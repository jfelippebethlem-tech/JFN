"""MATÉRIA do painel: cada ponto de luz = uma OB paga (`compliance_agent.materia_ob`). Só leitura."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from datetime import date

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

from compliance_agent import materia_ob as M

router = APIRouter()
ANO_FECHADO_S = 86400                               # ano encerrado quase não muda (só devolução e reemissão)
_vistos: tuple[float, list[int]] = (0.0, [])
VALE_S = 900                                        # o painel aberto pergunta a cada minuto (ui/vivo.js)
_trava = threading.Lock()


def _con():
    base = M.PASTA.parent.parent / "compliance.db"
    return sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=20)


def _refazer(ano: int) -> None:
    try:
        con = _con()
        try:
            M.gerar(con, ano)
        finally:
            con.close()
    finally:
        _trava.release()


def _anos() -> list[int]:
    global _vistos
    if time.time() - _vistos[0] > 60:
        con = _con()
        try:
            _vistos = (time.time(), M.anos_com_ob(con))
        finally:
            con.close()
    return _vistos[1]


@router.get("/api/materia/meta")
def api_materia_meta(ano: int = 0):
    """Versão vigente da cena de um ano; sem `ano`, a do ano mais novo que já tem OB paga. Passou do prazo: entrega a que há e refaz em
    segundo plano (um cálculo por vez). `anos` = os que têm cena; `corrente` = o ano de hoje, que entra na 1ª OB."""
    hoje, anos = date.today(), _anos()
    ano = ano or (anos[0] if anos else hoje.year)
    if ano not in anos:
        return JSONResponse({"ok": False, "erro": f"sem OB paga na base para {ano}", "estado": "INDISPONIVEL", "anos": anos}, status_code=404)
    vale = VALE_S if ano == hoje.year or (ano == hoje.year - 1 and hoje.month <= 3) else ANO_FECHADO_S
    arq = M.PASTA / str(int(ano)) / "meta.json"
    if not arq.exists():
        if _trava.acquire(timeout=60):
            _refazer(ano)
        if not arq.exists():
            return JSONResponse({"ok": False, "erro": f"sem OB paga na base para {ano}", "estado": "INDISPONIVEL"}, status_code=404)
    elif time.time() - arq.stat().st_mtime > vale and _trava.acquire(blocking=False):
        threading.Thread(target=_refazer, args=(ano,), daemon=True, name="materia").start()
    return JSONResponse({"ok": True, **json.loads(arq.read_text(encoding="utf-8")), "anos": anos, "corrente": hoje.year})


@router.get("/api/materia/pontos")
def api_materia_pontos(ano: int, versao: str):
    arq = M.PASTA / str(int(ano)) / f"pontos-{versao}.bin"
    if not re.fullmatch(r"[\d-]+", versao) or not arq.exists():
        return JSONResponse({"ok": False, "erro": "versão da cena não existe mais", "estado": "INDISPONIVEL"}, status_code=404)
    return FileResponse(arq, media_type="application/octet-stream", headers={"Cache-Control": "private, max-age=86400, immutable"})


@router.get("/api/materia/ob")
def api_materia_ob(ano: int, versao: str, i: int):
    con = _con()
    try:
        r = M.ponto(con, ano, versao, i)
    finally:
        con.close()
    return JSONResponse(r, status_code=200 if r["ok"] else 404)


@router.get("/api/materia/detalhe")
def api_materia_detalhe(ug: str, ob: str, ano: int):
    """Tudo em volta de uma OB (lançamento, processo, liquidação, histórico do credor no órgão)."""
    con = _con()
    try:
        r = M.detalhe(con, ug[:12], ob[:30], ano)
    finally:
        con.close()
    return JSONResponse(r, status_code=200 if r["ok"] else 404)


@router.get("/api/materia/recebido")
def api_materia_recebido(cnpj: str):
    """Tudo o que um CNPJ recebeu por OB paga (por órgão, por ano e os maiores pagamentos)."""
    con = _con()
    try:
        r = M.recebido(con, cnpj[:20])
    finally:
        con.close()
    return JSONResponse(r)      # CNPJ sem OB paga é resposta, não página inexistente: a tela lê `ok` e `erro`


@router.get("/api/materia/credor")
def api_materia_credor(ano: int, versao: str, q: str = ""):
    r = M.credores(ano, versao, q[:120])
    return JSONResponse(r, status_code=200 if r["ok"] else 404)
