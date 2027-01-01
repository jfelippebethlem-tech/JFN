# -*- coding: utf-8 -*-
"""E7, o caso sem nada a guardar: o índice da porta já tem o conteúdo e nenhum nó tem o original (29/12/2026).

Eram 81% da fila (3.444 de 4.255 em 40 min, com 564 mil esperando), e cada um custava segundos: uma dúzia de consultas soltas ao
banco e um recorte do índice central por documento, duas vezes. Aqui as mesmas perguntas de `arquivar.ja_guardado_sem_original` e
de `arquivar.conferir` são feitas de uma vez para o lote. Nada é copiado nem apagado. Na dúvida (registro anterior, original em
algum nó, item legado, conteúdo que o índice não confirma) o job segue pelo E7 de sempre."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from pathlib import Path

from compliance_agent import armazenamento as AR
from compliance_agent.aplicacao.estagios import Contexto, ErroPermanente
from compliance_agent.aplicacao.estagios import arquivar as E7
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo import fila

FATIA = 400                    # parâmetros por consulta ao SQLite


def _na_porta(caminhos: set[str], md5s: set[str], bancos: list) -> tuple[dict, dict]:
    """{caminho: [membro de cada conteúdo guardado ali]} e {md5: membro} dos que têm cópia conferida."""
    por_caminho: dict[str, list] = {}
    por_md5: dict[str, dict] = {}
    for db in bancos:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)
        try:
            for coluna, valores in (("caminho", caminhos), ("md5", md5s - por_md5.keys())):       # o nome se repete entre capturas: todos
                faltam = sorted(valores)
                for i in range(0, len(faltam), FATIA):
                    parte = faltam[i:i + FATIA]
                    for chave, cam, md5, n in c.execute(
                            f"SELECT m.chave, m.caminho, m.md5, m.bytes FROM membros m JOIN copias c ON c.chave = m.chave "
                            f"WHERE m.{coluna} IN ({','.join('?' * len(parte))}) AND c.status = 'ok'", parte):
                        m = {"chave": chave, "caminho": cam, "md5": md5, "indice": Path(db).name}
                        if coluna == "md5":
                            por_md5.setdefault(md5, m)
                        else:
                            por_caminho.setdefault(cam, []).append((m, n))
        finally:
            c.close()
    return por_caminho, por_md5


def _md5_do_cache(copias: dict, sha: str) -> set[str]:
    """O md5 da primeira cópia do cache que confere pelo sha (como `arquivar.copia_no_cache`): não é o original, diz o conteúdo."""
    return next(({E7.md5_arquivo(Path(c))} for _, c in copias[sha] if "/jfn-frio/" in c and "/jfn-frio/conteudo/" not in c
                 and Path(c).is_file() and T.sha256_arquivo(Path(c)) == sha), set())


def _origem_no_cache(caminho: str) -> str | None:
    """`…/jfn-frio/home/x/054.pdf` é a cópia de `/home/x/054.pdf`. `conteudo/<md5>.pdf` não diz de onde veio."""
    resto = caminho.partition("/jfn-frio/")[2]
    return f"/{resto}" if resto and not resto.startswith("conteudo/") else None


def _md5_da_origem(origens: dict[int, set[tuple[str, int]]], bancos: list) -> dict[int, str]:
    """O md5 do que a cópia do cache era, quando a limpeza já a tirou do disco: o do original guardado naquele caminho. 01/01/2027:
    78% da fila (3.141 de 4.000) estava assim, e cada um era trazido de novo do pacote só para fechar. O nome é reaproveitado entre
    capturas: só vale com UM conteúdo guardado ali, do mesmo tamanho da cópia que teve o sha256 conferido."""
    todos, guardados = sorted({c for o in origens.values() for c, _ in o}), defaultdict(set)
    for db in bancos:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)
        try:
            for i in range(0, len(todos), FATIA):
                parte = todos[i:i + FATIA]
                for cam, md5, n in c.execute("SELECT caminho, md5, bytes FROM membros WHERE caminho IN "
                                             f"({','.join('?' * len(parte))})", parte):
                    guardados[cam].add((md5, n))
        finally:
            c.close()
    return {f: next(iter(guardados[cam]))[0] for f, o in origens.items() for cam, n in o
            if len(guardados[cam]) == 1 and next(iter(guardados[cam]))[1] == n}


def _candidatos(jobs: list[fila.Job], no: str) -> dict[int, tuple[str, str, str]]:
    out = {}
    for j in jobs:
        p = j.payload or {}
        if p.get("rel") or p.get("arquivo"):
            continue
        try:
            out[j.ficha] = T.alvo_do(p, Contexto(no=no, tipo=j.tipo, chave=j.chave, ficha=j.ficha, tentativa=j.tentativas,
                                                 correlation_id=j.correlation_id))
        except ErroPermanente:                   # o E7 dá o desfecho dele
            continue
    return out


def fechar(fila_con, jobs: list[fila.Job], no: str) -> tuple[int, list[fila.Job]]:
    """Conclui os que já estão guardados e devolve (quantos, os outros)."""
    alvos = _candidatos(jobs, no)
    if not alvos:
        return 0, jobs
    p0 = jobs[0].payload or {}
    destino = E7.obter_destino().nome
    con = T.conectar(p0.get("dsn"), p0.get("esquema"))
    try:
        procs, docs, shas = (list(x) for x in zip(*alvos.values()))
        trio = "(SELECT DISTINCT * FROM unnest(%s::text[], %s::text[], %s::text[]) AS t(processo, doc_id, sha256)) t"
        com_registro = {tuple(r) for r in con.execute(
            f"SELECT a.processo, a.doc_id, a.sha256 FROM {trio} JOIN arquivamento a USING (processo, doc_id, sha256) "
            "WHERE a.destino = %s", (procs, docs, shas, destino))}
        nos_captura = defaultdict(set)
        for pr, d, s, n in con.execute(
                f"SELECT t.processo, t.doc_id, t.sha256, a.no FROM {trio} JOIN versoes v USING (processo, doc_id, sha256) "
                "JOIN aquisicao a ON a.id = v.aquisicao_id WHERE v.hash_de = 'binario' AND a.no IS NOT NULL", (procs, docs, shas)):
            nos_captura[pr, d, s].add(n)
        copias = defaultdict(list)
        tamanho = {}
        for s, n, cam, b in con.execute("SELECT sha256, no, caminho, bytes FROM binario_onde WHERE sha256 = ANY(%s)", (list(set(shas)),)):
            copias[s].append((n, str(cam)))
            tamanho[s, str(cam)] = b
    finally:
        con.close()
    payloads = {j.ficha: j.payload or {} for j in jobs}

    def sem_original(ficha: int) -> bool:
        s = alvos[ficha][2]
        if any("/jfn-frio/" not in cam and Path(cam).is_file() for _, cam in copias[s]) \
                or (BO.cache_local(A.RAIZ) / f"{s}.pdf").is_file():
            return False
        outros = {n for n in payloads[ficha].get("nos") or [] if n != no}
        onde = {n for n, cam in copias[s] if "/jfn-frio/" not in cam}
        # como em `no_do_original`: índice que diz «aqui» sem estar aqui é índice velho, e não manda a vez a outro nó
        return not outros & (nos_captura[alvos[ficha]] | (set() if no in onde else onde))

    livres = [f for f, a in alvos.items() if a not in com_registro and sem_original(f)]
    if not livres:
        return 0, jobs
    caminhos = {f: {c for _, c in copias[alvos[f][2]] if "/jfn-frio/" not in c} for f in livres}
    md5s = {f: {Path(c).stem for _, c in copias[alvos[f][2]] if "/jfn-frio/conteudo/" in c} | _md5_do_cache(copias, alvos[f][2])
            for f in livres}
    origens = {f: {(o, tamanho[alvos[f][2], c]) for _, c in copias[alvos[f][2]] if (o := _origem_no_cache(c))}
               for f in livres if not caminhos[f] and not md5s[f]}
    todos_c, todos_m = set().union(*caminhos.values()), set().union(*md5s.values())
    bancos = AR.indices_para({p for p in map(AR.processo_de, todos_c | {c for o in origens.values() for c, _ in o}) if p}, md5s=todos_m)
    for f, m in _md5_da_origem(origens, bancos).items():
        md5s[f].add(m)
        todos_m.add(m)
    por_caminho, por_md5 = _na_porta(todos_c, todos_m, bancos)
    prontos = []
    for f in livres:
        porta = next((m for c in sorted(caminhos[f]) if (m := E7.o_mesmo_conteudo(por_caminho.get(c, []), tamanho[alvos[f][2], c]))),
                     None) or next((por_md5[m] for m in sorted(md5s[f]) if m in por_md5), None)
        if porta is None or not sem_original(f) or E7.original_de_volta(porta, alvos[f][2]):     # olhado de novo na hora de fechar
            continue
        processo, doc_id, sha = alvos[f]
        prontos.append((f, {"processo": processo, "doc_id": doc_id, "sha256": sha, "ja_na_porta": True, "porta": porta,
                            "liberado_bytes": 0, "versao": E7.VERSAO, "em_lote": True,
                            "conferencia": {"copia_na_porta": True, "sem_original_local": True, "ok": True}}))
    fechados = fila.concluir_muitos(fila_con, prontos)
    return len(fechados), [j for j in jobs if j.ficha not in fechados]
