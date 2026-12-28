# -*- coding: utf-8 -*-
"""
Os CASOS do vault (`~/vault/casos/*.md`) para o painel — os dossiês que passaram por leitura humana.

POR QUE EXISTE. O painel mostrava achado de detector (achados.db: muitos "confirmados" com score 0,3 e a
própria explicação dizendo "falso positivo a descartar") e nenhuma tela mostrava os casos que de fato foram
conferidos à mão e viraram dossiê. Pedido do dono em 03/11/2026: "uma aba dos casos confirmados".

O frontmatter das notas é heterogêneo (a gravidade aparece como `severidade`, `grau`, `gravidade` ou `risco`):
o nível sai do PRIMEIRO emoji de semáforo em qualquer um deles. Nota sem semáforo fica "sem grau" — nunca
vira verde por omissão. Cada número de processo SEI citado na nota é cruzado com o parecer do Processo 360
(`processo_avaliacao`), para o caso mostrar o que o motor diz hoje dos mesmos autos.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

VAULT_CASOS = Path(os.environ.get("JFN_VAULT_CASOS") or Path.home() / "vault" / "casos")
_DB = Path(__file__).resolve().parents[1] / "data" / "compliance.db"
_NIVEL = (("🔴", 4, "alto"), ("🟠", 3, "médio-alto"), ("🟡", 2, "médio"), ("🟢", 1, "baixo"))
_ESCRITO = {"alto": 4, "alta": 4, "médio-alto": 3, "medio-alto": 3, "médio": 2, "medio": 2, "média": 2, "media": 2, "baixo": 1, "baixa": 1}
_CAMPOS_GRAU = ("severidade", "grau", "gravidade", "risco")
_SEI = re.compile(r"SEI-\d{6}/\d{6}/\d{4}")
_CNPJ = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
_SLUG = re.compile(r"^[\w.\-]+$")


def _frontmatter(texto: str) -> tuple[dict, str]:
    if not texto.startswith("---"):
        return {}, texto
    fim = texto.find("\n---", 3)
    if fim < 0:
        return {}, texto
    meta = {}
    for linha in texto[3:fim].splitlines():
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", linha)
        if m:
            meta[m.group(1).lower()] = m.group(2).strip().strip('"')
    return meta, texto[fim + 4:].lstrip("\n")


def _nivel(meta: dict) -> tuple[int, str, str]:
    """(ordem, rótulo, texto do grau). Sem semáforo nem grau escrito = 0 — "sem grau", não verde."""
    for campo in _CAMPOS_GRAU:
        v = meta.get(campo) or ""
        # vale o emoji que aparece PRIMEIRO no texto: «🟡 a verificar — rebaixado de 🔴 alto» é médio (saía como alto)
        achados = [(v.index(emoji), ordem, rot) for emoji, ordem, rot in _NIVEL if emoji in v]
        if achados:
            return min(achados)[1], min(achados)[2], v
    for campo in _CAMPOS_GRAU:                       # 22/12/2026: 27 notas trazem o grau por extenso («alto»), sem o emoji
        ordem = _ESCRITO.get((meta.get(campo) or "").strip().lower())
        if ordem:
            return ordem, next(r for _, o, r in _NIVEL if o == ordem), meta[campo]
    return 0, "sem grau", next((meta[c] for c in _CAMPOS_GRAU if meta.get(c)), "")


def _situacao(status: str) -> str:
    s = status.lower()
    if re.search(r"conclu|encerrad|arquivad", s):
        return "concluído"
    if re.search(r"afastad|descartad|improced", s):
        return "afastado"
    if "contexto" in s:
        return "contexto"
    return "aberto"


def _resumo(meta: dict, corpo: str) -> str:
    if meta.get("resumo"):
        return meta["resumo"]
    for bloco in re.split(r"\n\s*\n", corpo):
        b = bloco.strip()
        if b and not b.startswith(("#", ">", "|", "<!--", "---", "-", "*")) and not re.match(r"[*_\s]*(relacionad|ver |veja|links?)", b, re.I):
            b = re.sub(r"\[\[(?:[^\]|]*/)?([^\]|]+)(?:\|([^\]]+))?\]\]", lambda m: m.group(2) or m.group(1), b)
            return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", b))[:400]
    return ""


def _quadro(corpo: str) -> dict:
    """O quadro «| **Campo** | valor |» do topo dos pareceres de contrato (órgão, fornecedor, objeto): é onde eles
    dizem de quem se trata, porque o frontmatter vem vazio."""
    return {k.strip().lower(): re.sub(r"[*_`]", "", v).strip() for k, v in re.findall(r"^\|\s*\*\*([^*|]+)\*\*\s*\|\s*([^|\n]+?)\s*\|\s*$", corpo, re.M)}


def _titulo(corpo: str, slug: str) -> str:
    m = re.search(r"^#\s+(.+)$", corpo, re.M)
    return m.group(1).strip() if m else slug.replace("-", " ")


def _pareceres(numeros: set[str]) -> dict[str, dict]:
    if not numeros or not _DB.exists():
        return {}
    try:
        con = sqlite3.connect(f"file:{_DB}?mode=ro", uri=True, timeout=10)
        try:
            q = ",".join("?" * len(numeros))
            return {r[0]: {"grau": r[1], "score100": r[2], "avaliado_em": r[3]} for r in con.execute(
                f"SELECT numero_sei, grau, score100, avaliado_em FROM processo_avaliacao "  # noqa: S608
                f"WHERE numero_sei IN ({q})", sorted(numeros))}
        finally:
            con.close()
    except sqlite3.Error:
        return {}                                    # 360 indisponível: o caso aparece sem o cruzamento


_datas: dict[tuple, dict[str, set[str]]] = {}              # (último rowid da OB, processos) → datas; a lista é relida a cada visita


def _datas_pagas(seis: set[str]) -> dict[str, set[str]] | None:
    """Dias em que cada processo citado teve OB paga: é o que liga o caso a um governo ou período. None = base ausente."""
    if not _DB.exists():
        return None
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.ob_processo import grafias_gravadas
    con = sqlite3.connect(f"file:{_DB}?mode=ro", uri=True, timeout=20)
    try:
        # ob-qualquer-status: só o último rowid, para saber se a base mudou
        memo = (con.execute("SELECT max(rowid) FROM ob_orcamentaria_siafe").fetchone()[0], frozenset(seis))
        if memo in _datas:
            return _datas[memo]
        grafias, out = grafias_gravadas(con, sorted(seis)), {}
        lista = list(grafias)
        for i in range(0, len(lista), 800):
            parte = lista[i:i + 800]
            for proc, dia in con.execute(
                    f"SELECT DISTINCT processo, data_emissao_iso FROM ob_orcamentaria_siafe WHERE processo IN "
                    f"({','.join('?' * len(parte))}) AND {ob_paga_sql(con)} AND data_emissao_iso <> ''", parte):
                out.setdefault(grafias[proc], set()).add(dia[:10])
    except sqlite3.OperationalError:                       # base sem a tabela de OB: sem data, nunca «não pagou»
        return None
    finally:
        con.close()
    _datas.clear()
    _datas[memo] = out
    return out


_lidos: dict[str, tuple[tuple, dict]] = {}                 # slug → (data e tamanho do arquivo, caso lido): só relê o que mudou


def _caso(p: Path) -> dict:
    """Um dossiê do vault, sem o que depende da base (parecer, dias pagos). Cópia: quem chama acrescenta campos."""
    st = p.stat()
    marca = (str(p), st.st_mtime_ns, st.st_size)
    if _lidos.get(p.stem, (None,))[0] != marca:
        _lidos[p.stem] = (marca, _ler_caso(p, p.read_text(encoding="utf-8")))
    return dict(_lidos[p.stem][1])


def _ler_caso(p: Path, texto: str) -> dict:
    meta, corpo = _frontmatter(texto)
    ordem, rot, grau_txt = _nivel(meta)
    quadro = _quadro(corpo)
    forn = re.sub(r"\s*\(\d{14}\)\s*$", "", quadro.get("fornecedor", ""))
    resumo = _resumo(meta, corpo)
    if quadro.get("objeto") and (not resumo or resumo.startswith(("Conclusão", "Dimensões"))):
        resumo = " · ".join(x for x in (quadro.get("órgão"), quadro["objeto"]) if x)[:400]
    crus = [f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" for d in re.findall(r"\((\d{14})\)", quadro.get("fornecedor", ""))]
    seis = sorted(set(_SEI.findall(texto)))
    return {
        "slug": p.stem, "titulo": _titulo(corpo, p.stem), "resumo": resumo,
        "nivel": ordem, "nivel_rotulo": rot, "grau": grau_txt,
        "status": meta.get("status", ""), "situacao": _situacao(meta.get("status", "")),
        "entidade": meta.get("entidade") or meta.get("fornecedor") or forn or meta.get("orgao") or "",
        "esfera": meta.get("esfera", ""),
        "ug": meta.get("ug", "") if re.fullmatch(r"\d{6}", meta.get("ug", "")) else "",   # UG declarada no frontmatter
        "atualizado": meta.get("atualizado") or meta.get("criado") or meta.get("aberto_em")
        or meta.get("detectado_em") or "",
        "tags": [t.strip() for t in meta.get("tags", "").strip("[]").split(",") if t.strip()],
        "fonte": meta.get("fonte", ""), "sei": seis, "cnpjs": sorted({*_CNPJ.findall(texto), *crus})[:12],
        "piso_siafe": "<!-- piso-siafe -->" in texto,
    }


def listar() -> dict:
    if not VAULT_CASOS.is_dir():
        return {"ok": False, "erro": f"pasta de casos indisponível: {VAULT_CASOS}"}
    casos, todos_sei = [], set()
    for p in sorted(VAULT_CASOS.glob("*.md")):
        try:
            c = _caso(p)
        except OSError:
            continue
        todos_sei.update(c["sei"])
        casos.append(c)
    par = _pareceres(todos_sei)
    for c in casos:
        c["pareceres"] = [{"numero": n, **par[n]} for n in c["sei"] if n in par]
    datas = _datas_pagas(todos_sei)
    for c in casos:
        c["pagos_em"] = sorted({d for n in c["sei"] for d in datas.get(n, ())}) if datas is not None else None
    casos.sort(key=lambda c: (-c["nivel"], c["situacao"] != "aberto", -int(re.sub(r"\D", "", c["atualizado"])[:8] or 0)))
    cont = {}
    for c in casos:
        cont[c["nivel_rotulo"]] = cont.get(c["nivel_rotulo"], 0) + 1
    return {"ok": True, "total": len(casos), "por_nivel": cont,
            "abertos": sum(c["situacao"] == "aberto" for c in casos),
            "com_parecer_360": sum(bool(c["pareceres"]) for c in casos), "casos": casos}


def nota(slug: str) -> dict:
    if not _SLUG.match(slug or ""):
        return {"ok": False, "erro": "identificador de caso inválido"}
    p = VAULT_CASOS / f"{slug}.md"
    if not p.is_file():
        return {"ok": False, "erro": "caso não encontrado"}
    meta, corpo = _frontmatter(p.read_text(encoding="utf-8"))
    return {"ok": True, "slug": slug, "meta": meta, "markdown": corpo}
