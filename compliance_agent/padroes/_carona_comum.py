"""Base comum da família CARONA EM ATA (adesão) E CONTRATAÇÃO DIRETA (docs/PADROES-DE-IRREGULARIDADE.md).

Leitura do acervo SEI (data/sei_arquivo/<tag> e data/sei_cache/integra_<tag>), trecho literal para a prova e OB paga
do SIAFE (`_ob_paga`). Só leitura. Nada aqui decide achado: só entrega texto e número com proveniência.

Custo medido em 18/11/2026 (VM-1, load 27): o acervo tem ~570 mil textos / 7 GB e a leitura a frio sai a ~7
arquivos/s (IOPS do volume, não CPU) — grep no acervo inteiro levaria horas por detector. Por isso a seleção é pelo
ÍNDICE DE TÍTULOS (manifestos, um arquivo por processo) e só os documentos do tipo que o detector precisa são lidos;
a modalidade pela NE (um documento por processo) fica em cache em disco (`data/padroes/_cache_ne_carona.json`).
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from datetime import datetime, timezone
from pathlib import Path

from compliance_agent.padroes._comum import DB, RAIZ, con_ro, credor_publico, documento_publico, ordenar, travar_ocr_ia
from compliance_agent.padroes._comum import trecho as _trecho
from compliance_agent.rotina_base import gravar_json
from compliance_agent.sei.acervo_texto import bruto

ARQUIVO = RAIZ / "data" / "sei_arquivo"
CACHE = RAIZ / "data" / "sei_cache"

_RX_TAG = re.compile(r"(\d{6})_(\d{6})_(\d{4})")


@dataclass
class Doc:
    fonte: str        # "arquivo" | "integra"
    i: str            # índice do documento na árvore daquela fonte
    titulo: str
    texto: str

    @property
    def ref(self) -> str:
        return f"doc {self.i}" if self.fonte == "arquivo" else f"íntegra doc {self.i}"


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canon(tag: str) -> str:
    a, b, c = tag.split("_")
    return f"SEI-{a}/{b}/{c}"


def tag_de(caminho: str | Path) -> str | None:
    m = _RX_TAG.search(str(caminho))
    return "_".join(m.groups()) if m else None


_TIRA_ACENTO = str.maketrans("áàâãäéèêëíìîïóòôõöúùûüçÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ",
                              "aaaaaeeeeiiiiooooouuuucAAAAAEEEEIIIIOOOOOUUUUC")


def sem_acento(s: str) -> str:
    """Tira acento do português (str.translate, em C — o unicodedata por caractere pesava na VM-1)."""
    return (s or "").translate(_TIRA_ACENTO)


def _ler(p: Path) -> str:
    try:
        return bruto(p) if p.name.endswith(".json.txt") else p.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return ""


def _norm_tit(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", sem_acento(t or "").lower())[:60]


@dataclass
class Ref:
    fonte: str
    i: str
    titulo: str
    caminhos: tuple[str, ...]      # arquivo: (texto,); íntegra: (.txt, .ocr.txt) — vale o mais longo


def _docs_do_manifesto(m) -> list[dict]:
    """Manifesto pode ser {"docs": [...]} ou, nos antigos, a lista direta; entrada que não é dict é ignorada."""
    lst = m.get("docs") if isinstance(m, dict) else m
    return [x for x in (lst or []) if isinstance(x, dict)] if isinstance(lst, list) else []


@lru_cache(maxsize=None)
def refs(tag: str) -> tuple[Ref, ...]:
    """Documentos do processo SEM ler o texto: o arquivo (texto já lido, com título) primeiro; da íntegra entram os
    títulos que o arquivo não tem."""
    out: list[Ref] = []
    vistos: set[str] = set()
    d = ARQUIVO / tag
    try:
        m = json.loads(_ler(d / "manifest.json") or "{}")
    except ValueError:
        m = {}
    for x in _docs_do_manifesto(m):
        if x.get("texto"):
            out.append(Ref("arquivo", str(x.get("i")), str(x.get("titulo") or ""), (str(d / str(x["texto"])),)))
            vistos.add(_norm_tit(str(x.get("titulo") or "")))
    di = CACHE / f"integra_{tag}"
    try:
        m = json.loads(_ler(di / "manifest.json") or "{}")
    except ValueError:
        m = {}
    for x in _docs_do_manifesto(m):
        tit = str(x.get("titulo") or "")
        if _norm_tit(tit) in vistos:
            continue
        stem = Path(str(x.get("arquivo") or f"{int(x.get('i') or 0):03d}.pdf")).stem
        out.append(Ref("integra", str(x.get("i")), tit, (str(di / f"{stem}.txt"), str(di / f"{stem}.ocr.txt"))))
    return tuple(out)


def ler(r: Ref) -> Doc | None:
    txt = max((_ler(Path(c)) for c in r.caminhos), key=len)
    return Doc(r.fonte, r.i, r.titulo, txt) if txt.strip() else None


def docs(tag: str, tipos: tuple[str, ...] | None = None) -> list[Doc]:
    """Lê os documentos do processo (só os de `tipos`, por `tipo_doc(titulo)`, quando dado). Texto vazio fica de fora
    (INDISPONÍVEL ≠ texto sem o sinal — quem chama mede a cobertura)."""
    out = []
    for r in refs(tag):
        if tipos is None or tipo_doc(r.titulo) in tipos:
            d = ler(r)
            if d:
                out.append(d)
    return out


def tags() -> list[str]:
    """Todos os processos do acervo (arquivo ∪ íntegra)."""
    a = {p.name for p in ARQUIVO.iterdir() if _RX_TAG.fullmatch(p.name)} if ARQUIVO.exists() else set()
    b = {p.name[8:] for p in CACHE.glob("integra_*") if _RX_TAG.fullmatch(p.name[8:])} if CACHE.exists() else set()
    return sorted(a | b)


# ─────────────── modalidade pela NE (um documento por processo; cache em disco) ───────────────
CACHE_NE = RAIZ / "data" / "padroes" / "_cache_ne_carona.json"
_RX_MOD = re.compile(r"Mod\.?\s*Licita[çc][ãa]o\s*\n?\s*(\d{2})\s*-\s*([^\n]{3,80})", re.I)
_RX_EMB = re.compile(r"Emb\.?\s*Legal\s*\n?\s*([^\n]{3,80})", re.I)


def carregar_cache_ne() -> dict:
    try:
        return json.loads(CACHE_NE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def salvar_cache_ne(c: dict) -> None:
    gravar_json(CACHE_NE, c)


def modalidade_ne(tag: str, cache: dict) -> dict:
    """{"mod": "12 - Adesão ao Registro de Preços Externo - Pregão" | None, "emb": "...", "prova": "doc i — …",
    "sem_ne": bool}. Lê a NE ORIGINAL (ou a primeira NE) — a modalidade se repete em todas as NE do contrato."""
    if tag in cache:
        return cache[tag]
    rs = [r for r in refs(tag) if re.search(r"empenho", sem_acento(r.titulo), re.I)]
    rs.sort(key=lambda r: (0 if re.search(r"original", r.titulo, re.I) else 1))
    out = {"mod": None, "emb": None, "prova": None, "sem_ne": not rs}
    for r in rs[:2]:
        d = ler(r)
        if not d:
            continue
        m = _RX_MOD.search(d.texto)
        if m:
            e = _RX_EMB.search(d.texto)
            out = {"mod": f"{m.group(1)} - {m.group(2).strip()}", "emb": e.group(1).strip() if e else None,
                   "prova": f'{d.ref} ({d.titulo[:50]}) — "{trecho(d.texto, m.start(), m.end(), 0)[:120]}"',
                   "sem_ne": False}
            break
    cache[tag] = out
    return out


def trecho(texto: str, ini: int, fim: int, raio: int = 140) -> str:
    return _trecho(texto, ini, fim, raio)


@lru_cache(maxsize=200_000)
def tipo_doc(titulo: str) -> str:
    t = sem_acento(titulo).lower()
    if re.search(r"estudo\s*t[eé]?cnico|\betp\b|estudos?\s+preliminar", t):
        return "etp"
    if re.search(r"termo\s+de\s+refer|\btr\b|projeto\s+b[aá]sico", t):
        return "tr"
    if re.search(r"edital", t):
        return "edital"
    if re.search(r"\bata\b|\barp\b|registro\s+de\s+pre", t):
        return "ata"
    if re.search(r"extrato.*contrato|^contrato|\bcontrato\s+n|termo\s+de\s+contrato|instrumento\s+contratual", t):
        return "contrato"
    if re.search(r"empenho|\bne\b", t):
        return "empenho"
    if re.search(r"pesquisa\s+de\s+pre|mapa\s+(comparativo|de\s+pre)|cota[cç]", t):
        return "pesquisa"
    return "outro"


def regime(ds: list[Doc]) -> str:
    """'14133' | '8666' | '?' — pelo fundamento declarado na NE/contrato/despacho (o que o próprio processo diz)."""
    n14 = n8 = 0
    for d in ds:
        n14 += len(re.findall(r"14\.?133", d.texto))
        n8 += len(re.findall(r"8\.?666", d.texto))
    if n14 and not n8:
        return "14133"
    if n8 and not n14:
        return "8666"
    if n14 or n8:
        return "14133" if n14 >= 2 * n8 else ("8666" if n8 >= 2 * n14 else "?")
    return "?"


def ob_pagas(processos: set[str]) -> dict[str, dict]:
    """OB PAGA (SIAFE, `_ob_paga`) por processo, pela coluna `processo` — PISO: a ligação por NL/PD dos autos
    (tools/lex_execucao.mapa_obs_siafe, em correção por outra frente) pode achar mais. Uma varredura só.
    A devolução sai da soma pela régua de `ob_processo`: `valor` é o que ficou pago; OB com guia de devolução de valor
    desconhecido fica fora e aparece em `devolucao_sem_valor` (R$ bruto), para que 0,00 não se leia como "nada pago"."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.processo_da_ob import PID, divergencias, onde
    from compliance_agent.ob_processo import _consolidar, _gds, _linha, _select, grafias_gravadas
    if not processos or not DB.exists():
        return {}
    canons = sorted({p for p in processos if re.fullmatch(r"SEI-\d{6}/\d{6}/20\d{2}", p)})
    con = con_ro()
    try:
        de = grafias_gravadas(con, canons)
        variantes, div = sorted(de), divergencias(con)
        # filtro no SQL (IN em C): o laço Python sobre 1,36 mi de linhas levava ~15 min na VM-1 carregada
        achadas: dict[str, dict] = {}
        for k in range(0, len(variantes), 500):
            lote = variantes[k:k + 500]
            for r in con.execute(f"SELECT {_select(con)}, nome_credor, rowid, processo FROM ob_orcamentaria_siafe WHERE {_ob_paga(con)} AND "
                                 + onde(con, f"processo IN ({','.join('?' * len(lote))})", lote), lote):
                o = _linha(r)
                d = div.get(r[-2])
                achadas.setdefault(de[r[-1]] if d is None or d.vale == d.na_ob else PID.legivel(d.vale), {})[(o["numero_ob"], o["ug_emitente"])] = {
                    **o, "nome_credor": r[-3], "via": "processo"}
        gds = _gds(con) if achadas else {}
        out: dict[str, dict] = {}
        for proc, obs in achadas.items():
            c = _consolidar(obs, gds, {})
            out[proc] = {"total": c["total"], "piso": True,
                         "devolucao_sem_valor": round(sum(x["valor"] for x in c["obs"] if x["marca"] == "devolvida_sem_valor"), 2),
                         "obs": [{"ob": x["numero_ob"], "valor": x["valor_efetivo"], "data": x["data"], "credor": o["nome_credor"],
                                  "cnpj": o["credor"], "ug": x["ug"]}
                                 for x in c["obs"] for o in [obs[(x["numero_ob"], x["ug"])]]],
                         "fonte": "SIAFE ob_orcamentaria_siafe (_ob_paga, menos devolução), ligação pela coluna processo — piso"}
        return out
    finally:
        con.close()


def credor_principal(ob: dict | None) -> str | None:
    if not ob or not ob.get("obs"):
        return None
    soma: dict[str, float] = {}
    for o in ob["obs"]:
        soma[o.get("credor") or "?"] = soma.get(o.get("credor") or "?", 0) + float(o.get("valor") or 0)
    return max(soma, key=soma.get)


def orgao(ds: list[Doc]) -> str | None:
    """UG/órgão pela NE dos autos, quando houver ('180100 - SECRETARIA DE ESTADO DE EDUCACAO')."""
    for d in ds[:120]:
        m = re.search(r"\b(\d{6})\s*-\s*([A-ZÀ-Ú][A-ZÀ-Ú0-9 ,.\-/]{6,90})\(CNPJ", d.texto)
        if m:
            return f"{m.group(1)} - {m.group(2).strip()}"
    return None


def ligar(achados: list[dict], vicio: str, violado=lambda a: False) -> list[dict]:
    """Liga cada achado ao vício do catálogo canônico (`knowledge/catalogo_vicios.py`) e ao gradeador epistemológico
    (`editais/flags.grau_flag`): teto legal excedido em número + fonte → A; indício textual isolado → C."""
    from compliance_agent.editais.flags import grau_flag
    from compliance_agent.knowledge.catalogo_vicios import obter
    v = obter(vicio)
    for a in achados:
        a["vicio_catalogo"] = {"id": vicio, "nome": v.nome if v else None, "escalada": v.escalada if v else None}
        a["flag"] = grau_flag(origem="deterministico", teste_status="violado" if violado(a) else None,
                              score=0.9 if a.get("grau") == "forte" else 0.6)
    return achados


def orgao_ou_ug(ds: list[Doc], ob: dict | None) -> str | None:
    """Órgão pela NE dos autos; sem NE lida, a UG emitente da OB (SIAFE)."""
    o = orgao(ds)
    if o or not ob or not ob.get("obs"):
        return o
    ugs = sorted({str(x.get("ug")) for x in ob["obs"] if x.get("ug")})
    return f"UG {', '.join(ugs)} (SIAFE)" if ugs else None


def campos_ob(ds: list[Doc], ob: dict | None) -> dict:
    """Órgão, credor, valor pago (PISO) e as OB de um achado — `ob` é o item de `ob_pagas` do processo. Credor pessoa
    física sai com o nome omitido e o CPF mascarado (`_comum`); o `ob` cru segue disponível para casar nomes."""
    nome = credor_principal(ob)
    doc = next((o.get("cnpj") for o in (ob or {}).get("obs", []) if (o.get("credor") or "?") == nome), None)
    return {"orgao": orgao_ou_ug(ds, ob), "credor": credor_publico(doc, nome) if nome != "?" else nome,
            "valor_pago_ob": ob["total"] if ob and (ob["total"] or not ob.get("devolucao_sem_valor")) else None,
            **({"valor_ob_devolucao_sem_valor": ob["devolucao_sem_valor"]} if ob and ob.get("devolucao_sem_valor") else {}),
            "obs": [{**o, "credor": credor_publico(o.get("cnpj"), o.get("credor")), "cnpj": documento_publico(o.get("cnpj"))}
                    for o in (ob or {}).get("obs", [])[:20]]}


def resultado(id_: str, universo: int, cobertura: dict, achados: list[dict], **extra) -> dict:
    return {"id": id_, "gerado_em": agora(), "universo": universo, "cobertura": cobertura,
            "achados": ordenar(travar_ocr_ia(achados)), **extra}


# Leitura a frio é latência de disco, não CPU: 16 leituras em paralelo saem ~6× mais rápidas que em série
# (medido 18/11/2026: 200 manifestos em 4,3 s × 0,8 s). Threads, não processos: o GIL é solto no read().
LEITORES = 12


def prefetch_ne(todos: list[str], cache: dict) -> None:
    """Preenche `cache` com a modalidade da NE de todos os processos, em paralelo, salvando a cada lote."""
    falta = [t for t in todos if t not in cache]
    with ThreadPoolExecutor(LEITORES) as ex:
        for k in range(0, len(falta), 500):
            lote = falta[k:k + 500]
            for t, r in zip(lote, ex.map(lambda x: modalidade_ne(x, {}), lote)):
                cache[t] = r
            salvar_cache_ne(cache)


def em_paralelo(fn, itens: list, lote: int = 200):
    """Gera (item, fn(item)) na ordem, lendo em paralelo por lotes (memória limitada a um lote de textos)."""
    with ThreadPoolExecutor(LEITORES) as ex:
        for k in range(0, len(itens), lote):
            parte = itens[k:k + lote]
            yield from zip(parte, ex.map(fn, parte))


def docs_em_paralelo(pedidos: list[tuple[str, tuple[str, ...] | None]]):
    """[(tag, tipos)] → gera (tag, docs) na mesma ordem, lendo em paralelo."""
    for (t, _), ds in em_paralelo(lambda p: docs(p[0], p[1]), pedidos):
        yield t, ds


def refs_em_paralelo(todos: list[str]) -> None:
    """Aquece o cache de `refs` (manifestos) em paralelo."""
    with ThreadPoolExecutor(LEITORES) as ex:
        list(ex.map(refs, todos))


# ─────────────── adesão (carona): o universo e a prova de que ESTE órgão aderiu ───────────────
RX_ADESAO_EXTERNA = re.compile(r"ades[ãa]o\s+ao\s+registro\s+de\s+pre[çc]os\s+externo", re.I)
RX_ADESAO_INTERNA = re.compile(r"ades[ãa]o\s+ao\s+registro\s+de\s+pre[çc]os\s+interno", re.I)
# ato de adesão praticado por este órgão (não cláusula genérica de edital): pedido/autorização/termo de adesão
RX_ATO_ADESAO = re.compile(
    r"(?:solicit\w+|autoriz\w+|requer\w*|pedido\s+de|termo\s+de|of[íi]cio\s+de|anu[êe]ncia\s+(?:para|à|a)\s+(?:a\s+)?)"
    r"[^.;]{0,60}?ades[ãa]o\s+(?:à|a|ao)\s+(?:ata|arp|sistema\s+de\s+registro|registro\s+de\s+pre)"
    r"|ades[ãa]o\s+(?:à|a)\s+(?:ata|arp)[^.;]{0,120}?(?:gerenciad[ao]|d[oa]\s+(?:IF|Instituto|Funda|Cons[óo]rcio|Prefeitura|Munic|Minist|Secretaria|Universidade))",
    re.I)


def provas_de_adesao(ds: list[Doc]) -> tuple:
    """(externo, interno, ato): o 1º (doc, match) de NE de adesão externa, de NE de adesão interna e de ato de adesão."""
    externo = interno = ato = None
    for d in ds:
        externo = externo or ((d, RX_ADESAO_EXTERNA.search(d.texto)) if RX_ADESAO_EXTERNA.search(d.texto) else None)
        interno = interno or ((d, RX_ADESAO_INTERNA.search(d.texto)) if RX_ADESAO_INTERNA.search(d.texto) else None)
        if not ato:
            m = RX_ATO_ADESAO.search(d.texto)
            ato = (d, m) if m else None
    return externo, interno, ato


def tipo_adesao(ds: list[Doc]) -> str | None:
    """'externa' (NE de adesão externa ou ato de adesão deste órgão) · 'interna' · None (sem prova de adesão)."""
    externo, interno, ato = provas_de_adesao(ds)
    return "externa" if (externo or ato) else ("interna" if interno else None)


_RX_TIT_ADESAO = re.compile(r"ades[aã]o|carona|anu[eê]ncia|\barp\b|ata de registro", re.I)


def base_adesao(limite: int | None = None) -> tuple[list[tuple[str, dict]], dict]:
    """Processos de ADESÃO do acervo: NE com Mod. Licitação 12 (externa) / 10 (interna) ou, sem NE legível, título de
    documento que fala de adesão/ARP. → [(tag, info_ne)], cobertura."""
    cache = carregar_cache_ne()
    todos = tags()[: limite or None]
    base, cob = [], {"processos_no_acervo": len(todos), "sem_ne_legivel": 0, "ne_12_externa": 0, "ne_10_interna": 0,
                     "sem_ne_mas_titulo_de_adesao": 0}
    prefetch_ne(todos, cache)
    refs_em_paralelo([t for t in todos if codigo_mod(cache[t]) is None])   # títulos dos sem NE, em paralelo
    try:
        for n, t in enumerate(todos):
            ne = modalidade_ne(t, cache)
            cod = codigo_mod(ne)
            if cod == "12":
                cob["ne_12_externa"] += 1
                base.append((t, ne))
            elif cod == "10":
                cob["ne_10_interna"] += 1
                base.append((t, ne))
            elif cod is None:
                cob["sem_ne_legivel"] += 1
                if titulos_casam(t, _RX_TIT_ADESAO):
                    cob["sem_ne_mas_titulo_de_adesao"] += 1
                    base.append((t, ne))
            if n % 500 == 499:
                salvar_cache_ne(cache)
    finally:
        salvar_cache_ne(cache)
    return base, cob


def codigo_mod(ne: dict) -> str | None:
    """'12' adesão externa · '10' adesão interna · '06' inexigibilidade · … (tabela do SIAFE-RJ na NE)."""
    m = re.match(r"(\d{2})", ne.get("mod") or "")
    return m.group(1) if m else None


def titulos_casam(tag: str, rx: re.Pattern) -> bool:
    """`rx` sobre o título CRU (o padrão tolera acento) — sem_acento por título custava CPU que a VM-1 não tem."""
    return any(rx.search(r.titulo) for r in refs(tag))
