# -*- coding: utf-8 -*-
"""Capítulos do dossiê completo que reaproveitam o que o motor JÁ apurou (dono, 22/12/2026: ligar os módulos parados).

  · matriz de achados ........... laudos da perícia → uma linha por ponto, célula sem fonte proibida
  · qualificação jurídica ....... pontos desconformes → hipóteses de enquadramento e o que falta provar
  · o atesto faz sentido? ....... sinais objetivos dos autos × leitura da perícia
  · curva ABC dos itens ......... o que o fornecedor vendeu (PNCP): onde está o dinheiro e onde o preço destoa
  · rastro digital .............. de quem é o domínio do e-mail declarado à Receita

Sem IA. Cada função devolve {titulo, html} ou None. Indício ≠ acusação; INDISPONÍVEL ≠ 0.
"""
from __future__ import annotations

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
_ROTULO = {"verde": "coerente", "amarelo": "atenção", "vermelho": "alerta", "pendente": "não aferido", None: "não aferido"}
MIN_ITENS_CURVA = 5       # planilha menor que isto se lê inteira: a curva não prioriza nada


def _pct(f: float) -> str:
    return f"{100 * f:.1f}%".replace(".", ",")


def _legivel(t: str | None) -> str | None:
    """O laudo é escrito em partes («fatias» de leitura) e o enunciado do ponto traz instrução ao perito: nada disso é
    para o leitor do dossiê. Não se aplica à citação, que é literal."""
    return re.sub(r"\bfatia(s?)\b", r"parte\1 dos autos", re.sub(r"\s*\(use a FAMÍLIA.*$", "", t)) if t else t


def _sem_prefixo(numero: str) -> str:
    return str(numero or "").strip().removeprefix("SEI-").strip()


def laudos_dos_processos(processos: list[str], con=None, esq: str | None = None) -> dict[str, dict]:
    """{processo: laudo} dos laudos vigentes e LIDOS. PG fora do ar levanta exceção (o dossiê diz INDISPONÍVEL)."""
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
    finally:
        if proprio:
            con.close()
    return {p: mascarar_payload(laudo) for p, laudo in linhas}


def _achados(laudo: dict):
    for eixo in (laudo.get("eixos") or {}).values():
        yield from (a for a in eixo.get("achados") or [] if a.get("ponto"))


def secao_matriz(laudos: dict[str, dict]) -> dict | None:
    """Uma linha por constatação (com documento, página e trecho); os pontos não aferidos vão em lista."""
    from compliance_agent.aplicacao.estagios.periciar import EIXOS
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
        if not linhas and not faltam:
            continue
        bloco = f"<h3>Processo {_esc(proc)}</h3>"
        if linhas:
            c = M.consolidar(linhas)
            bloco += (f"<p>{c['linhas_completas']} de {c['n_linhas']} constatações com trecho conferido nos autos.</p>"
                      + M.render_html(linhas, titulo="Constatações"))
        if faltam:                   # em lista: uma linha de tabela por ponto não aferido eram três páginas vazias
            bloco += (f"<p><b>Não aferidos ({len(faltam)}), por documento ausente ou não lido.</b> Pedem diligência; não são "
                      "indício nem atestado de regularidade:</p><ul>" + "".join(f"<li>{_esc(k)} · {_esc(texto.get(k, ''))}</li>" for k in faltam) + "</ul>")
        blocos.append(bloco)
    if not blocos:
        return None
    return {"titulo": "Matriz de achados por processo", "html":
            "<p>Cada linha é um ponto verificado na leitura dos autos. São <b>indícios</b> a apurar, com a explicação inocente ao "
            "lado, não conclusão de irregularidade.</p>" + "".join(blocos)}


def secao_qualificacao(laudos: dict[str, dict]) -> dict | None:
    """Por vício (não por achado): processos em que apareceu, regimes possíveis e o que falta provar."""
    from compliance_agent.reporting import qualificacao_juridica as Q
    por_vicio: dict[str, dict] = {}
    for proc, laudo in laudos.items():
        for a in _achados(laudo):
            v = VICIO_DO_PONTO.get(a["ponto"])
            if v and a.get("estado") == "VERIFICADO":
                d = por_vicio.setdefault(v, {"procs": {}, "conduta": False})
                d["procs"].setdefault(proc, _legivel(a.get("descricao")) or "")
                d["conduta"] |= a.get("forca_prova") == "direta"
    if not por_vicio:
        return None
    partes = ["<p>Hipóteses de enquadramento dos indícios da leitura dos autos. Leitura documental sustenta <b>diligência</b>; "
              "representação e sanção exigem a prova indicada em cada quadro. A tipificação cabe ao Ministério Público, ao "
              "Tribunal de Contas e ao Judiciário.</p>"]
    for v, d in sorted(por_vicio.items(), key=lambda x: (-len(x[1]["procs"]), x[0])):
        q = Q.qualificar(v, provas_disponiveis={"conduta"} if d["conduta"] else set(), grau_evidencia="C", peca_recomendada="representacao")
        itens = "".join(f"<li><b>{_esc(p)}</b>: {_esc(t)}</li>" for p, t in d["procs"].items())
        partes.append(f"<h3>{_esc(v.replace('_', ' ').capitalize())} (hipótese, {len(d['procs'])} processo(s))</h3><ul>{itens}</ul>"
                      + Q.render_html(q))
    return {"titulo": "Qualificação jurídica e o que falta provar", "html": "".join(partes)}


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
