# -*- coding: utf-8 -*-
"""repactuacao_acima_da_convencao — DEGASE × MANUTEC contra o Corpo de Bombeiros, a mesma convenção RJ001023/2024."""
from compliance_agent.padroes import repactuacao_acima_da_convencao as M

DEGASE = ("em razão de convenção coletivo de trabalho relativo à 2024/2025, com número de registro no Ministério do Trabalho e Emprego RJ001023/2024. PARÁGRAFO ÚNICO ? O valor mensal do Contrato "
          "nº 008/2022 passa de R$ {} (cento e noventa e sete mil e cento e setenta e sete reais e cinquenta e cinco centavos) para R$ {} (duzentos e quarenta e quatro mil), a vigorar")
CBMERJ = ("repactuação embasada na Convenção Coletiva de Trabalho 2024/2025, registrada no MTE sob n° RJ 001023/2024 homologada (76596380). Este termo tem o valor total de R$ 27.260,16 (vinte e sete mil). "
          "O valor mensal passará de R$ {} (quarenta e um mil novecentos e oitenta e seis reais e cinquenta e seis centavos) para R$ {} (quarenta e quatro mil).")


def _a(modelo, de, para, processo="p"):
    return {**M.ler(modelo.format(de, para)), "processo": processo, "doc": "doc"}


PARES = [("41.986,56", "44.165,51"), ("79.936,23", "83.635,41"), ("116.165,16", "121.447,75")]


def test_positivo_degase_24_por_cento_contra_5_na_mesma_convencao():
    """SEI-030002/008733/2024 (89913020) × SEI-270003/000276/2025, 001532/2024 e 001549/2024."""
    d = _a(DEGASE, "197.177,55", "244.500,98")
    assert (d["alta"], d["registro"]) == (24.0, "RJ001023/2024")
    (r,) = M.julgar([d, d, *(_a(CBMERJ, *x) for x in PARES)])
    assert (r["grau"], r["pares"], r["mediana"]) == ("forte", 3, 4.63)


def test_medio_sem_outros_contratos_para_comparar():
    (r,) = M.julgar([_a(DEGASE, "197.177,55", "244.500,98")])
    assert r["grau"] == "medio" and r["mediana"] is None


def test_negativo_alta_normal_da_convencao():
    """SEI-270003/000276/2025, 78155452: 5,19%, e não 62% (o «valor total» do termo não é o valor de partida)."""
    assert _a(CBMERJ, *PARES[0])["alta"] == 5.19
    assert M.julgar([_a(CBMERJ, *x) for x in PARES]) == []


def test_negativo_sem_convencao_ou_parcela_contra_global():
    assert M.ler("reajuste pelo IPCA: o valor passará de R$ 100.000,00 (cem mil) para R$ 130.000,00") is None
    assert M.ler(CBMERJ.format("56.374,44", "702.165,36")) is None
