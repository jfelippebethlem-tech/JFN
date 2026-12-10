"""Triagem dos amarelos (zona cinzenta) — o ranking semanal que ia ao Telegram calado vira tela.

10/12/2026: a rotina `triagem_amarelos` mandava o top 15 ao Telegram; com o Telegram calado por regra do dono
(«Yoda só fala quando pedido»), o envio voltava ok=False e a rotina caía em quarentena toda semana. O dono
mandou eu decidir: o ranking passa a ser lido aqui (painel) e a rotina não envia mais nada.
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get("/api/triagem/amarelos")
def api_triagem_amarelos(limite: int = 50):
    """Os 🟡 que ainda são 🟡 pelo critério do motor, em ordem de score × volume pago × sanção federal ativa.
    Cada linha pede um veredito humano (confirmar/descartar treina a calibração)."""
    from rotas.investigacao import _cache_calc
    from tools.triagem_amarelos import top_amarelos
    limite = max(1, min(int(limite), 500))
    try:
        rows = _cache_calc(f"triagem_amarelos:{limite}", 3600, lambda: top_amarelos(limite))
    except (sqlite3.Error, OSError, ImportError, ValueError) as e:
        return JSONResponse(content={"ok": False, "indisponivel": True, "erro": str(e)[:200]})
    itens = [{k: r.get(k) for k in ("cnpj", "ug", "favorecido", "n_obs", "total_pago", "score", "resumo", "n_sancoes")}
             for r in rows]
    return JSONResponse(content={
        "ok": True, "n": len(itens), "itens": itens,
        "criterio": "grau 🟡 em pericia_fornecedor, reaplicado o critério do motor (grau_de + fora da bateria); "
                    "ordem = score × (1 + min(pago, R$ 1 bi)/R$ 100 mi) × 3 se há sanção federal",
        "ressalva": "zona cinzenta: indício a conferir, não acusação; o veredito humano é o que decide."})
