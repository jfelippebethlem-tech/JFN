# -*- coding: utf-8 -*-
"""Emergência recontratada, emergência que esperou e prazo de edital, ligados ao E10 (perícia) e ao achados.db (página do processo)."""
import sqlite3

import pytest

from compliance_agent.aplicacao.detectores import emergencia_e_prazo as E
from compliance_agent.detectores import emergencia_e_prazo as T
from tests.test_emergencia_prazo import CHAGAS, ECO, IV, VIII
from tests.test_emergencia_prazo import _con as _emergencias
from tests.test_prazo_edital_pncp import L14
from tests.test_prazo_edital_pncp import _con as _certames

DOIS = [("0800070219712023", ECO, CHAGAS, "2023-12-22", None, None, IV), ("0800020103192024", ECO, CHAGAS, "2025-05-13", "2025-06-01", "2026-06-01", VIII)]
TERMO = (ECO, "01/08/2024", "31/08/2024")


def _e10(det, con, e9="E"):
    carga = det.carregar(con)
    for c in carga.itens:
        c["e9"] = e9
    return carga, det.detectar(carga.itens, carga.contexto)


def _com_processo(con):
    con.execute("ALTER TABLE compras_diretas_tcerj ADD COLUMN processo")
    con.execute("ALTER TABLE compras_diretas_tcerj ADD COLUMN unidade")
    con.execute("UPDATE compras_diretas_tcerj SET unidade='FSERJ', processo='SEI-'||substr(sei_norm,1,6)||'/'||substr(sei_norm,7,6)||'/'||substr(sei_norm,13)")
    return con


def _com_contrato(con):
    con.execute("CREATE TABLE contratos_tcerj(processo, num_contratacao, unidade)")
    con.executemany("INSERT INTO contratos_tcerj VALUES ('SEI-260007/000300/2025',?,'HUPE')", [("n1",), ("n2",)])
    return con


CURTO = ("Prestação de serviços de limpeza", "2025-03-07", "2025-03-07", "2025-03-18", L14)      # 7 dias úteis; serviço pede 10


def test_recontratada_e_espera_viram_indicio():
    con = _com_processo(_emergencias(DOIS, [TERMO]))
    _, (d,) = _e10(E.RECONTRATADA, con)
    assert (d.estado, d.processo, d.valores["anterior"]) == ("INDICIO", "SEI-080002/010319/2024", "0800070219712023")
    assert "não pagos" in d.observacao and "Lei 8.666/1993, que o inciso não cita" in d.observacao and {f.fonte for f in d.evidencias} == {"contratos_siga", "doerj_tac"}
    _, (d,) = _e10(E.ESPEROU, con)
    assert d.estado == "INDICIO" and d.valores["espera_minima_dias"] == 133


def test_espera_sem_termo_e_so_incerta():
    _, (d,) = _e10(E.ESPEROU, _com_processo(_emergencias(DOIS)))
    assert d.estado == "INCERTO" and "licitação" in d.motivo_estado


def test_prazo_curto_vira_indicio_com_destaque():
    carga, (d,) = _e10(E.PRAZO, _com_contrato(_certames(CURTO)))
    assert len(carga.itens) == 1 and d.estado == "INDICIO" and d.valores["destaque"] and "faltam 3" in d.observacao


def test_prazo_cumprido_nao_dispara():
    longo = ("Prestação de serviços de limpeza", "2025-03-07", "2025-03-07", "2025-04-07", L14)
    carga, ds = _e10(E.PRAZO, _com_contrato(_certames(longo)))
    assert len(carga.itens) == 1 and ds == []


@pytest.mark.parametrize("det, con", [(E.RECONTRATADA, lambda: _com_processo(_emergencias(DOIS))), (E.PRAZO, lambda: _com_contrato(_certames(CURTO)))])
def test_so_item_elegivel_e_a_conferencia_da_o_mesmo(det, con):
    con = con()
    carga, _ = _e10(det, con, "?:SEM_CNPJ")
    assert det.detectar(carga.itens) == [] and det.resumo(carga.itens, [])["achados_fora_da_e9"] == 1
    _, (d,) = _e10(det, con)
    c2 = det.carregar_grupo(con, det.grupo_de(d))
    for c in c2.itens:
        c["e9"] = "E"
    (d2,) = det.detectar(c2.itens, c2.contexto)
    assert (d2.chave, d2.estado, d2.entradas) == (d.chave, d.estado, d.entradas)


def test_grava_onde_a_pagina_do_processo_le_e_rebaixa_o_que_caiu():
    from compliance_agent.acervo import _variantes_estado
    from compliance_agent.varredura_orgaos import init_schema
    ca = sqlite3.connect(":memory:")
    init_schema(ca)
    assert T.gravar(_emergencias(DOIS, [TERMO]), ca) == {"EMG-RECONTRATADA": 1, "EMG-ESPEROU": 1, "EDITAL-PRAZO": 0}
    vs = _variantes_estado("SEI-080002/010319/2024")
    lidos = ca.execute(f"SELECT detector, status, motivo FROM achado_detector WHERE processo IN ({','.join('?' * len(vs))}) ORDER BY detector", vs).fetchall()
    assert [(a, b) for a, b, _ in lidos] == [("EMG-ESPEROU", "confirmado"), ("EMG-RECONTRATADA", "confirmado")] and "13/05/2025" in lidos[1][2]
    outro = [("0800070219712023", ECO, CHAGAS, "2022-12-22", None, None, IV), ("0800020999992024", ECO, CHAGAS, "2025-05-13", None, None, VIII)]
    T.gravar(_emergencias(outro), ca)
    assert ca.execute("SELECT status FROM achado_detector WHERE processo='SEI-080002/010319/2024' AND detector='EMG-RECONTRATADA'").fetchone() == ("descartado",)


def test_processo_com_lote_no_meio_e_gravado_nos_autos_de_base():
    """080002/010448/3/2024 no SIGA é o lote 3 do SEI-080002/010448/2024: 8 dos 17 fortes sumiam na gravação."""
    from compliance_agent.varredura_orgaos import init_schema
    lote = [("08000701733612023", ECO, CHAGAS, "2023-12-22", None, None, IV), ("08000201044832024", ECO, CHAGAS, "2025-05-13", None, None, VIII)]
    assert T.processo_sei("SEI-080002/010448/3/2024") == "SEI-080002/010448/2024" and T.processo_sei("sem número") is None
    ca = sqlite3.connect(":memory:")
    init_schema(ca)
    assert T.gravar(_emergencias(lote), ca)["EMG-RECONTRATADA"] == 1
    (proc, motivo), = ca.execute("SELECT processo, motivo FROM achado_detector WHERE detector='EMG-RECONTRATADA'")
    assert proc == "SEI-080002/010448/2024" and "SEI-080007/017336/2023" in motivo


def test_por_padrao_so_grava_o_sinal_sem_pedir_ia(monkeypatch):
    from compliance_agent.aplicacao.detectores import SO_SINAL
    from compliance_agent.fluxo import expandir as X
    assert {E.RECONTRATADA.ID, E.ESPEROU.ID, E.PRAZO.ID} <= SO_SINAL
    monkeypatch.setattr(X, "_con_achados", lambda _p: pytest.fail("não devia nem abrir o banco"))
    assert X._gerar("conferir", {"rodada": f"{E.ESPEROU.ID}:todos"}) == []
