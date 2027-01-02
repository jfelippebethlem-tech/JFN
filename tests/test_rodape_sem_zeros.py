# -*- coding: utf-8 -*-
"""Rodapé de página do SEI no meio da frase: sai também quando o processo está escrito sem os zeros do sequencial."""
import pytest

from compliance_agent.padroes._aditivos_comum import sem_rodape


@pytest.mark.parametrize("numero", ["040014/001296/2024", "040014/1296/2024", "040014/7/2024"])
def test_rodape_sai_com_e_sem_zeros(numero):
    texto = f"acréscimo de 20% do\nTermo Aditivo 79635048         SEI SEI-{numero} / pg. 1\nvalor do contrato"
    assert sem_rodape(texto) == "acréscimo de 20% do\n\nvalor do contrato"


def test_citacao_do_processo_no_texto_fica():
    texto = "conforme o SEI SEI-040014/1296/2024, à folha 3\nvalor do contrato"
    assert sem_rodape(texto) == texto
