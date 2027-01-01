# -*- coding: utf-8 -*-
"""FICHA OFICIAL do processo para a perícia (E11) — o que as fontes OFICIAIS já sabem e os autos lidos não mostram.

Por que existe (medido 4/12/2026 nos 418 laudos julgados): o laudo recebia só o texto das peças e o TOTAL pago.
  · pontos contábeis O2/O3 (empenho prévio, OB ≤ liquidado) ficavam 88–90% `indeterminado` — as datas e as NL de cada
    OB estão no SIAFE, não na fatia;
  · contratação/preço ~85% `indeterminado` — o processo lido é, em geral, o de PAGAMENTO; a contratação e os aditivos
    moram em outros processos (a FAMÍLIA: quem ele cita e quem o cita);
  · 193 processos com 390 indícios dos detectores (E10) e NENHUM com laudo que os visse: `periciar(sinais=…)` existia
    e o handler nunca passava (186 desses achados ligam VÁRIOS processos e nem tinham `processo` preenchido).

Regra: a ficha é CONTEXTO CALCULADO (como o cérebro e os sinais) — orienta o que procurar e permite confrontar; NÃO é
documento dos autos e NÃO pode ser citada. Divergência entre ficha e autos é, ela mesma, coisa a apontar (com a citação
do documento). Fonte ausente = INDISPONÍVEL declarado (nunca "nada consta").
"""
from __future__ import annotations

import os
import re
import sqlite3

from compliance_agent import vigencia as V

MAX_OBS = 25            # OBs listadas (as mais recentes); o total e a contagem vêm sempre inteiros
MAX_FAMILIA = 15
MAX_SINAIS = 30
TABELA_FAMILIA = "sei_familia"          # embutida na cópia distribuída da fonte (fonte_coleta.distribuir)


def _tem(con, t: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None


def familia(fonte: sqlite3.Connection, processo: str) -> dict:
    """Processos que ESTE cita e que o CITAM (nº de documentos que citam), da tabela embutida na fonte."""
    con, propria = fonte, False
    if not _tem(fonte, TABELA_FAMILIA):          # nó: a família vem em arquivo próprio ao lado da fonte
        from compliance_agent.fluxo.fonte_coleta import FAMILIA_DB
        if not FAMILIA_DB.is_file():
            return {"estado": "INDISPONIVEL", "motivo": "mapa de família ausente neste nó"}
        con, propria = sqlite3.connect(f"file:{FAMILIA_DB}?mode=ro", uri=True), True
    n = V.so_digitos(processo)
    out = {"estado": "OK", "cita": [], "citado_por": []}
    try:
        rows = con.execute(
            f"SELECT outro, direcao, n_docs, no_acervo FROM {TABELA_FAMILIA} WHERE processo_norm = ? "
            f"ORDER BY n_docs DESC", (n,)).fetchall()
    finally:
        if propria:
            con.close()
    for outro, direcao, k, no_acervo in rows:
        lista = out["cita" if direcao == "cita" else "citado_por"]
        if len(lista) < MAX_FAMILIA:
            lista.append({"processo": outro, "n_docs": k, "no_acervo": bool(no_acervo)})
    return out


def obs(fonte: sqlite3.Connection, processo: str) -> dict:
    """OB PAGAS do processo (régua única `ob_processo`), com data, valor efetivo, NL e credor."""
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    k = chave_processo(processo)
    d = obs_por_processo(fonte, [processo], autos=True, so_pagos=True).get(k) if k else None
    if d is None or d.get("total") is None:
        r = {"estado": "INDISPONIVEL", "motivo": "nenhuma OB paga ligada pelo nº do processo (não prova ausência)"}
        if p := pago_em_outros(fonte, processo):
            r["pago_em_outros"] = p
        return r
    itens = sorted(({"data": V.iso(o.get("data")), "valor": float(o.get("valor_efetivo") or 0), "nl": o.get("nl"),
                     "numero_ob": o.get("numero_ob"), "credor": o.get("credor"), "ug": o.get("ug")}
                    for o in d.get("obs") or [] if float(o.get("valor_efetivo") or 0) > 0),
                   key=lambda x: x["data"] or "", reverse=True)
    anotar_retencao(fonte, itens)
    return {"estado": "OK", "total": round(float(d["total"]), 2), "n": len(itens), "itens": itens[:MAX_OBS]}


def pago_em_outros(fonte: sqlite3.Connection, processo: str) -> dict | None:
    """Processo sem OB própria: o que saiu com o número de outro. Primeiro o vínculo contábil (empenho deste processo); depois o que o
    órgão escreveu na observação da OB; depois o processo de pagamento que os autos nomeiam; sem os três, o provável (empresa contratada paga em processo que cita este)."""
    from compliance_agent.ob_processo import pagos_pelos_autos, pagos_por_citacao, pagos_por_empenho, pagos_por_observacao
    p, via = pagos_por_empenho(fonte, processo), "empenho"
    dito = pagos_por_observacao(fonte, processo)
    if p is None and dito:
        p, via = dito, "observacao"
    if p is None and (nos_autos := pagos_pelos_autos(fonte, processo)):
        p, via = nos_autos, "autos"
    if p is None:
        fam = familia(fonte, processo)
        p, via = pagos_por_citacao(fonte, processo, [x["processo"] for x in fam.get("citado_por") or []]), "citacao"
    r = p and {"via": via, "total": p["total"], "n": p["n"], "n_processos": len(p["processos"]),
               "empenhos": p.get("empenhos", [])[:10], "processos": dict(list(p["processos"].items())[:10])}
    if r and via == "empenho" and dito:                  # OB que a observação liga a este processo e o empenho não alcançou
        ja = {(o["numero_ob"], o["ug"]) for o in p["obs"]}
        if mais := [o for o in dito["obs"] if (o["numero_ob"], o["ug"]) not in ja]:
            r["mais_pela_observacao"] = {"n": len(mais), "total": round(sum(o["valor_efetivo"] for o in mais), 2)}
    return r


def anotar_retencao(fonte: sqlite3.Connection, itens: list[dict]) -> None:
    """Põe em cada OB o bruto e o retido da sua NL quando a OB é menor que o bruto. 26/12/2026: a ficha só dava o líquido, e o perito
    apontava como diferença sem explicação o IR retido na fonte (080002/022394/2026: NL de R$ 24.026,98, retido R$ 1.153,30, OB
    de R$ 22.873,68). A conta fecha por NL, que pode ter mais de uma OB; o que não fecha sai com o valor que falta."""
    if not _tem(fonte, "nl_siafe"):
        return
    pago: dict[tuple, float] = {}
    for o in itens:
        pago[(o["nl"], o["ug"])] = pago.get((o["nl"], o["ug"]), 0.0) + o["valor"]
    for o in itens:                      # as OB já passaram pela régua `_ob_paga` (`obs_por_processo`); o status abaixo é o da NL
        r = fonte.execute("SELECT valor, valor_retido FROM nl_siafe WHERE numero = ? AND ug_emitente = ? AND status = 'Contabilizado'",
                          (o["nl"], o["ug"])).fetchone() if o["nl"] else None
        soma = pago[(o["nl"], o["ug"])]
        if r and r[0] and r[0] - soma > 0.01:
            retido = float(r[1] or 0)
            o["nl_bruto"], o["nl_retido"], o["nl_falta"] = r[0], retido, round(r[0] - retido - soma, 2)


def sinais_e10(processo: str, con=None) -> list[dict]:
    """Indícios dos detectores (E10) ligados ao processo — pelo `processo` único OU pelo vínculo com vários."""
    from compliance_agent.aplicacao.estagios import detectar as D
    esq = D.esquema_vigente()
    dig = V.so_digitos(processo)
    if not dig:
        return []
    proprio = con is None
    con = con or D.conectar({})
    try:
        rows = con.execute(
            f'SELECT e.regra_id, a.estado, a.observacao, a.hipoteses_alternativas FROM "{esq}".execucao_regra e '
            f'JOIN "{esq}".achado a ON a.execucao_regra_id = e.id WHERE a.status <> \'arquivado\' AND a.estado IN (\'INDICIO\', \'INCERTO\') AND '
            # pelos DÍGITOS: o E10 grava `SEI-310003/…` e `310003/…` (medido 4/12); a perícia usa a forma sem prefixo
            "(regexp_replace(coalesce(e.processo, ''), '\\D', '', 'g') = %s OR EXISTS (SELECT 1 FROM "
            "jsonb_array_elements(coalesce(e.resultado->'vinculo_processo'->'processos', '[]'::jsonb)) x "
            "WHERE regexp_replace(coalesce(x->>'processo', ''), '\\D', '', 'g') = %s)) ORDER BY e.id DESC LIMIT %s",
            (dig, dig, MAX_SINAIS * 3)).fetchall()
    finally:
        if proprio:
            con.close()
    out, vistos = [], set()
    for r in rows:                      # o mesmo indício volta por rodada/escopo: um por (detector, resumo)
        if (r[0], r[2]) in vistos:
            continue
        vistos.add((r[0], r[2]))
        out.append({"detector": r[0], "estado": r[1], "resumo": r[2],
                    "hipoteses_inocentes": [h for h in (r[3] or []) if isinstance(h, str)][:3]})
    return out[:MAX_SINAIS]


def sinais(processo: str) -> list[dict]:
    """E10 + o que as regras de `data/padroes` e `achados.db` provaram no processo (31/12/2026: 44 regras não chegavam aqui).
    Fora da chave de reaproveitamento da fatia: ligar não refaz leitura já paga."""
    from compliance_agent import sinais_regras as SR
    return sinais_e10(processo) + SR.do_processo(processo)


def tacs(fonte: sqlite3.Connection, processo: str) -> list[dict]:
    """TAC cujo extrato no DOERJ traz o nº DESTE processo. 26/12/2026: a mesma peça publica vários termos, e o perito atribuía a este
    processo o TAC de outra empresa ou unidade (080002/025990/2026: citou o 3004/2026; o do processo é o 3021/2026)."""
    if not _tem(fonte, "doerj_tac"):
        return []
    return [dict(zip(("numero", "fornecedor", "valor", "assinatura", "objeto"), r)) for r in fonte.execute(
        "SELECT DISTINCT numero_tac, fornecedor, valor, data_assinatura, objeto FROM doerj_tac WHERE processo IN (?, ?) ORDER BY data_doe",
        (processo, f"SEI-{processo}"))]


def _nome(t: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(t or "").upper())


MAX_SERIE_TAC = 12


def serie_do_tac(fonte: sqlite3.Connection, processo: str, termos: list[dict]) -> list[dict]:
    """Os outros termos da mesma empresa na MESMA unidade, do mais novo ao mais velho: com eles o perito compara mensalidade, postos e mês
    repetido sem sair do processo. Sem unidade reconhecida no objeto, nada (série de outra unidade levaria a conta errada)."""
    from compliance_agent import tac_irregularidades as TI
    alvo = {(_nome(t["fornecedor"]), lugar) for t in termos if (lugar := TI._lugar(t["objeto"])) and TI._rx_unidade(lugar)}
    if not alvo:
        return []
    proprio, vistos, out = V.so_digitos(processo), set(), []
    for doe, num, forn, valor, proc, obj in fonte.execute(
            "SELECT data_doe, numero_tac, fornecedor, valor, processo, objeto FROM doerj_tac WHERE valor > 0 ORDER BY data_doe DESC"):
        dig = V.so_digitos(proc or "")
        if dig in ("", proprio) or (dig, num) in vistos or not any(
                _nome(forn) == n and TI._rx_unidade(lugar).search(TI.TP._maiusculas(obj or "")) for n, lugar in alvo):
            continue
        vistos.add((dig, num))
        out.append({"processo": proc, "numero": num, "valor": valor, "objeto": obj})
        if len(out) >= MAX_SERIE_TAC:
            break
    return out


# 01/01/2027, dono: «pode periciar os TACs melhor». MEDIDO em 222 laudos de TAC: 16 trouxeram grave além da falta de contrato, só 1 de preço.
# 1ª versão REPROVADA no mesmo dia (12 fatias): mandava não repetir a falta de contrato e juntar os achados de proposta alheia, e a leitura
# encolheu de 55 para 22 achados, com a falta de contrato rebaixada a leve em duas. O roteiro só ACRESCENTA o que procurar; nunca manda calar.
# 2ª versão, mesmas 12 fatias, contra a configuração que roda hoje: 28 → 31 achados, preço (P2) 4 → 9, mesmo grau máximo em todas, +9% de cota.
ENV_TAC_ROTEIRO = "JFN_PERICIA_TAC_ROTEIRO"
ROTEIRO_TAC = (
    "ROTEIRO DO TAC: ALÉM de tudo o que você já apontaria (nada deixa de ser apontado por causa deste roteiro, e os graus seguem as regras de sempre), "
    "confira nesta fatia, com a conta escrita na descrição:",
    "T1. PREÇO (P2): preço por posto, plantão, hora ou exame cobrado × estimado pela Administração × contrato ou termo anterior, do mesmo item.",
    "T2. QUANTIDADE (X2, X5): postos, horas ou exames cobrados × folha de ponto, lista de pessoal, produção ou relatório do mesmo mês; posto vago, "
    "falta sem glosa, quantidade igual em meses de tamanhos diferentes.",
    "T3. COBRANÇA REPETIDA (O6): o mesmo mês, posto, pessoa ou nota em outro termo; a mesma cobertura paga duas vezes na planilha (hora extra e reposição de ausente).",
    "T4. ORIGEM (J3): quem pediu a continuidade e em que data, se a indenização foi prometida antes do serviço, desde quando a licitação está parada e por quê.",
    "T5. PAGO (O6, O8): termo × nota × OB, com glosas e retenções.",
    "T6. VERBA SEM FATO (P2): parcela paga sem ocorrer no mês (rescisão, uniforme, insalubridade em posto administrativo, tributo de quem é imune, "
    "adicional calculado sobre o salário de outro cargo).")


def _roteiro_tac(f: dict) -> list[str]:
    if os.environ.get(ENV_TAC_ROTEIRO, "0").strip() != "1":
        return []
    ln = list(ROTEIRO_TAC)
    if f.get("tac_serie"):
        ln.append("OUTROS TERMOS da mesma empresa na mesma unidade (extratos no DOERJ, do mais novo ao mais velho), para T1 a T3:")
        ln += [f"- {t['processo']} | TAC {t['numero']} | {_moeda(t['valor'])} | {str(t['objeto'] or '')[:160]}" for t in f["tac_serie"]]
    return ln


def incorporadas(fonte: sqlite3.Connection, credores: set[str]) -> list[dict]:
    """Empresas que o SIGA registra como incorporadas pelo credor das OB, com a data da baixa por incorporação (motivo 02) na Receita.
    26/12/2026: contrato em nome da EBEC, OB para a LET'S RENT A CAR, e o perito apontava credor estranho ao contrato em 7 processos."""
    credores = {V.so_digitos(c) for c in credores} - {""}
    if not credores or not _tem(fonte, "contratos_siga"):
        return []
    out = {}
    for nome, cnpj in fonte.execute("SELECT DISTINCT fornecedor, cnpj FROM contratos_siga WHERE fornecedor LIKE '%INCORPORADA PELA %'"):
        m = re.search(r"\(INCORPORADA PELA ([^)]+)\)", nome)
        for c in credores if m and cnpj not in credores else ():
            if _nome(m[1]) in {_nome(n) for (n,) in fonte.execute("SELECT DISTINCT fornecedor FROM contratos_siga WHERE cnpj = ?", (c,))}:
                b = fonte.execute("SELECT data_situacao FROM receita_credor WHERE cnpj = ? AND situacao = 'BAIXADA' AND motivo = '02'",
                                  (cnpj,)).fetchone() if _tem(fonte, "receita_credor") else None
                out[(c, cnpj)] = {"credor": c, "cnpj": cnpj, "nome": nome.replace(m[0], "").strip(), "baixa": f"{b[0][6:8]}/{b[0][4:6]}/{b[0][:4]}" if b else None}
    return list(out.values())


def ficha(fonte: sqlite3.Connection, processo: str) -> dict:
    ob = obs(fonte, processo)
    termos = tacs(fonte, processo)
    return {"tac": termos, "tac_serie": serie_do_tac(fonte, processo, termos), "vigencia": V.do_processo(fonte, V.so_digitos(processo)), "obs": ob,
            "familia": familia(fonte, processo), "incorporadas": incorporadas(fonte, {o["credor"] for o in ob.get("itens") or []})}


def _retencao(o: dict) -> str:
    if "nl_bruto" not in o:
        return ""
    t = f" | NL bruta {_moeda(o['nl_bruto'])}, retido na fonte {_moeda(o['nl_retido'])}"
    if abs(o["nl_falta"]) <= 0.01:
        return t + ": bruto menos retido = pago"
    return t + f": NÃO fecha com o pago por essa NL neste processo, diferença de {_moeda(o['nl_falta'])} (pode ser parcela paga em outro processo ou retenção fora da base: só é achado com prova nos autos)"


def _moeda(v) -> str:
    from compliance_agent.reporting.intel_base import moeda
    return f"R$ {moeda(float(v or 0))}"


def bloco(f: dict | None) -> list[str]:
    """Linhas da FICHA OFICIAL para as instruções da fatia (o chamador mascara com o mapa da fatia)."""
    if not f:
        return ["FICHA OFICIAL: INDISPONÍVEL (não montada) — não é 'nada consta'"]
    ln = ["=== FICHA OFICIAL (SIGA, TCE-RJ, SIAFE, mapa de família) — CALCULADA POR CÓDIGO; NÃO é documento dos autos e "
          "NÃO pode ser citada. Use para saber O QUE procurar e para CONFRONTAR: divergência entre ficha e autos é "
          "achado a apontar com a citação do documento ==="]
    vg = f.get("vigencia") or {}
    if vg.get("contratos"):
        ln.append(f"CONTRATOS no SIGA (situação do processo em {vg.get('hoje')}: {vg.get('situacao')}):")
        for c in vg["contratos"][:10]:
            tce, orig = c.get("tce") or {}, c.get("original")
            ln.append(f"- contratação {c.get('contratacao')} | {c.get('tipo')} | status {c.get('status')} | vigência "
                      f"{c.get('inicio') or '?'} a {c.get('fim') or '?'} | {_moeda(c.get('valor'))} | classe "
                      f"{c.get('classe')} | última OB ao contratado {c.get('ultima_ob_ao_contratado') or '—'}"
                      + (f" | TCE-RJ: {tce.get('tce_status')} até {tce.get('tce_fim') or '?'}"
                         f"{'' if tce.get('concorda', True) else ' (DIVERGE do SIGA)'}" if tce else "")
                      + f" | objeto: {str(c.get('objeto') or '')[:160]}")
            if orig and orig["instrumento"] == "Empenho":
                # 320001/003054/2025 e 310003/000068/2026: o SIAFE diz «SEM CONTRATO» porque não houve termo, e saía como falta de cobertura
                ln.append("  INSTRUMENTO dessa contratação no PNCP: nota de empenho no lugar do termo de contrato. O campo «SEM CONTRATO» do "
                          "SIAFE pode decorrer disso e não prova, sozinho, falta de contratação; o que cabe conferir é se a troca era permitida "
                          "(Lei 14.133/2021, art. 95). Não vale para pagamento por TAC ou indenização, que continua sem contrato")
            if orig and orig["difere"]:
                ln.append(f"  TERMO ORIGINAL dessa contratação no PNCP: vigência {orig['inicio']} a {orig['fim']}"
                          + (f" | {_moeda(orig['valor'])}" if orig.get("valor") else "")
                          + (f" | {orig['termos']} termo(s) posterior(es): a vigência e o valor da linha acima são os do último; o "
                             f"contrato começou em {orig['inicio']}" if orig["termos"]
                             else " | sem termo posterior no PNCP: o SIGA e o PNCP divergem" if orig.get("termos_conferidos")
                             else " | termos posteriores ainda NÃO COLETADOS do PNCP: não conclua que não há aditivo")
                          + (f" | {orig['vao_dias']} dia(s) entre o fim do original e o início da linha acima: confira nos autos se "
                             "outro termo cobre" if orig["vao_dias"] else ""))
    else:
        ln.append(f"CONTRATOS no SIGA: {vg.get('situacao') or 'INDISPONIVEL'} — {vg.get('motivo') or 'nenhum pelo nº do processo'}")
    ob = f.get("obs") or {}
    if ob.get("estado") == "OK":
        ln.append(f"OB PAGAS (SIAFE): {ob['n']} OB, total {_moeda(ob['total'])}; as {len(ob['itens'])} mais recentes "
                  "(data | valor | NL | nº OB | credor | UG) — compare datas com empenho, liquidação e atesto dos autos:")
        ln += [f"- {o['data'] or '?'} | {_moeda(o['valor'])} | NL {o['nl'] or '?'} | {o['numero_ob'] or '?'} | "
               f"{o['credor'] or '?'} | {o['ug'] or '?'}{_retencao(o)}" for o in ob["itens"]]
    else:
        ln.append(f"OB PAGAS (SIAFE): INDISPONÍVEL — {ob.get('motivo')}")
        if fora := ob.get("pago_em_outros"):
            ln.append((f"PAGO COM O NÚMERO DE OUTROS PROCESSOS (vínculo contábil: empenho deste processo → liquidação → OB; empenhos "
                       f"{', '.join(fora['empenhos'])})" if fora["via"] == "empenho" else
                       "PAGO COM O NÚMERO DE OUTROS PROCESSOS (a observação da própria OB diz que a despesa é deste processo)"
                       if fora["via"] == "observacao" else
                       "PAGO À EMPRESA DESTES AUTOS NO PROCESSO QUE ELES CHAMAM DE PROCESSO DE PAGAMENTO (confira se a despesa é deste contrato)"
                       if fora["via"] == "autos" else
                       "PAGO À EMPRESA CONTRATADA EM PROCESSOS QUE CITAM ESTE (vínculo PROVÁVEL, a confirmar nos autos)")
                      + f": {fora['n']} OB, total {_moeda(fora['total'])}, em {fora['n_processos']} processo(s); os maiores:")
            ln += [f"- {p} | {x['n']} OB | {_moeda(x['total'])}" for p, x in fora["processos"].items()]
            if m := fora.get("mais_pela_observacao"):
                ln.append(f"- além dessas, {m['n']} OB, {_moeda(m['total'])}, ligadas a este processo só pela observação da OB")
    for i in f.get("incorporadas") or []:
        ln.append(f"INCORPORAÇÃO: o SIGA registra {i['nome']} (CNPJ {i['cnpj']}) como incorporada pelo credor {i['credor']}"
                  + (f"; a Receita a dá como baixada por incorporação em {i['baixa']}. Desde essa data a incorporadora a sucede nos direitos "
                     "e obrigações (Lei 6.404/1976, art. 227): contrato em nome da incorporada e OB para este credor não são, sozinhos, "
                     "divergência de credor. OB anterior a essa data continua a pedir explicação" if i["baixa"] else "; a Receita não confirma a data")
                  + ". Confira nos autos o termo aditivo que troca a contratada, a data dele e a habilitação da incorporadora")
    if f.get("tac"):
        ln.append("TAC DESTE PROCESSO (extrato no DOERJ); outro TAC citado nos autos é de outro processo, até prova em contrário:")
        ln += [f"- TAC {t['numero']} | {t['fornecedor']} | {_moeda(t['valor'])} | assinado em {t['assinatura'] or '?'} | "
               f"{str(t['objeto'] or '')[:200]}" for t in f["tac"][:MAX_FAMILIA]]
        ln += _roteiro_tac(f)
    fa = f.get("familia") or {}
    if fa.get("estado") == "OK" and (fa["cita"] or fa["citado_por"]):
        ln.append("FAMÍLIA (outros processos ligados por citação — a contratação, os aditivos e os pagamentos costumam "
                  "estar neles; o que só se resolve lá é LACUNA com diligência nomeando o processo):")
        ln += [f"- este processo CITA {x['processo']} ({x['n_docs']} doc.){'' if x['no_acervo'] else ' — fora do acervo'}"
               for x in fa["cita"]]
        ln += [f"- é CITADO POR {x['processo']} ({x['n_docs']} doc.){'' if x['no_acervo'] else ' — fora do acervo'}"
               for x in fa["citado_por"]]
    else:
        ln.append(f"FAMÍLIA: {fa.get('estado') or 'INDISPONIVEL'}{' — ' + fa['motivo'] if fa.get('motivo') else ' — nenhuma citação cruzada'}")
    ln.append("=== FIM DA FICHA OFICIAL ===")
    return ln
