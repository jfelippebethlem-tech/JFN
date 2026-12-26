# -*- coding: utf-8 -*-
"""Diário de obra cujo PDF foi GERADO ANTES dos dias que ele relata.

ORIGEM (perícia 26/12/2026): SEHIS × Fab Mix, SEI-490001/001738/2025, doc SEI 121250224 — PDF criado e modificado em
10/12/2025 às 15:07 («Microsoft: Print To PDF»), com registros diários preenchidos até 19/12/2025.

SINAL: a data interna do arquivo (CreationDate e ModDate) é anterior a dias rotulados como dia do registro («DATA 03/12/25»,
«Data RDO Nº 1/11/25», «CONDIÇÕES CLIMÁTICAS: 01/09/2024» — o modelo da SEIOP). Datas de contrato, prazo, vigência e
assinatura não contam.
  · forte = 2 dias ou mais posteriores à ÚLTIMA gravação do arquivo (criação e modificação);
  · medio = posteriores só à criação: o arquivo foi reaberto depois (juntar PDF ou assinar muda a data de modificação);
  · um único dia posterior = erro de digitação: não vira achado.
O binário não mora na VM-1: `coletar` roda no nó que tem os PDFs e grava uma linha por diário; `varrer` só lê esse arquivo.
Sem ele, a resposta é INDISPONÍVEL, não «zero achado». PDF escaneado, sem data interna ou sem dia rotulado é contado à parte.
EXPLICAÇÕES INOCENTES: relógio do computador atrasado; modelo com os dias pré-impressos (o corpo do dia tem de estar preenchido).
"""
from __future__ import annotations

import json
import re
from datetime import date

from compliance_agent.padroes import _aditivos_comum as C

ID = "diario_gerado_antes_do_dia"
METADADOS = C.RAIZ / "data" / "padroes" / "_diarios_metadados.jsonl"
MIN_TEXTO = 200          # página com menos texto que isto é imagem ou folha em branco
_RE_DATA = re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](20\d{2}|\d{2})(?!\d)")
_RE_DIA = re.compile(r"(?:\bdata(?:\s+(?:do\s+)?rdo)?(?:\s+n[º°o]?)?(?:\s+processo:?\s*SEI-?[\d/]+)?|\bdia|condi[çc][õo]es\s+clim[áa]ticas)\W{0,12}$", re.I)


def _data_pdf(s: str | None) -> date | None:
    m = re.match(r"(?:D:)?(\d{4})(\d\d)(\d\d)", s or "")
    try:
        return date(*map(int, m.groups())) if m else None
    except ValueError:
        return None


def dias_relatados(paginas: list[str]) -> list[date]:
    """Dias com rótulo de dia do registro, nas páginas que têm texto."""
    out = set()
    for t in paginas:
        t = re.sub(r"\s+", " ", t or "")
        if len(t) < MIN_TEXTO:
            continue
        for m in _RE_DATA.finditer(t):
            if _RE_DIA.search(t[max(0, m.start() - 45):m.start()]):
                try:
                    out.add(date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), int(m[2]), int(m[1])))
                except ValueError:
                    continue
    return sorted(out)


def avaliar(criacao: str | None, modificacao: str | None, dias: list[date]) -> dict | None:
    c = _data_pdf(criacao)
    if not c or not dias:
        return None
    ultima = max(c, _data_pdf(modificacao) or c)
    apos_tudo, apos_criacao = [d for d in dias if d > ultima], [d for d in dias if d > c]
    # um dia só é data mal digitada, não diário antecipado: os 2 casos do acervo eram «08/08» no lugar do 08/06 que
    # falta no mês (SEI-330018/000245/2022) e «05/05» no do 05/03 (SEI-070002/019996/2025)
    if len(apos_criacao) < 2:
        return None
    grau = "forte" if len(apos_tudo) >= 2 else "medio"
    return {"grau": grau, "criado": c, "gravado": ultima, "dias": apos_tudo if grau == "forte" else apos_criacao}


def coletar(caminho: str) -> dict:
    """Uma linha do arquivo de metadados. Roda onde o PDF está."""
    import pymupdf
    with pymupdf.open(caminho) as f:
        m = f.metadata or {}
        return {"cri": m.get("creationDate"), "mod": m.get("modDate"), "prod": m.get("producer"), "np": len(f),
                "com_texto": any(len(p.get_text()) >= MIN_TEXTO for p in f),
                "dias": [d.isoformat() for d in dias_relatados([p.get_text() for p in f])]}


def varrer(limite: int | None = None) -> dict:
    funil = {"diarios": 0, "sem_texto": 0, "sem_data_interna": 0, "sem_dia_rotulado": 0, "comparaveis": 0, "achados": 0}
    if not METADADOS.exists():
        return C.resultado(ID, 0, {"estado": "INDISPONÍVEL", "motivo": f"sem {METADADOS.name}: rodar `coletar` no nó dos PDFs"},
                           [], funil)
    achados = []
    for n, linha in enumerate(METADADOS.read_text(encoding="utf-8").splitlines()):
        if limite and n >= limite:
            break
        r = json.loads(linha)
        funil["diarios"] += 1
        falta = ("sem_texto" if not r.get("com_texto") else "sem_data_interna" if not _data_pdf(r.get("cri"))
                 else "sem_dia_rotulado" if not r.get("dias") else None)
        if falta:
            funil[falta] += 1
            continue
        funil["comparaveis"] += 1
        a = avaliar(r["cri"], r.get("mod"), [date.fromisoformat(d) for d in r["dias"]])
        if not a:
            continue
        funil["achados"] += 1
        achados.append(C.achado(
            r["processo"], a["grau"],
            prova=(f"{r['titulo'][:90]} — PDF criado em {a['criado']:%d/%m/%Y}, última gravação {a['gravado']:%d/%m/%Y} "
                   f"({r.get('prod') or 'programa não informado'}); relata {len(a['dias'])} dia(s) posterior(es), "
                   f"de {a['dias'][0]:%d/%m/%Y} a {a['dias'][-1]:%d/%m/%Y}"),
            porque=("O diário descreve dias que ainda não tinham acontecido quando o arquivo foi gerado. Pede o arquivo original e "
                    "o registro do fiscal; não prova sozinho serviço não executado."),
            fonte="metadado interno do PDF juntado aos autos × dias rotulados no próprio diário",
            doc=r["doc"], sha256=r.get("sha"), dias_posteriores=len(a["dias"])))
    return C.resultado(ID, funil["diarios"], {"diarios_comparaveis": funil["comparaveis"]}, achados, funil)
