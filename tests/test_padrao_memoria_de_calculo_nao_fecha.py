# -*- coding: utf-8 -*-
"""memoria_de_calculo_nao_fecha — SEI-260007/013202/2026: «6,77 x 4,75 x 70,00% = 32,15», quando a conta dá 22,51."""
from compliance_agent.padroes import memoria_de_calculo_nao_fecha as M

CERTAS = " ".join(f"{a},50 x 2,00 x 70,00% = {f'{(a + .5) * 1.4:.2f}'.replace('.', ',')}" for a in range(1, 21))


def test_positivo_fator_declarado_e_nao_aplicado():
    cs = M.contas("6,77 x 4,75 x 70,00% = 32,15 " + CERTAS + " 11,90 x 4,75 x 70,00% = 56,52")
    r = M.avaliar(cs)
    assert len(cs) == 22 and r["grau"] == "forte"
    assert sorted((c["produto"], c["lancado"]) for c in r["linhas"]) == [(22.51, 32.15), (39.57, 56.52)]


def test_negativo_arredondamento_fator_oculto_e_formula():
    assert M.avaliar(M.contas(CERTAS)) is None
    assert all(c["fecha"] for c in M.contas("0,33 x 0,33 x 100 = 11,11 30 X 8 X 2 X 70,00% X 1 = H 336,00 29 X 8 X 2 X 20,00% X 1 = H 92,80 1.200 x 2,5 = 3.000,00"))
    dobro = " ".join(f"{a},00 x 2,00 = {a * 4},00" for a in range(1, 21))                    # duas faces em todas as linhas: fator oculto
    assert M.avaliar(M.contas(dobro)) is None
    assert M.contas("(3,00 + 2,00 x 4,00 = 20,00") == []                                        # há soma antes
    assert M.avaliar(M.contas(CERTAS + " 6,77 x 4,75 x 70,00% = 12,15")) is None               # a menos não é achado
    assert M.avaliar(M.contas(CERTAS + " 4,00 x 0,40 = 9,60 52,00 x 8,00 x 11,02% = 108,87")) is None      # multiplicador que não está escrito
    meia = " 29,00 x 4,00 x 50,00% = 116,00 17,00 x 4,00 x 50,00% = 68,00"
    assert M.avaliar(M.contas(CERTAS + meia))["grau"] == "medio"                                   # 50% pode ser duas faces
    assert M.avaliar(M.contas(CERTAS + meia + " 3,00 x 5,00 = 30,00")) is None                     # outra linha prova o «vezes 2»
    assert M.contas("0,05 x 0,05 x 1,00 = 3,00") == []                                            # produto menor que um centavo não se compara
    assert M.contas("12,000 meses X 0,087% = 0,042")[0]["fator_ignorado"] is None                 # 070002/024121/2024: arredondamento de milésimo
