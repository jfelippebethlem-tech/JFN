# -*- coding: utf-8 -*-
"""ratificacao_depois_da_ob — SEI-150013/000410/2025: ato 131407620 (08/05/2026) × 2026OB00357 (04/05/2026)."""
from datetime import date

from compliance_agent.padroes import ratificacao_depois_da_ob as R

ATO = ("DESPACHO E ATO DE RATIFICAÇÃO Encaminha-se o presente para RATIFICAÇÃO pela autoridade superior competente. PROCESSO Nº SEI-50013/000410/2025 – RATIFICO a "
       "INEXIGIBILIDADE DE LICITAÇÃO em favor da CIBELAE – Corporación Iberoamericana de Loterías y Apuestas de Estado, para o pagamento da anuidade, no valor de US$ 2.550,00, "
       "com fundamento no inciso I do art. 74, da Lei nº 14.133/2021. Documento assinado eletronicamente por Fulana, Presidenta, em 08/05/2026, às 16:01, conforme")
OB = {"numero": "2026OB00357", "valor": 12826.50, "dia": date(2026, 5, 4), "credor": "RF0013806", "nome": "CORPORACION IBEROAMERICANA DE LOTERIAS Y APOSTAS DE ES."}


def test_positivo_ob_quatro_dias_uteis_antes_do_ato():
    r = R.julgar([{**R.ler(ATO), "doc": "131407620"}], [], [OB])
    assert (r["dias"], r["grau"], r["obs"]) == (4, "forte", [OB])


def test_autorizacao_anterior_baixa_o_grau():
    aut = R.autorizacao("AUTORIZO a contratação direta e a despesa. Documento assinado eletronicamente por Fulana, Presidenta, em 20/08/2025, às 10:00")
    assert aut == date(2025, 8, 20)
    assert R.julgar([{**R.ler(ATO), "doc": "1"}], [aut], [OB])["grau"] == "medio"
    assert R.julgar([{**R.ler(ATO), "doc": "1"}], [date(2026, 5, 6)], [OB])["grau"] == "forte"                       # autorização também posterior à OB


def test_ato_que_autoriza_publicado_no_pncp_antes_da_ob_baixa_o_grau():
    """SEI-150013/000410/2025, 131358683: a página do PNCP traz o «Ato que autoriza a Contratação Direta» divulgado em 19/09/2025, sete meses antes da OB."""
    pncp = R.autorizacao("Ato que autoriza a Contratação Direta nº 07493/202/2025 Última atualização 19/09/2025 Modalidade da contratação: Inexigibilidade Tipo: Ato que autoriza a "
                         "Contratação Direta Registro de preço: Não Data de divulgação no PNCP: 19/09/2025 Situação: Divulgada no PNCP")
    assert pncp == date(2025, 9, 19)
    assert R.julgar([{**R.ler(ATO), "doc": "1"}], [pncp], [OB])["grau"] == "medio"
    assert R.autorizacao("Modalidade: Pregão - Eletrônico Tipo: Edital Data de divulgação no PNCP: 19/09/2025") is None


def test_negativo_ordem_certa_outro_credor_republicacao_e_minuta():
    ato = {**R.ler(ATO), "doc": "1"}
    assert R.julgar([ato], [], [{**OB, "dia": date(2026, 5, 7)}]) is None                                            # um dia: tempo de assinar e enviar
    assert R.julgar([ato], [], [{**OB, "nome": "LIGHT SERVICOS DE ELETRICIDADE SA", "credor": "60444437000146"}]) is None
    assert R.julgar([ato, {**ato, "em": date(2025, 9, 1)}], [], [OB]) is None                                        # vale a primeira ratificação
    assert R.ler(ATO.replace("RATIFICO a", "RETIFICO a publicação em que RATIFICO a")) is None
    assert R.ler(ATO.split("Documento assinado")[0]) is None                                                         # sem assinatura e sem data


def test_ratificacao_anterior_sem_assinatura_no_texto_ou_so_no_diario_oficial():
    """SEI-050002/000102/2025: o ato de 16/06/2025 (102985056) está sem a linha da assinatura; o de 12/06/2026 (134321322) só o repete."""
    fecho = R.ler("Processo nº SEI E-050002/000102/2025 - RATIFICO a dispensa de licitação em favor da PRIME CONSULTORIA. Rio de Janeiro, 16 de junho de 2025 Fulano Diretor Presidente")
    diario = R.ler("Id: 2656397 DESPACHO DO DIRETOR PRESIDENTE DE 16/06/2025 *PROCESSO Nº SEI-050002/000102/2025 - RATIFICO a dispensa de licitação em favor da PRIME CONSULTORIA. Id: 1 "
                   + "RETIFICAÇÃO D.O. de 10/06/2025 " + "x " * 9000, "050002/000102/2025")
    assert fecho["em"] == diario["em"] == date(2025, 6, 16)
    assert R.ler("DESPACHO DE 16/06/2025 PROCESSO Nº SEI-010001/000001/2025 - RATIFICO a dispensa de licitação. " + "x " * 9000, "050002/000102/2025") is None      # ato de outro processo


def test_credor_pelo_cnpj():
    ato = R.ler("RATIFICO a dispensa em favor da empresa ALFA, CNPJ 12.345.678/0001-95, art. 75, VIII. Documento assinado eletronicamente por Beltrano, Diretor, em 08/05/2026, às 9:00")
    assert R.julgar([{**ato, "doc": "1"}], [], [{**OB, "credor": "12345678000195", "nome": "OUTRO NOME LTDA"}])["dias"] == 4


def test_ato_anterior_que_nao_se_consegue_datar_suspende_o_julgamento(monkeypatch, tmp_path):
    """SEI-180001/000032/2026: há ato (127057803) e publicação (127900124) antes da ratificação datada de 06/11/2026 (146079880)."""
    textos = {"38": "ATO DE INEXIGIBILIDADE ilegível", "201": ATO}
    monkeypatch.setattr(R.C, "ler", lambda p, m, d, teto=None: textos[d["n"]])
    monkeypatch.setattr(R.C, "numero_doc", lambda d: "doc " + d["n"])
    sel = [{"n": "38", "i": 38, "titulo": "Ato de Inexigibilidade de Licitação 127057803"}, {"n": "201", "i": "201", "titulo": "Publicação de Ratifico (146079880)"}]
    assert R._do_processo(tmp_path / "180001_000032_2026", {}, sel) == ([], {"processos_com_ratificacao_assinada": 0, "ato_anterior_sem_data": 1})
    assert len(R._do_processo(tmp_path / "180001_000032_2026", {}, sel[1:])[0]) == 1
    minuta = [{**sel[0], "titulo": "Ato de Inexigibilidade de Licitação Minuta (1)"}, sel[1]]
    assert len(R._do_processo(tmp_path / "180001_000032_2026", {}, minuta)[0]) == 1


def test_ob_muito_anterior_nao_e_forte():
    velha = {**OB, "dia": date(2025, 10, 1)}                                                            # contrato que já corria: SEI-050002/000121/2023
    assert R.julgar([{**R.ler(ATO), "doc": "1"}], [], [velha])["grau"] == "medio"
