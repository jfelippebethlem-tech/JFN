# -*- coding: utf-8 -*-
"""_extrato_doe — leitura do extrato de contrato no Diário Oficial, com as letras espaçadas que o jornal traz."""
from datetime import date

import pytest

from compliance_agent.padroes import _extrato_doe as E

PAGINA = ("UNIVERSIDADE DO ESTADO EXTRATO DE CONTRATO I N S T R U M E N TO : Contrato 133/2026. PA R T E S : UERJ e NOTORIO REPR. E SERV. EM GERAL LTDA. O B J E TO : Prestação de serviços de "
          "produção e distribuição de refei- ções para o CAp-UERJ. PRAZO: 1 ano, contado a partir de 07/04/2026, limitado ao período necessário à contratação regular. VA L O R : R$ 6.498.488,64. "
          "DATA DA A S S I N AT U R A : 0 5 / 0 8 / 2 0 2 6 . F U N D A M E N TO : Lei nº 14.133, de 1º de abril de 2021. Processo nº SEI-260007/004424/2026. Id: 2750001 "
          "I N S T R U M E N TO : 2º Termo Aditivo ao Contrato nº 028/2025. PA R T E S : SEIOP e o Consórcio X. OBJETO: prorrogação. PRAZO: 90 (noventa) dias. DATA DE ASSINATURA: 12 de agosto de 2026 "
          "FUNDAMENTO: art. 111. PROCESSO Nº SEI-330001/001337/2025")


def test_le_os_campos_mesmo_com_letras_espacadas():
    a, b = E.extratos(PAGINA)
    assert (a["contrato"], a["assinatura"], a["processo"], a["valor"]) == ("133/2026", date(2026, 8, 5), "SEI-260007/004424/2026", 6498488.64)
    assert a["campos"]["PRAZO"].startswith("1 ano, contado a partir de 07/04/2026") and "refeições" in a["campos"]["OBJETO"]
    assert a["partes"] == "UERJ e NOTORIO REPR. E SERV. EM GERAL LTDA"
    assert (b["contrato"], b["assinatura"], b["termo"], b["ordinal"]) == ("28/2025", date(2026, 8, 12), True, 2) and a["termo"] is False


def test_extrato_colado_no_seguinte_para_no_rotulo_repetido():
    """IRM, 25/05/2026: o jornal juntou dois extratos; o prazo e o fundamento do segundo não podem entrar no primeiro."""
    t = ("INSTRUMENTO: Termo Aditivo ao Contrato nº 007/2023. PARTES: IRM e LOCADORA LTDA. OBJETO: prorrogação por mais 24 meses. PRAZO: 24 (vinte e quatro) meses. VALOR ESTIMADO: R$ 269.995,68. "
         "PRAZO: 1 (um) ano, a contar da emergência. DATA DE ASSINATURA: 22/05/2026. FUNDAMENTO: Art. 75, inciso VIII da Lei 14.133/2021. PROCESSO Nº SEI-150160/000001/2026")
    x = E.extratos(t)[0]
    assert x["assinatura"] is None and "75" not in x["texto"]


def test_aviso_de_outra_secretaria_nao_entra_no_extrato():
    t = ("INSTRUMENTO: Termo Aditivo do Contrato n° 001/2023 PARTES: O Estado e a Empresa Y S.A. OBJETO: Prorrogação pelo período de 60 dias a contar de 03/08/2026. Secretaria de Estado das Cidades "
         "SECRETARIA DE ESTADO DAS CIDADES AVISO torna-se público a CONTRATAÇÃO EMERGENCIAL DE EMPRESA")
    assert "EMERGENCIAL" not in E.extratos(t)[0]["texto"]


def test_duracao_e_data():
    assert E.dias("90 (noventa) dias") == 90 and E.dias("por mais 06 (seis) meses") == 183 and E.dias("1 (um) ano") == 365 and E.dias("conforme o termo") is None
    assert E.data("1º de abril de 2026") == date(2026, 4, 1) and E.data("31/02/2026") is None


def test_secretaria_em_maiusculas_nas_partes_nao_corta():
    t = "INSTRUMENTO: Contrato nº 49/2026 PARTES: SECRETARIA DE ESTADO DE POLÍCIA MILITAR e JMV LTDA. OBJETO: plataforma. DATA DA ASSINATURA: 09/02/2026 PROCESSO Nº SEI-350001/000001/2025. SECRETARIA DE ESTADO DE SAÚDE emergencial"
    x = E.extratos(t)[0]
    assert x["assinatura"] == date(2026, 2, 9) and "JMV" in x["partes"] and "emergencial" not in x["texto"]


def test_nome_de_pessoa_nao_sai():
    assert E.partes_publicas("CODERTE e FULANA DE TAL") == "contratado sem tipo de empresa no extrato (nome omitido)"
    assert E.partes_publicas("UERJ e NOTORIO REPR. E SERV. EM GERAL LTDA") == "UERJ e NOTORIO REPR. E SERV. EM GERAL LTDA" and "S/A" in E.partes_publicas("UENF e CEG RIO S/A")


def test_partes_com_hifen_de_quebra_e_contrato_sem_partes_nao_casa():
    """FSERJ 13/2021 («PA R - TES:») casava com termo da EMOP de mesmo número: as duas partes vinham vazias."""
    a = E.extratos("INSTRUMENTO: Contrato n° 013/2021. PA R - TES: Fundação Saúde e a empresa MEGABOR LTDA. VA - LOR TOTAL: R$ 155.494,00. PROCESSO Nº SEI-080007/005793/2020.")[0]
    assert a["partes"].endswith("MEGABOR LTDA") and a["valor"] == 155494.0
    assert not E.mesmo_contrato({**a, "partes": ""}, {**a, "partes": "", "processo": "SEI-170002/001128/2021"})


@pytest.mark.parametrize("a,b,igual", [
    ("DER/RJ e ORIENTE CONSTRUÇÃO CIVIL LTDA", "O DER/RJ e a Oriente Construção Civil Ltda", True),
    ("INSTITUTO VITAL BRAZIL S.A (IVB) e BETEL DO BRASIL SERVIÇOS DISTRIBUI- ÇÃO E IMPORTAÇÃO LTDA", "INSTITUTO VITAL BRAZIL S/A E BETEL DO BRA- SIL SERVIÇOS DISTRIBUIÇÃO E IMPORTAÇÃO LTDA", True),
    ("DER/RJ e NOVA ORIENTE CONSTRUÇÃO CIVIL LTDA", "INEA e a ORIENTE CONSTRUÇÃO CIVIL LTDA", False),
    ("SECRETARIA DE ESTADO DE SAÚDE e MULTIFARMA COMÉRCIO E REPRESENTA- CÕES LTDA", "INEA e a Empresa Simtech Representações Ltda", False),
    ("SECRETARIA DE ESTADO DE SAÚDE e LAPA TERCEIRIZAÇÕES E PLANEJAMENTO LTDA - EM RECUPERAÇÃO JUDICIAL", "RIOTRILHOS e a empresa OI S.A. - \"Em Recuperação Judicial”", False),
    ("FAETEC e AMD SERVIÇOS, INSTALAÇÕES E MANUTEN- ÇÃO LTDA", "Universidade Estadual do Norte Fluminense Darcy Ribeiro - UENF e NAVEBRAS SERVIÇOS E MANUTENÇÃO LTDA", False),
    ("SECRETARIA DE ESTADO DE SAÚDE e BREF GESTÃO EMPRESARIAL EIRELI", "Secretaria de Estado de Juventude e a Empresa Prime Consultoria e Assessoria Empresarial Ltda", False),
    ("Fundação Saúde do Estado do Rio de Janeiro e a empresa ABC REFRIGERAÇÃO EIRELI", "Empresa de Pesquisa Agropecuária e a Empresa INTELIGÊNCIA ARTIFICIAL TECNOLOGIA E REFRIGERAÇÃO EIRELI", False),
    ("UERJ/HUPE e CONTATTI COMÉRCIO E REPRESENTA- ÇÃO LTDA", "UERJ e a empresa DE SÁ SERVIÇOS LTDA", False),       # só o órgão em comum
    ("Fundação Saúde do Estado do Rio de Janeiro e a empresa MORAES E SOEIRO SERVIÇOS MÉDICOS LTDA", "ESTADO DO RIO DE JANEIRO pela SECRETARIA DE ES- TADO DE SAÚDE e PS SOLUÇÕES E COMERCIO LTDA", False),
    ("UERJ e ECOLD CLIMATIZAÇÃO E SERVIÇOS DE ENGE- NHARIA LTDA", "UERJ e a Empresa Ecold Climatização e serviços de Engenharia Ltda", True),
    ("UERJ e ELEVATOR MANUTENÇÃO E CONSERVAÇÃO DE ELEVADORES LTDA", "UERJ e a empresa ELEVATOR MANUTENÇÃO E CON- SERVAÇÃO DE ELEVADORES LTDA", True),
])
def test_mesmo_numero_e_empresas_de_nome_parecido(a, b, igual):
    x = {"contrato": "40/2021", "processo": None}
    assert E.mesmo_contrato({**x, "partes": a}, {**x, "partes": b}) is igual


def test_numero_do_processo_com_algarismos_espacados():
    """DER/RJ 13/2024, DOERJ de 29/08/2024: «PROCESSO Nº SEI-3 3 0 0 0 2 / 0 0 11 9 0 / 2 0 2 4»."""
    x = E.extratos("INSTRUMENTO: Contrato nº 013/2024. PARTES: DER/RJ e CONSÓRCIO X. FUNDAMENTAÇÃO LEGAL: Lei nº 14.133/21. PROCESSO Nº SEI-3 3 0 0 0 2 / 0 0 11 9 0 / 2 0 2 4 .")[0]
    assert x["processo"] == "SEI-330002/001190/2024"
