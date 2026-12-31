# -*- coding: utf-8 -*-
"""errata_sem_reabrir_prazo — Instituto Rio Metrópole (positivo) e as erratas que não contam."""
from datetime import date

from compliance_agent.padroes import errata_sem_reabrir_prazo as M

ASS = " Documento assinado eletronicamente por Fulano de Tal, Presidente, em {}, às 21:33, conforme horário oficial de Brasília"
IRM = ("ERRATA 01 LICITAÇÃO POR PREGÃO ELETRÔNICO Nº 002/2024, que tem como objeto o “SERVIÇOS DE RESTAURAÇÃO”. Comunicamos aos interessados as alterações efetuadas no Edital: "
       "Anexo II – Planilha Orçamentária – Item 3.07 – ALTERADO Item 13.6 - Relevância Técnica - Alterado Onde se lê: 13.6.1 - A comprovação de aptidão através da apresentação de atestados "
       "técnicos deverá ser exigida para os itens de maior relevância listados a seguir Leia-se: 13.6.1 - A comprovação deverá ser exigida para os itens b), c), e) e f), no mínimo de 40% dos "
       "quantitativos estabelecidos na Planilha Orçamentária. Informamos, ainda, que o prazo estipulado para a realização do certame em referência não sofreu alteração." + ASS.format("08/04/2024"))
ATA = "Ata de realização do Pregão Eletrônico nº 002/2024 Às 11:00 (onze horas) horas do dia 10 de abril de 2024, reuniram-se a Pregoeira e membros da Equipe de Apoio"


def _julga(errata, *docs, proc="SEI-150005/000005/2024", publicacao=False):
    an, re_, at = set(), set(), set()
    for d in docs:
        a, r, s = M.datas(d, proc, publicacao)
        an, re_, at = an | a, re_ | r, at | s
    return M.julgar(errata, an, re_, at)


def test_positivo_irm_errata_dois_dias_antes():
    """SEI-150005/000005/2024: errata 71801125 e ata 74253921."""
    e = M.ler_errata(IRM)
    assert e["em"] == date(2024, 4, 8) and e["manteve"] and e["muda"] == ["habilitação", "planilha, quantidade ou valor"]
    r = _julga(e, ATA)
    assert (r["sessao"], r["dias"], r["pela_ata"]) == (date(2024, 4, 10), 2, True)
    assert M.grau({**r, "muda": e["muda"]}) == "forte"


def test_fraco_so_o_modo_do_lance():
    """SEI-080001/029394/2024, 101968257: lance pelo valor total em vez do unitário, assinada em 06/06/2025; sessão em 09/06/2025."""
    e = M.ler_errata("ERRATA AO EDITAL Pregão Eletrônico nº 126/25 Onde se lê: 5.5 O lance deverá ser ofertado pelo valor unitário do item. Leia-se: 5.5 O lance deverá ser ofertado "
                     "pelo valor total do item. Os demais itens do Edital permanecem inalterados." + ASS.format("06/06/2025"))
    r = _julga(e, "Ata de Sessão Pública PREÂMBULO No dia 09/06/2025 10:04:10, o pregoeiro(a), e a Equipe de Apoio")
    assert M.grau({**r, "muda": e["muda"]}) == "fraco"


def test_negativo_so_a_data_erro_formal_e_credenciamento():
    quadro = ("A abertura da presente licitação dar-se-á em sessão pública, conforme indicado abaixo: Data da realização do Pregão {} 09h30min Processo nº SEI-270005/000349/2024 "
              "Tipo MENOR PREÇO POR LOTE Prazo para impugnação 03 (três) dias úteis ")
    so_data = ("ERRATA Nº 001 AO EDITAL DE PREGÃO ELETRÔNICO N.º 018/2025, que tem por objeto a AQUISIÇÃO DE VIATURAS, da seguinte forma: 1. FICA ALTERADO O ITEM 6.1 DO EDITAL ONDE SE LÊ: 6.1 "
               + quadro.format("15 09 2025") + "LEIA-SE: 6.1 " + quadro.format("19 09 2025") + "AS DEMAIS DISPOSIÇÕES PERMANECEM INALTERADAS" + ASS.format("17/09/2025"))
    assert M.ler_errata(so_data) is None                                                           # SEI-270005/000349/2024, 114157547
    assert M.ler_errata("ERRATA ao Edital do Pregão Eletrônico n.º 42/2022: Fica substituído o percentual de insalubridade do Termo de Referência. Tal alteração se dá por erro meramente "
                        "formal de digitação" + ASS.format("12/08/2022")) is None                  # SEI-270042/000192/2021, 37724948
    assert M.ler_errata(IRM.replace("PREGÃO ELETRÔNICO", "EDITAL DE CREDENCIAMENTO")) is None


def test_negativo_digitacao_no_par():
    assert M.ler_errata("ERRATA AO EDITAL do Pregão Eletrônico nº 1/25 Onde se lê: 3.1 Conforme o Termo de Referencia, a contratada entregara o material no local indicado pelo orgao gestor da ata "
                        "Leia-se: 3.1 Conforme o Termo de Referência, a contratada entregará o material no local indicado pelo órgão gestor da ata." + ASS.format("08/04/2024")) is None


def test_negativo_prazo_reaberto_e_sessao_suspensa_no_dia():
    """SEI-080002/000344/2024: errata 105599926 em 29/07/2025, sessão desse dia suspensa, nova abertura em 15/08/2025."""
    e = {**M.ler_errata(IRM), "em": date(2025, 7, 29)}
    assert _julga(e, "Data/Hora de Abertura da Sessão - 15/08/2025 14:05:00", "No dia 29/07/2025 14:06:53, o pregoeiro(a)") is None
    assert _julga(e, "NOVA DATA DE ABERTURA: 15/08/2025, às 9h", "No dia 01/08/2025 14:06:53, o pregoeiro(a)") is None


def test_negativo_aviso_vizinho_na_pagina_do_diario():
    pagina = "PREGÃO Nº 9/24 DATA DE ABERTURA: 10/04/2024 PROCESSO Nº SEI-270042/001325/2021 " + "x " * 900 + "PREGÃO Nº 2/24 PROCESSO Nº SEI-150005/000005/2024"
    assert _julga(M.ler_errata(IRM), pagina, publicacao=True) is None


def test_concorrencia_da_8666_conta_30_dias_corridos():
    assert M.minimo("errata da concorrencia nacional 006/2023, lei federal 8.666/93") == (30, "dias corridos")
    assert M.minimo("errata da concorrencia eletronica 001/2025, lei 14.133") == (8, "dias úteis")


def test_negativo_data_de_assinatura_impossivel_nao_conta():
    assert M.ler_errata(IRM.replace("08/04/2024", "08/04/2222")) is None
