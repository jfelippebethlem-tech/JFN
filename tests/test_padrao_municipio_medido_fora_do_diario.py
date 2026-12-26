# -*- coding: utf-8 -*-
"""municipio_medido_fora_do_diario — Fab Mix (SEI-490001/001738/2025, docs 121250223 × 121250224)."""
from compliance_agent.padroes.municipio_medido_fora_do_diario import comparar, lugares_citados, lugares_medidos

MEMORIA = ("Rua Srg. Arnaldo Conceição Fernandes, Parque São Vicente - Belford Roxo 537,00 x 6,00 "
           "R. Srg. Valmor García Soares, Parque São Vicente - Belford Roxo 420,00 x 6,00 "
           "Rua Luciano Vaena, Vale do Ipê - Belford Roxo 225,00 x 7,00 ")


def test_positivo_fabmix_belford_roxo_fora_do_diario():
    r = comparar(lugares_medidos(MEMORIA), lugares_citados("RDO 001 Rua Eloi Teixeira, Queimados - RJ. Praça em Benfica, Rio de Janeiro"))
    assert r == (["BELFORD ROXO"], "medio")


def test_negativo_municipio_no_diario():
    assert comparar(lugares_medidos(MEMORIA), lugares_citados("Diário: serviços em BELFORD ROXO e Queimados")) is None


def test_diario_sem_lugar_nao_prova_ausencia():
    assert comparar(lugares_medidos(MEMORIA), lugares_citados("Diário: escavação e concretagem")) is None


def test_so_a_capital_no_diario_e_fraco_e_nome_de_rua_nao_conta():
    assert comparar(lugares_medidos(MEMORIA), lugares_citados("Av. Presidente Vargas, Rio de Janeiro"))[1] == "fraco"
    assert not lugares_medidos("Construtora X, Rua A, 10 - Belford Roxo CEP 26182-300 tel. 2222 " * 5)      # endereço da empresa
    assert not lugares_medidos("Rua Valença 100 m Rua Vassouras 200 m Rua Valença 30 m Rua Valença 40 m")
