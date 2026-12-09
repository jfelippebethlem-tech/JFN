# -*- coding: utf-8 -*-
"""folha_estado (GESPERJ) — helpers determinísticos (sem rede)."""
from compliance_agent.collectors import folha_estado as FE


def test_cpf_middle6_padrao_gesperj():
    # máscara real da API: "***.889.157-**" → middle-6 no padrão do projeto
    assert FE._cpf_middle6("***.889.157-**") == "XX889157XXX"


def test_cpf_middle6_invalido_vazio():
    assert FE._cpf_middle6("") == ""
    assert FE._cpf_middle6(None) == ""
    assert FE._cpf_middle6("***.88.157-**") == ""  # 5 dígitos ≠ middle-6
