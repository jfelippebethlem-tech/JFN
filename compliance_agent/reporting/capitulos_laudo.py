# -*- coding: utf-8 -*-
"""Capítulos do dossiê completo que reaproveitam o que o motor JÁ apurou (dono, 22/12/2026: ligar os módulos parados).

  · matriz de achados ........... laudos da perícia → uma linha por ponto, célula sem fonte proibida
  · qualificação jurídica ....... pontos desconformes → hipóteses de enquadramento e o que falta provar
  · quesitos e diligências ...... o que falta provar → pergunta ao perito e documento a requisitar
  · linha do tempo .............. abertura, sócios, sanções, contratos e OB em ordem: o que só a sequência mostra
  · o atesto faz sentido? ....... sinais objetivos dos autos × leitura da perícia
  · curva ABC dos itens ......... o que o fornecedor vendeu (PNCP): onde está o dinheiro e onde o preço destoa
  · rastro digital .............. de quem é o domínio do e-mail declarado à Receita

Sem IA. Cada função devolve {titulo, html} ou None. Indício ≠ acusação; INDISPONÍVEL ≠ 0.
"""
from __future__ import annotations

import json
import re
import sqlite3

from compliance_agent.cpf_cnpj import mascarar_payload
from compliance_agent.reporting.capitulos_dossie import _docs_do_processo, _esc
from compliance_agent.reporting.intel_base import so_digitos

# ponto da perícia → vício do catálogo, só onde a correspondência é inequívoca. Os demais pontos (parecer, publicidade,
# instrução, contabilidade) são falhas de rito: ficam na matriz e não ganham hipótese de improbidade ou crime.
VICIO_DO_PONTO = {"C5": "especificacao_dirigida", "C6": "fracionamento_despesa", "P3": "aditivo_excessivo",
                  "P4": "jogo_planilha", "J2": "contratacao_direta_indevida", "J3": "emergencia_fabricada",
                  "S2": "sancionada_contratada", "S3": "empresa_fachada", "S4": "servidor_socio", "S5": "propostas_cobertura"}
# 23/12/2026: os pontos com mais achado grave estavam fora do mapa e a qualificação jurídica não os via. Só valem no grau 2: no
# grau 1 são falhas de instrução, e a seção viraria a matriz de achados outra vez
VICIO_SE_GRAVE = {"O3": "execucao_financeira_anomala", "O5": "execucao_financeira_anomala", "O6": "execucao_financeira_anomala",
                  "O8": "execucao_financeira_anomala", "X6": "execucao_financeira_anomala", "X7": "execucao_financeira_anomala",
                  "X2": "entrega_fantasma", "X5": "entrega_fantasma", "S6": "cartel_rodizio"}
# Nestes o ponto não diz qual é o vício: o texto decide (lidos os 60 graves de 23/12). «O4» também traz multa de INSS atrasado,
# «J1» traz bolsa usada como vínculo de trabalho, «C8» traz objeto estranho ao contrato: nada disso é serviço sem contrato
_PELO_TEXTO = ("O4", "C8", "J1", "C3")
# «SEM CONTRATO» em maiúsculas é campo da PD/NE do SIAFE: sai até em guia de INSS e compra por ata. Sozinho não prova nada
_RX_SEM_CONTRATO = re.compile(r"(?-i:[Ss]em contrato)|sem (?:cobertura|licita|procedimento de contrata)|antes da assinatura do contrato|"
                              r"contratação (?:dos serviços )?ainda está sendo providenciada|termo de ajuste de contas|\bTACs?\b", re.I)
_RX_ENCARGO = re.compile(r"\b(?:multa|juros|encargos?|acréscimos?)\b", re.I)
_RX_SERVICO = re.compile(r"termo de ajuste|\bTACs?\b|servi[çc]os? [^.]{0,60}prestad|prestad[^.]{0,60}servi[çc]o|fornecimento|loca[çc][ãa]o", re.I)
_RX_DIRETA = re.compile(r"dispensa|inexigib|contratação direta", re.I)
_RX_DIRIGE = re.compile(r"prefer[êe]n|\bmarca\b|direcion|restri|exclusiv|afasta\w* d[ae] compet|previamente (?:definid|escolhid)", re.I)


def vicio_do(achado: dict) -> str | None:
    """O vício do catálogo a que o achado corresponde, ou None quando a correspondência não é segura."""
    p, t = achado.get("ponto"), achado.get("descricao") or ""
    if p in _PELO_TEXTO:
        if _RX_SEM_CONTRATO.search(t) and not (p == "O4" and _RX_ENCARGO.search(t) and not _RX_SERVICO.search(t)):
            return "pagamento_fora_contrato_tac"
        if p == "O4" and _RX_ENCARGO.search(t):
            return "execucao_financeira_anomala"
        return "contratacao_direta_indevida" if p == "J1" and _RX_DIRETA.search(t) else None
    if p == "C5" and not _RX_DIRIGE.search(t):          # proposta aceita abaixo da especificação não é especificação dirigida
        return None
    return VICIO_DO_PONTO.get(p) or VICIO_SE_GRAVE.get(p)


_ROTULO = {"verde": "coerente", "amarelo": "atenção", "vermelho": "alerta", "pendente": "não aferido", None: "não aferido"}
MIN_ITENS_CURVA = 5       # planilha menor que isto se lê inteira: a curva não prioriza nada


def _pct(f: float) -> str:
    return f"{100 * f:.1f}%".replace(".", ",")


def _legivel(t: str | None) -> str | None:
    """O laudo é escrito em partes («fatias» de leitura) e o enunciado do ponto traz instrução ao perito: nada disso é
    para o leitor do dossiê. Não se aplica à citação, que é literal."""
    from compliance_agent.laudos_painel import texto_cortado
    t = texto_cortado(t)
    return re.sub(r"\bfatia(s?)\b", r"parte\1 dos autos", re.sub(r"\s*\(use a FAMÍLIA.*$", "", t)) if t else t


def _sem_prefixo(numero: str) -> str:
    return str(numero or "").strip().removeprefix("SEI-").strip()


def laudos_dos_processos(processos: list[str], con=None, esq: str | None = None) -> dict[str, dict]:
    """{processo: laudo} dos laudos vigentes e LIDOS. O achado derrubado na conferência sai dos eixos e vai para `derrubados`, com o motivo. PG fora do ar levanta exceção (o dossiê diz INDISPONÍVEL)."""
    from compliance_agent import laudos_painel as LP
    alvos = sorted({_sem_prefixo(p) for p in processos if p})
    if not alvos:
        return {}
    proprio = con is None
    if proprio:
        con, esq = LP._conectar()
    try:
        linhas = con.execute(f'SELECT l.processo, l.laudo FROM "{esq}".laudos_v2 l WHERE l.vigente AND {LP._LIDO} '
                             "AND l.processo = ANY(%s) ORDER BY l.processo", (alvos,)).fetchall()
        ver, caiu = LP.vereditos(con, esq), LP.derrubados(con, esq)
    finally:
        if proprio:
            con.close()
    return {p: mascarar_payload({**_sem_derrubados(p, laudo, caiu), "conferencia": ver.get(p)}) for p, laudo in linhas}


def _sem_derrubados(proc: str, laudo: dict, caiu: dict) -> dict:
    from compliance_agent.aplicacao.estagios.conferir import id_do_achado
    from compliance_agent.laudos_painel import sem_id_interno
    eixos, fora = {}, []
    for nome, e in (laudo.get("eixos") or {}).items():
        ficam = []
        for i, a in enumerate(e.get("achados") or []):
            porque = caiu.get((proc, id_do_achado(nome, i), str(a.get("doc_id") or "")))
            if porque:
                fora.append({**a, "derrubado": sem_id_interno(porque, laudo["eixos"])})
            else:
                ficam.append(a)
        eixos[nome] = {**e, "achados": ficam}
    return {**laudo, "eixos": eixos, "derrubados": fora}


def _achados(laudo: dict):
    for eixo in (laudo.get("eixos") or {}).values():
        yield from (a for a in eixo.get("achados") or [] if a.get("ponto"))


def secao_matriz(laudos: dict[str, dict]) -> dict | None:
    """Uma linha por constatação (com documento, página e trecho); os pontos não aferidos vão em lista."""
    from compliance_agent.aplicacao.estagios.periciar import EIXOS
    from compliance_agent.laudos_painel import CONTRA
    from compliance_agent.reporting import matriz_achados as M
    texto = {p["id"]: _legivel(p["texto"]) for e in EIXOS for p in e["pontos"]}
    blocos = []
    for proc, laudo in laudos.items():
        linhas = []
        for a in _achados(laudo):
            ok = a.get("estado") == "VERIFICADO"
            doc = str(a.get("doc_id") or "").replace("sei:", "Documento SEI ")
            fonte = {"documento": doc, "localizador": f"p. {a['pagina']}" if a.get("pagina") else ""} if ok else {}
            motivo = "" if ok else "citação não conferida com o documento"
            linhas.append(M.linha(f"{a['ponto']} · {texto.get(a['ponto'], '')}", {
                "Constatação": M.celula(_legivel(a.get("descricao")) if ok else None, motivo=motivo, **fonte),
                "Trecho dos autos": M.celula(a.get("citacao") if ok else None, motivo=motivo, **fonte),
                "Explicação a descartar": M.celula(_legivel(a.get("hipotese_inocente")) if ok else None, motivo=motivo, **fonte),
            }, decisivos=("Constatação", "Trecho dos autos")))
        faltam = sorted({k for eixo in (laudo.get("eixos") or {}).values()
                         for k, v in (eixo.get("pontos") or {}).items() if v == "indeterminado"})
        fora = laudo.get("derrubados") or []
        if not linhas and not faltam and not fora:
            continue
        bloco = f"<h3>Processo {_esc(proc)}</h3>"
        if (laudo.get("conferencia") or ("",))[0] in CONTRA:
            bloco += f"<p><b>Rebaixado na conferência.</b> {_esc(_legivel(laudo['conferencia'][1]))}</p>"
        if linhas:
            c = M.consolidar(linhas)
            bloco += (f"<p>{c['linhas_completas']} de {c['n_linhas']} constatações com trecho conferido nos autos.</p>"
                      + M.render_html(linhas, titulo="Constatações"))
        if fora:
            bloco += ("<p><b>Derrubados na conferência.</b> Não sustentam indício:</p><ul>" + "".join(
                f"<li>{_esc(_legivel(a.get('descricao')))} <b>Motivo:</b> {_esc(_legivel(a['derrubado']))}</li>" for a in fora) + "</ul>")
        if faltam:                   # em lista: uma linha de tabela por ponto não aferido eram três páginas vazias
            bloco += (f"<p><b>Não aferidos ({len(faltam)}), por documento ausente ou não lido.</b> Pedem diligência; não são "
                      "indício nem atestado de regularidade:</p><ul>" + "".join(f"<li>{_esc(k)} · {_esc(texto.get(k, ''))}</li>" for k in faltam) + "</ul>")
        blocos.append(bloco)
    if not blocos:
        return None
    return {"titulo": "Matriz de achados por processo", "html":
            "<p>Cada linha é um ponto verificado na leitura dos autos. São <b>indícios</b> a apurar, com a explicação inocente ao "
            "lado, não conclusão de irregularidade.</p>" + "".join(blocos)}


def secao_pericias_por_agente(processos: list[str], ja_com_laudo=(), pasta=None, corpus=None) -> dict | None:
    """Leituras integrais por agente (nov/2026, data/pericia_agentes) dos processos SEM laudo do motor. Eram 587 e o dossiê
    não mostrava nenhuma (B7, 22/12/2026). Só entra achado com citação localizada no texto do processo; o resto é contado."""
    from compliance_agent import cerebro_ponte as P
    from compliance_agent.pericia_contabil import fmt_brl
    pasta = pasta or P.DATA / "pericia_agentes"
    fora = {_sem_prefixo(p) for p in ja_com_laudo}
    blocos = []
    for proc in sorted({_sem_prefixo(p) for p in processos if p} - fora):
        arq = pasta / f"{re.sub(r'[^0-9A-Za-z]+', '_', proc)}.json"
        if not arq.exists():
            continue
        laudo = mascarar_payload(json.loads(arq.read_text(encoding="utf-8")))
        achados = laudo.get("achados_principais") or []
        conf = P.conferir(laudo, (corpus or P._corpus)(laudo["tag"]), None)
        provados = [a for a, m in zip(achados, conf["achados"]) if m is True]
        lido = laudo.get("lido") or {}
        bloco = (f"<h3>Processo {_esc(proc)}</h3><p>{_esc(lido.get('docs_lidos', '?'))} de {_esc(lido.get('docs_total', '?'))} documentos lidos. "
                 f"{len(provados)} de {len(achados)} constatações com citação localizada nos autos"
                 + ("" if conf["fonte_lida"] else " (texto do processo INDISPONÍVEL nesta geração)") + ".</p>")
        if provados:
            bloco += "<table class='tabela'><tr><th>Constatação</th><th>Prova nos autos</th><th>Valor envolvido</th><th>Ponderação e norma</th></tr>" + "".join(
                f"<tr><td>{_esc(P.limpar(a.get('titulo')))}</td><td>{_esc(P.limpar(a.get('prova')))}</td><td>"
                + (f"R$ {fmt_brl(a['valor_envolvido'])}" if isinstance(a.get("valor_envolvido"), (int, float)) else "INDISPONÍVEL")
                + f"</td><td>{_esc(P.limpar(a.get('porque')))} <span class='dim'>{_esc(P.limpar(a.get('norma')))}</span></td></tr>" for a in provados) + "</table>"
        blocos.append(bloco)
    if not blocos:
        return None
    return {"titulo": "Leituras integrais anteriores", "html":
            "<p>Processos lidos por inteiro em novembro de 2026, antes do motor atual. São <b>indícios</b> a apurar; valor envolvido não é "
            "prejuízo apurado.</p>" + "".join(blocos)}


def _vicios(laudos: dict[str, dict]) -> dict[str, dict]:
    """{vício: {procs: {processo: descrição}, conduta: há prova direta?}} dos pontos com citação conferida."""
    por_vicio: dict[str, dict] = {}
    for proc, laudo in laudos.items():
        for a in _achados(laudo):
            v = vicio_do(a) if a["ponto"] in VICIO_DO_PONTO or int(a.get("grau") or 0) >= 2 else None
            if v and a.get("estado") == "VERIFICADO":
                d = por_vicio.setdefault(v, {"procs": {}, "conduta": False})
                d["procs"].setdefault(proc, _legivel(a.get("descricao")) or "")
                d["conduta"] |= a.get("forca_prova") == "direta"
    return por_vicio


def _teses_conferidas(vicios) -> str:
    """Só o verbete conferido na fonte primária entra; o «a conferir» não chega ao leitor."""
    from compliance_agent.knowledge import doutrina as D
    alvos = ["Lei 8.429/1992"] + (["Lei 14.133/2021 art. 124", "Lei 14.133/2021 art. 134"]
                                  if {"aditivo_excessivo", "jogo_planilha"} & set(vicios) else [])
    teses = {v.id: v for alvo in alvos for v in D.por_dispositivo(alvo) if v.verificado}
    return ("<h3>O que a lei exige para cada enquadramento</h3><ul>" + "".join(
        f"<li>{_esc(v.tese)} <span class='dim'>({_esc(v.fonte)})</span></li>" for v in teses.values()) + "</ul>") if teses else ""


def secao_qualificacao(laudos: dict[str, dict]) -> dict | None:
    """Por vício (não por achado): processos em que apareceu, regimes possíveis e o que falta provar."""
    from compliance_agent.reporting import qualificacao_juridica as Q
    por_vicio = _vicios(laudos)
    if not por_vicio:
        return None
    partes = ["<p>Hipóteses de enquadramento dos indícios da leitura dos autos. Leitura documental sustenta <b>diligência</b>; "
              "representação e sanção exigem a prova indicada em cada quadro. A tipificação cabe ao Ministério Público, ao "
              "Tribunal de Contas e ao Judiciário.</p>"]
    diverge = None                      # as perguntas são as mesmas para todo vício: saem uma vez, no fim
    for v, d in sorted(por_vicio.items(), key=lambda x: (-len(x[1]["procs"]), x[0])):
        q = Q.qualificar(v, provas_disponiveis={"conduta"} if d["conduta"] else set(), grau_evidencia="C", peca_recomendada="representacao")
        itens = "".join(f"<li><b>{_esc(p)}</b>: {_esc(t)}</li>" for p, t in d["procs"].items())
        partes.append(f"<h3>{_esc(v.replace('_', ' ').capitalize())} (hipótese, {len(d['procs'])} processo(s))</h3><ul>{itens}</ul>"
                      + Q.render_html({**q, "divergencia": None}))
        diverge = diverge or q["divergencia"]
    return {"titulo": "Qualificação jurídica e o que falta provar", "html": "".join(partes) + Q.html_divergencia(diverge) + _teses_conferidas(por_vicio)}


def secao_quesitos(laudos: dict[str, dict]) -> dict | None:
    """O que falta provar vira pedido: uma linha por elemento (não por vício), com os processos a que serve."""
    from compliance_agent.reporting import quesitos_diligencia as QD
    itens: dict[str, dict] = {}
    externas: dict[str, str] = {}
    for v, d in _vicios(laudos).items():
        pac = QD.montar(v, {"conduta"} if d["conduta"] else set())
        docs = {x["elemento"]: x for x in pac["diligencias"]}
        for q in pac["quesitos"]:
            i = itens.setdefault(q["elemento"], {**docs[q["elemento"]], "quesito": q["quesito"], "nota": q["nota"], "procs": set()})
            i["procs"] |= set(d["procs"])
        externas |= {r["elemento"]: r["motivo"] for r in pac.get("requisicoes_a_orgao_competente") or []}
    if not itens:
        return None
    linhas = "".join(
        f"<tr><td>{n}</td><td>{_esc(i['quesito'])}" + (f"<br><span class='dim'>{_esc(i['nota'])}</span>" if i["nota"] else "")
        + f"</td><td><ul>{''.join(f'<li>{_esc(x)}</li>' for x in i['documentos'])}</ul></td><td>{_esc(i['onde'])}</td>"
        f"<td>{_esc(', '.join(sorted(i['procs'])))}</td></tr>"
        for n, i in enumerate(sorted(itens.values(), key=lambda x: -len(x["procs"])), 1))
    return {"titulo": "Quesitos ao perito e documentos a requisitar", "html":
            "<p>O que falta para confirmar ou afastar cada hipótese, em forma de pedido. Perguntam o fato, não afirmam o vício.</p>"
            "<table class='tabela'><tr><th>#</th><th>Quesito</th><th>Documentos</th><th>Onde</th><th>Processos</th></tr>" + linhas + "</table>"
            + (f"<p><b>Fora do alcance do controle administrativo:</b> {_esc(' '.join(externas.values()))}</p>" if externas else "")}


def secao_atesto(laudos: dict[str, dict]) -> dict | None:
    from compliance_agent.execucao_cerebro import avaliar_execucao
    linhas, notas = [], []
    for proc, laudo in laudos.items():
        eixo = (laudo.get("eixos") or {}).get("execucao")
        if not eixo:
            continue
        docs, texto, _ = _docs_do_processo(proc)
        if texto.strip():
            r = avaliar_execucao(texto, eixo, titulos=[d.get("tipo") or "" for d in docs])
            objetivo, final = _ROTULO.get(r["grau_det"], r["grau_det"]), _ROTULO.get(r["grau"], r["grau"])
        else:                       # íntegra em outra máquina: só a leitura vale, e isso é dito
            from compliance_agent.execucao_cerebro import coerencia_do_laudo
            r = {"coerencia_atesto": coerencia_do_laudo(eixo), "divergencia": None}
            objetivo, final = "INDISPONÍVEL (texto fora desta máquina)", _ROTULO[r["coerencia_atesto"]["grau"]]
        c = r["coerencia_atesto"]
        linhas.append(f"<tr><td>{_esc(proc)}</td><td>{_esc(objetivo)}</td><td>{_esc(_ROTULO[c['grau']])}</td><td><b>{_esc(final)}</b>"
                      + (" (as duas leituras divergem)" if r.get("divergencia") else "") + f"</td><td>{_esc(c['resumo'])}</td></tr>")
        notas += [f"<li><b>{_esc(proc)}</b>: {_esc(_legivel(a.get('descricao')))} <em>«{_esc(a.get('citacao'))}»</em></li>" for a in c["achados"]]
    if not linhas:
        return None
    return {"titulo": "O atesto faz sentido?", "html":
            "<p>Não basta o atesto existir: ele precisa ser coerente com a medição, o período e o objeto pago. A tabela cruza os sinais "
            "objetivos do processo com a leitura dos autos; quando divergem, vale o mais severo e a divergência fica à vista.</p>"
            "<table class='tabela'><tr><th>Processo</th><th>Sinais objetivos</th><th>Leitura dos autos</th><th>Conciliado</th>"
            "<th>Síntese</th></tr>" + "".join(linhas) + "</table>" + (f"<ul>{''.join(notas)}</ul>" if notas else "")}


def secao_curva_abc(con: sqlite3.Connection, cnpj: str) -> dict | None:
    """Itens que o fornecedor venceu no PNCP, por certame: faixa A (80% do valor) e dano potencial onde há referência."""
    from compliance_agent import comparador_precos as CP
    from compliance_agent.analysis import curva_abc as ABC
    from compliance_agent.pericia_contabil import fmt_brl
    cnpj = so_digitos(cnpj)
    por_certame: dict[str, dict] = {}
    for cert, orgao, it, desc, un, vu, q, vt in con.execute(
            "SELECT certame, orgao_nome, item, item_descricao, unidade_medida, valor_unitario, quantidade, valor_homologado "
            "FROM pncp_resultado WHERE fornecedor_cnpj=? AND (ordem_classificacao=1 OR ordem_classificacao IS NULL) ORDER BY certame, item", (cnpj,)):
        por_certame.setdefault(cert, {"orgao": orgao, "itens": []})["itens"].append(
            {"item": it, "descricao": desc, "unidade": un, "valor_total": vt, "preco_unitario": vu, "quantidade": q})
    curvas = {k: (v["orgao"], ABC.montar(v["itens"])) for k, v in por_certame.items() if len(v["itens"]) >= MIN_ITENS_CURVA}
    curvas = {k: v for k, v in curvas.items() if v[1]["estado"] == "calculada"}
    if not curvas:
        return None
    # desvio só do comparador da casa (mesmo produto e unidade, preço isolado): sem referência, o item não recebe desvio
    desvios: dict[str, dict] = {}
    ref = CP._ro()                      # o comparador exige a própria conexão (linhas por nome)
    try:
        for g in CP.comparacao_homogenea(ref)["grupos"]:
            for r, _z in CP.achados_do_grupo(g):
                if r["fornecedor_cnpj"] == cnpj:
                    desvios.setdefault(r["certame"], {})[r["item"]] = r["pn"] / g["mediana"] - 1
    finally:
        ref.close()
    partes = []
    for cert, (orgao, c) in sorted(curvas.items(), key=lambda x: -x[1][1]["total"]):
        util = ("Auditar a faixa A cobre o que importa." if c["curva_util_para_priorizar"]
                else "Valor espalhado: a faixa A não resume a planilha e todos os itens pedem conferência.")
        linhas = "".join(f"<tr><td>{x['posicao']}</td><td>{x['item']}</td><td>{_esc(x['descricao'])}</td><td>R$ {fmt_brl(x['valor'])}</td>"
                         f"<td>{_pct(x['fracao_acumulada'])}</td></tr>" for x in c["faixa_a"])
        partes.append(f"<h3>{_esc(orgao)} · certame {_esc(cert)}</h3><p>{c['n_com_valor']} itens vencidos, R$ {fmt_brl(c['total'])} homologados; "
                      f"{c['n_faixa_a']} concentram a faixa A. {util} {_esc(c['nota_sem_valor'])}</p>"
                      "<table class='tabela'><tr><th>#</th><th>Item</th><th>Descrição</th><th>Homologado</th><th>Acumulado</th></tr>"
                      + linhas + "</table>")
        dano = ABC.dano_potencial(c, desvios.get(cert, {}))
        if dano["linhas"]:
            partes.append("<p><b>Preço acima da mediana do mesmo produto</b>, em ordem de dano potencial:</p><ul>" + "".join(
                f"<li>Item {x['item']}: {100 * x['desvio']:.0f}% acima da mediana, diferença potencial de R$ {fmt_brl(x['dano_potencial'])}</li>"
                for x in dano["linhas"]) + f"</ul><p class='dim'>{_esc(dano['ressalva'])}</p>")
    return {"titulo": "Curva ABC dos itens vencidos", "html":
            "<p>Onde está o dinheiro em cada planilha vencida pelo fornecedor (PNCP). Valor <b>homologado</b>, que não é pagamento. Só entram "
            f"certames com {MIN_ITENS_CURVA} itens ou mais.</p>" + "".join(partes)}


_REGRA = {"empresa_criada_as_vesperas": "Empresa criada às vésperas do edital", "empresa_aberta_apos_o_edital": "Empresa aberta depois do edital",
          "contrato_com_empresa_recem_aberta": "Contrato com empresa recém-aberta", "pagamento_apos_baixa": "Pagamento após a baixa do CNPJ",
          "qsa_alterado_apos_homologacao": "Quadro societário alterado logo após a contratação",
          "sancao_vigente_na_homologacao": "Sanção impeditiva em vigor na contratação"}
_NIVEL = {"critico": "crítico", "forte": "forte", "medio": "médio", "fraco": "fraco"}


def _dia(iso: str | None) -> str:
    return "/".join(reversed(iso[:10].split("-"))) if iso else "sem data"


def _datas_br(t: str) -> str:
    return re.sub(r"\b(\d{4})-(\d\d)-(\d\d)\b", r"\3/\2/\1", t)


def secao_linha_do_tempo(con: sqlite3.Connection, cnpj: str, cadastro: dict) -> dict | None:
    """Abertura, sócios, sanções, contratos (SIGA) e OB em ordem. As regras rodam contrato a contrato: o primeiro contrato
    do fornecedor não responde pelos seguintes."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.osint import timeline as T
    from compliance_agent.pericia_contabil import fmt_brl
    from compliance_agent.reporting.cobertura_siafe import ISO_EMISSAO_SIAFE as ISO
    from compliance_agent.sancao_abrangencia import sql_campos_ceis, veda_ente, vigente_em
    from compliance_agent.sancao_impeditiva import SQL_IMPEDITIVA
    cnpj = so_digitos(cnpj)
    bruto = cadastro.get("raw") or {}
    abertura = cadastro.get("data_abertura") or None
    baixada = "BAIXADA" in str(cadastro.get("situacao") or "").upper()
    baixa = bruto.get("data_situacao_cadastral") if baixada else None
    base = [{"tipo": "empresa_aberta", "data": abertura, "fonte": "Receita Federal"}] if abertura else []
    if baixada:
        base.append({"tipo": "empresa_baixada", "data": baixa, "fonte": "Receita Federal"})
    entradas: dict[str, list[str]] = {}
    for x in cadastro.get("socios") or []:
        dia = str(x.get("data_entrada") or "")[:10]
        if len(dia) == 10 and dia != abertura:           # sócio fundador não é alteração
            entradas.setdefault(dia, []).append(str(x.get("nome") or ""))
    base += [{"tipo": "alteracao_qsa", "data": k, "descricao": "ingresso no quadro societário: " + ", ".join(v), "fonte": "Receita Federal"}
             for k, v in entradas.items()]
    campos = ("data_inicio", "data_fim", "orgao", "categoria", "cadastro", "fundamentacao", "uf")
    cur = con.execute(f"SELECT DISTINCT {', '.join(campos)}, {sql_campos_ceis(con)} FROM sancoes_federais WHERE cpf_cnpj=? "
                      f"AND {SQL_IMPEDITIVA} AND data_inicio<>'' ORDER BY data_inicio", (cnpj,))
    sancoes = [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]
    alcanca = [x for x in sancoes if veda_ente(x)["veda"]]          # contratos do SIGA = Executivo do Estado do RJ
    contratos = con.execute("SELECT coalesce(data_assinatura, data_contratacao), contratacao, unidade, valor_contrato, processo FROM contratos_siga "
                            "WHERE cnpj=? AND coalesce(data_assinatura, data_contratacao) IS NOT NULL ORDER BY 1", (cnpj,)).fetchall()
    paga = _ob_paga(con)
    n_ob, tot_ob, ob_ini, ob_fim = con.execute(f"SELECT count(*), coalesce(sum(valor),0), min({ISO}), max({ISO}) FROM ob_orcamentaria_siafe "
                                               f"WHERE credor=? AND {paga}", (cnpj,)).fetchone()
    obs_pos = [{"tipo": "ordem_bancaria", "data": d, "valor": v, "fonte": "SIAFE-Rio"} for d, v in con.execute(
        f"SELECT {ISO}, valor FROM ob_orcamentaria_siafe WHERE credor=? AND {paga} AND {ISO} > ?", (cnpj, baixa))] if baixa else []
    if not contratos and not n_ob:
        return None

    achados: dict[str, dict] = {}
    def soma(a: dict, onde: str) -> None:
        d = achados.setdefault(a["regra"], {**a, "casos": []})
        d["casos"].append((_datas_br(a["texto"]), onde))
        if a["nivel"] == "forte" and d["nivel"] == "medio":
            d["nivel"] = "forte"
    for a in T.analisar([*base, *obs_pos])["achados"]:
        soma(a, "")
    for dia, num, unidade, valor, _proc in contratos:
        vig = [x for x in alcanca if vigente_em(x, dia)]
        ev = [e for e in base if e["tipo"] != "empresa_baixada"] + [{"tipo": "contrato_assinado", "data": dia, "fonte": "SIGA"}]
        if vig:
            v = vig[0]
            ev += [{"tipo": "sancao_inicio", "data": v["data_inicio"], "fonte": v["cadastro"]}] + (
                [{"tipo": "sancao_fim", "data": v["data_fim"]}] if v["data_fim"] else [])
        onde = f"contratação {num}, {unidade}, R$ {fmt_brl(valor or 0)}" + (f"; sanção de {v['orgao']} ({v['categoria']}): {veda_ente(v)['motivo']}" if vig else "")
        for a in T.analisar(ev)["achados"]:
            soma(a, onde)

    marcos = [(e["data"], e.get("descricao") or T.TIPOS[e["tipo"]], e["fonte"]) for e in base if e["data"]]
    unicas: dict[tuple, dict] = {}        # a mesma sanção vem 2× no CEIS, com o órgão escrito de dois jeitos (B7, 22/12/2026)
    for x in sancoes:
        k = (x["data_inicio"], x["data_fim"], x["categoria"], " ".join(str(x["orgao"] or "").lower().split()[:4]))
        if k not in unicas or len(str(x["orgao"] or "")) > len(str(unicas[k]["orgao"] or "")):
            unicas[k] = x
    marcos += sorted({(x["data_inicio"], f"início de sanção: {x['categoria']}, {x['orgao']}" + (
        f" (até {_dia(x['data_fim'])})" if x["data_fim"] else " (sem termo final na fonte)")
        + (". Alcança o Estado do RJ" if x in alcanca else ". Alcance sobre o Estado do RJ não demonstrado"), x["cadastro"]) for x in unicas.values()})
    if contratos:
        marcos.append((contratos[0][0], f"primeiro contrato registrado, {contratos[0][2]}", "SIGA"))
        if len(contratos) > 1:
            marcos.append((contratos[-1][0], f"contrato mais recente, {contratos[-1][2]} ({len(contratos)} no total)", "SIGA"))
    if n_ob:
        marcos += [(ob_ini, "primeira Ordem Bancária na base", "SIAFE-Rio"),
                   (ob_fim, f"Ordem Bancária mais recente ({n_ob} OBs, R$ {fmt_brl(tot_ob)} pagos)", "SIAFE-Rio")]
    html = ("<p>A ordem dos fatos, que cada peça isolada não mostra. Datas de contrato do SIGA e de pagamento do SIAFE-Rio.</p>"
            "<table class='tabela'><tr><th>Data</th><th>Marco</th><th>Fonte</th></tr>" + "".join(
                f"<tr><td>{_dia(d)}</td><td>{_esc(t)}</td><td>{_esc(f)}</td></tr>" for d, t, f in sorted(marcos)) + "</table>")
    if baixada and not baixa:
        html += "<p class='indisp'>CNPJ baixado, com data da baixa INDISPONÍVEL: não se verificou pagamento posterior.</p>"
    if achados:
        ordem = ("critico", "forte", "medio", "fraco")
        for a in sorted(achados.values(), key=lambda x: ordem.index(x["nivel"])):
            html += (f"<h3>{_esc(_REGRA[a['regra']])} ({_NIVEL[a['nivel']]}, {len(a['casos'])})</h3><ul>"
                     + "".join(f"<li>{_esc(t)}" + (f" <span class='dim'>({_esc(o)})</span>" if o else "") + "</li>" for t, o in a["casos"])
                     + f"</ul><p class='dim'>Explicação a descartar: {_esc(a['explicacao_inocente'])}.</p>")
    else:
        html += "<p>Nenhuma das sequências de risco verificadas apareceu nos fatos datados (não atesta regularidade).</p>"
    return {"titulo": "Linha do tempo do fornecedor", "html": html}


def secao_rastro_digital(cnpj: str) -> dict | None:
    from compliance_agent.enriquecimento.footprint_alvo import avaliar_footprint
    r = avaliar_footprint(cnpj)
    if r["estado"] == "INDISPONIVEL":
        html = f"<p>INDISPONÍVEL: {_esc(r['motivo'])}.</p>"
    elif r["estado"] == "NAO_REGISTRADO":
        html = f"<p>Domínio <b>{_esc(r['dominio'])}</b>: {_esc(r['motivo'])}. O e-mail cadastral pode estar desatualizado.</p>"
    else:
        doc = f" (CNPJ {_esc(r['titular_cnpj'])})" if r["titular_cnpj"] else ""
        html = (f"<p>Domínio <b>{_esc(r['dominio'])}</b>, registrado em {_esc(r['registrado_em'])}. Titular: <b>{_esc(r['titular'])}</b>{doc}. "
                f"{_esc(r['leitura'])}</p>")
    return {"titulo": "Rastro digital", "html": html + "<p class='dim'>Fonte: e-mail do cadastro da Receita Federal e titularidade "
            "publicada pelo Registro.br. É pista de vínculo, não prova.</p>"}
