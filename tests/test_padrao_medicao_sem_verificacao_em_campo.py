# -*- coding: utf-8 -*-
"""medicao_sem_verificacao_em_campo — Axial (SEI-330001/002077/2025, nota técnica SEI 121765167)."""
from compliance_agent.padroes.medicao_sem_verificacao_em_campo import confissao

AXIAL = ("Relatório de medições: 1ª medição. Diante da expressiva quantidade de contratos acompanhados simultaneamente, não houve "
         "tempo hábil para verificação integral\nem campo de todos os serviços declarados nesta etapa, razão pela qual a análise "
         "realizada se apoia, de forma preponderante, nos documentos apresentados pela contratada.")


def test_positivo_axial():
    assert confissao(AXIAL)


def test_negativo_vistoria_feita():
    assert not confissao("Atestamos que os serviços da 3ª medição foram verificados em campo pela comissão em 30/01/2026.")
    assert not confissao("Na medição não foram verificadas divergências em campo.")


def test_negativo_frase_fora_de_medicao():
    assert not confissao("Não houve tempo hábil para verificação em campo do endereço da licitante.")
