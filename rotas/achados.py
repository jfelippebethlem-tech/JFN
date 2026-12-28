# -*- coding: utf-8 -*-
"""Rotas do recorte global (período / governo) e dos achados avaliados por código — painel v2 «por quem».

``GET /api/recorte/governos`` — mandatos e cobertura de cada fonte (a barra de recorte do painel).
``GET /api/orgaos/ranking?governo=&de=&ate=`` — órgãos (UG pagadora) pelo pago a fornecedores no recorte, com a
  «metade do dinheiro» de cada um (k de n fornecedores).
``GET /api/achados?entidade=orgao|fornecedor|cidade&id=<UG|CNPJ|IBGE>&governo=&de=&ate=`` — o que o JFN achou
  naquele órgão, fornecedor ou cidade e recorte.
``GET /api/doerj/tac_irregularidades`` — irregularidades termo a termo nos Termos de Ajuste de Contas.
Tudo por código (compliance_agent.achados); OB só SIAFE pela regra `_ob_paga`; fora da cobertura = INDISPONÍVEL.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from rotas.investigacao import TETO_LISTA

router = APIRouter()
RAIZ = Path(__file__).resolve().parent.parent
_TTL = 3600


def _con():
    db = Path(os.environ.get("JFN_DATA_DIR", RAIZ / "data")) / "compliance.db"
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)


def _janela(governo: str, de: str, ate: str):
    from compliance_agent import recorte as R
    return R.janela(governo=governo or None, de=de or None, ate=ate or None)


def _serie_meses():
    """Pago a fornecedores mês a mês, pela MESMA régua do ranking de órgãos: a soma da linha do tempo bate com a da tela.
    [mês, SIAFE, Transparência ou None]. O segundo valor só existe em 2019–2020, e já soma a Assembleia (SIAFE)."""
    from compliance_agent import achados as A
    con = _con()
    try:
        pub, paga = A._publicos(con), A._paga(con)
        linhas = con.execute(f"SELECT substr(data_emissao_iso, 1, 7), credor, sum(valor) FROM ob_orcamentaria_siafe "
                             f"WHERE {paga} AND {A.CNPJ14} AND data_emissao_iso >= '2016-01-01' GROUP BY 1, 2").fetchall()
        tfe = []
        for ano in (2019, 2020):
            de, ate = f"{ano}-01-01", f"{ano}-12-31"
            tem = {r[0] for r in con.execute(f"SELECT DISTINCT ug_emitente FROM ob_orcamentaria_siafe WHERE {paga} "
                                             f"AND {A.CNPJ14} AND data_emissao_iso BETWEEN ? AND ?", (de, ate))}
            tfe += [r[1:] for r in con.execute("SELECT ug_codigo, substr(data_emissao, 1, 7), favorecido_cpf, sum(valor) FROM ordens_bancarias "
                                               "WHERE data_emissao BETWEEN ? AND ? GROUP BY 1, 2, 3", (de, ate))
                    if r[0] not in tem and len(r[2] or "") == 14 and r[2].isdigit()]
        fora = A.nao_fornecedores(con, {r[1] for r in linhas} | {r[1] for r in tfe})
        siafe, portal = {}, {}
        for destino, origem in ((siafe, linhas), (portal, tfe)):
            for mes, c, v in origem:
                if A._dig(c)[:8] not in pub and A._dig(c) not in fora:
                    destino[mes] = destino.get(mes, 0) + (v or 0)
        return {"meses": [[m, round(siafe.get(m, 0), 2), round(portal[m] + siafe.get(m, 0), 2) if m in portal else None]
                          for m in sorted(set(siafe) | set(portal))]}
    finally:
        con.close()


@router.get("/api/recorte/governos")
def api_recorte_governos(meses: bool = False):
    from datetime import date

    from compliance_agent import achados as A
    from compliance_agent import recorte as R
    hoje = date.today().isoformat()
    if meses:
        from rotas.investigacao import _cache_calc
        return JSONResponse({"ok": True, **_cache_calc("recorte:meses:v1", _TTL, _serie_meses)})
    cfg = R._cfg()
    return JSONResponse({"ok": True, "governos": [{k: g[k] for k in ("id", "rotulo", "de", "ate", "nota")} for g in R.governos()],
                         "cobertura": {g["id"]: A.cobertura_ob(*R.janela(governo=g["id"])) for g in R.governos() if g["de"] <= hoje},
                         "fontes": {k: {"rotulo": f["rotulo"], "completo_de": f["completo_de"], "parcial_de": f.get("parcial_de")}
                                    for k, f in cfg["fontes"].items()}})


def _ranking(de, ate):
    def calcular():
        from compliance_agent import achados as A
        con = _con()
        try:
            w, a = A._janela_sql(de, ate)
            pub = A._publicos(con)
            por_ug: dict = {}
            paga = A._paga(con)
            linhas = con.execute(
                f"SELECT ug_emitente, credor, max(nome_credor), sum(valor) FROM ob_orcamentaria_siafe "
                f"WHERE {paga} AND {A.CNPJ14} AND {w} GROUP BY ug_emitente, credor", a).fetchall()
            if A.usa_transparencia(de, ate):                 # 2019–2020: o SIAFE da base só tem a Assembleia
                com_siafe = {r[0] for r in linhas}
                linhas += [r[:4] for r in A.pago_transparencia(con, de, ate) if r[0] not in com_siafe]
            fora = A.nao_fornecedores(con, [r[1] for r in linhas])
            for ug, c, nm, v in linhas:
                if A._dig(c)[:8] in pub or A._dig(c) in fora:
                    continue
                por_ug.setdefault(ug, []).append({"cnpj": A._dig(c), "nome": (nm or "").strip(), "valor": round(v or 0, 2)})
            out = []
            for ug, forn in por_ug.items():
                forn.sort(key=lambda x: -x["valor"])
                k, s, tot = A._metade(forn)
                nome = A.nome_orgao(con, ug, int(ate[:4]))
                out.append({"ug": ug, "nome": nome, "pago_fornecedores": round(tot, 2), "fornecedores": len(forn),
                            "metade_k": k, "maior": forn[0]["nome"] if forn else None,
                            "maior_parte": round(forn[0]["valor"] / tot, 4) if forn and tot else None})
            out.sort(key=lambda x: -x["pago_fornecedores"])
            return {"orgaos": out}
        finally:
            con.close()
    return calcular


@router.get("/api/orgaos/ranking")
def api_orgaos_ranking(governo: str = "", de: str = "", ate: str = ""):
    from compliance_agent import achados as A
    from rotas.investigacao import _cache_calc
    try:
        jan = _janela(governo, de, ate)
    except ValueError as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=400)
    if jan is None:
        return JSONResponse({"ok": True, "orgaos": [], "nota": "Esse governo ainda não começou."})
    cob = A.cobertura_ob(*jan)
    if cob["estado"] == "INDISPONIVEL":
        return JSONResponse({"ok": True, "orgaos": [], "de": jan[0], "ate": jan[1], "cobertura": cob})
    try:
        d = _cache_calc(f"orgaos_ranking:{jan[0]}:{jan[1]}:v3", _TTL, _ranking(*jan))
    except sqlite3.Error as exc:
        return JSONResponse({"ok": False, "erro": f"{type(exc).__name__}: {exc}"}, status_code=500)
    return JSONResponse({"ok": True, **d, "de": jan[0], "ate": jan[1], "governo": governo or None, "cobertura": cob,
                         "fonte": (A.FONTE_TFE + "; Assembleia: SIAFE-Rio" if A.usa_transparencia(*jan) else "SIAFE-Rio · Ordem Bancária paga")
                         + " · só fornecedores (CNPJ, sem entes públicos)"})


@router.get("/api/achados")
def api_achados(entidade: str = "orgao", id: str = "", governo: str = "", de: str = "", ate: str = ""):
    from compliance_agent import achados as A
    from rotas.investigacao import _cache_calc
    ident = "".join(ch for ch in id if ch.isdigit())
    if (entidade not in ("orgao", "fornecedor", "cidade") or not ident or (entidade == "fornecedor" and len(ident) != 14)
            or (entidade == "cidade" and len(ident) != 7)):
        return JSONResponse({"ok": False, "erro": "use entidade=orgao&id=<código da UG>, entidade=fornecedor&id=<CNPJ> ou "
                                                  "entidade=cidade&id=<código IBGE do município>"}, status_code=400)
    try:
        jan = _janela(governo, de, ate)
    except ValueError as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=400)

    def calcular():
        con = _con()
        try:
            return A.achados(con, entidade, ident, governo=governo or None, de=de or None, ate=ate or None)
        finally:
            con.close()
    try:
        chave = f"achados:{entidade}:{ident}:{governo}:{jan[0] if jan else ''}:{jan[1] if jan else ''}:v3"
        return JSONResponse({"ok": True, **_cache_calc(chave, _TTL, calcular)})
    except (sqlite3.Error, ValueError) as exc:
        return JSONResponse({"ok": False, "erro": f"{type(exc).__name__}: {exc}"}, status_code=500)


@router.get("/api/fornecedores/explorador")
def api_fornecedores_explorador():
    """Uma linha por empresa paga pelo Estado com todos os cruzamentos da base (aba Fornecedores). O filtro é feito na tela.
    Sem `except` genérico de propósito (catraca): erro aqui é 500 honesto, não `ok:false` mudo."""
    from compliance_agent.explorador_fornecedores import explorador
    from rotas.investigacao import _cache_calc, _noutro_processo
    return JSONResponse(_cache_calc("forn:explorador", 3600, lambda: _noutro_processo(explorador)))


_SIGLA_ORGAO = {"SEPOL": "Secretaria de Estado de Polícia Civil", "SEPM": "Secretaria de Estado de Polícia Militar",
                "SES": "Secretaria de Estado de Saúde"}


def orgao_na_tela(nome: str) -> str:
    """O mesmo órgão com um nome só: o extrato do Diário traz artigo ou letra solta na frente, tudo em maiúscula e a sigla no fim."""
    n = re.sub(r"\s+-\s+[A-ZÀ-Ý]{3,}$", "", re.sub(r"^(?:[AOÁÀÇÉ]\s+)+", "", str(nome or "").strip()))
    n = _SIGLA_ORGAO.get(n, n)
    if n == n.upper() and " " in n:
        n = " ".join(p if "/" in p else p.lower() if p in ("DE", "DA", "DO", "DAS", "DOS", "E", "PARA") else p.capitalize() for p in n.split())
    return n


@router.get("/api/doerj/tac_irregularidades")
def api_doerj_tac_irregularidades(limite: int = TETO_LISTA):
    """Irregularidades termo a termo nos Termos de Ajuste de Contas: cada termo do DOERJ confrontado com os outros termos,
    a OB paga, os contratos, as sanções e a Receita. Materializado por compliance_agent.tac_irregularidades (cruzador 23:00).
    Indício a confirmar nos autos; o valor é o dos termos ou o pago, como o texto de cada linha diz. Sem arquivo = INDISPONÍVEL."""
    from compliance_agent.tac_irregularidades import FORCA, ROTULO
    try:
        d = json.loads((RAIZ / "data" / "tac_irregularidades.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return JSONResponse({"ok": True, "estado": "INDISPONIVEL", "aviso": "cálculo ainda não rodou", "itens": []})
    itens = [{"forca": FORCA[a["nivel"]], "irregularidade": ROTULO[a["regra"]], "fornecedor": a["empresa"], "cnpj": a["cnpj"],
              "orgao": orgao_na_tela(a["orgao"]), "valor": a["valor"], "n": len(a["termos"]), "detalhe": a["texto"], "conferir": a["conferir"],
              "processos": ", ".join(dict.fromkeys(t["processo"] for t in a["termos"] if t["processo"])),
              "obs": ", ".join(o["ob"] for o in a["obs"] if o["ob"])} for a in d["achados"]]
    por = [{"irregularidade": ROTULO[k], "casos": v["casos"], "valor": v["valor"]} for k, v in d["por_regra"].items()]
    return JSONResponse({"ok": True, "estado": "PENDENTE", "gerado_em": d["gerado_em"], "cobertura": d["cobertura"], "total": len(itens),
                         "nota": "Um mesmo termo pode aparecer em mais de um tipo, e parte ainda está a conferir: os valores não se somam."
                         + (f" {len(x)} casos saíram da lista depois de lidos nos autos." if len(x := d.get("explicados") or []) > 1
                            else " Um caso saiu da lista depois de lido nos autos." if x else ""),
                         "nao_somar": ["valor"], "em_ordem": True, "por_regra": por, "itens": itens[:max(1, min(int(limite or TETO_LISTA), TETO_LISTA))]})
