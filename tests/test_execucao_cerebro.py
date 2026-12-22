# -*- coding: utf-8 -*-
"""O atesto FAZ SENTIDO? — sinais dos autos × leitura da perícia (eixo «execucao» do laudo), conciliados."""
from __future__ import annotations

import pytest

from compliance_agent import execucao_cerebro as EC


def _eixo(pontos=None, achados=(), estado="PROPOSTA"):
    return {"estado": estado, "pontos": pontos or {}, "achados": list(achados), "lacunas": ["boletim de medição"]}


def _achado(ponto, grau=1, estado="VERIFICADO"):
    return {"ponto": ponto, "grau": grau, "estado": estado, "citacao": "de acordo", "descricao": "atesto genérico"}


@pytest.mark.parametrize("eixo,grau", [
    (None, "pendente"),
    (_eixo({"X2": "conforme", "X4": "conforme", "X5": "conforme", "X6": "nao_se_aplica"}), "verde"),
    (_eixo({"X2": "conforme", "X4": "indeterminado"}), "pendente"),          # ponto não aferido nunca vira verde
    (_eixo({"X2": "nao_se_aplica"}), "pendente"),
    (_eixo({"X2": "conforme"}, estado="INCERTO"), "pendente"),
    (_eixo({"X5": "desconforme"}, [_achado("X5")]), "amarelo"),
    (_eixo({"X6": "desconforme"}, [_achado("X5"), _achado("X6", 2)]), "vermelho"),
    (_eixo({"X2": "conforme"}, [_achado("X1", 2)]), "verde"),                # fiscal designado não é o sentido do atesto
    (_eixo({"X5": "desconforme"}, [_achado("X5", 2, "PENDENTE")]), "pendente"),   # citação não conferida não acusa
])
def test_grau_da_leitura(eixo, grau):
    assert EC.coerencia_do_laudo(eixo)["grau"] == grau


_ALERTA = "Ordem Bancária 2025OB800123 no valor de R$ 480.000,00. A nota fiscal foi cancelada após a emissão. Atesto. "


def test_conciliacao_nunca_silencia_o_alarme_objetivo():
    r = EC.avaliar_execucao(_ALERTA, _eixo({"X2": "conforme", "X5": "conforme"}))
    assert (r["grau_det"], r["grau_llm"], r["grau"]) == ("vermelho", "verde", "vermelho") and r["divergencia"]


def test_leitura_pendente_nao_tinge_o_objetivo():
    r = EC.avaliar_execucao(_ALERTA, None)
    assert r["grau_llm"] is None and r["grau"] == r["grau_det"]
