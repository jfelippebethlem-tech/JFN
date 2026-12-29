# -*- coding: utf-8 -*-
"""Capítulos NOVOS do dossiê completo (pedido do dono, 2026-07-20): cláusulas restritivas na
ÍNTEGRA, veredito de fachada explícito, suspeitas registradas e árvore/íntegra SEI dos processos.

Cada função devolve uma SEÇÃO no contrato do render_html ({titulo, html}) ou None quando não há
matéria — o montador do dossiê só anexa o que existe (INDISPONÍVEL ≠ 0). Prosa explicando cada
achado + tabelas; datas sempre que o dado tiver. Nenhum termo interno (gate de neutralidade).

Fontes (compliance.db): edital_clausula/clausula_veredito (cláusulas + vereditos do colegiado),
pcrj_contratos/pncp_resultado (o que o fornecedor venceu), fantasma_score (fachada); SEI em disco
(data/sei_arquivo/<processo>/manifest.json — árvore + textos).
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
from pathlib import Path

from compliance_agent.editais.flags import grau_flag
from compliance_agent.sei import acervo_texto
from compliance_agent.editais.peer_diff import forca_e7
from compliance_agent.knowledge.jurisprudencia import obter_sumula
from compliance_agent.reporting.intel_base import esc, moeda, so_digitos as _dig

# tetos de exibição do capítulo de cláusulas (evita despejar 100+ cláusulas NÃO-AFERÍVEIS)
_MAX_SEM_VEREDITO = 20

_REPO = Path(__file__).resolve().parent.parent.parent
_ARQUIVO_SEI = _REPO / "data" / "sei_arquivo"


def _esc(s) -> str:
    return esc(s).strip()


def _certames_do_fornecedor(con: sqlite3.Connection, cnpj: str) -> list[str]:
    """Certames (nº de controle PNCP) que este fornecedor venceu — via contrato (numero_compra) e
    via resultado homologado. Dedup, ordem estável."""
    cnpj = _dig(cnpj)
    vistos: list[str] = []
    seen = set()
    for sql, params in (
        ("SELECT DISTINCT ed.numero_controle_pncp FROM pcrj_contratos pc "
         "JOIN edital_documento ed ON (ed.numero_controle_pncp=pc.numero_compra "
         "OR ed.numero_controle_pncp=pc.numero_controle_pncp) "
         "WHERE replace(replace(replace(pc.fornecedor_documento,'.',''),'/',''),'-','')=?", (cnpj,)),
        ("SELECT DISTINCT certame FROM pncp_resultado "
         "WHERE replace(replace(replace(fornecedor_cnpj,'.',''),'/',''),'-','')=? "
         "AND (ordem_classificacao=1 OR ordem_classificacao IS NULL)", (cnpj,)),
    ):
        try:
            for (c,) in con.execute(sql, params):
                if c and c not in seen:
                    seen.add(c)
                    vistos.append(c)
        except sqlite3.OperationalError:
            continue
    return vistos


def secao_clausulas_restritivas(con: sqlite3.Connection, cnpj: str) -> dict | None:
    """Capítulo: a ÍNTEGRA de cada cláusula restritiva dos certames vencidos pelo fornecedor, com
    fundamento (súmula verbatim), grau de flag e o veredito do colegiado quando houver."""
    certames = _certames_do_fornecedor(con, cnpj)
    if not certames:
        return None
    marks = ",".join("?" for _ in certames)
    todas = con.execute(
        f"SELECT ec.numero_controle_pncp, ec.subtipo, ec.eixo, ec.texto, ec.trecho_fonte, "
        f"cv.score_final, cv.veredito, cv.sumula, cv.raridade "
        f"FROM edital_clausula ec "
        f"LEFT JOIN clausula_veredito cv ON cv.clausula_id = ec.id "
        f"WHERE ec.numero_controle_pncp IN ({marks}) AND ec.texto IS NOT NULL "
        f"ORDER BY COALESCE(cv.score_final,0) DESC, ec.numero_controle_pncp", certames).fetchall()
    if not todas:
        return None
    # foco > ruído: mostra as com VEREDITO (colegiado falou) + as de tier FORTE (capital, atestado,
    # marca, visita…); dedup por (certame, subtipo); as de menor peso viram nota agregada.
    com_veredito = [r for r in todas if r[5] is not None]
    forte_sem_veredito, vistos, omitidas = [], set(), 0
    for r in todas:
        if r[5] is not None:
            continue
        nivel, _ = forca_e7(r[1])
        chave = (r[0], r[1])
        if nivel == "forte" and chave not in vistos:
            vistos.add(chave)
            forte_sem_veredito.append(r)
        else:
            omitidas += 1
    linhas = com_veredito + forte_sem_veredito[:_MAX_SEM_VEREDITO]
    omitidas += max(0, len(forte_sem_veredito) - _MAX_SEM_VEREDITO)
    if not linhas:
        return None

    blocos = ["<p>Este capítulo transcreve, <b>na íntegra</b>, as cláusulas de habilitação e "
              "julgamento de maior potencial restritivo nos certames vencidos por este fornecedor "
              "(as de menor peso são resumidas ao final). Cada cláusula vem com seu fundamento "
              "normativo (súmula transcrita literalmente), o grau de certeza do indício e, quando o "
              "colegiado analítico já se pronunciou, o veredito e o escore. <b>Indício não é "
              "acusação</b>: presume-se a legitimidade dos atos.</p>"]
    n_viciada = 0
    for r in linhas:
        subtipo, eixo, texto, fonte = r[1], r[2], r[3], r[4]
        score, veredito, sumula_nome, raridade = r[5], r[6], r[7], r[8]
        # grau de flag: com veredito do colegiado (LLM) vira suspeito/forte; determinístico se score alto
        origem = "llm" if score is not None else "deterministico"
        gf = grau_flag(origem=origem, score=(score / 10.0 if score is not None else None),
                       familias_convergentes=1 if (raridade or 0) >= 0.7 else 0)
        if gf["grau"] in ("A", "B"):
            n_viciada += 1
        sm = obter_sumula(sumula_nome or "")
        fund = (f"<div class='fund'><b>Fundamento:</b> {_esc(sm['numero'])} — “{_esc(sm['texto'])}” "
                f"({_esc(sm['orgao'])})</div>" if sm else
                (f"<div class='fund'><b>Fundamento:</b> {_esc(sumula_nome)}</div>" if sumula_nome else ""))
        vered = (f" · veredito do colegiado: <b>{_esc(veredito)}</b> ({score}/10)"
                 if score is not None else "")
        rar = (f" · rara entre os pares ({int(raridade * 100)}% dos editais do mesmo objeto NÃO a exigem)"
               if raridade is not None else "")
        blocos.append(
            f"<div class='clausula'>"
            f"<div class='chd'>{gf['emoji']} <b>{_esc(gf['rotulo'])}</b> — {_esc(subtipo)} "
            f"<span class='dim'>({_esc(eixo)}; certame {_esc(r[0])}{rar}{vered})</span></div>"
            f"<blockquote>{_esc(texto)}</blockquote>"
            + (f"<div class='fonte dim'>Trecho do documento: “{_esc(fonte)}”</div>" if fonte else "")
            + fund + "</div>")
    nota_omit = (f"<p class='dim'>{omitidas} cláusula(s) de menor potencial restritivo foram "
                 "omitidas desta transcrição para foco (constam na base analítica).</p>" if omitidas else "")
    cabecalho = (f"<p><b>{len(linhas)}</b> cláusula(s) transcrita(s) de {len(todas)} extraída(s); "
                 f"<b>{n_viciada}</b> com grau CERTO/FORTE (podem fundamentar peça).</p>")
    return {"titulo": "Cláusulas restritivas — íntegra e fundamento",
            "html": cabecalho + "\n".join(blocos) + nota_omit}


def secao_veredito_fachada(d: dict) -> dict | None:
    """Veredito EXPLÍCITO de empresa-fachada, a partir dos red flags já coletados pelo dossiê 360
    (d['red_flags']/d['fantasma']). Diz claramente se há perfil de fachada e por quê."""
    fant = d.get("fantasma") or {}
    flags = d.get("red_flags") or d.get("flags") or []
    score = fant.get("score")
    sinais = fant.get("sinais") or fant.get("sinais_json") or []
    if isinstance(sinais, str):
        try:
            sinais = json.loads(sinais)
        except (ValueError, TypeError):
            sinais = [sinais]
    if score is None and not sinais and not flags:
        return {"titulo": "Veredito de empresa-fachada",
                "html": "<p class='indisp'>INDISPONÍVEL — sem sinais cadastrais suficientes para o "
                        "juízo de fachada (INDISPONÍVEL ≠ ausência de risco). Nada foi fabricado.</p>"}
    classe = (fant.get("classificacao")
              or ("FORTE" if (score or 0) >= 70 else "MODERADO" if (score or 0) >= 40 else "FRACO"))
    itens = "".join(f"<li>{_esc(s)}</li>" for s in sinais) or "<li>—</li>"
    prosa = (f"<p>O perfil cadastral e financeiro deste fornecedor foi submetido a oito sinais "
             f"objetivos de empresa-fachada (situação na Receita, capital frente ao recebido, "
             f"endereço, idade do CNPJ, quadro societário, CNAE, sanções). O escore consolidado é "
             f"<b>{score if score is not None else 'INDISPONÍVEL'}/100</b> — perfil de fachada "
             f"<b>{_esc(classe)}</b>. Os sinais acesos:</p><ul>{itens}</ul>"
             "<p>Escore alto é <b>indício de interposição/laranja</b> a confirmar (endereço real, "
             "capacidade operacional, QSA), não prova. Escore baixo não inocenta — apenas não acende.</p>")
    return {"titulo": "Veredito de empresa-fachada", "html": prosa}


def secao_suspeitas(con: sqlite3.Connection, cnpj: str, d: dict) -> dict | None:
    """Registra as SUSPEITAS (grau SUSPEITO / indícios que não fecham) — o dono pediu que suspeita
    também tenha registro, não só o que é certo."""
    itens: list[str] = []
    # cláusulas de grau suspeito (colegiado <7 ou determinístico isolado)
    certames = _certames_do_fornecedor(con, cnpj)
    if certames:
        marks = ",".join("?" for _ in certames)
        for r in con.execute(
                f"SELECT ec.subtipo, cv.score_final, ec.numero_controle_pncp FROM edital_clausula ec "
                f"JOIN clausula_veredito cv ON cv.clausula_id=ec.id "
                f"WHERE ec.numero_controle_pncp IN ({marks}) AND cv.score_final BETWEEN 1 AND 6",
                certames).fetchall():
            itens.append(f"Cláusula <b>{_esc(r[0])}</b> no certame {_esc(r[2])}: colegiado {r[1]}/10 — "
                         "abaixo do limiar de direcionamento, mas fora do padrão (acompanhar).")
    # red flags de gravidade média do dossiê
    for f in (d.get("red_flags") or []):
        obs = f.get("obs") if isinstance(f, dict) else str(f)
        grav = f.get("grav") if isinstance(f, dict) else None
        if grav is not None and grav <= 2 and obs:
            itens.append(_esc(obs)[:400])
    if not itens:
        return None
    return {"titulo": "Suspeitas registradas (indícios que ainda não fecham)",
            "html": ("<p>Nem todo indício alcança o grau de certeza para fundamentar uma peça. Os "
                     "pontos abaixo <b>não são acusação</b> — ficam registrados para diligência e "
                     "acompanhamento, porque o padrão pode se confirmar com novos dados.</p><ul>"
                     + "".join(f"<li>{i}</li>" for i in itens) + "</ul>")}


def secao_tac(con: sqlite3.Connection, cnpj: str, tacs: list[dict]) -> dict | None:
    """Histórico de Termos de Ajuste de Contas da empresa (`lex_conflito.tacs_do_fornecedor`): publicado no Diário Oficial × pago por
    ordem bancária no mesmo processo. Republicação do processo conta uma vez, pelo maior valor."""
    from compliance_agent.dominio import processo_id as PID
    from compliance_agent.reincidencia import credores
    from compliance_agent.tac_pago import MAXIMO, MINIMO
    unicos: dict = {}
    for t in tacs:
        k = (PID.chave_processo(t["processo"]) if t["processo"] else None) or (t["numero"], t["orgao"], t["valor"], t["data"])
        u = unicos.get(k, t)
        unicos[k] = {**max(u, t, key=lambda x: x["valor"] or 0), "data": min(u["data"], t["data"])}
    if not unicos:
        return None
    pagos = credores(con, {k for k in unicos if isinstance(k, str)})
    anos: dict[str, list] = {}
    linhas, total_pago, n_pago = [], 0.0, 0
    for k, t in sorted(unicos.items(), key=lambda x: x[1]["data"], reverse=True):
        c, v = pagos.get(k) if isinstance(k, str) else None, t["valor"] or 0
        if not c:
            pago = "INDISPONÍVEL: nenhuma ordem bancária paga achada por este processo"
        elif c["cnpj"][:8] != cnpj[:8]:
            pago = "a conferir: a maior parte do pago neste processo foi a outro credor"
        elif v and not MINIMO <= c["pago"] / v <= MAXIMO:
            pago = f"R$ {moeda(c['pago'])} no processo, valor diferente do termo: pode incluir outra despesa e não entra na soma"
        elif not v:
            pago = f"R$ {moeda(c['pago'])} no processo; termo sem valor lido, fora da soma"
        else:
            pago, total_pago, n_pago = f"R$ {moeda(c['pago'])}", total_pago + c["pago"], n_pago + 1
        a = anos.setdefault(t["data"].split("-")[0], [0, 0.0])
        a[0] += 1
        a[1] += v
        linhas.append(f"<tr><td>{_esc('/'.join(reversed(t['data'][:10].split('-'))))}</td><td>{_esc(t['orgao']) or 'não lido'}</td>"
                      f"<td>{_esc(t['processo']) or 'não publicado'}</td><td class='num'>{'R$ ' + moeda(v) if v else 'não lido'}</td><td>{pago}</td></tr>")
    por_ano = "".join(f"<tr><td>{a}</td><td class='num'>{n}</td><td class='num'>R$ {moeda(v)}</td></tr>" for a, (n, v) in sorted(anos.items()))
    soma = sum(t["valor"] or 0 for t in unicos.values())
    return {"titulo": "Pagamentos sem contrato (Termos de Ajuste de Contas)",
            "html": (f"<p>O Diário Oficial do Estado publicou <b>{len(unicos)}</b> termo(s) em favor desta empresa, somando <b>R$ {moeda(soma)}</b> "
                     f"reconhecidos. Em <b>{n_pago}</b> deles a ordem bancária paga no mesmo processo confere com o valor do termo: "
                     f"<b>R$ {moeda(total_pago)}</b>. Valor reconhecido não é valor pago.</p>"
                     "<p>O termo indeniza serviço prestado sem contrato vigente (Decreto estadual 47.283/2020) e exige apurar quem deu causa à falta. "
                     "Repetição mês a mês indica serviço contínuo sem licitação: conferir nos autos a justificativa e a apuração. É indício, não acusação.</p>"
                     f"<table><thead><tr><th>Ano</th><th>Termos</th><th>Reconhecido</th></tr></thead><tbody>{por_ano}</tbody></table>"
                     "<table><thead><tr><th>Publicação</th><th>Órgão</th><th>Processo</th><th>Reconhecido</th><th>Pago por ordem bancária</th></tr></thead>"
                     f"<tbody>{''.join(linhas)}</tbody></table><p>Fontes: Diário Oficial do Estado (extratos) e SIAFE-Rio (ordens bancárias pagas). "
                     "O extrato raramente traz CNPJ; a ligação com a empresa é pelo nome e pelas grafias já confirmadas.</p>")}


def secao_reincidencia(r: dict) -> dict | None:
    """O mesmo ponto de controle em vários processos desta empresa, acima do acaso (`reincidencia.do_fornecedor`)."""
    from compliance_agent.laudos_painel import CONTRA
    if not r.get("itens"):
        return None
    blocos = []
    for x in r["itens"]:
        linhas = "".join(f"<tr><td>{_esc(p['processo'])}{' (rebaixado na conferência)' if p.get('veredito') in CONTRA else ''}</td>"
                         f"<td class='num'>R$ {moeda(p['pago'])}</td></tr>" for p in x["lista"])
        blocos.append(
            f"<h3>Regra não atendida: {_esc(x['ponto_texto'])}</h3><p>O descumprimento foi apontado em <b>{x['processos']} de {x['periciados']}</b> processos já analisados "
            f"desta empresa ({_esc(x['cnpj'])}). Entre os demais fornecedores, o mesmo ponto aparece em {100 * x['taxa_geral']:.1f}% "
            f"dos processos.</p><table><thead><tr><th>Processo</th><th>Pago por ordem bancária</th></tr></thead>"
            f"<tbody>{linhas}<tr><td><b>Total</b></td><td class='num'><b>R$ {moeda(x['pago'])}</b></td></tr></tbody></table>")
    return {"titulo": "O mesmo problema em vários processos",
            "html": "<p>Cada apontamento abaixo tem trecho conferido no documento do processo. O que esta seção mostra é a "
                    "<b>repetição</b>, que um processo lido sozinho não revela.</p>" + "".join(blocos)
                    + f"<p>{_esc(r['ressalva'])} Fonte: análises vigentes dos processos e ordens bancárias do SIAFE.</p>"}


def secao_nomeacoes_orgao(orgao_nome: str, pcrj_db_path: str = "data/pcrj.db",
                          limite: int = 60) -> dict | None:
    """Capítulo de NOMEAÇÕES do órgão com DATAS (mês de admissão e de exoneração — o dono frisou que
    datas importam). Fonte: pcrj_comissionado_candidato (comissionados que também foram candidatos —
    o retrato do aparelhamento). Casa por nome de órgão (municipal). Sem match → None (honesto)."""
    if not (orgao_nome or "").strip():
        return None
    con = sqlite3.connect(f"file:{Path(pcrj_db_path)}?mode=ro", uri=True)
    try:
        # orgao_pcrj guarda SIGLAS (PCRJ, SMAC, SMS…). Casa por sigla (all-caps ≥2) e por palavra
        # significativa do nome — o que vier. Sem termo → None (honesto, sem varrer tudo).
        siglas = re.findall(r"\b[A-Z]{2,}\b", orgao_nome)
        palavras = [t for t in re.findall(r"[A-Za-zÀ-ú]{4,}", orgao_nome) if t.lower() not in
                    ("estado", "municipio", "governo", "secretaria", "fundo", "instituto", "companhia")]
        termos = list(dict.fromkeys(siglas + palavras))[:3]
        if not termos:
            return None
        cond = " OR ".join("orgao_pcrj LIKE ?" for _ in termos)
        rows = con.execute(
            f"SELECT nome_pcrj, cargo_pcrj, orgao_pcrj, admissao, exoneracao, matricula, cand_cargo "
            f"FROM pcrj_comissionado_candidato WHERE {cond} ORDER BY admissao DESC LIMIT ?",
            tuple(f"%{t}%" for t in termos) + (limite,)).fetchall()
    except sqlite3.OperationalError:
        return None
    finally:
        con.close()
    if not rows:
        return None
    linhas = ["<table class='tabela'><tr><th>Nome</th><th>Cargo</th><th>Órgão</th>"
              "<th>Admissão</th><th>Exoneração</th><th>Matrícula</th><th>Também candidato a</th></tr>"]
    for r in rows:
        exo = r[4] if (r[4] and r[4] not in ("None", "")) else "— (ativo)"
        linhas.append(f"<tr><td>{_esc(r[0])}</td><td>{_esc(r[1])}</td><td>{_esc(r[2])}</td>"
                      f"<td>{_esc(r[3])}</td><td>{_esc(exo)}</td><td>{_esc(r[5])}</td>"
                      f"<td>{_esc(r[6])}</td></tr>")
    linhas.append("</table>")
    return {"titulo": "Nomeações e vínculos — comissionados com datas de admissão/exoneração",
            "html": ("<p>Comissionados do órgão que também disputaram eleição — o retrato do "
                     "<b>aparelhamento político</b> da máquina. Cada linha traz a <b>data de admissão "
                     "e de exoneração</b> (mês e ano), o cargo e a candidatura. Cargo de confiança "
                     "ocupado por quem disputa mandato é indício de uso político do cargo público; "
                     "confirmar homônimo pelo fragmento de CPF. Indício ≠ acusação.</p>"
                     + "".join(linhas))}


def _slug_processo(numero: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in (numero or "").replace("SEI-", "")).strip("_")


def secao_sei_arvore(processos_sei: list[str], max_docs_por_processo: int | None = None,
                     max_recorte_chars: int | None = None) -> dict | None:
    """Capítulo: a ÁRVORE do SEI (lista de documentos por processo, com fase/tipo/datas) e RECORTES
    da íntegra dos documentos-chave (parecer, ata, edital, despacho decisório). Lê o arquivo compacto
    em data/sei_arquivo (regra da casa: arquivo antes de browser). Sem arquivo → None (honesto)."""
    blocos: list[str] = []
    tipos_chave = {"parecer", "julgamento", "edital", "despacho", "homologacao", "orgao_controle"}
    for numero in processos_sei:
        pdir = _ARQUIVO_SEI / _slug_processo(numero)
        man = pdir / "manifest.json"
        if not man.exists():
            continue
        try:
            j = json.loads(man.read_text())
        except (ValueError, OSError):
            continue
        docs = j.get("docs") or []
        if not docs:
            continue
        arvore = ["<table class='tabela'><tr><th>#</th><th>Documento</th><th>Fase</th><th>Tipo</th></tr>"]
        recortes = []
        # sem teto por padrão — a árvore inteira e a íntegra dos documentos-chave (diretriz do dono)
        for i, doc in enumerate(docs[:max_docs_por_processo] if max_docs_por_processo else docs):
            arvore.append(f"<tr><td>{doc.get('i', i)}</td><td>{_esc(doc.get('titulo'))}</td>"
                          f"<td>{_esc(doc.get('fase'))}</td><td>{_esc(doc.get('tipo'))}</td></tr>")
            if doc.get("tipo") in tipos_chave and doc.get("texto"):
                f = pdir / doc["texto"]
                if f.exists():
                    try:
                        # sem a etiqueta do arquivo: o recorte é CITAÇÃO do documento no
                        # entregável, e o título já aparece na linha de cima — o rótulo
                        # interno duplicava e ainda comia o teto do recorte.
                        txt = acervo_texto.sem_etiqueta(
                            html.unescape(f.read_text(errors="replace")),
                            str(doc.get("titulo") or "")).strip()
                    except OSError:
                        continue
                    if txt:
                        corte = txt[:max_recorte_chars] if max_recorte_chars else txt
                        recortes.append(
                            f"<div class='recorte'><b>{_esc(doc.get('titulo'))}</b> "
                            f"<span class='dim'>({_esc(doc.get('tipo'))})</span>"
                            f"<blockquote>{_esc(corte)}"
                            + ("…" if max_recorte_chars and len(txt) > max_recorte_chars else "")
                            + "</blockquote></div>")
        arvore.append("</table>")
        blocos.append(f"<h3>Processo {_esc(numero)}</h3>"
                      f"<p class='dim'>{len(docs)} documento(s) na árvore.</p>"
                      + "\n".join(arvore)
                      + ("<h4>Recortes da íntegra (documentos-chave)</h4>" + "\n".join(recortes)
                         if recortes else ""))
    if not blocos:
        return None
    return {"titulo": "Processos administrativos — árvore do SEI e recortes da íntegra",
            "html": ("<p>Abaixo, a <b>árvore documental</b> de cada processo administrativo ligado ao "
                     "fornecedor (a sequência de peças, com fase e tipo) e, na sequência, <b>recortes "
                     "da íntegra</b> dos documentos-chave — parecer jurídico, ata de julgamento, edital, "
                     "despacho decisório. A leitura vem do arquivo documental; o texto é transcrito "
                     "como está no processo.</p>" + "\n".join(blocos))}


# ─────────────────────────── Execução contratual e controle prévio ───────────────────────────
# WIRING (2026-07-24): capítulo que traz para o dossiê os detectores construídos nesta frente —
# execução sem comprovação (§2: OB ≠ empenho), NF-e pela chave de acesso, cumprimento das
# condicionantes do parecer da PGE e reciclagem de foto de medição. Sem este capítulo os módulos
# existiriam sem chegar a nenhum produto.
_GRAU_ROTULO = {"vermelho": "🔴 alto", "amarelo": "🟡 médio", "verde": "🟢 sem achado",
                "a_verificar": "🟡 a verificar", "nao_aplicavel": "— não se aplica",
                "pendente_captura": "— captura pendente", "pendente_reprocessar": "— análise pendente"}


def _docs_do_processo(numero: str) -> tuple[list[dict], str, bool]:
    """Documentos NA ORDEM do processo (o que separa 'antes' de 'depois' do parecer) + texto completo +
    se o arquivo veio do CACHE (parcial) em vez da íntegra."""
    pdir = _ARQUIVO_SEI / _slug_processo(numero)
    man = pdir / "manifest.json"
    if not man.exists():
        return [], "", False
    try:
        j = json.loads(man.read_text())
    except (ValueError, OSError):
        return [], "", False
    do_cache = str(j.get("origem") or "").startswith("cache CDP")
    docs, partes = [], []
    for i, doc in enumerate(j.get("docs") or []):
        txt = ""
        if doc.get("texto"):
            f = pdir / doc["texto"]
            if f.exists():
                try:
                    txt = html.unescape(f.read_text(errors="replace")).strip()
                except OSError:
                    txt = ""
        docs.append({"ref": str(doc.get("i", i)), "tipo": doc.get("titulo") or doc.get("tipo") or "",
                     "texto": txt})
        if txt:
            partes.append(txt)
    return docs, "\n\n".join(partes), do_cache


def secao_execucao_controle_previo(processos_sei: list[str], max_processos: int | None = None) -> dict | None:
    """Capítulo: a despesa foi COMPROVADA e o controle prévio foi CUMPRIDO?

    Roda sobre o arquivo documental já capturado (regra da casa: arquivo antes de browser), sem IA e
    sem rede — as camadas subjetivas (coerência do atesto, leitura visual da foto) ficam de fora aqui e
    são apontadas como pendentes quando fazem falta. Sem arquivo → None (honesto)."""
    from compliance_agent import (cadeia_processo, coerencia_valores, execucao_sinais, foto_medicao,
                                  nfe_verifica, parecer_cumprimento)

    linhas, detalhes = [], []
    analisados = 0
    # SEM TETO por padrão (diretriz do dono: dossiê completo, sem limite de páginas). `max_processos`
    # existe só para chamadas pontuais que queiram uma amostra.
    lista = list(processos_sei or [])
    parciais = []
    for numero in (lista[:max_processos] if max_processos else lista):
        docs, texto, do_cache = _docs_do_processo(numero)
        if do_cache:
            parciais.append(numero)
        if not docs or not texto.strip():
            continue
        analisados += 1
        # títulos da árvore entram como prova: "Anexo NF 16787" diz que a nota fiscal está nos autos
        # mesmo quando a extração não trouxe o texto dela.
        ex = execucao_sinais.analisar_execucao_det(
            texto, titulos_documentos=[d.get("tipo") or "" for d in docs])
        pg = parecer_cumprimento.auditar_parecer_pge(docs)
        # ORDEM dos atos (art. 53 da Lei 14.133; arts. 60/62-63 da Lei 4.320): presença sem sequência
        # não prova regularidade — e a inversão é o vício mais eloquente do processo.
        cad = cadeia_processo.analisar_cadeia([{"titulo": d.get("tipo"), "tipo": ""} for d in docs])
        # o dinheiro fecha? (pago × teto contratual) e o favorecido é a contratada?
        val = coerencia_valores.analisar_valores(
            [{"titulo": d.get("tipo"), "tipo": "", "texto": d.get("texto")} for d in docs])
        chaves = nfe_verifica.extrair_chaves(texto)
        contingencia = [c for c in chaves if nfe_verifica.tp_emissao(c)["contingencia"]]
        linhas.append(
            f"<tr><td>{_esc(numero)}</td>"
            f"<td>{_esc(_GRAU_ROTULO.get(ex.get('grau'), ex.get('grau')))}</td>"
            f"<td>{_esc(ex.get('estagio_despesa'))}</td>"
            f"<td>{_esc(_GRAU_ROTULO.get(pg.get('grau'), pg.get('grau')))}</td>"
            f"<td>{(str(len(chaves)) + (' (' + str(len(contingencia)) + ' em contingência)' if contingencia else '')) if chaves else '—'}</td></tr>")
        bloco = [f"<h3>Processo {_esc(numero)}</h3>"]
        if ex.get("grau") not in ("verde", "nao_aplicavel"):
            bloco.append(f"<p><b>Comprovação da execução:</b> {_esc(ex.get('resumo'))}</p>")
        if pg.get("veredito") not in ("SEM_PARECER_LOCALIZADO", "SEM_CONDICIONANTES"):
            # TODAS as condicionantes, com o texto INTEIRO: é a peça que o auditor vai cobrar item a
            # item — resumir aqui obrigaria a voltar ao processo para saber o que foi exigido.
            itens = "".join(
                f"<li><b>({_esc(c.get('id'))}) {_esc(c.get('tipo'))}</b> — {_esc(c.get('status'))}: "
                f"{_esc(c.get('texto'))}"
                + (f"<br><span class='dim'>evidência: {_esc(c.get('evidencia'))}</span>"
                   if c.get("evidencia") else "")
                + f"<br><span class='dim'>{_esc(c.get('observacao'))}</span></li>"
                for c in (pg.get("condicionantes") or []))
            bloco.append("<p><b>Condicionantes do parecer jurídico</b> (art. 53 da Lei 14.133/2021 — a "
                         f"manifestação é prévia e vincula a instrução): {_esc(pg.get('leitura'))}</p>"
                         + (f"<ul>{itens}</ul>" if itens else ""))
        if val.get("grau") == "vermelho":
            bloco.append(f"<p><b>Valores:</b> {_esc(val['resumo'])} "
                         "<span class='dim'>Explicações que precisam ser descartadas antes de qualquer "
                         "apontamento: " + _esc("; ".join(val.get("explicacoes_possiveis") or [])) +
                         ".</span></p>")
        for inv in (cad.get("inversoes") or []):
            bloco.append(f"<p><b>Ordem dos atos:</b> {_esc(inv['observacao'])} "
                         f"<span class='dim'>({_esc(inv['fundamento'])} · {_esc(inv['como_soube'])})</span></p>")
        if contingencia:
            bloco.append(f"<p><b>Nota fiscal:</b> {len(contingencia)} NF-e emitida(s) em CONTINGÊNCIA "
                         "(lido na própria chave de acesso). Emitir em contingência é lícito; verificar a "
                         "autorização definitiva na SEFAZ.</p>")
        if len(bloco) > 1:
            detalhes.append("\n".join(bloco))
    if not analisados:
        return None
    rec = foto_medicao.reciclagem([_ARQUIVO_SEI / _slug_processo(n) for n in (processos_sei or [])])
    if rec.get("grau") == "vermelho":
        detalhes.append("<h3>Registro fotográfico</h3><p><b>" + _esc(rec.get("resumo")) + "</b></p>")
    return {"titulo": "Execução contratual e cumprimento do controle prévio",
            "html": ("<p>Este capítulo confronta o que foi <b>pago</b> com o que foi <b>comprovado</b> nos "
                     "autos e verifica se as <b>condicionantes do parecer jurídico</b> foram atendidas. "
                     "Regra observada: empenho e liquidação não são pagamento — só a Ordem Bancária "
                     "significa dinheiro efetivamente saído. A ausência de um documento no processo lido é "
                     "fragilidade a verificar, jamais prova de irregularidade.</p>"
                     "<table class='tabela'><tr><th>Processo</th><th>Comprovação da execução</th>"
                     "<th>Estágio da despesa</th><th>Condicionantes do parecer</th><th>NF-e</th></tr>"
                     + "\n".join(linhas) + "</table>"
                     + ("\n".join(detalhes) if detalhes else
                        "<p>Nenhum apontamento nos processos lidos.</p>")
                     + (("<p class='dim'><b>Cobertura:</b> "
                         f"{len(parciais)} processo(s) desta lista foram lidos do CACHE do sweep — é o "
                         "texto dos documentos que o sweep alcançou, <b>não é a íntegra</b> do processo "
                         "(sem anexos binários e sem fotos de medição). Neles, a ausência de um documento "
                         "indica <b>lacuna de captura</b> tanto quanto ausência real: para afirmar "
                         "qualquer coisa, capturar a íntegra e reavaliar.</p>") if parciais else ""))}
