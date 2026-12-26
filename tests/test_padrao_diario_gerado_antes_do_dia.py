# -*- coding: utf-8 -*-
"""diario_gerado_antes_do_dia — Fab Mix (SEI-490001/001738/2025, doc SEI 121250224)."""
import json
from datetime import date

from compliance_agent.padroes import diario_gerado_antes_do_dia as D

CORPO = "SERVIÇOS EXECUTADOS: escavação de vala, assentamento de meio-fio e lançamento de concreto na rua principal. " * 3
FABMIX = ("D:20251210150739-03'00'", "D:20251210150739-03'00'")


def _paginas(dias, rotulo="DATA {}"):
    return [f"DIÁRIO DE OBRA INÍCIO DO CONTRATO: 05/12/2025 FIM DO CONTRATO: 30/11/2026 {rotulo.format(d)} {CORPO}" for d in dias]


def test_positivo_fabmix_pdf_de_10_12_relata_ate_19_12():
    dias = D.dias_relatados(_paginas([f"{d:02d}/12/25" for d in range(3, 20)]))
    assert dias[0] == date(2025, 12, 3) and dias[-1] == date(2025, 12, 19) and len(dias) == 17
    r = D.avaliar(*FABMIX, dias)
    assert r["grau"] == "forte" and len(r["dias"]) == 9


def test_negativo_diario_gerado_depois_do_ultimo_dia():
    dias = D.dias_relatados(_paginas([f"{d:02d}/11/2025" for d in range(1, 31)], "CONDIÇÕES CLIMÁTICAS: {}"))
    assert len(dias) == 30 and D.avaliar("D:20251203090000", "D:20251203090000", dias) is None


def test_datas_de_contrato_e_pagina_em_branco_nao_sao_dia():
    assert D.dias_relatados([f"INÍCIO DO CONTRATO: 05/12/2025 PRAZO 30/11/2026 {CORPO}", "DATA 19/12/2025"]) == []


def test_modelo_da_sehis_com_processo_entre_o_rotulo_e_o_dia():
    assert D.dias_relatados([f"RDO 001 DATA PROCESSO: SEI-490001/001323/2024 19/09/25 {CORPO}"]) == [date(2025, 9, 19)]


def test_reaberto_depois_e_medio_e_um_dia_so_e_erro_de_digitacao():
    dias = [date(2025, 9, d) for d in range(1, 31)]
    assert D.avaliar("D:20250926", "D:20251002", dias)["grau"] == "medio"
    assert D.avaliar("D:20250715", "D:20250715", [date(2025, 6, 1), date(2025, 8, 8)]) is None


def test_sem_arquivo_de_metadados_e_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "METADADOS", tmp_path / "nao_ha.jsonl")
    assert D.varrer()["cobertura"]["estado"] == "INDISPONÍVEL"


def test_varrer_le_a_coleta(tmp_path, monkeypatch):
    f = tmp_path / "m.jsonl"
    base = {"processo": "490001/001738/2025", "doc": "sei:121250224", "titulo": "Diário de Obras (121250224)", "com_texto": True}
    f.write_text("\n".join(json.dumps(x) for x in (
        {**base, "cri": FABMIX[0], "mod": FABMIX[1], "dias": [f"2025-12-{d:02d}" for d in range(3, 20)]},
        {**base, "cri": "", "mod": "", "dias": ["2025-12-19"]})), encoding="utf-8")
    monkeypatch.setattr(D, "METADADOS", f)
    monkeypatch.setattr(D.C, "pago", lambda k: None)
    monkeypatch.setattr(D.C, "info_credor", lambda k: {})
    r = D.varrer()
    assert len(r["achados"]) == 1 and r["funil"]["sem_data_interna"] == 1 and "9 dia(s)" in r["achados"][0]["prova"]
