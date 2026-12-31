# -*- coding: utf-8 -*-
"""Quem caiu no certame e por quê, tirado dos AUTOS por código (25/12/2026, custo zero).

`certame_julgamento` tinha 149 linhas. O número do certame quase nunca está escrito nos autos, mas o PNCP informa o PROCESSO de
cada compra (`pncp_certame_datas.processo`): 590 certames têm os autos no acervo. E o leitor antigo tratava certidão da SEFAZ e banco
de preços como ata (ver `detectores/coletor_ata`). São três passos porque o `compliance.db` mora na VM-1 e os textos na VM-2:

    pedir (VM-1)  → põe em `julgamento_sei` (PG) cada processo que tem certame conhecido
    ler   (VM-2)  → lê as peças de quem ainda não foi lido, ou ganhou peça nova
    ligar (VM-1)  → grava em `certame_julgamento` e retira o que a leitura nova não confirma

A tela do SIGA manda; sem ela, a ata. O número de licitantes só é gravado quando a tela traz o placar E o vencedor declarado: contar
os CNPJs citados numa ata não diz quantos disputaram. Sem isso fica INDISPONÍVEL (NULL), e valem só as quedas e os motivos.

    python -m compliance_agent.editais.julgamento_sei pedir|ler|ligar
"""
from __future__ import annotations

import json
import re
import sys

from compliance_agent.detectores import coletor_ata as CA
from compliance_agent.dominio.processo_id import analisar
from compliance_agent.editais import cotacao_vencedora as CV
from compliance_agent.editais import sessao_siga as SS

VERSAO = "julg-9"
DDL = """CREATE TABLE IF NOT EXISTS julgamento_sei (processo text PRIMARY KEY, certame text NOT NULL, versao text, marca bigint,
    fonte text, resultado jsonb, lido_em timestamptz)"""
_RX_DILIGENCIA = re.compile(r"dilig[êe]ncia|sanea", re.I)
_RX_RECURSO = re.compile(r"recurso|contrarraz", re.I)


def do_siga(pecas: list[tuple[str, str, str]]) -> dict | None:
    """[(doc_id, título, texto)] → resultado no formato de `salvar_julgamento`, ou None sem placar nem queda."""
    quadros = SS.juntar([(d, x) for d, _, t in pecas if (x := SS.ler(t))])
    SS.por_vencedor(quadros, [v for _, _, t in pecas if (v := SS.vencedores(t))])
    lotes: dict[str, list[bool]] = {}
    quedas: dict[str, dict] = {}
    vencedor = None
    for q in quadros.values():
        for p in q["placar"].values():
            lotes.setdefault(SS._chave(p), []).append(bool(p["eliminado"]))
        for x in q["quedas"]:
            if x["cnpj"]:
                quedas.setdefault(x["cnpj"], x)
        vencedor = vencedor or q.get("vencedor")
    if not lotes and not quedas:
        return None
    fora = {c for c, e in lotes.items() if all(e)} | {c for c in quedas if c not in lotes}
    # quem só caiu porque outra já estava classificada não foi inabilitado; com lance menor que o da vencedora, continua na conta
    caiu = [x for q in quadros.values() for x in q["quedas"] if x["cnpj"]]
    barata = {p["cnpj"] for q in quadros.values() if (v := q.get("vencedor")) and v["lance"] for p in q["placar"].values()
              if 0 < p["lance"] < v["lance"]}
    fora -= {x["cnpj"] for x in caiu if x["motivo"] == SS.PRETERIDA} - {x["cnpj"] for x in caiu if x["motivo"] != SS.PRETERIDA} - barata
    det = [{"cnpj": c, "motivo": x["porque"], "diligencia": bool(_RX_DILIGENCIA.search(x["porque"]))}
           for c, x in quedas.items() if c in fora and x["porque"]]
    massa = max((m for q in quadros.values() if (m := SS.silencio_em_massa(q["quedas"]))), key=lambda m: m["n"], default=None)
    completo = vencedor or any(q.get("mapa") for q in quadros.values())      # o mapa comparativo lista todos os participantes
    nome = {SS._chave(p): p.get("nome") for q in quadros.values() for p in q["placar"].values()} | {c: x["nome"] for c, x in quedas.items()}
    quando = min((m["em"] for q in quadros.values() for m in q["mensagens"]), default=None)
    return {"licitantes": len(set(lotes) | fora) if completo and lotes else None, "inabilitados": len(fora),
            "motivos": [d["motivo"] for d in det], "motivos_det": det, "vencedor_cnpj": (vencedor or {}).get("cnpj"),
            "cotacao_vencedora": CV.comparar(quadros, pecas),
            "silencio_em_massa": massa, "sessao_em": f"{quando:%Y-%m-%d}" if quando else None,
            # quem disputou, só com CNPJ lido na tela (piso, não a lista completa): alimenta `conluio_participacao.certames_estado`
            "participantes": [{"cnpj": c, "nome": nome.get(c), "caiu": c in fora} for c in sorted(set(lotes) | set(quedas))
                              if re.fullmatch(r"\d{14}", c or "")]}


def da_ata(pecas: list[tuple[str, str, str]]) -> dict | None:
    """Só as quedas. 25/12/2026: a peça de recurso é a versão de quem perdeu («em face da decisão que declarou vencedor o CDP») e
    virava vencedor o recorrente: as 2 atas com vencedor divergiam do PNCP. Vencedor só da tela do SIGA."""
    pecas = [p for p in pecas if not _RX_RECURSO.search(p[1])]
    r = CA.montar_ctx_julgamento({"conteudo_documentos": [{"doc": t, "conteudo": x} for _, t, x in pecas]}).get("resultado")
    return {**r, "licitantes": None, "vencedor_cnpj": None} if r else None


def julgar(pecas: list[tuple[str, str, str]]) -> tuple[str | None, dict | None]:
    """Sem placar completo e sem ninguém eliminado, a peça não disse nada do julgamento: não grava linha vazia."""
    for fonte, r in (("siga", do_siga(pecas)), ("ata", da_ata(pecas))):
        if r and (r["licitantes"] or r["inabilitados"]):
            return fonte, r
    return None, None


def processo_para_certame(con) -> dict[str, str]:
    """{processo: certame}. O que o PNCP informa vale mais que o par já gravado. Processo com dois certames fica fora: sem palpite.
    O número com letra, lote ou barra a mais («SEI-080001/005854-B/2025») é outro certame dos MESMOS autos. 25/12/2026: a leitura
    rígida perdia 376 compras assim escritas e dava por certame único 62 processos que tinham outro com letra."""
    mapa: dict[str, str] = {}
    for sql in ("SELECT processo, certame FROM pncp_certame_datas WHERE processo IS NOT NULL",
                "SELECT processo_sei, certame FROM certame_julgamento WHERE processo_sei IS NOT NULL AND processo_sei <> ''"):
        achados: dict[str, set] = {}
        for bruto, c in con.execute(sql):
            if p := analisar(bruto):
                achados.setdefault(p.canonica, set()).add(c)
        for p, cs in achados.items():
            if len(cs) == 1:
                mapa.setdefault(p, next(iter(cs)))
    return mapa


def pedir(con, pg) -> int:
    mapa = processo_para_certame(con)
    pg.execute(DDL)
    n = pg.execute("INSERT INTO julgamento_sei (processo, certame) SELECT * FROM unnest(%s::text[], %s::text[]) AS x(p, c) WHERE EXISTS "
                   "(SELECT 1 FROM documentos d WHERE d.processo = x.p) ON CONFLICT (processo) DO UPDATE SET certame = excluded.certame",
                   (list(mapa), list(mapa.values()))).rowcount
    print(f"julgamento_sei: {n} processo(s) com certame e autos no acervo")
    return n


def _pecas(pg, processo: str) -> list[tuple[str, str, str]]:
    from compliance_agent.aplicacao.estagios import texto as T
    out = []
    for doc, titulo, _pos, tipo, lateral in sorted(pg.execute(
            "SELECT DISTINCT ON (d.doc_id) d.doc_id, d.titulo, d.posicao, t.tipo, t.parametros->>'lateral' FROM documentos d JOIN "
            "transformacao t ON t.processo = d.processo AND t.doc_id = d.doc_id AND t.tipo IN ('ocr', %s) WHERE d.processo = %s AND NOT "
            "d.restrito ORDER BY d.doc_id, (t.tipo = 'ocr') DESC, t.id DESC", (T.TIPO_TRANSFORMACAO, processo)).fetchall(),
            key=lambda x: (x[2] or 0, x[0])):
        try:
            j = json.loads(T.corpo_lateral(lateral)) if lateral else {}
        except (OSError, ValueError):
            j = {}
        if texto := (T.QUEBRA.join(j.get("compostas") or []) if tipo == "ocr" else T.texto_composto(j)) if j else "":
            out.append((doc, " ".join(str(titulo or "").split()), texto))
    return out


def ler(pg) -> dict[str, int]:
    """Nenhuma peça legível neste nó, ou peça guardada no frio que não voltou = não lido (fica para a próxima), nunca «sem
    julgamento»."""
    from compliance_agent.aplicacao.estagios.texto import TextoIndisponivel
    n = {"siga": 0, "ata": 0, "sem julgamento": 0, "sem texto aqui": 0}
    for p, marca in pg.execute(
            "SELECT j.processo, max(t.id) FROM julgamento_sei j JOIN transformacao t ON t.processo = j.processo GROUP BY j.processo, "
            "j.versao, j.marca HAVING j.versao IS DISTINCT FROM %s OR max(t.id) > coalesce(j.marca, 0)", (VERSAO,)).fetchall():
        try:
            pecas = _pecas(pg, p)
        except TextoIndisponivel as e:
            print(f"{p}: {str(e)[:200]}")
            n["no frio, não voltou"] = n.get("no frio, não voltou", 0) + 1
            continue
        if not pecas:
            n["sem texto aqui"] += 1
            continue
        fonte, r = julgar(pecas)
        pg.execute("UPDATE julgamento_sei SET versao = %s, marca = %s, fonte = %s, resultado = %s, lido_em = now() WHERE processo = %s",
                   (VERSAO, marca, fonte, json.dumps(r, ensure_ascii=False) if r else None, p))
        n[fonte or "sem julgamento"] += 1
    print("julgamento_sei: lidos · " + " · ".join(f"{k} {v}" for k, v in n.items()))
    return n


def estado_dos_autos(con, pg) -> int:
    """Grava em `certame_autos` até onde os autos de cada compra chegaram: é o que explica um INDETERMINADO no índice."""
    donos = processo_para_certame(con)
    procs = {c: (a.canonica if (a := analisar(bruto)) else None)
             for c, bruto in con.execute("SELECT certame, processo FROM pncp_certame_datas WHERE estado = 'ok'")}
    lista = sorted({p for p in procs.values() if p})
    # `restrito` NULO existe (270006/002397/2024, 209 peças): o processo está no acervo, só não há peça marcada como pública
    pecas = dict(pg.execute("SELECT processo, count(DISTINCT doc_id) FILTER (WHERE NOT restrito) FROM documentos WHERE processo = "
                            "ANY(%s) GROUP BY 1", (lista,)).fetchall())
    texto = dict(pg.execute("SELECT processo, count(DISTINCT doc_id) FROM transformacao WHERE processo = ANY(%s) AND tipo IN "
                            "('texto_nativo', 'ocr') GROUP BY 1", (lista,)).fetchall())
    lidos = {p: (v, bool(r)) for p, v, r in pg.execute(
        "SELECT processo, versao, resultado IS NOT NULL FROM julgamento_sei WHERE processo = ANY(%s)", (lista,)).fetchall()}
    linhas = []
    for c, p in procs.items():
        if not p:
            estado = "sem_processo"
        elif p not in pecas:
            estado = "fora_do_acervo"
        elif not pecas[p]:
            estado = "sem_peca_publica"
        elif donos.get(p) != c:
            estado = "processo_de_varios_certames"
        elif not texto.get(p):
            estado = "sem_texto"
        elif lidos.get(p, (None, False))[0] != VERSAO:
            estado = "aguardando_leitura"
        else:
            estado = "julgamento_lido" if lidos[p][1] else "lido_sem_julgamento"
        linhas.append((c, estado, p, pecas.get(p), min(texto.get(p, 0), pecas.get(p, 0))))
    con.execute("CREATE TABLE IF NOT EXISTS certame_autos (certame TEXT PRIMARY KEY, estado TEXT, processo TEXT, pecas INTEGER, "
                "com_texto INTEGER)")
    con.execute("DELETE FROM certame_autos")
    con.executemany("INSERT INTO certame_autos VALUES (?,?,?,?,?)", linhas)
    return len(linhas)


def ligar(con, pg) -> dict[str, int]:
    from compliance_agent.editais.db import init_schema, salvar_julgamento
    init_schema(con)
    n = {"gravados": 0, "retirados": 0}
    for p, c, r in pg.execute("SELECT processo, certame, resultado FROM julgamento_sei WHERE versao = %s", (VERSAO,)).fetchall():
        if r:
            salvar_julgamento(con, c, r, processo_sei=p, houve_diligencia=any(d["diligencia"] for d in r.get("motivos_det") or []))
            n["gravados"] += 1
        elif con.execute("DELETE FROM certame_julgamento WHERE certame = ? AND processo_sei LIKE ?", (c, f"%{p}%")).rowcount:
            n["retirados"] += 1
            print(f"retirado {c} ({p}): a leitura nova não confirma julgamento nos autos")
    estado_dos_autos(con, pg)
    con.commit()
    print("julgamento_sei: ligados · " + " · ".join(f"{k} {v}" for k, v in n.items()))
    return n


def main(argv: list[str] | None = None) -> int:
    acao = (sys.argv[1:] if argv is None else argv)
    if acao not in (["pedir"], ["ler"], ["ligar"]):
        print(__doc__)
        return 2
    from compliance_agent.aplicacao.estagios.arvore import conectar
    pg = conectar()
    try:
        if acao == ["ler"]:
            ler(pg)
            return 0
        from compliance_agent.editais.db import conectar as conectar_db
        con = conectar_db()
        try:
            (pedir if acao == ["pedir"] else ligar)(con, pg)
        finally:
            con.close()
    finally:
        pg.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
