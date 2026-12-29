# -*- coding: utf-8 -*-
"""Vencimentos acima do teto, bolsas × salários nas universidades e pago sem dizer quem recebeu (29/12/2026). Só lê o que as rotinas gravaram."""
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


@router.get("/api/credor_sem_beneficiario")
def api_credor_sem_beneficiario():
    """Pago a credor genérico sem peça que mostre quem recebeu: situação por unidade gestora e a lista dos indícios. Os rótulos das
    contas pagas não saem daqui (só quantas são): a tela não mostra nome."""
    r = _ler("credor_sem_beneficiario.json")
    if r.status_code != 200:
        return r
    from compliance_agent import ugs
    d, nomes = json.loads(r.body), ugs.carregar()
    d["ugs"] = {ug: {**u, "nome": nomes.get(ug)} for ug, u in d["ugs"].items()}
    d["indicios"] = [{**{k: v for k, v in a.items() if k != "credores"}, "nome": nomes.get(a["ug"]), "n_contas": len(a["credores"])}
                     for a in d["indicios"]]
    return JSONResponse(d)
