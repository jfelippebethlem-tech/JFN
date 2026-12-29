# -*- coding: utf-8 -*-
"""Vencimentos acima do teto e bolsas × salários nas universidades (29/12/2026). Só lê o que a rotina `teto_orgaos` gravou."""
from __future__ import annotations

import json

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from compliance_agent.collectors.arquivos import dir_dados

router = APIRouter()


def _ler(arquivo: str) -> JSONResponse:
    try:
        return JSONResponse({"ok": True, **json.loads((dir_dados() / arquivo).read_text(encoding="utf-8"))})
    except (OSError, ValueError) as e:
        return JSONResponse({"ok": False, "erro": f"ainda não calculado ({type(e).__name__})"}, status_code=503)


@router.get("/api/teto")
def api_teto():
    """Quem passou do teto: por órgão e mês, por classe no último mês, por unidade do Executivo e por pessoa ao longo do tempo."""
    return _ler("teto_orgaos.json")


@router.get("/api/universidades/bolsas")
def api_universidades_bolsas():
    """Bolsas, auxílios e salários pagos por UERJ, UENF e FAPERJ, por ano e programa, e os processos onde pedir a relação de nomes."""
    return _ler("bolsas_universidades.json")
