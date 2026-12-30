# -*- coding: utf-8 -*-
"""E3 `capturar` — só os documentos NOVOS do processo, com versão sha256 e conferência com 0 omitido (plano mestre v2
§3.2 E3, §7 "delta"; item O3.3). Absorve `sei_integra_completa` (como motor, não reescrito), `sei_integra_fila`,
`sei_integra_vm2`, `run_integras_bombeiros` e `bombeiros_integra_supervisor`.

Entrada: `capturar:<processo>` (o evento `arvore/documento_novo` do E2). O que o estágio faz é um INVÓLUCRO com contrato:
  1. GUARDADOS do PG (documentos com alguma versão: texto do legado O3.1 ou binário de um E3 anterior) no formato de
     `captura_delta.exportar_guardados` — o delta por id_documento já existente (`captura_delta.plano_de_captura`);
  2. captura pelo navegador injetável: o real roda tools/sei_integra_completa.py com o delta da chave `JFN_E3_DELTA`
     (padrão desligado = sombra; `=1` só baixa o que não está guardado — O3.5, ligado na O9.0), "Gerar PDF" em
     lotes de 40 com CONFERÊNCIA POR MARCADOR (`cortar_lote`: pedido × marcador presente; o omitido calado vai ao
     laço doc a doc) e o laço até o fim da árvore (processo completo, nunca "os 40 primeiros"); a retomada é pelo id
     (`donos.json`), então a tentativa seguinte só busca o que faltou;
  3. APURAÇÃO (`apurar`, pura): do `manifest.json` da captura, cada documento com arquivo e dono conferido
     (`donos.json`: o id_documento do arquivo = o do nó) vira uma VERSÃO `hash_de='binario'` (sha256 do arquivo);
     o texto é do E4. OMITIDO = documento da árvore viva sem versão depois da captura e que não é restrito.
Grava no PG (ADR-001): `versoes` (+ `documentos` do que a árvore trouxe de novo) e uma `aquisicao` por execução
(`fonte='sei:e3'`, nó, ferramenta, commit, início/fim, e no `detalhe`: tree_hash, capturados, omitidos, restritos,
marcador). Idempotente: a mesma versão não duplica (PK processo, doc_id, sha256); a execução repetida da mesma posse
reaproveita a mesma aquisição.

Efeito conferido (outro processo): a aquisição desta posse existe; as versões dela no PG = as declaradas; cada arquivo
declarado existe e o sha256 RECALCULADO = o gravado; e as faltas recontadas (árvore do manifesto − versões − restritos)
são ZERO. Omitido > 0 ⇒ efeito falha ⇒ o job volta e a próxima tentativa só busca o que faltou.

CLI (teste real mínimo, um processo — navegador real):
    python -m compliance_agent.aplicacao.estagios.capturar um --processo 270006/000236/2026 [--raiz DIR] [--esquema X]
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NoReturn

from compliance_agent.aplicacao.estagios import MARCA_FORA_DE_ALCANCE, Contexto, ErroPermanente, Estagio
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.dominio import documento_id as DI
from compliance_agent.dominio import processo_id as PI
from compliance_agent.fluxo.fila import Resultado

VERSAO = "e3-1"
FONTE = "sei:e3"
ORIGEM = "sei:e3"
FERRAMENTA = "compliance_agent.aplicacao.estagios.capturar"
RAIZ_PADRAO = A.RAIZ / "data" / "sei_cache"          # o mesmo lugar do sei_integra_completa (o arquivador lê dali)
_BLOCO = 1 << 20


def sha256_arquivo(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(_BLOCO), b""):
            h.update(b)
    return h.hexdigest()


def com_binario(con, processo: str) -> set[str]:
    """doc_id com PDF (versão `binario` válida) — o que o E3 já TEM. 18/12/2026 (dono: «baixar os PDFs»): o texto do
    legado (`hash_de='texto'`, origem sei_arquivo, sem PDF) contava como guardado e o delta nunca o baixava, mas o E8
    exige o binário de cada peça (E4→E5→E6 conferido): 159.981 documentos em 2.598 processos barrados para sempre, e o
    E8 repedia o E3 a cada 6 h sem efeito (laço). `A.capturados` (com o legado) segue valendo para o E2."""
    return {r[0] for r in con.execute(f"SELECT DISTINCT v.doc_id FROM versoes v WHERE v.processo = %s AND "
                                      f"v.hash_de = 'binario' AND NOT COALESCE({A._FORA}, false)", (processo,))}


def nomes_vigentes(con, processo: str) -> dict[str, str]:
    """{id_documento: doc_id} da árvore vigente. 28/12/2026: o e-mail que a primeira árvore leu sem o número SEI ficou guardado
    como `pos:178`; a árvore nova traz o número, e a captura reprovava para sempre por um documento que já tinha."""
    r = con.execute("SELECT docs FROM arvore_leitura WHERE processo = %s ORDER BY id DESC LIMIT 1", (processo,)).fetchone()
    return {str(d["id_documento"]): d["doc_id"] for d in (r[0] if r else []) if d.get("id_documento")}


def pelo_nome_vigente(doc_id: str, id_documento, nomes: dict[str, str]) -> str:
    """O nome por posição (`pos:N`) cede ao número SEI que a árvore vigente dá ao mesmo id interno; o resto não muda."""
    novo = nomes.get(str(id_documento or ""), "") if doc_id.startswith("pos:") else ""
    return novo if novo.startswith("sei:") else doc_id


def guardados_do_pg(con, processo: str) -> dict:
    """O que o PG já tem do processo, no formato de `captura_delta.exportar_guardados` (chars > 0 = tem versão).
    Título e id_documento: os de `documentos` (o E2 os regrava com a árvore VIVA) só se alguma versão foi capturada
    com essa identidade (captura_002); senão, os CAPTURADOS — e o `retificado` do plano dispara. Legado sem
    identidade capturada: os de `documentos`."""
    linhas = con.execute(
        "SELECT d.doc_id, COALESCE(d.titulo, ''), COALESCE(max(v.chars), 0), count(v.sha256), "
        "COALESCE(d.id_documento, '') FROM documentos d JOIN versoes v ON v.processo = d.processo AND "
        f"v.doc_id = d.doc_id AND v.hash_de = 'binario' AND NOT COALESCE({A._FORA}, false) WHERE d.processo = %s "
        "GROUP BY d.doc_id, d.titulo, d.id_documento ORDER BY d.doc_id", (processo,)).fetchall()
    cap = A.identidade_capturada(con, processo)
    docs, nomes = [], nomes_vigentes(con, processo)
    for k, t, c, n, idd in linhas:
        if pelo_nome_vigente(k, idd, nomes) != k:
            continue                            # guardado com o nome antigo: volta a baixar, com o nome da árvore vigente
        if A.retificados([k], [{"titulo": t, "id_documento": idd}], cap):
            idd, t = sorted(cap[k])[0]          # nenhuma versão com a identidade viva: o plano vê "retificado"
        docs.append([k, t, max(int(c or 0), 1 if n else 0), idd])
    return {"tag": PI.pasta(processo), "processo": processo, "docs": docs}


def restritos_da_arvore(con, processo: str) -> set[str]:
    """id_documento marcados restritos na leitura vigente do E2 (restrito não é omitido: o SEI não o serve)."""
    r = con.execute("SELECT docs FROM arvore_leitura WHERE processo = %s ORDER BY id DESC LIMIT 1",
                    (processo,)).fetchone()
    return {d["id_documento"] for d in (r[0] if r else []) if d.get("restrito") and d.get("id_documento")}


def _ler_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


DONOS = Path("_retomada") / "donos.json"        # onde `tools/sei_integra_completa.py` o grava. Até 23/12/2026 líamos a raiz da
#                                                 pasta: a trava do arquivo de outro documento nunca disparou
RETOMADOS = Path("_retomada") / "retomados.txt"   # idem: os que voltaram da rodada anterior com a data de agora


def donos_por_sha(con, processo: str) -> dict[str, set[str]]:
    """{sha256: documentos do processo que já têm esses bytes} — para `apurar` não dar o arquivo de um a outro."""
    d: dict[str, set[str]] = {}
    for k, s in con.execute("SELECT doc_id, sha256 FROM versoes WHERE processo = %s AND hash_de = 'binario'", (processo,)):
        d.setdefault(s, set()).add(k)
    return d


def apurar(outdir: Path, ja_tinha: set[str], restritos: set[str], conhecidos: dict[str, set[str]] | None = None,
           desde: float = 0.0, nomes: dict[str, str] | None = None) -> dict:
    """Do manifesto da captura: versões novas (doc_id, i, arquivo, sha256, id_documento, título), omitidos e o resumo
    da conferência por marcador. `ja_tinha` = doc_id com versão ANTES desta captura (o delta os pulou de propósito).
    Arquivo que JÁ ESTAVA na pasta (mais velho que `desde`, ou trazido de `_retomada/`, que ganha data nova) e cujos bytes o PG conhece como de OUTRO documento
    (`conhecidos`) não vira versão deste e sai do lugar (`_trocados/`): em 23/12/2026 a pasta que misturava arquivos de
    dois nós tinha dado a «Ordem Bancária 2025OB0347» o conteúdo de um checklist. Baixado agora, os bytes iguais são o
    mesmo anexo juntado duas vezes, e valem."""
    man = _ler_json(outdir / "manifest.json")
    entradas = [e for e in (man.get("docs") or []) if isinstance(e, dict)]
    if not entradas:
        raise RuntimeError(f"captura sem manifesto/documentos em {outdir}")
    ids = [pelo_nome_vigente(k, e.get("id_documento"), nomes or {}) for k, e in zip(
        DI.ids_documentos([{"titulo": e.get("titulo", ""), "i": e.get("i")} for e in entradas]), entradas)]
    donos = _ler_json(outdir / DONOS)
    retomados = set((outdir / RETOMADOS).read_text(encoding="utf-8").split()) if (outdir / RETOMADOS).is_file() else set()
    versoes, omitidos, restr, sem_dono = [], [], [], []
    for k, e in zip(ids, entradas):
        idd = str(e.get("id_documento") or "")
        fp = outdir / str(e.get("arquivo") or "")
        tem_arquivo = bool(e.get("ok")) and fp.is_file() and fp.stat().st_size > 0
        sha = sha256_arquivo(fp) if tem_arquivo else ""
        if tem_arquivo and donos.get(fp.name) not in (None, idd):
            sem_dono.append(k)                  # arquivo de OUTRO documento no lugar: não vira versão deste
            tem_arquivo = False
        elif tem_arquivo and (fp.stat().st_mtime < desde or fp.name in retomados) and k not in (conhecidos or {}).get(sha, {k}):
            sem_dono.append(k)
            (outdir / "_trocados").mkdir(exist_ok=True)
            fp.replace(outdir / "_trocados" / f"{fp.stem}.{sha[:12]}{fp.suffix}")
            tem_arquivo = False
        if tem_arquivo:
            versoes.append({"doc_id": k, "i": e.get("i"), "arquivo": fp.name, "sha256": sha,
                            "id_documento": idd, "titulo": e.get("titulo", ""), "via": e.get("via")})
        elif k in ja_tinha:
            continue
        elif idd and idd in restritos:
            restr.append(k)
        else:
            omitidos.append({"doc_id": k, "i": e.get("i"), "titulo": e.get("titulo", ""), "via": e.get("via"),
                             **({"motivo": e["motivo"]} if e.get("motivo") else {})})
    lotes = man.get("pdf_lotes") or {}
    marcador = {"via_pdf": lotes.get("via_pdf", 0), "lotes_ok": lotes.get("lotes_ok", 0),
                "lotes_pedidos": lotes.get("lotes_pedidos", 0),
                "omitidos_pelo_pdf": len(lotes.get("omitidos") or []),
                "recusados_pelo_sei": len(lotes.get("recusados") or []),
                "pendentes_janela": lotes.get("pendentes_janela", 0)}
    pdf_omit = {o.get("i") for o in (lotes.get("omitidos") or [])}
    marcador["omitidos_pdf_recuperados_pelo_laco"] = sum(1 for v in versoes if v["i"] in pdf_omit)
    return {"versoes": versoes, "omitidos": omitidos, "restritos": restr, "sem_dono": sem_dono,
            "n_arvore": len(ids), "listados": ids, "completo_declarado": bool(man.get("completo")), "marcador": marcador,
            "delta": {k: (man.get("delta") or {}).get(k) for k in ("modo", "baixados", "mantidos", "removidos",
                                                                   "arvore_igual", "hash")}}


def _commit() -> str | None:
    try:
        p = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=A.RAIZ, capture_output=True, text=True,
                           timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() or None


def aquisicao_id(ctx: Contexto) -> str:
    return "e3:" + hashlib.sha256(f"{ctx.chave}|{ctx.ficha}".encode()).hexdigest()[:24]


# a identidade capturada (captura_002) vai na versão; os mesmos bytes sob identidade nova (título retificado sem mudar
# o PDF) atualizam a identidade — senão o E2 veria o documento "retificado" para sempre
_INS_VER = ("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, ocr, vista_em, hash_de, aquisicao_id, "
            "id_documento, titulo) VALUES (%s,%s,%s,0,%s,NULL,%s,'binario',%s,%s,%s) "
            "ON CONFLICT (processo, doc_id, sha256) DO UPDATE SET id_documento = excluded.id_documento, "
            "titulo = excluded.titulo, vista_em = excluded.vista_em WHERE (versoes.id_documento, versoes.titulo) "
            "IS DISTINCT FROM (excluded.id_documento, excluded.titulo)")
_INS_DOC = ("INSERT INTO documentos(processo, doc_id, posicao, titulo, visto_em, id_documento) VALUES (%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (processo, doc_id) DO NOTHING")


def gravar(con, processo: str, ap: dict, ctx: Contexto, outdir: Path, inicio: str, lente: list[str]) -> dict:
    aid = aquisicao_id(ctx)
    em = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        rel = str(outdir.resolve().relative_to(A.RAIZ))
    except ValueError:
        rel = str(outdir)
    detalhe = {"processo": processo, "outdir": rel, "capturados": len(ap["versoes"]), "omitidos": ap["omitidos"],
               "restritos": ap["restritos"], "sem_dono": ap["sem_dono"], "marcador": ap["marcador"],
               "delta": ap["delta"], "n_arvore": ap["n_arvore"], "lente": lente, "versao": VERSAO}
    with con.transaction():
        con.execute("INSERT INTO aquisicao(id, fonte, no, ferramenta, versao_codigo, iniciada_em, concluida_em, "
                    "detalhe) VALUES (%s,%s,%s,%s,%s,%s,now(),%s) ON CONFLICT (id) DO UPDATE SET "
                    "concluida_em = now(), detalhe = excluded.detalhe",
                    (aid, FONTE, ctx.no, FERRAMENTA, _commit(), inicio, json.dumps(detalhe, ensure_ascii=False)))
        cur = con.cursor()
        cur.executemany(_INS_DOC, [(processo, v["doc_id"], v["i"], v["titulo"], em, v["id_documento"] or None)
                                   for v in ap["versoes"]])
        cur.executemany(_INS_VER, [(processo, v["doc_id"], v["sha256"], ORIGEM, em, aid, v["id_documento"] or None,
                                    v["titulo"] or None) for v in ap["versoes"]])
        from compliance_agent.aplicacao.estagios import binario_onde as BO
        for v in ap["versoes"]:                    # índice de onde está o binário (captura_006)
            fp = (outdir / v["arquivo"]).resolve()
            BO.registrar(con, v["sha256"], ctx.no, fp, "e3", fp.stat().st_size if fp.is_file() else None)
    novas = con.execute("SELECT count(*) FROM versoes WHERE aquisicao_id = %s", (aid,)).fetchone()[0]
    return {"processo": processo, "aquisicao_id": aid, "outdir": str(outdir),
            "versoes": [[v["doc_id"], v["sha256"], v["arquivo"]] for v in ap["versoes"]],
            "versoes_desta_aquisicao": novas, "omitidos": len(ap["omitidos"]), "restritos": len(ap["restritos"]),
            "sem_dono": len(ap["sem_dono"]), "marcador": ap["marcador"], "n_arvore": ap["n_arvore"],
            "lente": lente, "versao": VERSAO}


def conferir(con, efeito: dict) -> dict:
    """Recontagem independente: aquisição, versões dela, sha256 recalculado de cada arquivo e faltas = 0."""
    aid, proc, outdir = efeito.get("aquisicao_id"), efeito.get("processo"), Path(str(efeito.get("outdir") or ""))
    r = con.execute("SELECT detalhe FROM aquisicao WHERE id = %s AND fonte = %s", (aid, FONTE)).fetchone()
    if r is None:
        return {"ok": False, "motivo": "aquisição desta posse não está no PG"}
    # a versão declarada pode ser de uma aquisição anterior (retomada pelo id: mesmo arquivo, mesmo sha) — vale a do
    # processo, não só a desta aquisição
    no_pg = {(k, s) for k, s in con.execute("SELECT doc_id, sha256 FROM versoes WHERE processo = %s", (proc,))}
    declaradas = {(k, s) for k, s, _ in efeito.get("versoes") or []}
    divergentes = [k for k, s, arq in efeito.get("versoes") or []
                   if not (outdir / arq).is_file() or sha256_arquivo(outdir / arq) != s]
    man = _ler_json(outdir / "manifest.json")
    entradas = [e for e in (man.get("docs") or []) if isinstance(e, dict)]
    nomes = nomes_vigentes(con, proc)
    ids = [pelo_nome_vigente(k, e.get("id_documento"), nomes) for k, e in zip(
        DI.ids_documentos([{"titulo": e.get("titulo", ""), "i": e.get("i")} for e in entradas]), entradas)]
    tem = com_binario(con, proc)
    restr = restritos_da_arvore(con, proc)
    ident = A.identidade_capturada(con, proc)
    if outdir.name.endswith(SUFIXO_PUBLICA):    # 12/12: a identidade da pública só se compara com versão DELA
        ident = so_da_publica(ident)
    ret = set(A.retificados(ids, entradas, ident))                               # versão de outra identidade
    # 26/12/2026: a pesquisa pública lista o processo ANEXADO e o documento sem link; a árvore da via logada não os tem, e 9 de 9
    # complementos olhados foram reprovados por eles sem nada a baixar. O que falta da árvore vigente é contado logo abaixo.
    falta = [k for k, e in zip(ids, entradas) if (k not in tem or k in ret) and not e.get("restrito")
             and str(e.get("id_documento") or "") not in restr]
    # a árvore VIGENTE do E2 também conta (revisão de falhas caladas S2): um manifesto que lista menos que a árvore
    # (captura parcial, só o baixado) não esconde o que nunca veio
    vig = con.execute("SELECT docs FROM arvore_leitura WHERE processo = %s ORDER BY id DESC LIMIT 1",
                      (proc,)).fetchone()
    if vig:
        no_man = set(ids)
        vd = [d for d in vig[0] if d["doc_id"] not in no_man and not d.get("restrito")]
        rv = set(A.retificados([d["doc_id"] for d in vd], vd, A.identidade_capturada(con, proc)))
        falta += [d["doc_id"] for d in vd if d["doc_id"] not in tem or d["doc_id"] in rv]
    novas = con.execute("SELECT count(*) FROM versoes WHERE processo = %s AND aquisicao_id = %s",
                        (proc, aid)).fetchone()[0]
    irrec = irrecuperaveis(con, proc, set(falta))
    falta = [k for k in falta if k not in irrec]
    c = {"versoes_no_pg": declaradas <= no_pg, "sha256_recalculado": not divergentes, "faltas_recontadas": len(falta),
         "arvore_nao_vazia": bool(ids), "divergentes": divergentes[:20], "novas_nesta_posse": int(novas),
         "irrecuperaveis": len(irrec)}
    c["ok"] = c["versoes_no_pg"] and c["sha256_recalculado"] and not falta and c["arvore_nao_vazia"]
    c["continua"] = continua(c)
    return c


TENTATIVAS_IRRECUPERAVEL = 3


def irrecuperaveis(con, processo: str, faltando: set[str]) -> set[str]:
    """Documento que faltou em TENTATIVAS_IRRECUPERAVEL aquisições do processo (qualquer via: logada ou pública) em que
    foi TENTADO de verdade (motivo que não seja «não tentado…»). 14/12/2026: 61 capturas em `falhou_efeito` para sempre
    por anexo sem texto extraível (zip/rar/vídeo), placeholder sem link de download e OCR vazio — um mesmo documento
    omitido em 8 capturas numa madrugada. Ele continua DECLARADO omitido, com o motivo, na aquisição (o E8 e a perícia
    leem); só deixa de reprovar a conferência. Janela esgotada nunca conta (não foi tentado)."""
    return set(motivos_irrecuperaveis(con, processo, faltando))


# 24/12/2026, lido ao vivo: o SEI responde «Documento não contém anexo.» (27 caracteres, nenhum link) quando o órgão
# registrou o documento e nunca subiu o arquivo — 538 documentos, quase todos ordens bancárias. É resposta, não falha.
SEM_ANEXO = "o órgão registrou o documento no SEI sem subir o arquivo («Documento não contém anexo»)"
_SQL_SEM_ANEXO = "(o->>'motivo' LIKE '%%não contém anexo%%' OR o->>'motivo' LIKE '%%(27 car. no frame, 0 links)%%')"


# 30/12/2026: PDF que o SEI entrega sem o fim e do qual nenhuma folha se salva (`pacote._sem_o_fim`). Cada captura o traz igual,
# sem versão nova e sem omitido: sem contar as capturas feitas DEPOIS da leitura que o deu por cortado, ela reprovava para sempre.
CORTADO = "o SEI entrega o arquivo cortado, sem o fim, e nenhuma folha se salva"
_SQL_CORTADOS = """
SELECT t.doc_id, count(DISTINCT a.id) FROM (
  SELECT DISTINCT ON (doc_id) doc_id, criada_em, parametros->>'invalido' AS invalido FROM {e}transformacao
  WHERE processo = %s AND doc_id = ANY(%s) AND tipo = 'texto_nativo' ORDER BY doc_id, criada_em DESC, id DESC) t
JOIN {e}aquisicao a ON a.fonte = %s AND a.detalhe->>'processo' = %s AND a.concluida_em > t.criada_em
WHERE t.invalido LIKE 'PDF cortado%%' GROUP BY 1"""


def motivos_irrecuperaveis(con, processo: str, faltando: set[str], esquema: str | None = None) -> dict[str, str]:
    """{doc_id: motivo} do que não há como obter: o SEI disse que não tem arquivo, ou faltou nas 3 tentativas de verdade."""
    if not faltando:
        return {}
    cortados = {k: f"{CORTADO} ({n} capturas depois da leitura)" for k, n in con.execute(
        _SQL_CORTADOS.format(e=f"{esquema}." if esquema else ""), (processo, sorted(faltando), FONTE, processo)).fetchall()
        if n >= TENTATIVAS_IRRECUPERAVEL}
    linhas = con.execute(
        "SELECT o->>'doc_id', count(DISTINCT a.id), bool_or(" + _SQL_SEM_ANEXO + "), "
        "(array_agg(o->>'motivo' ORDER BY a.id DESC))[1] FROM " + (f"{esquema}." if esquema else "") + "aquisicao a, "
        "jsonb_array_elements(coalesce(a.detalhe->'omitidos', '[]'::jsonb)) o "
        "WHERE a.fonte = %s AND a.detalhe->>'processo' = %s AND o->>'doc_id' = ANY(%s) "
        "AND coalesce(o->>'motivo', '') NOT LIKE 'não tentado%%' GROUP BY 1",
        (FONTE, processo, sorted(faltando))).fetchall()
    return cortados | {k: SEM_ANEXO if vazio else f"não obtido em {n} tentativas: {str(m)[:160]}"
            for k, n, vazio, m in linhas if vazio or n >= TENTATIVAS_IRRECUPERAVEL}


def continua(c: dict) -> bool:
    """Incompleto MAS com progresso nesta posse e sem defeito (sha, PG, árvore): a captura é por janela (lotes de 40,
    30 min) e o processo grande leva várias voltas — o motor reabre sem gastar tentativa (26/11/2026). Sem nada novo
    nesta posse é falha de verdade: volta com backoff e esgota, como sempre."""
    return (not c.get("ok") and c.get("faltas_recontadas", 0) > 0 and c.get("novas_nesta_posse", 0) > 0
            and bool(c.get("versoes_no_pg")) and bool(c.get("sha256_recalculado")) and bool(c.get("arvore_nao_vazia")))


def afastar_invalidos(con, processo: str, outdir: Path) -> list[str]:
    """O binário que o E4 declarou inválido (WAF/menu) sai do caminho da RETOMADA PELO ID (`NNN.pdf` do mesmo dono ou
    `_retomada/<id>.pdf`) para `_invalidos/` — preservado, nunca apagado; senão a captura seguinte o "retomaria" e o
    documento nunca seria baixado de novo (revisão 1.8). Só move arquivo cujo sha256 RECALCULADO = o inválido."""
    inval = A.versoes_invalidas(con, processo)
    if not inval or not outdir.is_dir():
        return []
    shas = {sh for _, sh, _ in inval}
    donos = _ler_json(outdir / DONOS)
    alvo_ids = {i for _, _, i in inval if i}
    cands = [outdir / n for n, idd in donos.items() if idd in alvo_ids]
    cands += [outdir / "_retomada" / f"{i}.pdf" for i in alvo_ids]
    movidos = []
    for fp in cands:
        if fp.is_file() and sha256_arquivo(fp) in shas:
            dest = outdir / "_invalidos" / f"{fp.stem}.{sha256_arquivo(fp)[:12]}{fp.suffix}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            fp.replace(dest)
            movidos.append(fp.name)
            donos.pop(fp.name, None)            # o dono era do arquivo que saiu: a retomada não o procura mais
    if movidos:
        tmp = outdir / DONOS.with_suffix(".tmp")
        tmp.write_text(json.dumps(donos, ensure_ascii=False), encoding="utf-8")
        tmp.replace(outdir / DONOS)
    return movidos


NO_DO_ESPELHO = "vm2"                                    # onde a captura tem de morar (§3.5: o original fica na VM-2)


def espelhar(outdir: Path, no: str | None) -> dict | None:
    """Captura feita FORA da VM-2 (it-campo) é espelhada nela e conferida do outro lado — o E4 roda na VM-2 e lê dali
    (26/11/2026: o E3 do it-campo gravava só no disco dele e todo job de texto falhava em < 1 s, «manifest.json
    ausente»). Destino em JFN_E3_ESPELHO ("host:caminho/da/sei_cache"). Na VM-2, ou sem destino, nada a fazer (None).
    Não conferiu (rsync falhou, md5 do manifesto diferente ou arquivo daqui ausente lá) ⇒ RuntimeError: não conta."""
    destino = os.environ.get("JFN_E3_ESPELHO")
    if not destino or no == NO_DO_ESPELHO:
        return None
    # 15/12/2026 (dono: «faz a captura do it-campo sem espelho na vm2»): o espelho enchia a VM-2 (90%, onde mora o PG).
    # Interruptor `e3_espelhar` = 0 no nó ⇒ a captura fica só aqui; quem precisar traz da ORIGEM (texto.trazer_captura,
    # pelo `aquisicao.no`) e o `binario_onde` registra onde está. Nada é apagado: a VM-2 só deixa de receber cópia.
    if os.environ.get("JFN_E3_ESPELHAR", "1") == "0":
        return None
    host, _, base = destino.partition(":")
    alvo = f"{base.rstrip('/')}/{outdir.name}"
    r = subprocess.run(["rsync", "-a", "--checksum", "--timeout=120", f"{outdir}/", f"{host}:{alvo}/"],
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError(f"espelho da captura em {host} falhou (rsync rc={r.returncode}): {r.stderr[-300:]}")
    md5 = hashlib.md5((outdir / "manifest.json").read_bytes()).hexdigest()
    nomes = sorted(p.name for p in outdir.iterdir())
    n = len(nomes)
    # lá conta quantos arquivos DAQUI existem (29/11: a pasta da VM-2 guarda capturas anteriores — 27 lá × 4 aqui com
    # md5 igual reprovava captura certa); o conteúdo já veio conferido pelo rsync --checksum
    v = subprocess.run(["ssh", "-o", "BatchMode=yes", host,
                        f"cd {alvo} && md5sum manifest.json | cut -d' ' -f1 && "
                        "while IFS= read -r f; do [ -e \"$f\" ] && echo; done | wc -l"],
                       input="\n".join(nomes) + "\n", capture_output=True, text=True, timeout=120)
    lado = (v.stdout or "").split()
    if v.returncode != 0 or lado[:2] != [md5, str(n)]:
        raise RuntimeError(f"espelho da captura em {host} não conferiu: local md5={md5} n={n}, "
                           f"lá {lado[:2]} (rc={v.returncode})")
    return {"ok": True, "destino": f"{host}:{alvo}", "manifest_md5": md5, "arquivos": n}


def capturar(con, nav, processo: str, ctx: Contexto, raiz: Path, lente: list[str]) -> dict:
    inicio, t0 = time.strftime("%Y-%m-%d %H:%M:%S%z"), time.time()
    ja = com_binario(con, processo)
    vig = con.execute("SELECT docs FROM arvore_leitura WHERE processo = %s ORDER BY id DESC LIMIT 1",
                      (processo,)).fetchone()
    if vig:                                     # retificado não "já tinha": se não vier agora, é omitido
        ja -= set(A.retificados([d["doc_id"] for d in vig[0]], vig[0], A.identidade_capturada(con, processo)))
    afastar_invalidos(con, processo, Path(raiz) / f"integra_{PI.pasta(processo)}")
    outdir = nav.capturar(processo, guardados_do_pg(con, processo), raiz)
    nomes = nomes_vigentes(con, processo)
    antigos = {k: pelo_nome_vigente(k, i, nomes) for k, v in A.identidade_capturada(con, processo).items() for i, _t in v}
    donos = {s: ks | {antigos.get(k, k) for k in ks} for s, ks in donos_por_sha(con, processo).items()}
    ap = apurar(outdir, ja, restritos_da_arvore(con, processo), donos, t0, nomes)
    # 28/12/2026: documento da árvore vigente que esta via nem lista sumia sem registro e a captura reprovava para sempre
    vistos = {x["doc_id"] for x in ap["versoes"] + ap["omitidos"]} | set(ap["restritos"]) | set(ap["listados"]) | ja
    ap["omitidos"] += [{"doc_id": d["doc_id"], "titulo": d.get("titulo", ""), "motivo": "está na árvore vigente e a árvore lida "
                        "nesta captura não o traz"} for d in (vig[0] if vig else [])
                       if d["doc_id"] not in vistos and not d.get("restrito")]
    esp = espelhar(outdir, ctx.no)              # antes de gravar: versão no PG só com o arquivo onde o E4 lê
    ef = gravar(con, processo, ap, ctx, outdir, inicio, lente)
    if esp:
        ef["espelho"] = esp
    return ef


SUFIXO_PUBLICA = "__publica"


def so_da_publica(ident: dict[str, set[tuple[str, str]]]) -> dict[str, set[tuple[str, str]]]:
    """Das identidades capturadas, só as da via pública (`p<nº>`). A pública e a logada nomeiam o MESMO documento de
    jeitos diferentes: comparar uma com a outra dava «retificado» em tudo, e a conferência do complemento só fechava
    com o processo inteiro rebaixado."""
    return {k: {(i, t) for i, t in v if str(i).startswith("p")} for k, v in ident.items()}


def guardados_pela_publica(con, processo: str, ids: list[str], docs: list[dict], tem: set[str]) -> dict:
    """Os guardados do PG com a identidade que a PÚBLICA dá ao que já tem versão. 12/12/2026 MEDIDO: a pública
    identifica o documento por `p<nº>` e escreve o título de outro jeito; a logada, pelo id interno. O plano de delta
    lia todo documento já capturado como «retificado» e o complemento rebaixava o processo inteiro — 25.428 das 30.792
    versões da via pública (15,3 de 24,0 GB, 30/11 a 12/12) já existiam pela logada, todas com id diferente. Só o que
    FALTA é baixado. Segue com a identidade do PG (e a pública o baixa, como antes) o que a árvore vigente da logada
    dá por retificado e o que a própria pública já capturou com outra identidade."""
    g = guardados_do_pg(con, processo)
    ident = A.identidade_capturada(con, processo)
    vig = con.execute("SELECT docs FROM arvore_leitura WHERE processo = %s ORDER BY id DESC LIMIT 1",
                      (processo,)).fetchone()
    ret = set(A.retificados(ids, docs, so_da_publica(ident)))
    if vig:
        ret |= set(A.retificados([d["doc_id"] for d in vig[0]], vig[0], ident))
    viva = dict(zip(ids, docs))
    g["docs"] = [[k, viva[k].get("t", t), c, A.id_documento(viva[k])] if k in tem and k in viva and k not in ret
                 else [k, t, c, idd] for k, t, c, idd in g["docs"]]
    return g


def _guardar_anteriores(antiga: Path, nova: Path) -> list[tuple[str, str, int]]:
    """Os binários da captura pública anterior passam para `nova/_anteriores/<sha>.<ext>`. 23/12/2026: a pasta nova só
    traz o que FALTAVA, e a antiga era apagada com PDF que ninguém tinha lido (27 de 140001/096519/2024 sem cópia
    nenhuma; 40 mil documentos não lidos moram nessas pastas)."""
    if not antiga.is_dir():
        return []
    from compliance_agent.aplicacao.estagios.binario_onde import sha256_arquivo
    fora, guardados = nova / "_anteriores", []
    for f in sorted(antiga.rglob("*")):
        if not f.is_file() or f.suffix.lower() in (".json", ".log", ".txt"):
            continue
        sha = sha256_arquivo(f)
        fora.mkdir(exist_ok=True)
        tam = f.stat().st_size
        f.replace(fora / f"{sha}{f.suffix.lower()}")
        guardados.append((sha, f"{sha}{f.suffix.lower()}", tam))
    return guardados


def complemento_publico(con, processo: str, ctx: Contexto, raiz: Path, lente: list[str], aid_logada: str | None,
                        nav_pub=None) -> dict | None:
    """Dono 29/11/2026: «completo = esgotadas TODAS as nossas vias»; «dá seu jeito de capturar». A via logada (unidade
    itkava) perde documento que a pesquisa PÚBLICA serve: medido em SEI-150001/004088/2025 — 81 capturados × 174 na
    pública, 50 que já existiam na captura, todos com link na pública. Depois da logada, a árvore pública é lida e o que
    tem link/CRC e ainda não tem versão é baixado por ela, numa AQUISIÇÃO PRÓPRIA (pasta `integra_<p>__publica`, id
    `chave|publica`: a da logada não é sobrescrita nem no espelho). O omitido da logada que a pública não recupera segue
    declarado omitido (a porta do E8 lê a última aquisição). None = nada a complementar."""
    nav_pub = nav_pub or A.obter_navegador_publico(A.pares_crc(con, processo))
    try:
        lido = A.ler_arvore(nav_pub, processo)
    except (RuntimeError, OSError, ValueError) as e:      # a pública fora não desfaz a captura logada
        return {"ok": None, "motivo": f"pesquisa pública indisponível ({type(e).__name__}: {str(e)[:120]})"}
    from compliance_agent.sei.pesquisa_publica import VIA_CONFERENCIA
    if lido["via"] == VIA_CONFERENCIA:                    # a pública não tem o processo: a lista dos pares não é árvore
        return None
    docs = lido["docs"]
    ids = DI.ids_documentos([{"titulo": d.get("t", ""), "i": i} for i, d in enumerate(docs)])
    tem = com_binario(con, processo)
    faltam = [k for k, d in zip(ids, docs) if k not in tem and (d.get("u") or d.get("crc"))]
    if not faltam:
        return None
    inicio = time.strftime("%Y-%m-%d %H:%M:%S%z")
    tmp = Path(raiz) / "_complemento_publico"
    saida = nav_pub.capturar(processo, guardados_pela_publica(con, processo, ids, docs, tem), tmp)
    destino = Path(raiz) / f"integra_{PI.pasta(processo)}{SUFIXO_PUBLICA}"
    anteriores = _guardar_anteriores(destino, Path(saida))
    if destino.exists():
        shutil.rmtree(destino)
    Path(saida).rename(destino)
    if anteriores:
        from compliance_agent.aplicacao.estagios import binario_onde as BO
        for sha, nome, tam in anteriores:
            BO.registrar(con, sha, BO.no_atual(), (destino / "_anteriores" / nome).resolve(), "e3", tam)
    ap = apurar(destino, tem, {str(d["id_documento"]) for d in docs if d.get("restrito") and d.get("id_documento")})
    if aid_logada:                                      # omitido da logada que a pública não trouxe continua faltando
        r = con.execute("SELECT detalhe->'omitidos' FROM aquisicao WHERE id = %s", (aid_logada,)).fetchone()
        novos = {v["doc_id"] for v in ap["versoes"]} | tem
        ja_omit = {o["doc_id"] for o in ap["omitidos"]}
        ap["omitidos"] += [o for o in ((r[0] if r else None) or []) if isinstance(o, dict)
                           and o.get("doc_id") not in novos and o.get("doc_id") not in ja_omit]
    esp = espelhar(destino, ctx.no)
    ef = gravar(con, processo, ap, dataclasses.replace(ctx, chave=f"{ctx.chave}|publica"), destino, inicio, lente)
    ef["faltavam_na_logada"] = len(faltam)
    if esp:
        ef["espelho"] = esp
    return ef


def _reler_arvore(processo: str, erro: A.FicouRestrito) -> NoReturn:
    """O processo ficou restrito depois da árvore: reabre o E2, que desvia para a pesquisa pública, e espera por ele.
    24/12/2026: 6 capturas gastaram as 5 tentativas na mesma resposta; 4 dos 6 processos estavam públicos."""
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo.triagem_quarentena import _reabrir_arvore
    cf = fila.conectar()
    try:
        estado, motivo, recente = cf.execute(
            "SELECT estado, erro_resumo, concluido_em > now() - interval '2 hours' FROM jobs WHERE chave = %s",
            (f"arvore:{processo}",)).fetchone() or (None, None, None)
        if estado == "quarentena" and MARCA_FORA_DE_ALCANCE in (motivo or ""):
            raise fila.Adiado(f"{processo}: ficou restrito e a pesquisa pública não o entrega (árvore fora de alcance)",
                              datetime.now(timezone.utc) + timedelta(days=7))
        if estado == "quarentena" or (estado == "feito" and recente):    # relida agora e nada mudou: falha de verdade
            raise erro
        _reabrir_arvore(cf, processo, "ficou_restrito")
    finally:
        cf.close()
    raise fila.Adiado(f"{processo}: ficou restrito depois da árvore — árvore reaberta pela pesquisa pública",
                      datetime.now(timezone.utc) + timedelta(hours=1))


def _handler(payload: dict, ctx: Contexto) -> Resultado:
    processo = A.processo_do(payload, ctx)
    raiz = Path(payload.get("raiz") or RAIZ_PADRAO)
    con = A.conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        from compliance_agent.sei.pesquisa_publica import VIA, VIA_CONFERENCIA
        # O3.8: processo lido pela pesquisa pública é capturado pela mesma via (HTTP), no mesmo contrato
        publica = A.via_vigente(con, processo) in (VIA, VIA_CONFERENCIA)
        nav = (A.obter_navegador_publico(A.pares_crc(con, processo)) if publica
               else A.obter_navegador())
        try:
            ef = capturar(con, nav, processo, ctx, raiz, A._lente(payload))
        except A.FicouRestrito as e:
            _reler_arvore(processo, e)
        except TimeoutError as e:
            if "fila de login" not in str(e):
                raise
            from compliance_agent.fluxo import fila       # espera pela vez é espera conhecida: não gasta tentativa
            raise fila.Adiado(f"{processo}: {e}") from e
        comp = None
        if not publica and os.environ.get("JFN_E3_COMPLEMENTO_PUBLICO", "1") != "0":
            comp = complemento_publico(con, processo, ctx, raiz, A._lente(payload), ef.get("aquisicao_id"))
            if comp is not None:
                ef["complemento_publico"] = comp
        from compliance_agent.aplicacao.estagios import texto as T
        ef["deve_texto"] = T.deve_texto(con, processo)     # retomada de captura que caiu antes do aviso: nada mudou, mas falta ler
    finally:
        con.close()
    ev = [{"fonte": "capturar", "tipo": "versao_nova", "chave": processo,
           "detalhe": {"aquisicao_id": x["aquisicao_id"], "n": len(x["versoes"])}}
          for x in (ef, comp) if x and x.get("aquisicao_id") and (x.get("versoes") or x.get("deve_texto"))]
    return Resultado(efeito=ef, eventos=ev)


def _efeito(payload: dict, ctx: Contexto, resultado: Resultado) -> bool:
    con = A.conectar(payload.get("dsn"), payload.get("esquema"))
    try:
        c = conferir(con, resultado.efeito)
        comp = resultado.efeito.get("complemento_publico") or {}
        if comp.get("aquisicao_id"):                      # a aquisição da pública confere pelo mesmo contrato
            comp["conferencia"] = conferir(con, comp)
            c = {**c, "ok": bool(c["ok"]) and bool(comp["conferencia"]["ok"]), "complemento_publico": comp["conferencia"]}
    finally:
        con.close()
    resultado.efeito["conferencia"] = c
    return bool(c["ok"])


ESTAGIO = Estagio(handler=_handler, efeito=_efeito, recursos=["navegador"], prioridade=45, volta={"nos": ["vm2"]})


def pendentes(con, limite: int = 50) -> dict:
    """Processos cuja leitura VIGENTE do E2 tem documento (não restrito) sem versão — o que o E3 ainda deve. Só lê."""
    linhas = con.execute(
        "WITH vig AS (SELECT DISTINCT ON (processo) processo, docs FROM arvore_leitura ORDER BY processo, id DESC) "
        "SELECT vig.processo, count(*) FROM vig, jsonb_array_elements(vig.docs) d WHERE NOT "
        "COALESCE((d->>'restrito')::boolean, false) AND NOT EXISTS (SELECT 1 FROM versoes v WHERE v.processo = "
        "vig.processo AND v.doc_id = d->>'doc_id') GROUP BY 1 ORDER BY 2 DESC").fetchall()
    return {"processos": len(linhas), "documentos": sum(n for _, n in linhas),
            "topo": [{"processo": p, "faltam": n} for p, n in linhas[:limite]]}


# ── CLI: teste real mínimo (E2 + E3 de um processo, fora do motor, com posse sintética) ─────────────────────────────
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="E3 capturar (O3.3) — teste real de um processo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("um")
    u.add_argument("--processo", required=True)
    u.add_argument("--raiz", default=str(RAIZ_PADRAO))
    u.add_argument("--esquema")
    u.add_argument("--no", default="manual")
    pe = sub.add_parser("pendentes")
    pe.add_argument("--esquema")
    pe.add_argument("--limite", type=int, default=50)
    a = ap.parse_args(argv)
    if a.cmd == "pendentes":
        con = A.conectar(esquema=a.esquema)
        try:
            print(json.dumps(pendentes(con, a.limite), ensure_ascii=False))
        finally:
            con.close()
        return 0
    proc = PI.chave_processo(a.processo)
    if not proc:
        raise ErroPermanente(f"processo inválido: {a.processo!r}")
    ficha = int(time.time())
    t0 = time.monotonic()
    e2 = A._handler({"processo": proc, "esquema": a.esquema}, Contexto(a.no, "arvore", f"arvore:{proc}", ficha, 1))
    ok2 = A._efeito({"esquema": a.esquema}, Contexto(a.no, "arvore", f"arvore:{proc}", ficha, 1), e2)
    t2 = time.monotonic() - t0
    out = {"processo": proc, "e2": {k: e2.efeito.get(k) for k in ("estado", "n_docs", "faltantes", "restritos",
                                                                    "paginas", "via", "tree_hash")},
           "e2_efeito": ok2, "e2_s": round(t2, 1)}
    if e2.efeito.get("estado") == A.DOC_NOVO:
        ctx3 = Contexto(a.no, "capturar", f"capturar:{proc}", ficha, 1)
        e3 = _handler({"processo": proc, "raiz": a.raiz, "esquema": a.esquema}, ctx3)
        ok3 = _efeito({"esquema": a.esquema}, ctx3, e3)
        out.update({"e3": {k: e3.efeito.get(k) for k in ("omitidos", "restritos", "sem_dono", "marcador", "n_arvore",
                                                         "versoes_desta_aquisicao")},
                    "e3_conferencia": e3.efeito.get("conferencia"), "e3_efeito": ok3,
                    "e3_s": round(time.monotonic() - t0 - t2, 1)})
    out["total_s"] = round(time.monotonic() - t0, 1)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
