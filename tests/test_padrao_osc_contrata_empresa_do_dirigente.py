# -*- coding: utf-8 -*-
"""osc_contrata_empresa_do_dirigente — a entidade paga empresa do próprio dirigente. Nomes e CPFs fictícios."""
from compliance_agent import pericia_retorno as R
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import osc_contrata_empresa_do_dirigente as P

SOCIO = ("FULANO EXEMPLO DE TAL", "***456789**", "Sócio-Administrador", "20220712")
RELACAO = C.norm("RELAÇÃO NOMINAL DE DIRIGENTES NOME: Fulano Exemplo de Tal CARGO: Presidente ENDEREÇO: Rua A, 1 CPF: 123.456.789-00")


def test_positivo_dirigente_na_relacao_dos_autos():
    e = P.elo([SOCIO], [], [("doc 40", RELACAO)])
    assert e["cargo"] == "presidente" and e["fonte"] == "doc 40"


def test_positivo_dirigente_no_qsa_da_entidade():
    assert P.elo([SOCIO], [("FULANO EXEMPLO DE TAL", "***456789**", "Diretor", "20200101")], [])["cargo"] == "Diretor"


def test_negativo_homonimo_ou_cpf_ausente():
    assert P.elo([SOCIO], [("FULANO EXEMPLO DE TAL", "***111222**", "Diretor", "")], []) is None
    assert P.elo([SOCIO], [], [("doc 40", RELACAO.replace("456.789", "111.222"))]) is None
    assert P.elo([("FULANO EXEMPLO DE TAL", "", "Sócio", "")], [], [("doc 40", RELACAO)]) is None


def test_linhas_da_relacao_de_pagamentos_somam_por_empresa():
    t = ("12.2 ALFA PRODUCOES LTDA 11.222.333/0001-81 E607 24/11/2025 162 28/11/2025 R$ 10.800,00 - Executar 1.1.3 BETA 44.555.666/0001-00 R$ 4.800,00 "
         "12.2 ALFA PRODUCOES LTDA 11.222.333/0001-81 E608 164 04/12/2025 R$ 1.200,00 GAMA 77.888.999/0001-00")
    d = P.empresas_do_papel(t)
    assert d["11222333"]["valor"] == 12000.0 and d["44555666"]["valor"] == 4800.0 and d["77888999"]["valor"] == 0.0


def test_papel_separa_pagamento_cotacao_e_mera_citacao():
    assert P.papel("Relação de Pagamentos (136536330)") == P.papel("Documentos fiscais (136538208)") == "pagamento"
    assert P.papel("Orçamento (116917632)") == "cotacao"
    for t in ("Relatório 3 (120960881)", "Atestado de CAPACIDADE TÉCNICA", "Relatório de Prestação de Contas", "Termo de Parceria Minuta"):
        assert P.papel(t) is None, t


def test_achado_traz_cargo_e_nunca_o_nome():
    a = P._achado("SEI-1/1/2026", "11222333", "ALFA LTDA", P.elo([SOCIO], [], [("doc 40", RELACAO)]),
                  [{"papel": "cotacao", "doc": "doc 9", "trecho": "x", "valor": 0.0}, {"papel": "pagamento", "doc": "doc 2", "trecho": "y", "valor": 12000.0}])
    assert a["grau"] == "forte" and "R$ 12.000,00" in a["prova"] and "12/07/2022" in a["prova"]
    assert "fulano" not in str(a).lower() and "456" not in str(a)


def test_a_pericia_conhece_a_regra():
    assert P.ID in R.ASSUNTO["S4"]
