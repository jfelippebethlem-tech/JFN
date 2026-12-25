# -*- coding: utf-8 -*-
"""FUNIL DA PERÍCIA do E11 — determinístico primeiro, juízo só no que precisa (dono 29/11/2026: "pode aprovar tudo").

ATRÁS DE FLAG: `JFN_PERICIA_FUNIL=1`. Sem ela o E11 roda exatamente como antes (`periciar.periciar`, todas as
fatias ao Opus). Só se liga por padrão depois do A/B (`tools/ab_pericia_funil.py`: concordância de grau ≥ 95%,
ZERO grau 2 perdido, tokens medidos) — ver `~/vault/refatoracao/funil-pericia-divergencias.md`.

CAMADAS:
  1. FATOS (E8, VERIFICADOS: citação literal já conferida por código) — o mesmo `fatos_pg` do E11.
  2. REGRAS (`compliance_agent.pericia_regras`): regime, teto de dispensa, OB paga × contrato, sequência OB × atesto
     × NF, peças presentes (ausência = lacuna, R1), sanção. Número nunca vem da IA.
  3. TRIAGEM (`triar`): vai ao juízo só se (a) alguma regra deu BANDEIRA que depende de EFEITO (R4), (b) OB paga
     ≥ limiar (`conferencia_risco.limiar_valor`, R$ 1 mi) ou INDISPONÍVEL (na dúvida, entra), ou (c) sorteio 1/8
     (`conferencia_risco.sorteado`, recall). Senão: laudo "SEM SINAL (código)", NÃO julgado, nunca VERIFICADO.
  4. JUÍZO: UMA chamada com os FATOS + PREMISSAS das regras + só os TRECHOS das bandeiras (os documentos citados nas
     evidências, até `ALVO_CHARS`), em vez do processo inteiro fatiado. Juiz = Sonnet da assinatura; sobe ao Opus
     (o Opus prevalece) quando o Sonnet dá grau 2, responde inválido, o valor é alto (`conferente_sonnet.limiar_alto`,
     R$ 10 mi, INDISPONÍVEL conta como alto) ou cai no sorteio 1/8 que mede o Sonnet contra o Opus.
A validação (citação ancorada, R1/R4/R7, grau estrito) e a gravação versionada são as MESMAS do E11.
"""
from __future__ import annotations

import os
import re

from compliance_agent.adaptadores.llm import prompt_seguro as PS
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.dominio import mascara as M

ENV = "JFN_PERICIA_FUNIL"
VERSAO = "funil-1"
PROMPT_VERSION = "pv2-1+funil-1"
MODELO_SONNET = "claude-sonnet-5-5"
TETO_FATOS = 30_000           # bloco de fatos do juízo (o processo inteiro, sem a linha do tempo repetida por fatia)
SEM_SINAL = "SEM_SINAL_CODIGO"
TETO_DOC = 12_000            # uma peça gigante não come o espaço das outras bandeiras


def ativo() -> bool:
    return os.environ.get(ENV, "").strip().lower() in ("1", "true", "on", "sim")


def datas_ob_siafe(processo: str, fonte) -> list[str] | None:
    """Datas (dd/mm/aaaa) das OB PAGAS do processo, pela MESMA régua do total do E11 (`ob_processo`, `_ob_paga`)."""
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    k = chave_processo(processo)
    d = obs_por_processo(fonte, [processo], autos=True, so_pagos=True).get(k) if k else None
    return list(d.get("datas") or []) if d else None


def valores_ob_siafe(processo: str, fonte) -> list[float] | None:
    """Valores (efetivos) das OB PAGAS do processo, mesma régua das datas — insumo do R_OB_LIQUIDA (29/11/2026)."""
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    k = chave_processo(processo)
    d = obs_por_processo(fonte, [processo], autos=True, so_pagos=True).get(k) if k else None
    return [x["valor_efetivo"] for x in d.get("obs") or [] if x["valor_efetivo"] > 0] or None if d else None


def ob_por_credor_siafe(processo: str, fonte) -> dict[str, list[tuple[str, float]]] | None:
    """{credor: [(data dd/mm/aaaa, valor efetivo)]} das OB PAGAS do processo (mesma régua das datas) — insumo do
    R_SITUACAO_NA_DATA e do R_IDADE_FORNECEDOR:
    a situação cadastral de um CNPJ só se compara com as OB pagas A ELE (29/11: o CNPJ citado nos fatos de dois
    processos não era o credor das OB e virava falso positivo)."""
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    k = chave_processo(processo)
    d = obs_por_processo(fonte, [processo], autos=True, so_pagos=True).get(k) if k else None
    out: dict[str, list[tuple[str, float]]] = {}
    for x in (d or {}).get("obs") or []:
        if x.get("valor_efetivo", 0) > 0 and x.get("credor"):
            dg = re.sub(r"\D", "", str(x["credor"]))
            out.setdefault(dg if len(dg) in (11, 14) else str(x["credor"]), []).append((x.get("data"), x["valor_efetivo"]))   # CG… fica como veio
    return out or None


def cadeia_empenho_siafe(processo: str, fonte) -> list[dict] | None:
    """Uma linha por OB paga do processo, com o fim da competência e o empenho a que a NL se liga; NE não coletada fica
    None (lacuna). Base sem NE/NL → None."""
    import calendar
    import sqlite3
    from datetime import date

    from compliance_agent import pericia_regras as PR
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    k = chave_processo(processo)
    d = obs_por_processo(fonte, [processo], autos=True, so_pagos=True).get(k) if k else None
    linhas = []
    try:
        paga = _ob_paga(fonte)
        for o in (d or {}).get("obs") or []:
            if o["valor_efetivo"] <= 0:                  # devolvida não é pagamento
                continue
            for r in fonte.execute(
                    "SELECT o.credor, o.competencia, e.numero, e.data_emissao, e.natureza, e.tipo_alt FROM (SELECT credor, "
                    f"competencia, nl, ug_emitente FROM ob_orcamentaria_siafe WHERE {paga} AND numero_ob = ? AND ug_emitente = ?) o "
                    "LEFT JOIN nl_siafe l ON l.numero = o.nl AND l.ug_emitente = o.ug_emitente "
                    "LEFT JOIN ne_siafe e ON e.numero = l.ne AND e.ug_emitente = l.ug_emitente LIMIT 1",
                    (o["numero_ob"], o["ug"])):
                m = re.fullmatch(r"(0[1-9]|1[0-2])/(20\d\d)", str(r[1] or "").strip())
                fim = date(int(m[2]), int(m[1]), calendar.monthrange(int(m[2]), int(m[1]))[1]) if m else None
                linhas.append({"ob": o["numero_ob"], "credor": r[0], "fim_competencia": fim, "ne": r[2],
                               "data_ne": PR.data_de(r[3]), "natureza": r[4], "reforco": bool(r[5])})
    except sqlite3.OperationalError:
        return None
    return linhas or None


def pago_a_ente_publico(ob_por_credor: dict | None, fonte) -> float:
    """R$ das OB pagas do processo cujo credor é ÓRGÃO: código de UG no campo do credor, ou CNPJ de ente público
    (`credor_generico.raizes_publicas`). 350005/004838/2025: três OB de R$ 5.387.372,04 da UG 261100 à UG 266500 saíam
    como «pago» num conserto de viatura. Medido em 23/12/2026: 266 de 2.459 laudos com OB, 169 deles por inteiro.
    Pode ser repasse, tributo ou retenção: o código só afirma QUEM recebeu."""
    if not ob_por_credor:
        return 0.0
    from compliance_agent.credor_generico import raizes_publicas
    pub = raizes_publicas(fonte)
    return round(sum(v for c, xs in ob_por_credor.items() for _, v in xs
                     if re.fullmatch(r"\d{6}", c.strip()) or (len(c) == 14 and c[:8] in pub)), 2)


def _alvo_situacao(cnpj: str | None, cnpj_fato: str | None, ob_por_credor: dict | None) -> tuple[str | None, list | None]:
    """CNPJ cuja situação se mede e as OB pagas A ELE [(data, valor)]: o do contrato (parâmetro); senão o credor-CNPJ que
    mais recebeu OB; o CNPJ dos fatos só vale se for credor. Sem OB a ele: None (a regra fica PENDENTE)."""
    por = {c: v for c, v in (ob_por_credor or {}).items() if len(c) == 14}
    alvo = re.sub(r"\D", "", cnpj or "") or None
    if not alvo and por:
        alvo = max(por, key=lambda c: len(por[c]))
    if not alvo and cnpj_fato:
        alvo = re.sub(r"\D", "", cnpj_fato)
    return alvo, (por.get(alvo) if alvo else None)


def cadastro_da_fonte(caminho_fonte, cnpj: str) -> dict:
    """Cadastro da Receita, porte e pico de recebimento do CNPJ, lidos da fonte distribuída ao nó (`receita_credor`)."""
    from compliance_agent import receita_credor
    fonte = P.E8.abrir_fonte(caminho_fonte)
    try:
        return receita_credor.ler(fonte, cnpj)
    finally:
        fonte.close()


def regras_processo(fatos: list[dict], *, ob_paga: float | None, datas_ob: list[str] | None,
                    obs_valores: list[float] | None, ob_por_credor: dict | None, cnpj: str | None = None,
                    sancoes=None, suja=None, contratos_siga: list[dict] | None = None, cadastro=None,
                    cadeia: list[dict] | None = None) -> list:
    """As regras determinísticas (`pericia_regras.avaliar`) com os insumos do SIAFE e da Receita — a MESMA conta no
    funil e no caminho normal do E11 (5/12/2026: antes só o funil, desligado, as via). `cadastro(cnpj)`: ver
    `cadastro_da_fonte`; sem ele, situação, idade e porte ficam INDISPONÍVEL."""
    from compliance_agent import pericia_regras as PR
    cnpj_fato = next((f.get("valor") for f in fatos if f.get("tipo") == "cnpj" and
                      len(re.sub(r"\D", "", str(f.get("valor") or ""))) == 14), None)
    # situação cadastral NA DATA do CNPJ que RECEBEU (base primária da Receita, 0 ms por CNPJ) × as OB pagas a ele
    alvo_sit, obs_alvo = _alvo_situacao(cnpj, cnpj_fato, ob_por_credor)
    cad = cadastro(alvo_sit) if cadastro and alvo_sit and len(alvo_sit) == 14 else {}
    # sanção mede o MESMO CNPJ da situação cadastral (5/12: sem CNPJ nos fatos, ficava "não resolvido" com o credor
    # das OB já conhecido)
    return PR.avaliar(fatos, ob_paga=ob_paga, datas_ob=datas_ob, cnpj=cnpj or cnpj_fato or alvo_sit, sancoes=sancoes,
                      suja=suja, obs_valores=obs_valores, situacao=cad.get("situacao"), obs_credor=obs_alvo,
                      abertura=cad.get("abertura"), porte=cad.get("porte"), pico_empresa=cad.get("pico"), cnae=cad.get("cnae"),
                      contratos_siga=contratos_siga, cadeia=cadeia)


def triar(resultados, *, ob_paga: float | None, chave: str) -> dict:
    from compliance_agent import pericia_regras as PR
    from compliance_agent.llm import conferencia_risco as CR
    motivos = [f"bandeira:{r.regra}" for r in PR.bandeiras(resultados)]
    # "sem sinal" só se afirma com as regras de EFEITO MEDIDAS (INDISPONÍVEL ≠ sem sinal): medido 29/11, 2 de 20
    # processos com grau 2 do Opus e OB < R$ 1 mi passavam sem bandeira porque a regra não tinha insumo
    nao_medidas = [r.regra for r in resultados if r.regra in PR.REGRAS_DE_EFEITO and r.sinal is None]
    if nao_medidas:
        motivos.append("regras_nao_medidas:" + ",".join(nao_medidas))
    if ob_paga is None:
        motivos.append("valor_indisponivel")
    elif ob_paga >= CR.limiar_valor():
        motivos.append("valor_alto")
    if CR.sorteado(chave):
        motivos.append("amostra")
    return {"vai_ao_juizo": bool(motivos), "motivos": motivos}


def sobe_ao_opus(contrib: dict | None, *, ob_paga: float | None, chave: str) -> list[str]:
    """Motivos para o Opus refazer o juízo do Sonnet (vazio = o Sonnet fecha)."""
    from compliance_agent.llm import conferencia_risco as CR
    from compliance_agent.llm import conferente_sonnet as CS
    m = []
    if contrib is None or "_absteve" in contrib:
        m.append("sonnet_invalido_ou_absteve")
    elif any(isinstance(e, dict) and e.get("grau") == 2 for e in contrib.values()):
        m.append("grave")
    if ob_paga is None or ob_paga >= CS.limiar_alto():
        m.append("valor_alto")
    if CR.sorteado(f"{chave}|opus"):
        m.append("amostra_sonnet")
    return m


def docs_das_bandeiras(p: P.Preparo, resultados, fatos: list[dict], alvo: int = P.ALVO_CHARS) -> list[str]:
    """Documentos que o juiz relê: os das evidências das bandeiras primeiro, depois os dos fatos de maior peso
    (ressalva, decisão, parecer, justificativa), até `alvo` caracteres. Nunca documento fora do processo."""
    from compliance_agent import pericia_regras as PR
    ordem: list[str] = []
    for r in PR.bandeiras(resultados):
        ordem += [e["doc_id"] for e in r.evidencias if e.get("doc_id")]
    peso = {t: i for i, t in enumerate(("ressalva", "decisao", "parecer", "justificativa", "condicao", "ato"))}
    ordem += [f["doc_id"] for f in sorted((f for f in fatos if f.get("tipo") in peso), key=lambda f: peso[f["tipo"]])]
    out, total = [], 0
    for d in dict.fromkeys(ordem):
        o = p.originais.get(d)
        if o is None:
            continue
        n = min(len(o["texto"]), TETO_DOC)
        if total + n > alvo and out:
            continue
        out.append(d)
        total += n
    return out


def montar_fatia(p: P.Preparo, doc_ids: list[str], fatos: list[dict]) -> P.Fatia:
    mapa: dict = {}
    docs = []
    for d in doc_ids:
        o = p.originais[d]
        texto, mapa = M.mascarar(o["texto"][:TETO_DOC], mapa, estrito=True)
        if M.cpfs_expostos(texto):
            raise P.ErroPermanente(f"{p.processo}: CPF com DV válido sobrou depois da máscara — nada é enviado")
        docs.append(PS.Documento(documento_id=d, texto=texto, versao_sha256=o["sha"],
                                 metadados={"titulo": M.mascarar(o["titulo"], mapa, estrito=True)[0]}))
    ftxt, fora = P.bloco_fatos(fatos, set(p.originais), teto=TETO_FATOS)
    ftxt, mapa = M.mascarar(ftxt, mapa, estrito=True)
    if M.cpfs_expostos(ftxt):
        raise P.ErroPermanente(f"{p.processo}: CPF com DV válido no bloco de fatos depois da máscara")
    if ftxt:
        docs.append(PS.Documento(documento_id=P.DOC_FATOS, texto=ftxt, origem="metadados"))
    chave = P.chave_fatia(p.processo, docs, ftxt, p.eixos, prompt_version=PROMPT_VERSION, modelo="funil")
    return P.Fatia(idx=0, chave=chave, mapa=mapa, documentos=docs, doc_ids=list(doc_ids), fatos_fora=fora)


_NOTA_FUNIL = ("\n\nMODO FUNIL: você recebe TODOS os fatos verificados do processo, os resultados da camada "
               "determinística (premissas calculadas por código) e SÓ os documentos ligados às bandeiras. Julgue as "
               "bandeiras e o que os fatos mostram; ponto que dependa de peça não enviada é `indeterminado` (R8).")


def juiz_modelo(modelo: str, con_fluxo=None):
    """Como `periciar.juiz_assinatura`, com o modelo escolhido (Sonnet ou Opus), sempre pela ASSINATURA."""
    from compliance_agent.adaptadores.llm import gateway as G

    def julgar(sis: str, instr: str, documentos: list):
        if P.motivo_assinatura(con_fluxo):
            return None
        try:
            r = G.chamar(P.TAREFA, [{"role": "system", "content": sis}, {"role": "user", "content": instr}],
                         prompt_version=PROMPT_VERSION, modelo_pref=modelo, classe_dado="interno",
                         documentos=documentos, max_tokens=P.MAX_TOKENS_SAIDA, timeout=900, so_camadas=[2])
        except (G.SemProvedor, G.OrcamentoEsgotado, G.CamadaForaDaPolitica):
            return None
        return P.Julgamento(texto=r.texto, motor=P.rotulo_motor(r.modelo, modelo))
    return julgar


def periciar_funil(con, processo: str, juiz_sonnet, juiz_opus, *, fatos: list[dict], ob_paga: float | None,
                   datas_ob: list[str] | None = None, cnpj: str | None = None, cerebro: dict | None = None,
                   eixos: tuple[str, ...] | None = None, con_cap=None, sancoes=None, suja=None,
                   gravar: bool = True, obs_valores: list[float] | None = None,
                   ob_por_credor: dict[str, list[str]] | None = None, cadastro=None,
                   cadeia: list[dict] | None = None) -> dict:
    from compliance_agent import pericia_regras as PR
    p = P.preparar(processo, fatos, eixos=eixos, con_cap=con_cap, textos_lidos={})
    rs = regras_processo(fatos, ob_paga=ob_paga, datas_ob=datas_ob, obs_valores=obs_valores,
                         ob_por_credor=ob_por_credor, cnpj=cnpj, sancoes=sancoes, suja=suja, cadastro=cadastro, cadeia=cadeia)
    tri = triar(rs, ob_paga=ob_paga, chave=processo)
    regras = [r.como_dict() for r in rs]
    cerebro = cerebro if cerebro is not None else {"estado": P.INDISPONIVEL, "motivo": "não consultado"}
    base = {"processo": processo, "funil": {"versao": VERSAO, "regras_versao": PR.VERSAO, "triagem": tri,
                                            "regras": regras}}
    contribs, invalidas, motor, julgamentos = [], [], "codigo", []
    fatia = None if p.fora_da_porta or not tri["vai_ao_juizo"] else montar_fatia(p, docs_das_bandeiras(p, rs, fatos),
                                                                                 fatos)
    pf = P.Preparo(**{**p.__dict__, "fatias": [fatia] if fatia else []})
    pf.chave = P.chave_laudo(processo, [fatia.chave] if fatia else [f"sem_juizo:{PR.VERSAO}:{p.chave}"], p.fatos_sha,
                             p.eixos, prompt_version=PROMPT_VERSION, modelo=VERSAO)
    if gravar:
        v = P.laudo_vigente(con, processo)
        if v and v["chave"] == pf.chave:             # mesma chave ⇒ nada é refeito nem pago de novo (como o E11)
            return {**base, "chave": pf.chave, "ja_periciado": True, "versao": v["versao"], "laudo_id": v["id"],
                    "fonte_texto": p.fonte_texto, "fatias": [pf.chave]}
    if fatia is not None:
        sis, instr = P.montar_prompt(P.Preparo(**{**p.__dict__, "fatias": [fatia]}), fatia, ob_paga=ob_paga,
                                     cerebro=cerebro)
        sis, instr = sis + _NOTA_FUNIL, instr + "\n" + PR.premissas(rs)
        r = juiz_sonnet(sis, instr, fatia.documentos)
        if r is None:
            raise P.SemCota(f"{processo}: juiz Sonnet sem cota (funil) — o processo NÃO foi periciado")
        c = P.interpretar(r.texto, p, fatia, ob_paga=ob_paga)
        julgamentos.append({"motor": r.motor, "grau": _grau_max(c)})
        motor = r.motor
        subir = sobe_ao_opus(c, ob_paga=ob_paga, chave=processo)
        if subir:
            r2 = juiz_opus(sis, instr, fatia.documentos)
            if r2 is None:
                raise P.SemCota(f"{processo}: Opus sem cota para conferir o Sonnet ({', '.join(subir)})")
            c2 = P.interpretar(r2.texto, p, fatia, ob_paga=ob_paga)
            julgamentos.append({"motor": r2.motor, "grau": _grau_max(c2), "motivos": subir})
            c, motor = c2, r2.motor                   # divergiu → vale o Opus (regra da casa)
        if c is None:
            invalidas.append(fatia)
        else:
            contribs.append(c)
    laudo = P.montar_laudo(pf, contribs, invalidas, modelo=motor, ob_paga=ob_paga,
                           cnpj_resolvido=bool(cnpj) or any(f.get("tipo") == "cnpj" and len(re.sub(
                               r"\D", "", str(f.get("valor") or ""))) == 14 for f in fatos), cerebro=cerebro)
    laudo["prompt_version"] = PROMPT_VERSION
    laudo["fonte_texto"] = p.fonte_texto
    laudo["funil"] = {**base["funil"], "julgamentos": julgamentos,
                      "docs_enviados": fatia.doc_ids if fatia else [], "docs_com_texto": len(p.originais)}
    if fatia is None and not p.fora_da_porta:
        laudo["estado_global"] = SEM_SINAL
        for e in laudo["eixos"].values():
            e["estado"], e["motivo"] = P.INCERTO, "sem sinal (código): não julgado por IA — amostra 1/8 vai ao juízo"
    if p.fora_da_porta:
        laudo["fora_da_porta"] = p.fora_da_porta
    out = {**base, "chave": pf.chave, "grau_global": laudo["grau_global"], "estado_global": laudo["estado_global"],
           "julgamentos": julgamentos, "laudo": laudo}
    if gravar:
        g = P.gravar_laudo(con, laudo)
        out.pop("laudo")                             # o efeito viaja na fila: o laudo fica só no PG
        out.update({"versao": g["versao"], "laudo_id": g["id"], "nova_versao": g["nova"], "ja_periciado": False,
                    "fonte_texto": p.fonte_texto, "fatias": [pf.chave]})
    return out


def _grau_max(c: dict | None) -> int | None:
    if not c or "_absteve" in c:
        return None
    gs = [e["grau"] for e in c.values() if isinstance(e, dict) and e.get("grau") is not None]
    return max(gs) if gs else None
