# -*- coding: utf-8 -*-
"""26/12/2026: «8184,08» (sem ponto de milhar) era extraído da página, mas a leitura de CONFERÊNCIA não o reconhecia: nenhum
leitor o confirmava, e 767 documentos (502 processos) ficavam fora da perícia só por isso."""
import pytest

from compliance_agent.aplicacao.estagios import ocr_recorte as R
from compliance_agent.sei import ocr_ia_prova as P


@pytest.mark.parametrize("texto, norma", [
    ("8184,08", "8184.08"), ("8184.08", "8184.08"), ("8.184,08", "8184.08"), ("R$3722,30", "3722.30"),
    ("Qtde: 17076,00 Unidade: un", "17076.00"), ("(=) Valor documento R$ 1234567,89", "1234567.89"), ("39,07", "39.07"),
])
def test_valor_sem_milhar_se_confirma(texto, norma):
    assert R.confirma("valor", norma, texto)
    assert R.linhas_com({"linhas": [{"texto": texto, "bbox": [0, 0, 9, 9]}]}, "valor", norma)
    n = [{"tipo": "valor", "norma": norma, "literal": texto}]
    assert P.confirmar_numeros(n, {"leitura:tesseract": texto})[0]["estado"] == "confirmado"


@pytest.mark.parametrize("texto", [
    "8134,08", "18184,08", "8184,0", "8184,081", "18.184,08", "8184", "08184/08", "Processo 8184.08.2024", "12.8184,08"])
def test_numero_diferente_nao_confirma(texto):
    assert not R.confirma("valor", "8184.08", texto)
    n = [{"tipo": "valor", "norma": "8184.08", "literal": "8184,08"}]
    assert P.confirmar_numeros(n, {"leitura:tesseract": texto})[0]["estado"] != "confirmado"
