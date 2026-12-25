# -*- coding: utf-8 -*-
"""A decisão do julgamento, que fica no fim da ata, tem de chegar ao modelo (25/12/2026)."""
from compliance_agent.detectores import coletor_ata, coletor_edital
from compliance_agent.direcionamento_cerebro import _KW_ATA, _trechos_relevantes

FIM = "A empresa Alfa foi inabilitada por falta de atestado e a Beta foi declarada vencedora após recurso."
ATA = "Ata da sessão. " + "O licitante enviou proposta e lance. " * 800 + FIM


def test_decisao_do_fim_entra_e_respeita_o_tamanho():
    t = _trechos_relevantes(ATA, _KW_ATA, 6000)
    assert "inabilitada" in t and "vencedora" in t and len(t) <= 6200


def test_texto_curto_vai_inteiro_e_sem_palavra_vai_o_comeco():
    assert _trechos_relevantes("curto", _KW_ATA, 100) == "curto"
    assert _trechos_relevantes("x" * 5000, _KW_ATA, 1200) == "x" * 1200


def test_extratores_mandam_o_fim_do_documento():
    visto = []
    coletor_ata._llm_extrair_decisoes([{"fonte": "ata", "texto": ATA}], lambda p, s: visto.append(p) or "{}")
    edital = "Considerações gerais do órgão. " * 900 + "O valor estimado é de R$ 1.234,00, na modalidade pregão."
    coletor_edital._llm_extrair(["valor_estimado"], [{"fonte": "edital", "texto": edital}], lambda p, s: visto.append(p) or "{}")
    assert "inabilitada" in visto[0] and "R$ 1.234,00" in visto[1]
