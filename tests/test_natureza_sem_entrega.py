# -*- coding: utf-8 -*-
"""Medição e atesto só se cobram de despesa que tem o que receber (26/12/2026: 58 dos 259 processos críticos eram
folha, diária, tributo, dívida ou auxílio)."""
import pytest

from compliance_agent import processo_360


def _nats(monkeypatch, *textos):
    monkeypatch.setattr(processo_360, "_texto_de", lambda pasta, d, teto=None: d["texto"])
    return processo_360._natureza_sem_entrega(None, [{"texto": t} for t in textos])


@pytest.mark.parametrize("texto,codigo", [
    ("Classificação Natureza 339014 - Diárias - Civil", "339014"),
    ("Natureza da Despesa: 3.1.90.11 - Vencimentos", "319011"),
    ("Natureza 329021 - Juros sobre a Dívida por Contrato", "329021"),
    ("Natureza 339047 - Obrigações Tributárias", "339047"),
])
def test_despesa_sem_entrega_e_reconhecida(monkeypatch, texto, codigo):
    assert _nats(monkeypatch, texto, "Despacho sem natureza") == [codigo]


@pytest.mark.parametrize("textos", [
    ["Natureza 339039 - Outros Serviços de Terceiros"],
    ["Natureza 449052 - Equipamentos"],
    ["Natureza 339093 - Indenizações e Restituições"],          # TAC: serviço sem contrato tem entrega a provar
    ["Natureza 335043 - Subvenções Sociais"],
    ["Natureza 339014 - Diárias", "Natureza 339039 - Serviços"],  # mista: a cobrança continua
    ["Ordem bancária sem natureza"],
    [],
])
def test_na_duvida_a_cobranca_continua(monkeypatch, textos):
    assert _nats(monkeypatch, *textos) == []
