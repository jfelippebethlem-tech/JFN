# -*- coding: utf-8 -*-
"""encargo_patronal_cobrado_sem_recolher — SEI-420001/004990/2025 (116679409 × 116679419), SEI-080002/003706/2026 (124989192 × 124997157) e SEI-080002/015010/2026."""
from compliance_agent.padroes import encargo_patronal_cobrado_sem_recolher as E

PLANILHA = ("Faturamento CNPJ 35.824.741/0001-71 2.2 GPS, FGTS e outras contribuições Percentual (%) Valor (R$) A INSS 20,00% R$ 430,66 B Salário Educação 2,50% R$ 53,83 C SAT R$ - "
            "D SESC ou SESI 1,50% R$ 32,30 E SENAI - SENAC 1,00% R$ 21,53 F SEBRAE 0,60% R$ 12,92 G INCRA 0,20% R$ 4,31 H FGTS 8,00% R$ 172,26")
PLANILHA_ANDEF = ("27.763.754/0001-50 A - IV - 1 Contribuição ao Instituto Nacional do Seguro Social (INSS) 431,20 20,00% B - IV - 1 Contribuição ao Serviço Social do Comércio (SESC) ou da "
                  "Indústria (SESI) - 0,00% E - IV - 1 Salário Educação - 0,00% F - IV - 1 Contribuição ao Fundo de Garantia (FGTS) 172,48 8,00%")
SO_SEGURADO = ("Documento de Arrecadação de Receitas Federais 35.824.741/0001-71 FORNECIMENTO LTDA Período de Apuração Janeiro/2026 1082 CONTR PREV DESCONTA SEGURADO-EMPREGADO/AVULSO "
               "4.453,21 4.453,21 01 CP SEGURADOS - EMPREGADOS/AVULSO PA:01/2026 Vencimento:20/02/2026 Totais 4.453,21 4.453,21")
COMPLETA = SO_SEGURADO + " 1138 CONTR PREVIDENCIÁRIA EMPREGADOR/EMPRESA 9.000,00 01 CP PATRONAL 1170 CP TERCEIROS - SALÁRIO EDUCAÇÃO 1.125,00"
RECIBO = ("Recibo de Entrega da Declaração de Débitos e Créditos Tributários Federais - DCTFWeb CNPJ/CPF 35.824.741/0001-71 Período de apuração 03/2025 Contribuição Previdenciária Segurados "
          "R$ 607.345,15 R$ 0,00 Contribuição Previdenciária Patronal R$ 1.510.085,96 R$ 0,00 Contribuição para Outras Entidades e Fundos R$ 400.506,49 R$ 0,00")


def _proc(p, guias, planilhas):
    return {"processo": p, "guias": [{**g, "doc": "g"} for t in guias if (g := E.guia(t))], "planilhas": [{**x, "doc": "p"} for t in planilhas if (x := E.planilha(t))]}


def test_le_a_guia_e_a_planilha():
    assert E.guia(SO_SEGURADO) == {"cnpj": "35824741000171", "pa": "01/2026", "segurado": 4453.21, "patronal": False, "zerado": False, "simples": False, "pis_folha": False}
    assert E.guia(COMPLETA)["patronal"] and E.guia(RECIBO)["patronal"]
    assert not E.guia(SO_SEGURADO + " 1162 CP PATRONAL - RETENÇÃO LEI 9.711/98 219,31 219,31 01 CP PATRONAL - RETENÇÃO LEI 9.711/98")["patronal"]   # retida de fornecedor dela: 420001/003822/2025
    residual = SO_SEGURADO + " " + RECIBO.replace("607.345,15", "93.370,68").replace("1.510.085,96", "219,31").replace("400.506,49", "0,00")                          # recibo 106668522, SEI-420001/003822/2025
    assert not E.guia(residual)["patronal"]                                                              # patronal menor que metade da parte do empregado não é a cota de 20%
    assert E.planilha(PLANILHA) == {"cnpjs": {"35824741000171"}, "inss": 430.66, "terceiros": True,
                                     "postos": [{"preco": None, "quantidade": None, "encargos": 555.55}]}
    assert E.planilha(PLANILHA_ANDEF) == {"cnpjs": {"27763754000150"}, "inss": 431.20, "terceiros": False, "postos": []}


def test_positivo_cobra_vinte_por_cento_e_so_recolhe_a_parte_do_empregado():
    (a,) = E.montar([_proc("SEI-080002/003706/2026", [SO_SEGURADO], [PLANILHA])], {})
    assert a["grau"] == "forte" and a["cnpj"] == "35824741000171" and "430,66" in a["prova"]
    (b,) = E.montar([_proc("SEI-420001/004990/2025", [SO_SEGURADO.replace("35.824.741/0001-71", "27.763.754/0001-50")], [PLANILHA_ANDEF])], {})
    assert b["grau"] == "medio"                                                                          # sem terceiros na planilha, a retenção de 11% ainda pode explicar


def test_negativo_empresa_que_mostra_a_patronal_em_qualquer_processo():
    so = _proc("SEI-080002/000001/2026", [SO_SEGURADO], [PLANILHA])
    assert E.montar([so, _proc("SEI-080002/000002/2026", [COMPLETA], [])], {}) == []
    assert E.montar([so, _proc("SEI-080002/000003/2026", [RECIBO], [])], {}) == []                                        # IDESI, SEI-080002/007288/2025: declara a patronal e a compensa
    assert E.montar([_proc("SEI-4", [SO_SEGURADO], [])], {}) == []                                       # não cobrou o encargo
    assert E.montar([_proc("SEI-5", [SO_SEGURADO], [PLANILHA.replace("35.824.741/0001-71", "11.111.111/0001-11")])], {}) == []        # planilha de outra empresa
    assert E.montar([_proc("SEI-5", [SO_SEGURADO], [PLANILHA.replace("35.824.741/0001-71", "")])], {"SEI-5": {"35824741000171"}}) != []  # sem CNPJ, vale o credor da OB


def test_planilha_de_pesquisa_de_precos_nao_entra():
    assert E._TIT_PLANILHA.search("Faturamento com Composição de Custo de Mão de Obra") and not E._e_planilha("Pesquisa de Preços do Processo SEI-080002/000408/2024 - 1")


HEAL = ("PC PRODUÇÕES 21.072.857/0001-97 TÉCNICOS DE RADIOLOGIA 28 R$ 10.060,14 R$ 281.684,06 B SUPERVISOR 1 R$ 15.910,67 R$ 15.910,67 A INSS 20,00% R$ 960,33 B Salário Educação 2,50% "
        "R$ 120,04 C SAT 3% R$ 144,05 D SESC ou SESI 1,50% R$ 72,02 E SENAI - SENAC 1,00% R$ 48,02 F SEBRAE 0,60% R$ 28,81 G INCRA 0,20% R$ 9,60 H FGTS 8,00% R$ 384,13 C Tributos SIMPLES "
        "NACIONAL 8,65% R$ 870,20 Valor Total por Empregado R$ 10.060,14 A INSS 20,00% R$ 1.557,53 B Salário Educação 2,50% R$ 194,69 C SAT 3% R$ 233,63 D SESC ou SESI 1,50% R$ 116,81 "
        "E SENAI - SENAC 1,00% R$ 77,88 F SEBRAE 0,60% R$ 46,73 G INCRA 0,20% R$ 15,58 H FGTS 8,00% R$ 623,01 Valor Total por Empregado R$ 15.910,67")
DCTF_HEAL = ("RELATÓRIO DA DECLARAÇÃO COMPLETA - DCTFWeb CNPJ 21.072.857/0001-97 Período apuração 05/2024 Classificação Tributária 1-Empresa enquadrada no regime de tributação Simples com "
             "tributação previdenciária substituída Código da Receita 1082-01 Descrição CP SEGURADOS Contribuição Previdenciária Segurados R$ 10.166,04 R$ 0,00 Contribuição Previdenciária "
             "Patronal R$ 0,00 R$ 0,00 Contribuição para Outras Entidades e Fundos R$ 0,00 R$ 0,00")


def test_positivo_recibo_zerado_e_valor_por_mes():
    (a,) = E.montar([_proc("SEI-080002/015423/2024", [DCTF_HEAL], [HEAL + " " + HEAL])], {})
    assert a["grau"] == "forte" and a["valor_mes"] == 40963.21 and a["postos"] == 29 and a["quantidade_conhecida"]
    assert "outras entidades R$ 0,00" in a["prova"] and "Simples" in a["prova"]


def test_patronal_de_outro_ano_nao_apaga_o_ano_do_simples():
    completa = RECIBO.replace("35.824.741/0001-71", "21.072.857/0001-97")
    heal = _proc("SEI-080002/015423/2024", [DCTF_HEAL], [HEAL])
    (a,) = E.montar([heal, _proc("SEI-080002/010073/2026", [completa.replace("03/2025", "03/2026")], [])], {})          # 2026: saiu do Simples, doc 129944007
    assert a["competencia"] == "05/2024" and "só para o ano do recibo" in a["prova"]
    assert E.montar([heal, _proc("SEI-080002/000001/2024", [completa.replace("03/2025", "11/2024")], [])], {}) == []      # no mesmo ano, apaga
    sem_mes = completa.replace("Período de apuração 03/2025", "")
    assert E.montar([heal, _proc("SEI-080002/000001/2025", [sem_mes], [])], {}) == []                                   # sem mês: vale o ano do processo e o anterior
    assert len(E.montar([heal, _proc("SEI-080002/023243/2026", [sem_mes], [])], {})) == 1
