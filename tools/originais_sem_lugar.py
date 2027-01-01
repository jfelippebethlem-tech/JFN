# -*- coding: utf-8 -*-
"""Documento capturado cujo ORIGINAL não tem lugar registrado em índice nenhum: procura na guarda e, se não houver, pede de novo ao SEI.

Dono, 01/01/2027: «por que foram perdidos processos? já mandei resolver isso, fazer índice e ter cuidado». Medido no dia: 1.447 documentos de 826
processos sem nenhuma versão em `binario_onde` nem em `arquivamento`. 1.214 já tinham o texto lido: nenhum trabalho voltava a precisar do PDF, e por isso
ninguém notava a falta. A triagem (R6) só pede a recaptura do que chega à quarentena.

  medir     conta e grava data/originais_sem_lugar.json, lido pela automelhoria. Só leitura no banco.
  procurar  no it-campo, que tem o HD2: lê os pacotes guardados de cada processo, no lugar, e registra pelo sha256 o endereço do que achar. Só o
            que uma procura COMPLETA não achou vira pedido de recaptura; guarda fora do ar não prova falta. O achado vai ao E7, que grava o lugar
            definitivo (`arquivamento`).

    python -m tools.originais_sem_lugar medir | procurar [--segundos 3000]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DIAS_SEM_RESPOSTA = 3          # pedido que o SEI não atendeu nesse prazo volta a ser cobrado
SAIDA = RAIZ / "data" / "originais_sem_lugar.json"

_SEM_LUGAR = ("NOT EXISTS (SELECT 1 FROM binario_onde b WHERE b.sha256 = {v}.sha256) AND "
              "NOT EXISTS (SELECT 1 FROM arquivamento a WHERE a.sha256 = {v}.sha256)")
# em duas etapas: numa só, o banco refazia a busca da «outra versão» para 4,3 milhões de linhas e passava de 3 minutos.
# versão antiga sem lugar não conta quando outra versão do mesmo documento está guardada
_SQL = ("WITH sem AS MATERIALIZED (SELECT v.processo, v.doc_id, v.sha256, v.vista_em FROM versoes v WHERE v.hash_de = 'binario' AND "
        + _SEM_LUGAR.format(v="v") + ") SELECT DISTINCT ON (s.processo, s.doc_id) s.processo, s.doc_id, s.sha256, "
        "(SELECT extract(epoch FROM now() - min(r.pedida_em)) / 86400 FROM recaptura_pedida r WHERE r.processo = s.processo AND r.doc_id = s.doc_id) "
        "FROM sem s WHERE NOT EXISTS (SELECT 1 FROM versoes w WHERE w.processo = s.processo AND w.doc_id = s.doc_id AND w.hash_de = 'binario' "
        "AND NOT (" + _SEM_LUGAR.format(v="w") + ")) ORDER BY s.processo, s.doc_id, s.vista_em DESC")


def listar(con) -> list[tuple[str, str, str, float | None]]:
    """(processo, doc_id, sha256 da versão mais nova, dias desde o pedido de recaptura ou None)."""
    return con.execute(_SQL).fetchall()


def resumo(linhas) -> dict:
    return {"documentos": len(linhas), "processos": len({x[0] for x in linhas}), "recaptura_pedida": sum(x[3] is not None for x in linhas),
            "pedida_sem_resposta": sum(x[3] is not None and x[3] > DIAS_SEM_RESPOSTA for x in linhas)}


def _arquivar(con, processo: str, doc_id: str, sha: str) -> None:
    from compliance_agent.fluxo import grafo as G
    from compliance_agent.fluxo.fila import enfileirar
    g = G.carregar_grafo_cache()
    c = g.contrato_do_estagio("E7")
    enfileirar(con, "arquivar", f"arquivar:{processo}|{doc_id}|{sha[:16]}",
               {**g.payload_do_estagio("E7"), "processo": processo, "doc_id": doc_id, "sha256": sha, "origem": "original_sem_lugar"},
               prioridade=c["prioridade"], recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
               correlation_id="original_sem_lugar", reabrir=True)


def _pedir(con, processo: str, docs: list[str]) -> None:
    from compliance_agent.aplicacao.estagios.arvore import MOTIVO_PERDIDO
    from compliance_agent.fluxo.triagem_quarentena import _reabrir_arvore
    with con.transaction():
        for d in docs:
            con.execute("INSERT INTO recaptura_pedida(processo, doc_id, motivo) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                        (processo, d, MOTIVO_PERDIDO))
        _reabrir_arvore(con, processo)


def na_guarda(processo: str):
    """(sha256, máquina, caminho, bytes) de cada conteúdo que a guarda tem do processo, lido DENTRO do pacote no HD2, sem gravar nada.
    01/01/2027: extrair levava 11 min por processo e encheu o C: do it-campo."""
    import hashlib
    import tarfile
    from compliance_agent import armazenamento as AR
    todos, aqui = set(), {}
    for db in AR.indices_para([processo]):
        con = AR.conectar(db)
        try:
            for m in con.execute("SELECT m.*, u.tipo, c.url FROM membros m JOIN unidades u USING(chave) JOIN copias c USING(chave) "
                                 "WHERE m.processo = ? AND c.status = 'ok'", (processo,)):
                if m["caminho"].lower().endswith((".pdf", ".html", ".htm")):
                    todos.add(m["md5"])
                    if m["md5"] not in aqui and (onde := AR._no_disco_local(m["url"])) is not None:
                        aqui[m["md5"]] = (onde, m)
        finally:
            con.close()
    lotes = collections.defaultdict(list)
    for onde, m in aqui.values():
        lotes[onde, m["tipo"]].append(m)
    for (onde, tipo), ms in sorted(lotes.items(), key=lambda x: -len(x[1])):
        pos = AR._posicoes_do_pacote(onde) if tipo == "pacote" else {}
        with AR._vez_no_hd(onde):
            for m in sorted(ms, key=lambda m: pos.get(m["nome"], [0])[0]):
                if tipo != "pacote":
                    dados = onde.read_bytes()
                elif m["nome"] in pos:
                    with AR._PorPosicao(onde, pos) as tf:
                        dados = tf.extractfile(m["nome"]).read()
                else:
                    with tarfile.open(onde) as tf:
                        dados = tf.extractfile(m["nome"]).read()
                if hashlib.md5(dados).hexdigest() != m["md5"]:
                    raise AR.ErroArmazenamento(f"{onde.name}: {m['nome']} não confere com o md5 do índice")
                yield hashlib.sha256(dados).hexdigest(), m["maquina"], m["caminho"], len(dados)
    if n := len(todos - aqui.keys()):
        raise AR.Indisponivel(f"{processo}: {n} conteúdo(s) guardado(s) fora do HD2 desta máquina")


def procurar(con, linhas, guardados=na_guarda, pedir=_pedir, arquivar=_arquivar, segundos: float = 3000, relogio=time.monotonic) -> dict:
    """{achados, pedidos, incompletos, sem_tempo}, em documentos. O que já foi pedido não se procura de novo."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    from compliance_agent.sinal_de_vida import pulsar
    por: dict[str, dict[str, list[str]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    for p, d, sha, pedida in linhas:
        if pedida is None:
            por[p][sha].append(d)
    r, fim = {"achados": 0, "pedidos": 0, "incompletos": 0, "sem_tempo": 0}, relogio() + segundos
    for p, faltam in por.items():
        if relogio() > fim:
            r["sem_tempo"] += sum(map(len, faltam.values()))
            continue
        try:
            for sha, no, caminho, n in guardados(p):
                pulsar()
                if sha in faltam:
                    BO.registrar(con, sha, no, caminho, "guarda", n)
                    for d in (docs := faltam.pop(sha)):
                        arquivar(con, p, d, sha)
                    r["achados"] += len(docs)
                if not faltam:
                    break
        except (OSError, RuntimeError, ValueError, LookupError) as e:      # a guarda não respondeu inteira: não prova falta
            print(f"{p}: procura incompleta: {type(e).__name__}: {str(e)[:160]}", file=sys.stderr)
            r["incompletos"] += sum(map(len, faltam.values()))
            continue
        if docs := [d for ds in faltam.values() for d in ds]:
            pedir(con, p, docs)
            r["pedidos"] += len(docs)
    return r


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="originais_sem_lugar")
    ap.add_argument("acao", choices=["medir", "procurar"])
    ap.add_argument("--segundos", type=float, default=3000)
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import fatos as E8
    con = E8._conectar_captura({})
    try:
        con.execute("SET statement_timeout = '300s'")
        linhas = listar(con)
        r = {"em": time.strftime("%Y-%m-%dT%H:%M:%S"), **resumo(linhas)}
        if a.acao == "procurar":
            r |= procurar(con, linhas, segundos=a.segundos)
        else:
            tmp = SAIDA.with_suffix(f".tmp{os.getpid()}")
            tmp.write_text(json.dumps({**r, "exemplos": [list(x[:2]) for x in linhas[:20]]}, ensure_ascii=False))
            os.replace(tmp, SAIDA)
    finally:
        con.close()
    print(f"originais_sem_lugar {a.acao}: {json.dumps(r, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
