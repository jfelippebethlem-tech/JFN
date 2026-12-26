"""QUADRO DE PROVAS: do achado da perícia à hipótese de improbidade, crime de licitação ou irregularidade (23/12/2026). Sem IA.

Objetivo do dono: «descobrir improbidade, corrupção e irregularidades administrativas de licitação e contratuais». O laudo prova o
defeito do ato e para aí. Aqui cada achado GRAVE, já com citação conferida, é ligado ao vício do catálogo e às hipóteses legais
(`knowledge/tipicidade`), e cada elemento que a lei exige sai em um de três estados:

  NOS_AUTOS  o documento citado o mostra (só a conduta e a norma violada chegam aqui);
  SINAL      há base objetiva, a confirmar: valor apontado como débito ou glosa, pagamento ligado a ele, e a INTENÇÃO, só por
             repetição acima do acaso (mesmo órgão ou fornecedor) ou trecho que revele que já se sabia. Ter recebido não é
             sinal de nada: quem recebeu é dito, e o vínculo com quem decidiu fica em FALTA;
  FALTA      nada nos autos lidos; vira pedido de diligência.

Água, luz e gás (monopólio legal) ficam só com a hipótese de controle externo: faltar contrato ali não sugere favorecimento.
Intenção, dano e autoria nunca saem daqui como provados: não podem ser presumidos (Lei 8.429/1992, art. 17-C, I). A tipificação é do
Ministério Público, do Tribunal de Contas e do Judiciário.
"""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

from compliance_agent.laudos_painel import SEM_DERRUBADO, texto_cortado
from compliance_agent.reporting.capitulos_laudo import vicio_do
from compliance_agent.reporting.intel_base import moeda

MIN_REPETE = 3
TOP_CADEIA = 60       # as de maior valor pago; a lista inteira sai de `tac_pago.cadeias`
TOP_TAC = 30          # as que mais receberam; a lista inteira sai de `tac_pago.por_empresa`
RESSALVA = ("Hipóteses para orientar diligência, não acusação. Intenção, dano e autoria aparecem no máximo como sinal a confirmar. Só "
            "entram processos já periciados, laudo sem conferência é proposta, e o rebaixado na conferência vai marcado, no fim.")
ESTADOS = {"NOS_AUTOS": 1.0, "SINAL": 0.5, "FALTA": 0.0}
ROTULO = {"conduta": "Conduta", "norma": "Norma violada", "dano": "Dano", "nexo": "Ligação com o pagamento", "dolo": "Intenção",
          "beneficiario": "Quem se beneficiou", "ato_lesivo": "Ato da empresa contra a licitação", "vantagem": "Vantagem do agente",
          "impacto_fiscal": "Falta de estimativa de impacto", "culpa_grave": "Dolo ou erro grosseiro do agente",
          "recebimento": "Valor indevido recebido"}
# o título do catálogo é o do vício consumado; aqui é hipótese, e o nome diz o que se viu
NOME = {"pagamento_fora_contrato_tac": "Pagamento sem contrato (indenização ou TAC)", "entrega_fantasma": "Medição ou atesto que não bate com o executado",
        "execucao_financeira_anomala": "Pagamento antecipado, a maior ou com multa e juros",
        "contratacao_direta_indevida": "Contratação direta fora das hipóteses legais", "propostas_cobertura": "Propostas com sinais de combinação",
        "emergencia_fabricada": "Emergência repetida ou sem fato concreto", "empresa_fachada": "Empresa sem estrutura aparente",
        "cartel_rodizio": "Concentração ou rodízio do mesmo grupo"}
# «sabia»: o próprio documento mostra que o problema era conhecido, ou combinado antes. Verbo no passado ou promessa, não opinião do perito
_RX_SABIA = re.compile(
    r"de antemão|garante\w* [^.]{0,40}(?:pagamento|indeniza)|sindicância[^.]{0,80}(?:confirm|conclu|reconhec)|"
    r"(?:parecer|assessoria|controladoria|contabilidade|auditoria)[^.]{0,90}(?:alert|advert|apont|apurou|constatou|recomend|contrári)|"
    r"reconhece[^.]{0,80}(?:sem (?:contrato|cobertura|licita)|irregular)|apesar d[aeo][^.]{0,40}(?:alerta|parecer|recomenda)|"
    r"já havia[^.]{0,60}(?:alert|aponta|recomenda)", re.I)
# contas que a contabilidade APUROU ou CONSTATOU no próprio ato não são aviso prévio: valem para «era conhecido», não para erro grosseiro
_RX_SO_APUROU = re.compile(r"\b(?:apurou|constatou|apont\w+)", re.I)
_SQL = """SELECT l.processo, l.modelo, coalesce((l.laudo->>'ob_paga')::numeric, 0), a - 'citacao' - 'doc_sha' FROM "{esq}".laudos_v2 l,
 jsonb_each(l.laudo->'eixos') e, jsonb_array_elements(CASE WHEN jsonb_typeof(e.value->'achados') = 'array' THEN e.value->'achados'
 ELSE '[]'::jsonb END) WITH ORDINALITY x(a, i) WHERE l.vigente AND a->>'estado' = 'VERIFICADO' AND coalesce(a->>'consequencia', 'ressalva') <> 'ressalva'""" + SEM_DERRUBADO


def _frase(rx: re.Pattern, texto: str, sem: re.Pattern | None = None) -> str | None:
    """A 1ª frase em que `rx` casa; com `sem`, casa sem contar as palavras de `sem`."""
    return next((f.strip() for f in re.split(r"(?<=[a-z0-9)»\"]\.)\s+(?=[A-ZÀ-Ú])", texto or "")
                 if rx.search(sem.sub("", f) if sem else f)), None)


def _prova(estado: str, texto: str, a: dict | None = None) -> dict:
    return {"estado": estado, "texto": texto, **({"processo": a["processo"], "doc_id": a.get("doc_id"), "pagina": a.get("pagina")} if a else {})}


def _risco(a: dict) -> float:
    v = a.get("valor_em_risco")
    return float(v) if isinstance(v, (int, float)) and v > 0 else 0.0


def _unicos(textos) -> list[str]:
    return list(dict.fromkeys(t.strip() for t in textos if t and t.strip()))


def elementos(achados: list[dict], pago: float, credor: dict | None, repete: dict, tac: dict | None = None,
              sinal: dict[str, str] | None = None, cadeia: dict | None = None) -> dict[str, dict]:
    """Os elementos que os achados de UM vício em UM processo sustentam. `repete` = {"orgao": (k, n), "fornecedor": (k, n)}: só o que
    passou no teste do acaso."""
    out: dict[str, dict] = {}
    direto = next((a for a in achados if a.get("forca_prova") == "direta"), None)
    if direto:
        out["conduta"] = _prova("NOS_AUTOS", direto["descricao"], direto)
        if direto.get("fundamento"):
            out["norma"] = _prova("NOS_AUTOS", direto["fundamento"], direto)
        if direto.get("ponto") in ("S5", "S6"):
            out["ato_lesivo"] = _prova("SINAL", direto["descricao"], direto)
    com_valor = max((a for a in achados if a.get("consequencia") in ("debito", "glosa") and _risco(a)), key=_risco, default=None)
    if com_valor:
        out["dano"] = _prova("SINAL", com_valor["descricao"], com_valor)
        if pago > 0:
            out["nexo"] = _prova("SINAL", "O processo tem Ordem Bancária paga; falta ligar o valor apontado ao pagamento exato.")
            if credor:
                out["recebimento"] = _prova("SINAL", f"Quem mais recebeu no processo: {credor['nome']}. Falta apurar quanto do valor apontado foi a ela.")
    if credor:
        out["beneficiario"] = _prova("FALTA", f"Falta apurar vínculo entre quem decidiu e quem mais recebeu: {credor['nome']}")
    if ag := (sinal or {}).get("agente_publico_no_qsa"):
        out["beneficiario"] = _prova("SINAL", f"Agente público entre os sócios da empresa, com CPF conferido: {ag}. Falta apurar se "
                                              "atuou na contratação e se já era sócio na data do pagamento.")
    sinais = []
    sabia = next(((a, f) for a in achados if (f := _frase(_RX_SABIA, a.get("descricao") or ""))), None)
    if sabia:
        sinais.append(f"Os autos indicam que o problema era conhecido: {sabia[1].rstrip('.')}")
    for quem, rotulo in (("orgao", "do mesmo órgão"), ("fornecedor", "do mesmo fornecedor")):
        if repete.get(quem):
            k, n = repete[quem]
            sinais.append(f"O mesmo problema em {k} dos {n} processos periciados {rotulo}, acima do que o acaso daria")
    if cadeia:
        sinais.append(f"Este pagamento é um elo de {cadeia['meses']} meses seguidos ({cadeia['de']} a {cadeia['ate']}) em que a mesma empresa "
                      f"foi paga sem contrato na mesma unidade ({cadeia['unidade']}): R$ {moeda(cadeia['pago'])}")
    if tac and tac["meses"] >= MIN_REPETE:
        sinais.append(f"A mesma empresa recebeu {tac['tacs']} indenizações por TAC publicadas em {tac['meses']} meses diferentes, "
                      f"R$ {moeda(tac['pago'])} em ordens bancárias")
    if tac is not None and (pca := (sinal or {}).get("previsto_no_pca")):
        sinais.append(f"A compra era previsível: {pca.split(' (ex.:')[0]}")
    if sinais:
        out["dolo"] = {**_prova("SINAL", ". ".join(sinais), sabia[0] if sabia else None), "conhecido": bool(sabia)}
    # repetição sozinha não é erro grosseiro; documento que mostra que já se fora avisado, sim, é sinal dele
    avisado = next(((a, f) for a in achados if (f := _frase(_RX_SABIA, a.get("descricao") or "", _RX_SO_APUROU))), None)
    if avisado:
        out["culpa_grave"] = _prova("SINAL", f"Os autos indicam aviso anterior: {avisado[1]}", avisado[0])
    return out


def _repeticoes(grupo: dict[str, str], com: dict[str, set[str]]) -> dict[tuple[str, str], tuple[int, int]]:
    """{(órgão ou fornecedor, vício): (k, n)} dos pares acima do acaso. `grupo` = {processo: chave}; `com` = {vício: processos}."""
    from compliance_agent.reincidencia import MAX_ACASO, chance_do_acaso
    todos, out = defaultdict(set), {}
    for p, g in grupo.items():
        todos[g].add(p)
    for v, ps in com.items():
        dentro = [p for p in ps if p in grupo]
        for g in {grupo[p] for p in dentro}:
            k, n = sum(grupo[p] == g for p in dentro), len(todos[g])
            fora = len(grupo) - n                       # a frequência é a dos OUTROS
            if k >= MIN_REPETE and fora and chance_do_acaso(k, n, (len(dentro) - k + 1) / (fora + 2)) <= MAX_ACASO:
                out[g, v] = (k, n)
    return out


def _peso(e: dict) -> float:
    """Repetição sozinha é o sinal mais fraco de intenção: vale metade do documento que mostra que já se sabia."""
    return ESTADOS[e["estado"]] / (2 if e["elemento"] == "dolo" and not e.get("conhecido") else 1)


def _hipoteses(vicio: str, tem: dict[str, dict], monopolio: bool = False) -> list[dict]:
    from compliance_agent.knowledge.tipicidade import PROVAS, enquadrar, regime
    e, out = enquadrar(vicio), []
    for rid in e.regimes if e else ():
        exige = e.provas_necessarias.get(rid)
        if not exige or (monopolio and rid not in ("controle_externo", "ressarcimento_empresa", "ressarcimento_agente")):
            continue
        r = regime(rid)
        els = [{"elemento": x, "rotulo": ROTULO[x], **tem.get(x, _prova("FALTA", f"Falta: {PROVAS[x]}"))} for x in exige]
        out.append({"regime": rid, "nome": r.nome, "dispositivo": r.dispositivo, "competente": r.orgao_competente, "elementos": els,
                    "proximidade": round(sum(_peso(x) for x in els) / len(els), 2)})
    return sorted(out, key=lambda x: (x["regime"] == "controle_externo", -x["proximidade"]))


def montar(achados: list[dict], credor: dict[str, dict], orgao: dict[str, str], lidos: set[str] | None = None,
           tacs: dict[str, dict] | None = None, sinais: dict[str, dict[str, str]] | None = None,
           cadeias: list[dict] | None = None, vereditos: dict[str, tuple[str, str]] | None = None) -> dict:
    """`achados` = achados conferidos de todos os laudos, cada um com `processo` e `pago`; `lidos` = todo processo periciado (a
    base do teste do acaso); `vereditos` = {processo: (veredito, justificativa)} da conferência. Puro."""
    from compliance_agent.aplicacao.detectores.concentracao_nicho import monopolio_legitimo
    from compliance_agent.knowledge.catalogo_vicios import obter
    from compliance_agent.laudos_painel import CONTRA
    ver = vereditos or {}
    contra = {p for p, (v, _m) in ver.items() if v in CONTRA}
    por: dict[tuple[str, str], list[dict]] = defaultdict(list)
    com: dict[str, set[str]] = defaultdict(set)
    for a in achados:
        if v := vicio_do(a):
            por[a["processo"], v].append(a)
            # sem empresa credora (guia de tributo, repasse) ou com concessionária, não há serviço contratado fora de contrato a repetir
            c = credor.get(a["processo"])
            if v != "pagamento_fora_contrato_tac" or (c and 2 * c["pago"] >= a["pago"] and not monopolio_legitimo(c["nome"])):
                com[v].add(a["processo"])
    lidos = lidos or {a["processo"] for a in achados}
    org = {p: orgao.get(p) or f"Unidade SEI {p.split('/')[0]}" for p in lidos}
    no_orgao = _repeticoes(org, com)
    no_forn = _repeticoes({p: credor[p]["cnpj"] for p in lidos if p in credor}, com)
    grave = {k for k, xs in por.items() if any(int(a.get("grau") or 0) >= 2 for a in xs)}
    elo = {p: x for x in reversed(cadeias or []) for p in x["processos"]}
    itens = []
    for p, v in grave:
        xs, cr = [a for a in por[p, v] if int(a.get("grau") or 0) >= 2], credor.get(p)
        mono = bool(cr) and monopolio_legitimo(cr["nome"])
        tac = (tacs or {}).get(cr["cnpj"][:8]) if cr and v == "pagamento_fora_contrato_tac" else None
        tem = elementos(xs, xs[0]["pago"], cr, {"orgao": no_orgao.get((org[p], v)),
                                                "fornecedor": no_forn.get((cr["cnpj"], v)) if cr and not mono else None}, tac,
                        (sinais or {}).get(cr["cnpj"][:8]) if cr else None, elo.get(p) if tac else None)
        if hip := _hipoteses(v, tem, mono):
            itens.append({"processo": p, "orgao": org[p], "vicio": v, "vicio_nome": NOME.get(v) or obter(v).nome, "pago": round(xs[0]["pago"], 2),
                          "cnpj": cr["cnpj"] if cr else None, "fornecedor": cr["nome"] if cr else None, "achados": len(xs),
                          "veredito": ver.get(p, (None, None))[0], "veredito_motivo": ver.get(p, (None, None))[1],
                          "resumo": xs[0]["descricao"], "tac": {c: v for c, v in tac.items() if c != "serie"} if tac else None,
                          "cadeia": {c: v for c, v in elo[p].items() if c != "processos"} if tac and p in elo else None,
                          # o maior, não a soma: peças do mesmo processo repetem o mesmo valor
                          "risco": round(max((_risco(a) for a in xs if a.get("consequencia") in ("debito", "glosa")), default=0.0), 2) or None,
                          "tira_duvida": _unicos(a.get("discriminante") for a in xs)[:5],
                          "outra_explicacao": _unicos(a.get("hipotese_inocente") for a in xs)[:3],
                          "hipoteses": hip, "proximidade": 0.0 if mono else hip[0]["proximidade"],
                          "sabia": bool(tem.get("dolo", {}).get("conhecido"))})
    itens.sort(key=lambda x: (x["processo"] in contra, -x["proximidade"], not x["sabia"], -(x["risco"] or 0), -x["pago"], x["processo"]))
    padroes = []
    for (o, v), (k, n) in no_orgao.items():
        ps = sorted((p for p in com[v] if org[p] == o), key=lambda p: ((p, v) not in grave, -por[p, v][0]["pago"]))
        padroes.append({"orgao": o, "vicio": v, "vicio_nome": NOME.get(v) or obter(v).nome, "processos": k, "periciados": n,
                        "graves": sum((p, v) in grave and p not in contra for p in ps), "pago": round(sum(por[p, v][0]["pago"] for p in ps), 2), "lista": ps})
    padroes.sort(key=lambda x: (-x["graves"], -x["pago"]))
    sem = {a["processo"] for a in achados if int(a.get("grau") or 0) >= 2} - {x["processo"] for x in itens}
    return {"itens": itens, "padroes": padroes, "processos": len({x["processo"] for x in itens}),
            "rebaixados": len({x["processo"] for x in itens} & contra), "sem_hipotese": len(sem)}


def _orgaos(fonte: sqlite3.Connection, processos: set[str]) -> dict[str, str]:
    """A unidade gestora que mais pagou no processo, pelo nome canônico."""
    from compliance_agent import ugs
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.ob_processo import grafias_gravadas
    out = {}
    for p in processos:
        grafias = sorted({*grafias_gravadas(fonte, [p]), "SEI-" + p})
        r = fonte.execute(f"SELECT ug_emitente FROM ob_orcamentaria_siafe WHERE processo IN ({','.join('?' * len(grafias))}) "
                          f"AND {ob_paga_sql(fonte)} GROUP BY 1 ORDER BY sum(valor) DESC LIMIT 1", grafias).fetchone()
        if r:
            out[p] = ugs.nome_canonico(str(r[0]), fallback="") or f"UG {r[0]}"
    return out


def _tacs(empresas: dict[str, dict], sin: dict[str, dict[str, str]], rotulo: dict[str, str]) -> list[dict]:
    """As TOP_TAC que mais receberam em meses repetidos e TODA empresa com agente público entre os sócios."""
    def linha(k: str, x: dict) -> dict:
        sk = sin.get(k, {})
        desde = sk.get("agente_desde")
        return {"cnpj_raiz": k, **{c: v for c, v in x.items() if c != "serie"}, "sinais": [rotulo[s] for s in rotulo if s in sk],
                "agente": sk.get("agente_publico_no_qsa"), "socios": sk.get("socios"), "agente_desde": desde,
                "pago_com_agente": round(sum(v for d, v in x["serie"] if d >= desde), 2) if desde else None}
    xs = sorted((linha(k, x) for k, x in empresas.items() if x["meses"] >= MIN_REPETE), key=lambda x: -x["pago"])
    return [x for i, x in enumerate(xs) if i < TOP_TAC or x["agente"]]


def listar() -> dict:
    from compliance_agent import assina_pela_empresa
    from compliance_agent.dominio import processo_id as PID
    from compliance_agent.laudos_painel import _conectar, chaves_derrubadas, contestacao, contestados, mascarar_payload, vereditos
    from compliance_agent.pessoas_tac import ler_saida
    from compliance_agent.reincidencia import _SQL_LIDOS, credores
    from compliance_agent.rotina_base import DATA
    from compliance_agent.tac_pago import SINAIS, cadeias, por_empresa
    from compliance_agent.tac_pago import sinais as sinais_tac
    con, esq = _conectar()
    try:
        linhas = con.execute(_SQL.format(esq=esq), (chaves_derrubadas(con, esq),)).fetchall()
        lidos = {PID.chave_processo(r[0]) or r[0] for r in con.execute(_SQL_LIDOS.format(esq=esq)).fetchall()}
        ver = {PID.chave_processo(p) or p: v for p, v in vereditos(con, esq).items()}
        contra = contestados(con, esq)
    finally:
        con.close()
    achados = [{**mascarar_payload({**a, **{c: texto_cortado(a.get(c)) for c in ("descricao", "hipotese_inocente", "discriminante")}}), "processo": PID.chave_processo(p) or p, "pago": float(ob or 0), "modelo": m,
                **({"valor_em_risco": None} if contestacao(contra, p, a) else {})} for p, m, ob, a in linhas]
    procs = lidos | {a["processo"] for a in achados}
    fonte = sqlite3.connect(f"file:{DATA / 'compliance.db'}?mode=ro", uri=True, timeout=30)
    try:
        cred, orgs, tac = credores(fonte, procs), _orgaos(fonte, procs), por_empresa(fonte)
        sin, cad = sinais_tac(fonte), cadeias(fonte, tac["pagos"])
    finally:
        fonte.close()
    return {"ok": True, "estado": "PENDENTE", **montar(achados, cred, orgs, procs, tac["empresas"], sin, cad, ver),
            "cadeias": cad[:TOP_CADEIA], "cadeias_total": len(cad), "cadeias_pago": round(sum(x["pago"] for x in cad), 2),
            "cadeias_um_ano": sum(x["meses"] >= 12 for x in cad),
            "tacs": _tacs(tac["empresas"], sin, SINAIS), "pessoas_tac": ler_saida(),
            "assina_pela_empresa": assina_pela_empresa.ler_saida(),
            "tacs_batem": tac["batem"], "tacs_por_valor": tac["por_valor"], "tacs_nao_batem": tac["nao_batem"], "ressalva": RESSALVA,
            "fonte": "laudos vigentes do motor (PostgreSQL), OB paga no SIAFE, TACs do Diário Oficial (compliance.db) e knowledge/tipicidade"}


def filtrar(r: dict, cnpj: str = "", processo: str = "") -> dict:
    """O mesmo resultado, só de uma empresa (pela raiz do CNPJ) ou de um processo."""
    from compliance_agent.dominio import processo_id as PID
    from compliance_agent.laudos_painel import CONTRA
    raiz, p = re.sub(r"\D", "", cnpj)[:8], (PID.chave_processo(processo) or processo.strip()) if processo.strip() else ""
    if cnpj.strip() and len(raiz) < 8:
        raise ValueError("CNPJ incompleto")
    itens = [x for x in r["itens"] if (not raiz or (x["cnpj"] or "").startswith(raiz)) and (not p or x["processo"] == p)]
    gente = r.get("pessoas_tac")
    if gente and (raiz or p):
        gente = {**gente, "itens": [x for x in gente["itens"] if (not raiz or x["cnpj_raiz"] == raiz)
                                    and (not p or any(y["processo"] == p for y in x["processos"]))],
                 "atesta_e_recebe": [x for x in gente.get("atesta_e_recebe", []) if (not raiz or x["cnpj_raiz"] == raiz)
                                     and (not p or any(d[0] == p for d in x["docs"] + x["docs_assina"]))],
                 "atesto_sem_cargo": [x for x in gente.get("atesto_sem_cargo", []) if (not raiz or raiz in x["raizes"])
                                      and (not p or any(y["processo"] == p for y in x["docs"]))],
                 **{k: [x for x in gente.get(k, []) if (not raiz or x["cnpj_raiz"] == raiz) and (not p or x["processo"] == p)]
                    for k in ("atesto_depois", "sem_apuracao", "inss_socios")},
                 **{k: [x for x in gente.get(k, []) if (not raiz or x["cnpj_raiz"] == raiz)
                        and (not p or any(y["processo"] == p for y in x["processos"]))] for k in ("diretor_socio", "diretor_na_escala")}}
    assina = r.get("assina_pela_empresa")
    if assina and (raiz or p):
        assina = {**assina, "itens": [x for x in assina["itens"] if (not raiz or x["cnpj_raiz"] == raiz)
                                      and (not p or any(d["processo"] == p for d in x["docs"]))]}
    return {**r, "assina_pela_empresa": assina, "itens": itens, "padroes": [] if raiz or p else r["padroes"], "pessoas_tac": gente,
            "tacs": [x for x in r.get("tacs", []) if not p and (not raiz or x["cnpj_raiz"] == raiz)],
            "cadeias": [x for x in r.get("cadeias", []) if (not raiz or x["cnpj_raiz"] == raiz) and (not p or p in x["processos"])],
            "processos": len({x["processo"] for x in itens}),
            "rebaixados": len({x["processo"] for x in itens if x["veredito"] in CONTRA})}


def em_texto(r: dict, n: int = 6) -> str:
    from compliance_agent.laudos_painel import CONTRA
    if not r["itens"]:
        return "Nenhum achado grave conferido nesse recorte. Isso não prova regularidade: só entram processos já periciados."
    reb = r["rebaixados"]
    linhas = [f"{r['processos'] - reb} processos com achado grave ligado a uma hipótese legal"
              + (f", mais {reb} rebaixado{'s' * (reb > 1)} na conferência, no fim da lista" if reb else "") + f". Os {min(n, len(r['itens']))} mais próximos de fechar:"]
    for x in r["itens"][:n]:
        h = x["hipoteses"][0]
        falta = [e["rotulo"].lower() for e in h["elementos"] if e["estado"] == "FALTA"]
        sinal = [e["rotulo"].lower() for e in h["elementos"] if e["estado"] == "SINAL"]
        linhas.append(f"• {x['processo']} ({x['orgao']}; {x['fornecedor'] or 'sem empresa com pagamento localizado'}): {x['vicio_nome']}. "
                      + ("REBAIXADO NA CONFERÊNCIA. " if x["veredito"] in CONTRA else "") +
                      f"Hipótese: {h['nome']}. Pago no processo: R$ {moeda(x['pago'])}."
                      + (f" Valor em risco: R$ {moeda(x['risco'])}." if x["risco"] else "")
                      + (f" Com sinal, a confirmar: {', '.join(sinal)}." if sinal else "") + (f" Falta: {', '.join(falta)}." if falta else ""))
    if r.get("tacs"):
        linhas.append("Quem mais recebeu sem contrato, por TAC publicado e pago:")
        linhas += [f"• {x['nome']}: R$ {moeda(x['pago'])} em {x['tacs']} TACs, {x['meses']} meses" for x in r["tacs"][:5]]
    if r.get("cadeias"):
        linhas.append("Meses seguidos pagos sem contrato, mesma empresa e mesma unidade:")
        linhas += [f"• {x['nome']} em {x['unidade']}: {x['meses']} meses ({x['de']} a {x['ate']}), R$ {moeda(x['pago'])}" for x in r["cadeias"][:5]]
    return "\n".join([*linhas, r["ressalva"]])
