# -*- coding: utf-8 -*-
from compliance_agent import auxilios_uerj as U

PERMANENCIA = """À DAF,
Encaminhamos as Folhas de Pagamento referente ao mês de NOVEMBRO de 2026 da Bolsa Permanência da Educação
Básica CAP-UERJ no valor total de R$ 300,00, da
seguinte forma:

Bolsa Permanência CAP UERJ
1 aluno
R$ 100,00
Bolsa Permanência I Graduação – parte 1
2.079 alunos
R$ 200,00
Subtotal de estudantes da Graduação UERJ
2.079
Total do Proc. SEI-260006/051576/2026 da Bolsa Permanência
R$ 300,00
"""
TRANSPORTE = """Encaminhamos as Folhas de Pagamento referente ao AUXÍLIO TRANSPORTE de JANEIRO de 2026, da seguinte forma:
 AT GRADUAÇÃO COTA                       6.695 alunos                 R$ 2.009.700,00
 AT GRADUAÇÃO COTA EAD                      69 alunos                     R$ 3.450,00
               Total do Proc. SEI-260006/ 000167/2026 do Auxílio Transporte                           R$ 9,00
"""


def test_le_os_totais_nas_duas_formas_de_texto():
    p = U.ler_oficio(PERMANENCIA)
    assert p["mes"] == "2026-11" and p["confere"] is True
    assert [(i["programa"], i["alunos"], i["valor"]) for i in p["itens"]] == [("Bolsa Permanência", 1, 100.0), ("Bolsa Permanência", 2079, 200.0)]
    t = U.ler_oficio(TRANSPORTE)
    assert t["mes"] == "2026-01" and t["soma"] == 2013150.0 and t["confere"] is False        # total que não fecha sai marcado
    assert {i["programa"] for i in t["itens"]} == {"Auxílio Transporte"}


def test_lista_com_nome_de_aluno_nao_e_lida():
    assert U.ler_oficio("1\nFULANO DE TAL\nBolsista\n201910195311\n07/10/1999\n") is None and U.ler_oficio("") is None


def test_oficio_repetido_conta_uma_vez():
    o = {"processo": "P", **U.ler_oficio(PERMANENCIA)}
    (r,) = U.juntar([o, dict(o)])
    assert (r["alunos"], r["valor"]) == (2080, 300.0)
    assert U.juntar([o, {**o, "processo": "Q"}])[0]["alunos"] == 4160
