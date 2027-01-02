# -*- coding: utf-8 -*-
"""Leitura comum da família PAGAMENTO, ATESTO, RETENÇÕES E PARCERIAS (MROSC) — docs/PADROES-DE-IRREGULARIDADE.md.

Uma porta só para: percorrer o acervo SEI pelos MANIFESTOS (só documento declarado conta — pasta pode ter órfão de
outra captura), escolher documentos pelo TÍTULO (barato: não abre o .txt), ler o texto sem a etiqueta da casa
(`sei.acervo_texto.ler`) e somar o pago por OB do SIAFE com o filtro canônico `cruzamentos_intel._ob_paga`.

Processo com árvore > 1.000 documentos: o índice do arquivo estava errado até o commit 80770d09 (1000.pdf virava o
documento 100). Para esses o texto vem de `data/sei_cache/integra_<tag>`, casado pelo nº SEI, quando existe; a contagem fica em
`cobertura["arvore_maior_que_1000"]`.

O pago por processo é PISO: a soma por processo está sendo refeita (frente 2bfd — OB por NL dos autos); aqui só a OB
cujo campo `processo` é o próprio SEI entra.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from compliance_agent.dominio.data_assinatura import possivel as _assinatura_possivel
from compliance_agent.padroes._comum import RAIZ, con_ro, credor_publico, mascarar_cpf, ordenar, travar_ocr_ia  # noqa: F401  (C.mascarar_cpf nos detectores)
from compliance_agent.padroes._comum import trecho as _trecho
from compliance_agent.rotina_base import gravar_json
from compliance_agent.sei.manifesto_norm import tipo_canonico

ACERVO = RAIZ / "data" / "sei_arquivo"
CACHE = RAIZ / "data" / "sei_cache"

_RE_TAG = re.compile(r"(\d{6})_(\d{6})_(\d{4})")
MOEDA = r"(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}"      # com ou sem ponto de milhar


def processo(tag: str) -> str:
    m = _RE_TAG.fullmatch(tag)
    return f"SEI-{m[1]}/{m[2]}/{m[3]}" if m else tag


def tag_de(proc: str) -> str:
    return re.sub(r"^SEI-", "", proc).replace("/", "_")


def norm(s: str) -> str:
    """Minúsculas sem acento e com espaço único — para casar texto e nomes."""
    s = unicodedata.normalize("NFKD", (s or "").casefold())
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def num(s: str) -> float:
    return float(s.replace("R$", "").strip().replace(".", "").replace(",", "."))


def fmt(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(s: str | None) -> date | None:
    """'DD/MM/AAAA' (o SIAFE guarda TEXTO, não ISO) → date; inválida → None."""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s or "")
    if not m:
        return None
    try:
        return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        return None


MES = r"(janeiro|fevereiro|mar[cç]o|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)"
_MESES = {m: i for i, m in enumerate(
    "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split(), 1)}
_RE_DATA_LOCAL = re.compile(r"Rio de Janeiro\s*,\s*(\d{1,2})\s+de\s+" + MES + r"\s+de\s+(\d{4})", re.I)
_RE_ASS = re.compile(r"assinado eletronicamente por .{3,160}?,\s*em\s+(\d{2}/\d{2}/\d{4})", re.I | re.S)


def mes_num(s: str) -> int | None:
    """'março' → 3."""
    return _MESES.get(norm(s).replace("ç", "c"))


def data_ymd(a, m, d) -> date | None:
    try:
        return date(int(a), int(m), int(d))
    except (ValueError, TypeError):
        return None


def data_do_atesto(texto: str) -> date | None:
    """Data de um ato assinado no SEI: a última assinatura eletrônica (a comissão só completa o atesto quando o último
    assina); sem ela, a data do fecho 'Rio de Janeiro, dd de mês de aaaa'. Data impossível (OCR) não conta."""
    t = re.sub(r"\s+", " ", texto or "")
    ds = [d for d in (data_br(x) for x in _RE_ASS.findall(t)) if _assinatura_possivel(d)]
    if ds:
        return max(ds)
    ds = [d for d in (data_ymd(m[3], mes_num(m[2]), m[1]) for m in _RE_DATA_LOCAL.finditer(t))
          if _assinatura_possivel(d)]
    return max(ds) if ds else None


_RE_NUM_TITULO = re.compile(r"\((\d{6,})\)\s*$")


def _num_titulo(d: dict) -> str | None:
    m = _RE_NUM_TITULO.search(str(d.get("titulo") or ""))
    return m[1] if m else None


@lru_cache(maxsize=8)
def _textos_do_cache(tag: str) -> dict[str, tuple[dict, Path]]:
    """{nº SEI: (doc, texto)} da captura anterior (`sei_cache`). Pelo NÚMERO: a posição muda de uma captura para a outra, e
    casar por ela dava a 4.562 documentos de 5 processos o texto de outro (210108/000169/2023, medido em 01/01/2027)."""
    integra = CACHE / f"integra_{tag}"
    try:
        m = json.loads((integra / "manifest.json").read_text(encoding="utf-8"))
        nomes = set(os.listdir(integra))
    except (OSError, ValueError):
        return {}
    out = {}
    for d in (m.get("docs") or [] if isinstance(m, dict) else m):
        if not isinstance(d, dict) or not (num := _num_titulo(d)) or not (stem := Path(str(d.get("arquivo") or "")).stem):
            continue
        nome = next((stem + x for x in (".ocr.txt", ".txt", ".ocr_gpu.txt") if stem + x in nomes), None)
        if nome:
            out.setdefault(num, (d, integra / nome))
    return out


def manifesto(pasta: Path) -> dict | None:
    """O manifesto do processo; o que só a captura anterior tem entra no fim (índice 100000+): recaptura pela metade não
    esconde documento já lido (150016/013211/2026: 481 de 808)."""
    try:
        m = json.loads((pasta / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict):
        return None
    lista = [d for d in m.get("docs") or [] if isinstance(d, dict)]
    cache = _textos_do_cache(pasta.name)
    for d in lista:
        if not d.get("texto") and (c := cache.get(_num_titulo(d) or "")):
            d["texto"] = str(c[1])
    ja = {_num_titulo(d) for d in lista}
    m["docs"] = lista + [{"i": 100000 + int(d.get("i") or 0), "titulo": d["titulo"], "tipo": tipo_canonico(None, d["titulo"]), "texto": str(p)}
                         for num, (d, p) in cache.items() if num not in ja]
    return m


def pastas(so: list[str] | None = None) -> list[Path]:
    """Pastas do acervo (todas, ou só as tags pedidas — lista vazia é universo vazio, não o acervo inteiro)."""
    if so is not None:
        return [ACERVO / tag_de(t) for t in so if (ACERVO / tag_de(t)).is_dir()]
    return sorted(p for p in ACERVO.iterdir() if p.is_dir() and _RE_TAG.fullmatch(p.name))


def docs(man: dict) -> list[dict]:
    return [d for d in (man.get("docs") or []) if isinstance(d, dict) and d.get("texto")]


def ler(pasta: Path, man: dict, d: dict, teto: int | None = None) -> str:
    """Texto do documento sem a etiqueta da casa; árvore > 1.000 → íntegra do sei_cache, pelo nº SEI."""
    from compliance_agent.sei import acervo_texto as A
    if int(man.get("total_arvore") or 0) > 1000 and (c := _textos_do_cache(pasta.name).get(_num_titulo(d) or "")):
        t = c[1].read_text(encoding="utf-8", errors="ignore")
        return t if teto is None else t[:teto]
    return A.ler(pasta, d, teto)


def numero_doc(d: dict) -> str:
    """'doc N (id SEI)' — como o laudo cita."""
    num, i = _num_titulo(d), d.get("i")
    if num and isinstance(i, int) and i >= 100000:      # veio da captura anterior: a posição não diz nada a quem lê
        return f"doc SEI {num}"
    return f"doc {i}" + (f" ({num})" if num else "")


_COLS = ("numero_ob", "ug_emitente", "data_emissao", "nl", "credor", "nome_credor", "valor", "competencia", "processo")


def obs_pagas(con, processos: list[str]) -> dict[str, list[dict]]:
    """OB pagas (filtro canônico `_ob_paga`) por processo SEI, pela régua de `processo_da_ob`: a que veio de outro processo traz `processo_na_ob`, e a
    que ficou apesar de a NL dizer outro traz `processo_na_nl`."""
    from compliance_agent import processo_da_ob as PO
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.ob_processo import grafias_gravadas
    out: dict[str, list[dict]] = {}
    paga = _ob_paga(con)
    de = grafias_gravadas(con, sorted(set(processos)))
    div, pedido = PO.divergencias(con), {PO.PID.chave_processo(p): p for p in processos}

    def juntar(rowid, *r):
        o, d = dict(zip(_COLS, r)), div.get(rowid)
        proc = de.get(o["processo"]) if d is None or d.vale == d.na_ob else pedido.get(d.vale)
        if proc is None:
            return
        if d:
            o["processo_na_nl" if d.vale == d.na_ob else "processo_na_ob"] = PO.PID.legivel(d.na_nl if d.vale == d.na_ob else d.na_ob)
        out.setdefault(proc, []).append(o)

    processos = sorted(de)
    if len(processos) > 200:   # sem índice em `processo`: uma varredura só, filtrada em Python
        for r in con.execute(f"SELECT rowid, {', '.join(_COLS)} FROM ob_orcamentaria_siafe WHERE {paga}"):
            juntar(*r)
        return out
    for i in range(0, len(processos), 500):
        lote = processos[i:i + 500]
        q = (f"SELECT rowid, {', '.join(_COLS)} FROM ob_orcamentaria_siafe WHERE {PO.onde(con, 'processo IN (' + ','.join('?' * len(lote)) + ')', lote)} "
             f"AND {paga}")
        for r in con.execute(q, lote):
            juntar(*r)
    return out


def pago(obs: list[dict]) -> float | None:
    """Soma das OB pagas (PISO); sem OB → None (INDISPONÍVEL ≠ 0)."""
    return round(sum(float(o["valor"] or 0) for o in obs), 2) if obs else None


def resultado(id_: str, universo: int, cobertura: dict, achados: list[dict], fonte: str) -> dict:
    ordenar(travar_ocr_ia(achados))
    return {"id": id_, "gerado_em": datetime.now().isoformat(timespec="seconds"), "universo": universo,
            "cobertura": cobertura, "fonte": fonte,
            "funil": {g: sum(1 for a in achados if a.get("grau") == g) for g in ("forte", "medio", "fraco")},
            "achados": achados}


def trecho(texto: str, ini: int, fim: int, folga: int = 90) -> str:
    return _trecho(texto, ini, fim, folga)[:400]


def _uma_pasta(args) -> tuple[list[dict], dict]:
    pasta, titulo_re, func = args
    man = manifesto(pasta)
    if not man:
        return [], {"sem_manifesto": 1}
    sel = [d for d in docs(man) if titulo_re is None or titulo_re.search(str(d.get("titulo") or ""))]
    if not sel:
        return [], {}
    cob = {"processos_com_doc_do_tipo": 1}
    if int(man.get("total_arvore") or 0) > 1000:
        cob["arvore_maior_que_1000"] = 1
    achs, c2 = func(pasta, man, sel)
    for k, v in (c2 or {}).items():
        cob[k] = cob.get(k, 0) + v
    return achs, cob


def varrer_acervo(titulo_re, func, so: list[str] | None = None, limite: int | None = None,
                  workers: int = 2) -> tuple[list[dict], dict, int]:
    """Percorre as pastas; `func(pasta, man, docs_do_tipo) -> (achados, cobertura)` só roda onde há documento
    cujo título casa `titulo_re`. Devolve (achados, cobertura somada, nº de pastas)."""
    ps = pastas(so)
    if limite:
        ps = ps[:limite]
    tarefas = [(p, titulo_re, func) for p in ps]
    if workers > 1 and len(tarefas) > 50:
        from multiprocessing import Pool
        with Pool(workers) as pool:
            res = pool.map(_uma_pasta, tarefas, chunksize=64)
    else:
        res = [_uma_pasta(t) for t in tarefas]
    achados, cob = [], {"pastas": len(ps)}
    for a, c in res:
        achados += a
        for k, v in c.items():
            cob[k] = cob.get(k, 0) + v
    return achados, cob, len(ps)


def obs_por_nl(con, nls: set[str], ugs: set[str]) -> list[dict]:
    """OB pagas pelas NL citadas nos autos, restritas às UG que os próprios autos imprimem (NL é numerada por UG:
    sem a UG, a mesma NL de outro órgão entraria). Usado quando o campo `processo` da OB não traz o SEI."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    if not nls or not ugs:
        return []
    q = (f"SELECT {', '.join(_COLS)} FROM ob_orcamentaria_siafe WHERE nl IN ({','.join('?' * len(nls))}) "
         f"AND ug_emitente IN ({','.join('?' * len(ugs))}) AND {_ob_paga(con)}")
    return [dict(zip(_COLS, r)) for r in con.execute(q, [*sorted(nls), *sorted(ugs)])]


def grep_candidatos(padrao: str, so: list[str] | None = None, limite: int | None = None,
                    nomes: list[str] | None = None) -> dict[str, list[str]]:
    """{tag: [nomes de .txt]} cujo texto casa `padrao` (grep -E, sem caixa) — I/O em ionice, sem abrir 10 mil pastas
    em Python. Quem chama confere o documento contra o manifesto (órfão não conta)."""
    import hashlib
    import subprocess
    import time
    # Varredura inteira custa ~45 min de I/O com a VM carregada: o resultado do acervo todo fica em cache por 12 h
    # (recalibrar uma regra não exige reler 14 GB). `so`/`limite` nunca usam nem gravam o cache.
    chave = hashlib.sha1(f"{padrao}|{sorted(nomes or [])}".encode()).hexdigest()[:16]
    cache = RAIZ / "data" / "padroes" / "_grep_cache" / f"{chave}.json"
    if so is None and not limite and cache.is_file() and time.time() - cache.stat().st_mtime < 12 * 3600:
        return json.loads(cache.read_text(encoding="utf-8"))
    alvo = [str(p / "texto") for p in pastas(so)][: limite or None]
    out: dict[str, list[str]] = {}
    for i in range(0, len(alvo), 400):
        # `nomes`: globs do NOME do .txt (derivado do título SEI: "024_nota_fiscal_….txt") — corta o I/O a quem o
        # detector leria de qualquer jeito.
        inc = [f"--include=*{n}*" for n in (nomes or [])]
        r = subprocess.run(["nice", "-n", "19", "ionice", "-c2", "-n7", "grep", "-RliE", *inc, padrao, *alvo[i:i + 400]],
                           capture_output=True, text=True, check=False)
        for linha in r.stdout.splitlines():
            m = re.search(r"sei_arquivo/([^/]+)/texto/(.+)$", linha)
            if m:
                out.setdefault(m[1], []).append(m[2].split("/")[-1])
    if so is None and not limite:
        gravar_json(cache, out)
    return out


def completar_com_ob(achados: list[dict]) -> None:
    """`valor_pago_ob` (PISO) e `credor` de cada achado pelas OB pagas do seu processo."""
    if not achados:
        return
    con = con_ro()
    try:
        obs = obs_pagas(con, [a["processo"] for a in achados])
    finally:
        con.close()
    for a in achados:
        a["valor_pago_ob"] = pago(obs.get(a["processo"], []))
        a["credor"] = credores(obs.get(a["processo"], []))


def docs_por_arquivo(man: dict) -> dict[str, dict]:
    return {str(d["texto"]).split("/")[-1]: d for d in docs(man)}


# Quem recebe o tributo retido na nota não é o fornecedor. 27/12/2026: Casa Civil × MGS Clean (SEI-150001/014695/2024) saía
# como «Ministério da Fazenda» em 13 dos 369 avisos de atesto, porque a OB da retenção vinha primeiro
_RECOLHE_TRIBUTO = re.compile(r"MINIST[EÉ]RIO DA FAZENDA|RECEITA FEDERAL|SEGURO SOCIAL|^INSS\b|^PREFEITURA|^MUNIC[IÍ]PIO", re.I)


def credor_nome(obs: list[dict]) -> str | None:
    """Nome do credor das OB (o da primeira com nome; quem só recolhe tributo, apenas se não houver outro); pessoa física
    sai omitida (`_comum.credor_publico`)."""
    com_nome = [o for o in obs if o.get("nome_credor")]
    o = next((o for o in com_nome if not _RECOLHE_TRIBUTO.search(o["nome_credor"].strip())), com_nome[0] if com_nome else None)
    return credor_publico(o.get("credor"), o["nome_credor"]) if o else None


def credores(obs: list[dict]) -> str:
    """Todos os credores das OB, distintos, em ordem alfabética (até 200 caracteres); pessoa física omitida."""
    return "; ".join(sorted({credor_publico(o.get("credor"), o["nome_credor"]) for o in obs
                             if o.get("nome_credor")}))[:200]
