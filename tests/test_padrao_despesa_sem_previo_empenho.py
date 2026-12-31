# -*- coding: utf-8 -*-
"""despesa_sem_previo_empenho — Cobrape (SEI-070002/004385/2024) × pareceres que citam a norma."""
from compliance_agent.padroes.despesa_sem_previo_empenho import achado_do_periodo, confissoes, fim_do_periodo, ne_posterior, periodo_ja_encerrado


def test_positivo_confissao_cobrape():
    t = ("JUSTIFICATIVA DE DESPESAS SEM PREVIO EMPENHO\nO pagamento da 33ª medição à COMPANHIA BRASILEIRA DE PROJETOS "
         "E EMPREENDIMENTOS, está sendo efetuado sem seu prévio empenho devido à natureza crítica")
    assert confissoes(t)
    assert confissoes("referente ao período de 01/01/2026 até 16/01/2026, pois no período não existia o prévio empenho")


def test_negativo_texto_normativo():
    assert confissoes("Quanto à reserva orçamentária é vedada a realização de despesa sem prévio empenho ou acima do "
                      "limite dos créditos orçamentários concedidos, nos termos dos arts. 59 e 60") == []
    assert confissoes("o Art. 60 veda qualquer realização de despesas sem prévio empenho, qual já atendido") == []


def test_positivo_ne_original_posterior_a_nf():
    nes = {"2026NE08145": {"data": "2026-05-14", "reforco": False, "reforco_de": None, "doc": 46, "titulo": "NE"}}
    nfs = [{"data": "2026-05-04", "doc": 54, "titulo": "NF", "trecho": ""}]
    assert ne_posterior(nes, nfs)["ne"]["numero"] == "2026NE08145"


def test_negativo_ne_original_anterior_e_reforco_sozinho():
    nes = {"2026NE03993": {"data": "2026-03-30", "reforco": False, "reforco_de": None, "doc": 45, "titulo": "NE"},
           "2026NE08145": {"data": "2026-05-14", "reforco": False, "reforco_de": None, "doc": 46, "titulo": "NE"}}
    nfs = [{"data": "2026-05-04", "doc": 54, "titulo": "NF", "trecho": ""}]
    assert ne_posterior(nes, nfs) is None
    so_reforco = {"2025NE14975": {"data": "2025-07-21", "reforco": True, "reforco_de": None, "doc": 24, "titulo": "NE"}}
    assert ne_posterior(so_reforco, [{"data": "2025-06-10", "doc": 18, "titulo": "NF", "trecho": ""}]) is None


def _ne(obs, emissao="10/02/26", numero="2026NE00051", natureza="339039"):
    return (f"Nota de Empenho Identificação Unidade Gestora Documento Emissão 324200 - FUNDACAO\n{numero}\n{emissao} Credor 1 - X Valor 43.042,43 (Quarenta) "
            f"Classificação Natureza {natureza} - Outros Município Rio de Janeiro Observação {obs} Produtos Produto Descrição x Tipificação A despesa é "
            "pré-existente? Não Emitido/contabilizado por Y em 10/02/26")


def test_positivo_ne_declara_periodo_encerrado():
    p = periodo_ja_encerrado(_ne("Abastecimento de água, COMPETÊNCIA JANEIRO DE 2026."))
    assert (p["numero"], p["fim"].isoformat(), p["valor"]) == ("2026NE00051", "2026-01-31", "43.042,43")
    for obs, fim in (("Competência Agosto e Setembro de 2026", "2026-09-30"), ("MESES DE MAIO À AGOSTO DE 2026", "2026-08-31"), ("competência Jul/2024", "2024-07-31"),
                     ("no período de 01/01 a 31/03/2026", "2026-03-31"), ("referência 04/2026", "2026-04-30"), ("Competência 12 a 31 de Maio de 2024", "2024-05-31"),
                     ("referente ao mês de março", "2026-03-31"), ("COMPETÊNCIA: 1 A 15 DE DEZEMBRO DE 2024", "2024-12-15"), ("PERÍODO: 01 A 15/12/2024", "2024-12-15"), ("REFEIÇÕES - OUTUBRO/2025 ( 01 A 09/10/2025 )", "2025-10-09"),
                     ("Vigência 01/01/2026 a 31/12/2026, competência março/2026", "2026-03-31")):
        assert fim_do_periodo(obs, 2026)[0].isoformat() == fim, obs
    nes = {"2026NE00051": {"data": "2026-02-10", "reforco": False, "doc": 40, "titulo": "NE", "periodo": p}}
    a = achado_do_periodo("SEI-310003/000068/2026", nes, "autos")
    assert a["grau"] == "medio" and "10 dias antes" in a["prova"] and "doc 40" in a["prova"]
    nes["2026NE00010"] = {"data": "2026-01-20", "reforco": False, "doc": 5, "titulo": "NE", "periodo": None}
    assert achado_do_periodo("SEI-310003/000068/2026", nes, "autos")["grau"] == "fraco"


def test_negativo_periodo_corrente_decreto_repasse_e_tac():
    for obs in ("Competência fevereiro de 2026", "MESES DE JANEIRO A DEZEMBRO DE 2026", "Obra no Estado do Rio de Janeiro, DECRETO Nº 49.509 DE 14 DE JANEIRO DE 2026",
                "Conforme Resolução de 16 de janeiro de 2026", "CTT 187/2023 VIG 15/01/25 A 14/01/26", "CTT Nº 213/2022 DE 29/01/2025 A 28/01/2026", "Competência dezembro de 2025", "Termo de Ajuste de Contas, competência janeiro de 2026", ""):
        assert periodo_ja_encerrado(_ne(obs)) is None, obs
    assert periodo_ja_encerrado(_ne("Competência janeiro de 2026", natureza="334041")) is None
    assert periodo_ja_encerrado(_ne("Competência janeiro de 2026", emissao="10/22/26")) is None
    assert achado_do_periodo("x", {"2026NE1": {"data": "2026-02-10", "reforco": True, "doc": 1, "titulo": "NE", "periodo": None}}, "autos") is None
