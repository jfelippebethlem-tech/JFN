# -*- coding: utf-8 -*-
"""1/12/2026: o painel mostrava «dado 23/11» com idade 0 — a idade da visão `fontes_frescor` era a da hora em que o
E15 materializou. Parado o E15, a idade congela e tudo parece fresco. A rota recalcula idade e estado NA LEITURA."""
import json
from datetime import datetime, timedelta, timezone

from starlette.responses import Response

from rotas import investigacao as I

AGORA = datetime(2026, 12, 2, 12, 0, tzinfo=timezone(timedelta(hours=-3)))


def _corpo():
    return {"ok": True, "fontes": [
        {"fonte": "SIAFE · OB orçamentária (dado)", "ultimo": "2026-11-23", "detalhe": "data da OB mais nova",
         "idade_dias": 0, "estado": "ok"},
        {"fonte": "Folha · Executivo estadual (GESPERJ)", "esfera": "estado", "ultimo": "2026-09-01",
         "detalhe": "competência mais nova (folha mensal)", "idade_dias": 0, "estado": "ok"},
        {"fonte": "PCRJ", "ultimo": None, "detalhe": "erro: x", "idade_dias": None, "estado": "critico"}]}


def test_idade_e_estado_recalculados_com_a_regua_de_cada_fonte():
    f = I._frescor_na_leitura(_corpo(), AGORA)["fontes"]
    assert (f[0]["idade_dias"], f[0]["estado"]) == (9, "atencao")        # 3/10 dias
    assert (f[1]["idade_dias"], f[1]["estado"]) == (92, "critico")       # folha: 45/75 dias
    assert (f[2]["idade_dias"], f[2]["estado"]) == (None, "critico")     # INDISPONÍVEL ≠ 0


def test_rota_recalcula_a_visao_e_mantem_os_cabecalhos(monkeypatch):
    velha = Response(content=json.dumps(_corpo()), media_type="application/json",
                     headers={"X-JFN-Visao": "fontes_frescor", "X-JFN-Visao-Gerado-Em": "1"})
    monkeypatch.setattr(I, "_visao", lambda nome: velha)
    r = I.api_fontes_frescor()
    d = json.loads(r.body)
    assert d["fontes"][0]["idade_dias"] >= 9 and d["fontes"][0]["estado"] != "ok"
    assert r.headers["X-JFN-Visao"] == "fontes_frescor"
