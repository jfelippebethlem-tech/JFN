# -*- coding: utf-8 -*-
"""ato_durante_sancao — contrato, prorrogação ou acréscimo assinado com a empresa sob sanção em vigor."""
import sqlite3

import pytest

from compliance_agent.padroes import ato_durante_sancao as P

TCU = {"cadastro": "CEIS", "categoria": "Declaração de Inidoneidade com prazo determinado", "data_inicio": "2025-11-26", "data_fim": "2026-11-26",
       "orgao": "TRIBUNAL DE CONTAS DA UNIAO", "uf": "DF", "processo": "1/2019", "fundamentacao": "LEI 8443 - ART. 46"}
TCE = {"cadastro": "CEIS", "categoria": "Impedimento/proibição de contratar com prazo determinado", "data_inicio": "2024-05-06", "data_fim": "2027-05-05",
       "orgao": "TRIBUNAL DE CONTAS DO ESTADO DO RIO DE JANEIRO", "uf": "RJ", "fundamentacao": "LEI 10520 - ART. 7º", "esfera_sancionador": "ESTADUAL",
       "abrangencia": "Em todos os Poderes da Esfera do órgão sancionador", "processo": None}
PARANA = {**TCE, "orgao": "SECRETARIA DE ESTADO DA ADMINISTRACAO", "uf": "PR"}
IV87 = {**TCU, "orgao": "CONTROLADORIA-GERAL DA UNIAO", "fundamentacao": "LEI 8666 - ART. 87, IV", "abrangencia": "Todas as Esferas em todos os Poderes", "esfera_sancionador": "FEDERAL"}
CNPJ = "11.111.111/0001-91"
RAIZ = "11111111"


def _termo(corpo, data="05 de outubro de 2026", cnpj=CNPJ):
    return f"SEGUNDO TERMO ADITIVO AO CONTRATO Nº 015/2024 entre o ESTADO e a EMPRESA FICTICIA LTDA, CNPJ nº {cnpj}. CLÁUSULA PRIMEIRA: {corpo}\nRio de Janeiro, {data}.\n"


PRORROGA = _termo("fica prorrogado o prazo de vigência por 12 (doze) meses, com reajuste")


@pytest.fixture
def autos(monkeypatch):
    """Monta os autos: {título: texto}."""
    def f(**textos):
        ds = [{"i": n, "titulo": t.replace("_", " "), "caminho": "x", "texto": x} for n, (t, x) in enumerate(textos.items())]
        monkeypatch.setattr(P.C, "ler", lambda d, teto=None: d["texto"])
        monkeypatch.setattr(P.C, "eh_termo_aditivo", lambda d: "ditivo" in d["titulo"])
        return ds
    return f


def test_positivo_prorrogacao_dentro_da_inidoneidade_do_tcu(autos):
    a, = P.atos_dos_autos(autos(Termo_Aditivo=PRORROGA), {RAIZ: [TCU]})
    assert (a["tipo"], a["data"], a["que"]) == ("prorrogação", "2026-10-05", "inidônea")
    assert P.grau(a["que"], a["tipo"], False) == "medio"      # não alcança o Estado: nunca forte


def test_positivo_impedimento_do_estado_sem_consulta_e_forte(autos):
    a, = P.atos_dos_autos(autos(Termo_Aditivo=PRORROGA), {RAIZ: [TCE]})
    assert a["que"] == "alcança" and P.grau(a["que"], a["tipo"], False) == "forte"


def test_positivo_cisao_passa_o_contrato_da_sancionada_a_outra(autos):
    a, = P.atos_dos_autos(autos(Termo_Aditivo=_termo("alteração da pessoa jurídica contratada em razão de cisão parcial", "29 de julho de 2024")), {RAIZ: [TCE]})
    assert a["tipo"] == "sucessão" and P.grau(a["que"], a["tipo"], False) == "medio"


@pytest.mark.parametrize("sancao, data, que", [
    (IV87, "2026-01-10", "alcança"), (TCE, "2026-01-10", "alcança"), (TCU, "2026-01-10", "inidônea"), ({**IV87, "orgao": TCU["orgao"]}, "2026-01-10", "inidônea"),
    (PARANA, "2026-01-10", None), (TCE, "2024-05-05", None), (TCE, "2027-05-06", None),
    ({**TCE, "data_fim": None}, "2026-01-10", None),                         # «com prazo determinado» sem o fim: não se afirma
])
def test_alcance_e_vigencia(sancao, data, que):
    r = P.alcance([sancao], data)
    assert (r[0] if r else None) == que


@pytest.mark.parametrize("corpo", ["fica formalizada a rescisão amigável", "o apostilamento do reajuste", "a supressão de 10% do valor", "fica concedido o reajuste de preços"])
def test_negativo_ato_que_nao_renova_o_vinculo(autos, corpo):
    assert P.atos_dos_autos(autos(Termo_Aditivo=_termo(corpo)), {RAIZ: [TCE]}) == []


def test_negativo_ato_fora_da_sancao_ou_de_outra_empresa(autos):
    assert P.atos_dos_autos(autos(Termo_Aditivo=_termo("fica prorrogado o prazo", "05 de outubro de 2023")), {RAIZ: [TCE]}) == []
    assert P.atos_dos_autos(autos(Termo_Aditivo=_termo("fica prorrogado o prazo", cnpj="22.222.222/0001-91")), {RAIZ: [TCE]}) == []


def test_negativo_pagina_do_diario_guardada_como_termo(autos):
    """02/01/2027: aviso de multa à Cruz Vermelha na mesma página do extrato de outra empresa (SEI-030001/069402/2024, doc 1)."""
    pagina = _termo("fica prorrogado o prazo", cnpj="22.222.222/0001-91") + "\nId: 2530346\nSECRETARIA DE ESTADO DE SAÚDE AVISO NOTIFICA a OUTRA, CNPJ nº " + CNPJ + " da decisão\nId: 2530347\n"
    assert P.pagina_do_diario("ANO L- Nº 143 - PARTE | SEGUNDA-FEIRA - 5 DEAGOSTO DE 2024 30 DIÁRIO")                         # OCR do SEI-030001/006332/2024
    assert P.pagina_do_diario(pagina) and P.atos_dos_autos(autos(Termo_Aditivo=pagina), {RAIZ: [TCE]}) == []
    assert P.atos_dos_autos(autos(Termo_Aditivo=_termo("fica prorrogado o prazo") + "\nId: 2530347"), {RAIZ: [TCE]})      # termo com o extrato ao pé continua valendo


def test_negativo_copia_de_contrato_de_outro_ano(autos):
    t = f"CONTRATO Nº 015/2021 que celebram o ESTADO e a EMPRESA, CNPJ nº {CNPJ}.\nDocumento assinado eletronicamente por Servidor, em 10/10/2026, às 10:00"
    assert P.atos_dos_autos(autos(Contrato=t), {RAIZ: [TCE]}) == []


def test_contrato_escaneado_sem_data_usa_o_extrato_do_diario(autos):
    ctt = f"CONTRATO Nº 192/2022 que fazem o ESTADO e a EMPRESA, CNPJ nº {CNPJ}. Rio de Janeiro, __ de novembro"
    extrato = "INSTRUMENTO: Termo de Contrato nº 192/2022. PARTES: Estado e Empresa. DATA DA ASSINATURA: 30/11/2022. GESTOR"
    s = {**TCU, "data_inicio": "2022-11-01", "data_fim": "2027-11-01"}
    a, = P.atos_dos_autos(autos(Anexo_CTT_192_assinado=ctt, Anexo_IOERJ_CTT_192=extrato), {RAIZ: [s]})
    assert (a["data"], a["que"], a["contrato"]) == ("2022-11-30", "inidônea", "192/2022")
    assert P.atos_dos_autos(autos(Anexo_CTT_192_assinado=ctt, Anexo_IOERJ=extrato.replace("192/2022", "191/2022")), {RAIZ: [s]}) == []


def test_consulta_nos_autos_nao_se_le_na_clausula_do_contrato(autos):
    assert P.consulta_nos_autos(autos(Contrato="a sanção será registrada no CEIS e no CNEP", Parecer="nada consta"))[0] is False
    assert P.consulta_nos_autos(autos(Despacho="realizada a consulta ao CEIS, nada consta"))[0] is True
    assert P.consulta_nos_autos(autos(Certidão_CEIS=""))[0] is True
    assert P.consulta_nos_autos([])[0] is None
    assert P.consulta_nos_autos(autos(Ata_de_abertura="em 10/05/2021 foi feita a consulta ao CEIS"), "2024-05-06")[0] is False      # anos antes da sanção
    assert P.consulta_nos_autos(autos(Anexo="CNPJ 22.222.222/0001-91, CEIS: nada consta"), raiz=RAIZ)[0] is False                       # de outra licitante
    assert P.consulta_nos_autos(autos(Anexo=f"CNPJ {CNPJ}, CEIS: nada consta"), raiz=RAIZ)[0] is True


def test_grau_cai_com_consulta_base_ou_data_incerta():
    assert P.grau("alcança", "contrato", True) == "fraco"
    assert P.grau("alcança", "contrato", None) == "medio"
    assert P.grau("alcança", "contrato", False, dos_autos=False) == "medio"
    assert P.grau("alcança", "contrato", False, data_incerta=True) == "fraco"


def test_decorrido_do_siga_nao_diz_quando_acabou():
    assert P._da_siga("Impedimento", "23/02/2024", "SEPM", "Decorrido") is None
    assert P._da_siga("Impedimento", "23/02/2024", "SEPM", "Vigente")["data_inicio"] == "2024-02-23"


def test_sancao_vencida_continua_conhecida():
    con = sqlite3.connect(":memory:")
    assert P.alcance(P.sancoes(con)["10981677"], "2026-10-05")[0] == "inidônea"      # a semente do yaml
    cols = "cpf_cnpj, cadastro, categoria, data_inicio, data_fim, orgao, uf, fundamentacao, processo, abrangencia, esfera_sancionador, data_publicacao"
    con.execute(f"CREATE TABLE sancoes_federais ({cols})")
    con.execute(f"CREATE TABLE sancoes_federais_vencidas ({cols}, saiu_em)")
    con.execute(f"INSERT INTO sancoes_federais_vencidas ({cols}) VALUES ({','.join('?' * 12)})", ("11111111000191", *(TCE.get(c) for c in cols.split(", ")[1:])))
    assert P.alcance(P.sancoes(con)[RAIZ], "2026-01-10")[0] == "alcança"
