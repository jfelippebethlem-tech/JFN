#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UMA leitura por certame: houve direcionamento? quem caiu, caiu por quê? (dono, 24/12/2026: «ter um pensamento bem mais
assertivo nas hipoteses de direcionamento nos editais e as formas como as empresas sao desclassificadas»).

Por que não a perícia inteira: os 25 processos com licitante mais barato eliminado pediriam ~3.300 fatias (11% de uma semana
de cota). Aqui o código junta o quadro da disputa (`editais/sessao_siga`), as cláusulas que restringem e as peças que decidem
(inabilitação, parecer técnico, recurso, decisão, ata, impugnação) e o modelo lê isso UMA vez.

O modelo não decide sozinho: citação que não existe na peça derruba o sinal; hipótese sem o 2º sinal, ou com a explicação
inocente demonstrada, fica com grau até 3 (falha a verificar). Nunca «fraude»: indício a conferir. Se o modelo
diz que falta uma peça e ela está no processo, o código a entrega e ele refaz a resposta (até duas vezes). Peça de OCR ainda não
conferido vai rotulada.

    python -m tools.leitura_certame --processo 030002/005101/2024 [--seco]   # --seco: monta e mede, sem chamar modelo
    python -m tools.leitura_certame --fila 6 [--seco]    # rotina, só na VM-2 (nó dos textos): varre as telas do acervo e lê as
                                                         # de maior diferença ainda não lidas (ou cuja peça que faltava chegou)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from compliance_agent.adaptadores.llm import prompt_seguro as PS
from compliance_agent import retirada_propostas as RP
from compliance_agent.editais import sessao_siga as SS

SAIDA = Path(__file__).resolve().parents[1] / "data" / "leitura_certame"
VERSAO, TETO, TETO_PECA = "certame-3", 90_000, 14_000
TETO_FALTA = 45_000                       # cada volta extra só leva as peças que a anterior disse faltar e que ESTÃO no processo
VOLTAS = 2
GRAU_FRACO = 3

# título → peso (o que decide a disputa primeiro); o edital entra só pelas cláusulas
PECAS = (
    (r"inabilit|desclassific|(?:in)?habilita[çc][ãa]o t[ée]c|qualifica[çc][ãa]o t[ée]c", 9),
    (r"recurso|contrarraz|decis[ãa]o", 8),
    (r"parecer t[ée]c|an[áa]lise|dilig[êe]ncia|amostra|exequib", 7),
    (r"impugna|esclarec", 6),
    (r"\bata\b|relat[óo]rio de julg|certid[ãa]o.*(?:aprova|entrega)|julgament", 5),
)
_RX_PECAS = tuple((re.compile(p, re.I), n) for p, n in PECAS)
_RX_EDITAL = re.compile(r"^(?:minuta d[eo] )?edital|termo de refer|estudo t[ée]cnico", re.I)
_RX_NAO = re.compile(r"e-mail de|publica[çc]|comprovante|nota de|contrata[çc][ãa]o ativa|parecer jur[íi]d|homologa|adjudica|checklist", re.I)
# o motivo da queda mora em despacho sem nome próprio («Despacho de Encaminhamento»): vale o que a peça DIZ
_RX_QUEDA = re.compile(r"inabilita\w*|desclassific\w*|inexequ\w*|(?:reabertura|retorno) (?:de|da|\u00e0) fase|dilig[êe]ncia\w* (?:ao|\u00e0|\u00e0s) (?:licitante|empresa)", re.I)
_RX_CLAUSULA = re.compile(
    r"atestad\w+ de capacidade|visita t[ée]cnica|amostra|prova de conceito|marca de refer|ou similar|certifica[çc][ãa]o|\bINMETRO\b|\bISO\b|"
    r"carta (?:do|de) fabricante|revenda autorizada|credenciad\w+ (?:pel|junto)|[íi]ndice de liquidez|patrim[ôo]nio l[íi]quido|capital (?:social )?m[íi]nimo|"
    r"garantia (?:de|da) proposta|quantitativo m[íi]nimo|parcela de maior relev|cons[óo]rcio|menor pre[çc]o (?:global|por lote)|prazo de (?:\w+ ){0,3}(?:horas|dias)", re.I)

SISTEMA = (
    "Você é auditor de controle externo e examina UMA licitação: houve direcionamento no edital ou no julgamento? Pense como quem "
    "conhece as manobras: cláusula que só uma empresa atende; atestado, amostra, índice, marca ou certificação sem necessidade; prazo "
    "curto; derrubar o mais barato por falha sanável sem diligência; régua dupla (perdoar no vencedor o vício que matou outro); silêncio "
    "no chat em minutos; critério que não está no edital; preço dito inexequível sem prova; motivo trocado depois do recurso; amostra "
    "julgada sem critério escrito; os primeiros abandonam em cadeia; cobertura entre licitantes.\n"
    "MÉTODO, para cada hipótese: SINAL 1 = o fato estranho; SINAL 2 = o que mostra que ele beneficiou alguém (comparação com o vencedor, "
    "com outro licitante ou com o preço); INOCENTE = a melhor explicação lícita e se os autos a demonstram. Só há indício com os dois sinais "
    "provados E a explicação inocente não demonstrada. Procure com o mesmo empenho a prova de que o julgamento foi correto: dizer «correto» com "
    "prova vale tanto quanto achar o indício. Empresa que não respondeu no prazo do edital caiu por culpa própria, salvo prova em contrário.\n"
    "Cada sinal traz CITAÇÃO LITERAL (40 a 300 letras, copiada sem mudar nada) e o id da peça. O QUADRO é calculado por código: use-o para "
    "raciocinar, nunca como citação. Não use a palavra fraude; não acuse ninguém. Você recebe uma seleção das peças: se falta uma, diga o NÚMERO dela em «falta». Número em peça «OCR não conferido» é provisório.")

FORMATO = (
    'Responda SÓ com JSON: {"julgamento":"correto|com indício|falha a verificar|sem elementos","resumo":"até 60 palavras, linguagem simples",'
    '"hipoteses":[{"padrao":"nome curto","quem_caiu":"","quem_ganhou":"","sinal1":{"fato":"","doc_id":"","citacao":""},'
    '"sinal2":{"fato":"","doc_id":"","citacao":""},"inocente":{"explicacao":"","situacao":"demonstrada|não demonstrada|não verificável",'
    '"doc_id":"","citacao":""},"grau":0-10,"falta":"a peça ou o dado que decide"}],'
    '"clausulas_restritivas":[{"clausula":"","doc_id":"","citacao":"","derrubou_quem":"nome ou vazio","justificada_nos_autos":"sim|não|não se vê"}]}. '
    "No máximo 5 hipóteses e 5 cláusulas, da mais forte para a mais fraca. Sem hipótese, lista vazia.")


def _corrido(texto: str) -> str:
    """Um parágrafo por linha: cada quebra de linha do PDF paga marca e token à toa. A citação é conferida sem espaços."""
    return "\n".join(t for b in re.split(r"\n\s*\n", texto) if (t := " ".join(b.split())))


def _trechos(texto: str, rx: re.Pattern, teto: int, antes: int = 150, depois: int = 350) -> str:
    t, out, fim, n = " ".join(texto.split()), [], -1, 0
    for m in rx.finditer(t):
        if m.start() < fim:
            continue
        a, fim = max(0, fim, m.start() - antes), m.end() + depois
        out.append(t[a:fim])
        n += fim - a
        if n > teto:
            break
    return "\n[…]\n".join(out)


def _caber(texto: str) -> str:
    """Peça grande: a abertura e os trechos que falam da queda (o motivo costuma estar no fim, não no começo)."""
    t = _corrido(texto)
    if len(t) <= TETO_PECA:
        return t
    return t[:4000] + "\n[… só os trechos sobre a disputa …]\n" + _trechos(t[4000:], _RX_QUEDA, TETO_PECA - 4000, 500, 900)


def linhas_de_retirada(textos: list[str]) -> list[str]:
    """Propostas que saíram em sequência, em frases. Fila de leitura, não indício (ver `retirada_propostas`)."""
    return [f"- RETIRADA EM SEQUÊNCIA (conferir motivo; não é indício) no lote {x['lote']}, de {x['de']} a {x['ate']}: "
            f"pediram para sair: {'; '.join(x['pediu'])}; calaram: {'; '.join(x['calou']) or 'nenhuma'}; "
            f"venceu: {x['vencedor'] or 'não consta'}." for x in RP.em_sequencia("\n".join(textos))]


def montar(pecas: list[dict]) -> tuple[list[str], list[PS.Documento]]:
    """[{doc_id, titulo, texto, ocr_pendente}] → (quadro, documentos escolhidos). As telas do SIGA já estão no quadro."""
    quadro = SS.bloco([(p["doc_id"], p["titulo"], p["texto"]) for p in pecas])
    quadro += linhas_de_retirada([p["texto"] for p in pecas])
    cand = []
    for i, p in enumerate(pecas):
        t = p["titulo"]
        if SS.e_tela(p["texto"]) or len(p["texto"].strip()) < 150:
            continue
        if _RX_EDITAL.search(t):
            c = _trechos(p["texto"], _RX_CLAUSULA, TETO_PECA)
            if c:
                cand.append((8, i, {**p, "texto": c, "titulo": t + " (só as cláusulas que podem restringir)"}))
            continue
        peso = 0 if _RX_NAO.search(t) else max((n for rx, n in _RX_PECAS if rx.search(t)), default=0)
        if not _RX_NAO.search(t) and len(p["texto"]) < 40_000 and len(_RX_QUEDA.findall(p["texto"])) >= 2:
            peso = max(peso, 8)
        if peso:
            cand.append((peso, i, {**p, "texto": _caber(p["texto"])}))
    docs, total, vistos = [], 0, set()
    for _, i, p in sorted(cand, key=lambda x: (-x[0], x[1])):
        chave = re.sub(r"\W", "", p["texto"])[:400]
        if chave in vistos or total + len(p["texto"]) > TETO:
            continue
        vistos.add(chave)
        total += len(p["texto"])
        rot = p["titulo"] + (" [OCR não conferido]" if p.get("ocr_pendente") else "")
        docs.append((i, PS.Documento(p["doc_id"], f"{rot}\n{p['texto']}")))
    return quadro, [d for _, d in sorted(docs, key=lambda x: x[0])]


def _raso(s: str) -> str:
    return re.sub(r"\W+", "", SS._plano(s)).lower()


def conferir(r: dict, pecas: list[dict]) -> dict:
    """A régua do código sobre a resposta: citação literal, dois sinais e explicação inocente."""
    textos = {p["doc_id"]: _raso(p["texto"]) for p in pecas}

    def provado(s: dict | None) -> bool:
        c = _raso((s or {}).get("citacao") or "")
        return len(c) >= 25 and c in textos.get(str((s or {}).get("doc_id")), "")
    for h in r.get("hipoteses") or []:
        h["sinal1_provado"], h["sinal2_provado"] = provado(h.get("sinal1")), provado(h.get("sinal2"))
        ino = h.get("inocente") or {}
        h["inocente_provada"] = ino.get("situacao") == "demonstrada" and provado(ino)
        g = h.get("grau") if isinstance(h.get("grau"), (int, float)) else 0
        forte = h["sinal1_provado"] and h["sinal2_provado"] and ino.get("situacao") != "demonstrada"
        h["grau_modelo"], h["grau"] = g, min(max(g, 0), 10) if forte else min(max(g, 0), GRAU_FRACO)
        h["situacao"] = "indício a conferir" if forte and h["grau"] > GRAU_FRACO else "falha a verificar" if h["sinal1_provado"] else "sem prova na peça"
    r["hipoteses"] = sorted(r.get("hipoteses") or [], key=lambda h: -h["grau"])
    r["clausulas_restritivas"] = [c for c in r.get("clausulas_restritivas") or [] if provado(c)]
    if r.get("julgamento") == "com indício" and not any(h["situacao"] == "indício a conferir" for h in r["hipoteses"]):
        r["julgamento"] = "falha a verificar"
    return r


def pecas_do_processo(processo: str) -> list[dict]:
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.aplicacao.estagios import texto as T
    con = E8._conectar_captura({})
    try:
        linhas = con.execute(
            "SELECT DISTINCT ON (d.doc_id) d.doc_id, d.titulo, d.posicao, t.tipo, t.parametros, t.saida_sha, "
            "(SELECT c.estado FROM ocr_conferencia c WHERE c.processo = d.processo AND c.doc_id = d.doc_id AND c.texto_sha = t.saida_sha) "
            "FROM documentos d JOIN transformacao t ON t.processo = d.processo AND t.doc_id = d.doc_id AND t.tipo IN ('ocr', %s) "
            "WHERE d.processo = %s AND NOT d.restrito ORDER BY d.doc_id, (t.tipo = 'ocr') DESC, t.id DESC", (T.TIPO_TRANSFORMACAO, processo)).fetchall()
    finally:
        con.close()
    out = []
    for doc, titulo, _pos, tipo, par, sha, conf in sorted(linhas, key=lambda x: (x[2] or 0, x[0])):
        texto, _motivo = E8._texto_gravado({"parametros": par, "saida_sha": sha}, "E5" if tipo == "ocr" else "E4")
        if texto:
            out.append({"doc_id": doc, "titulo": " ".join(str(titulo or "").split()), "texto": texto,
                        "ocr_pendente": tipo == "ocr" and conf != "confirmado"})
    return out


def pedidas(r: dict, pecas: list[dict], lidas: set[str]) -> list[PS.Documento]:
    """As peças que a resposta disse faltar e que estão no processo com texto, ainda não lidas."""
    nums = re.findall(r"\b\d{7,10}\b", " ".join(str(h.get("falta") or "") + json.dumps(h.get("inocente") or {}, ensure_ascii=False)
                                              for h in r.get("hipoteses") or []))
    por_num, out, total = {p["doc_id"].split(":")[-1]: p for p in pecas}, [], 0
    for n in dict.fromkeys(nums):
        p = por_num.get(n)
        if p is None or p["doc_id"] in lidas:
            continue
        t = _caber(p["texto"])
        if t and total + len(t) <= TETO_FALTA:
            total += len(t)
            out.append(PS.Documento(p["doc_id"], p["titulo"] + (" [OCR não conferido]" if p.get("ocr_pendente") else "") + "\n" + t))
    return out


def _json(bruto: str) -> dict | None:
    try:
        d = json.loads(bruto[bruto.index("{"):bruto.rindex("}") + 1])
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _chamar(pedido: str, docs: list[PS.Documento]):
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.aplicacao.estagios import periciar as P
    os.environ.setdefault(PS.ENV_MARCA_CURTA_PERICIA, "1")
    r = G.chamar(P.TAREFA, [{"role": "system", "content": SISTEMA}, {"role": "user", "content": pedido}], prompt_version=VERSAO,
                 modelo_pref=P.MODELO_SIMPLES, classe_dado="interno", documentos=docs, max_tokens=8000, timeout=900, so_camadas=[2], espera=900.0)
    return _json(r.texto or ""), r.modelo


def ler(processo: str, seco: bool = False) -> dict:
    pecas = pecas_do_processo(processo)
    quadro, docs = montar(pecas)
    lidas = {d.documento_id for d in docs}
    medida = {"processo": processo, "versao": VERSAO, "pecas_com_texto": len(pecas), "pecas_lidas": sorted(lidas),
              "letras": sum(len(d.texto) for d in docs) + sum(map(len, quadro)), "quadro": quadro[:-1]}
    if seco or not docs or not quadro:
        return {**medida, "julgamento": None, "motivo": "seco" if seco else "sem disputa nos autos lidos"}
    base = "\n".join([f"PROCESSO {processo}", *quadro[:-1], FORMATO])
    saida, modelo = _chamar(base, docs)
    if saida is None:
        return {**medida, "julgamento": None, "motivo": "resposta sem JSON"}
    medida["voltas"] = []
    for _ in range(VOLTAS):
        extra = pedidas(saida, pecas, lidas)
        if not extra:
            break
        nova, _m = _chamar(base + "\nSUA LEITURA ATÉ AQUI (com outras peças dos autos) foi esta:\n" + json.dumps(saida, ensure_ascii=False) +
                           "\nAgora vão as peças que você disse faltar. Refaça o JSON INTEIRO: confirme, derrube ou agrave cada hipótese com o que "
                           "elas mostram e mantenha as citações antigas que continuam valendo.", extra)
        if nova is None:
            break
        saida = nova
        lidas |= {d.documento_id for d in extra}
        medida["voltas"].append([d.documento_id for d in extra])
    return {**medida, **conferir(saida, pecas), "modelo": modelo, "lido_em": datetime.now().isoformat(timespec="seconds")}


DDL = ("CREATE TABLE IF NOT EXISTS leitura_certame (processo text PRIMARY KEY, versao text NOT NULL, lido_em timestamptz NOT NULL "
       "DEFAULT now(), julgamento text, diferenca numeric, faltam text[] NOT NULL DEFAULT '{}', laudo jsonb NOT NULL)")
_SEM_ACENTO = "translate(lower(coalesce(titulo, '')), 'áàâãéêíóôõúç', 'aaaaeeiooouc')"
SQL_TELAS = (
    "WITH a AS (SELECT DISTINCT processo, doc_id FROM documentos WHERE NOT restrito AND " + _SEM_ACENTO + " ~ 'siga|lances|proponente|"
    "desclassific|inabilitad|sessao|negociacao|vencedor|julgament|envio de documentos|classificad|adjudica|fase recursal|chat' AND " +
    _SEM_ACENTO + " !~ '^(e-mail|mensagem)|(pca|requisic|pesquisa).{0,25}siga|siga.{0,20}(pca|requisic|pesquisa)') "
    "SELECT DISTINCT ON (a.processo, a.doc_id) a.processo, a.doc_id, x.parametros->>'lateral', x.tipo FROM a JOIN transformacao x USING "
    "(processo, doc_id) WHERE x.tipo IN ('ocr', 'texto_nativo') AND x.parametros->>'lateral' IS NOT NULL "
    "ORDER BY a.processo, a.doc_id, (x.tipo = 'ocr') DESC, x.id DESC")


def alvos(telas: dict[str, list[tuple[str, str]]]) -> list[tuple[float, str]]:
    """{processo: [(doc_id, texto)]} → [(diferença em R$, processo)] dos certames com licitante mais barato eliminado, maior primeiro."""
    out = []
    for p, docs in telas.items():
        quadros = SS.juntar([(d, x) for d, t in docs if (x := SS.ler(t))])
        SS.por_vencedor(quadros, [v for _, t in docs if (v := SS.vencedores(t))])
        dif = sum(x["diferenca"] or 0 for q in quadros.values() if (x := SS.sinais(q))["mais_baratos_fora"])
        if dif > 0:
            out.append((round(dif, 2), p))
    return sorted(out, reverse=True)


def telas_do_acervo(con) -> dict[str, list[tuple[str, str]]]:
    """Só o que está NESTE disco (ou saiu dele para o frio): a varredura não traz arquivo de outra máquina. Processo com tela que
    não voltou do frio fica de fora desta rodada: com metade dos lances a diferença sairia errada. Texto de tela não decide nada sozinho; quem lê o
    processo depois confere a assinatura de cada peça (`pecas_do_processo`)."""
    from compliance_agent.aplicacao.estagios import texto as T
    out: dict[str, list[tuple[str, str]]] = {}
    sem: set[str] = set()
    for p, d, lateral, tipo in con.execute(SQL_TELAS).fetchall():
        try:
            j = json.loads(T.corpo_lateral(lateral))
        except T.TextoIndisponivel:
            sem.add(p)
            continue
        except (OSError, ValueError):
            continue
        t = T.QUEBRA.join(j.get("compostas") or []) if tipo == "ocr" else T.texto_composto(j)
        if SS.e_tela(t) or SS.vencedores(t):
            out.setdefault(p, []).append((d, t))
    if sem:
        print(f"{len(sem)} processo(s) com tela no frio que não voltou agora: ficam para a próxima rodada")
    return {p: v for p, v in out.items() if p not in sem}


def _numeros_em_falta(r: dict) -> list[str]:
    return sorted(set(re.findall(r"\b\d{7,10}\b", " ".join(str(h.get("falta") or "") for h in r.get("hipoteses") or []))))


def ja_lidos(con) -> set[str]:
    """Lidos nesta versão, menos os que esperavam uma peça que agora tem texto."""
    return {p for (p,) in con.execute(
        "SELECT l.processo FROM leitura_certame l WHERE l.versao = %s AND NOT EXISTS (SELECT 1 FROM transformacao t WHERE t.processo = "
        "l.processo AND t.criada_em::timestamptz > l.lido_em AND split_part(t.doc_id, ':', 2) = ANY(l.faltam))", (VERSAO,)).fetchall()}


def gravar(con, r: dict, diferenca: float) -> None:
    con.execute("INSERT INTO leitura_certame (processo, versao, julgamento, diferenca, faltam, laudo) VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (processo) DO UPDATE SET versao = excluded.versao, lido_em = now(), julgamento = excluded.julgamento, "
                "diferenca = excluded.diferenca, faltam = excluded.faltam, laudo = excluded.laudo",
                (r["processo"], VERSAO, r.get("julgamento"), diferenca, _numeros_em_falta(r), json.dumps(r, ensure_ascii=False)))


def rodar_fila(teto: int, seco: bool) -> int:
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.fluxo import fila
    from compliance_agent.reporting.intel_base import moeda
    con = E8._conectar_captura({})
    con.autocommit = True
    try:
        con.execute(DDL)
        telas = telas_do_acervo(con)
        todos = alvos(telas)
        for p, docs in sorted(telas.items()):                 # de graça: só lista, não manda nada a modelo
            for linha in linhas_de_retirada([t for _, t in docs]):
                print(f"{p} {linha}")
        prontos = ja_lidos(con)
        faltam = [(d, p) for d, p in todos if p not in prontos]
        print(f"certames com mais barato eliminado: {len(todos)}; por ler: {len(faltam)}")
        lidos = 0
        cf = fila.conectar()
        try:
            for dif, p in ([] if seco else faltam[:teto]):
                if m := P.motivo_assinatura(cf):
                    print(f"cota contida: {m}")
                    break
                try:
                    r = ler(p)
                except (G.SemProvedor, G.OrcamentoEsgotado) as e:
                    print(f"{p}: não lido agora — {str(e)[:160]}")
                    break
                if r.get("motivo") != "resposta sem JSON":
                    gravar(con, r, dif)
                lidos += 1
                print(f"{p}: {r.get('julgamento') or r.get('motivo')} (diferença R$ {moeda(dif)})")
        finally:
            cf.close()
        print(f"leitura_certame: {lidos} lido(s)")
    finally:
        con.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--processo", action="append")
    g.add_argument("--fila", type=int, metavar="N")
    ap.add_argument("--seco", action="store_true")
    a = ap.parse_args(argv)
    if a.fila is not None:
        return rodar_fila(a.fila, a.seco)
    SAIDA.mkdir(parents=True, exist_ok=True)
    for p in a.processo:
        r = ler(p, a.seco)
        if not a.seco:
            (SAIDA / f"{re.sub(r'[^0-9]', '_', p)}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({k: v for k, v in r.items() if k not in ("quadro", "pecas_lidas")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
