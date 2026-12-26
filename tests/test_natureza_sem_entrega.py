# -*- coding: utf-8 -*-
"""Medição e atesto só se cobram de despesa que tem o que receber (26/12/2026: 58 dos 259 processos críticos eram
folha, diária, tributo, dívida ou auxílio)."""
import pytest

from compliance_agent import processo_360


def _nats(monkeypatch, *textos):
    monkeypatch.setattr(processo_360, "_texto_de", lambda pasta, d, teto=None: d["texto"])
    return processo_360._natureza_sem_entrega(None, [{"texto": t} for t in textos])


@pytest.mark.parametrize("texto,codigo", [
    ("Classificação Natureza 339014 - Diárias - Civil", "339014"),
    ("Natureza da Despesa: 3.1.90.11 - Vencimentos", "319011"),
    ("Natureza 329021 - Juros sobre a Dívida por Contrato", "329021"),
    ("Natureza 339047 - Obrigações Tributárias", "339047"),
])
def test_despesa_sem_entrega_e_reconhecida(monkeypatch, texto, codigo):
    assert _nats(monkeypatch, texto, "Despacho sem natureza") == [codigo]


@pytest.mark.parametrize("textos", [
    ["Natureza 339039 - Outros Serviços de Terceiros"],
    ["Natureza 449052 - Equipamentos"],
    ["Natureza 339093 - Indenizações e Restituições"],          # TAC: serviço sem contrato tem entrega a provar
    ["Natureza 335043 - Subvenções Sociais"],
    ["Natureza 339014 - Diárias", "Natureza 339039 - Serviços"],  # mista: a cobrança continua
    ["Ordem bancária sem natureza"],
    [],
])
def test_na_duvida_a_cobranca_continua(monkeypatch, textos):
    assert _nats(monkeypatch, *textos) == []


@pytest.mark.parametrize("credores,esperado", [
    (["Aae Ce Santos Dias", "Associação de Apoio à Escola Rondonia"], True),
    (["Aae Ce Santos Dias", "Nbc Empreendimentos Ltda"], False),       # um fornecedor no meio: cobra o atesto
    (["Aae - Metalpartes Produtos E Servicos Ltda"], False),           # empresa com a sigla no nome
    ([], False),
])
def test_repasse_a_escola_pede_prestacao_de_contas(monkeypatch, tmp_path, credores, esperado):
    import sqlite3
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("create table ob_orcamentaria_siafe (processo, nome_credor, numero_ob, data_emissao, data_emissao_iso, status, status_envio)")
    con.executemany("insert into ob_orcamentaria_siafe values ('SEI-030001/000001/2024',?,'2024OB00001','02/01/2024','2024-01-02','Contabilizado','Processado e Pago')",
                    [(c,) for c in credores])
    con.commit()
    con.close()
    monkeypatch.setattr(processo_360, "_DB", db)
    assert processo_360._so_repasse_a_escola("030001/000001/2024") is esperado


@pytest.mark.parametrize("credores,esperado", [
    (["294200"], True),                          # UG da Fundação Saúde
    (["294200", "11222333000181"], False),       # um fornecedor no meio: cobra o atesto
    (["CG0014021"], False),                      # credor genérico não diz quem recebeu
    ([], False),
])
def test_repasse_a_unidade_do_estado_nao_tem_medicao(monkeypatch, credores, esperado):
    monkeypatch.setattr(processo_360, "_credores_pagos", lambda n, coluna: credores)
    monkeypatch.setattr(processo_360, "_e_ente_publico", lambda c: False)
    assert processo_360._so_transferencia_publica("080007/002208/2021") is esperado


BANCO = "Natureza 339039 - Outros Serviços Valor Serviços de Terceiros - Pessoa Jurídica 40 - DESPESAS BANCÁRIAS 194"
DESCENTRALIZADO = "Natureza 339039 - Outros Serviços 98 - REGIME EM DESEMBOLSO DESCENTRALIZADO - ÓRGÃOS ESTADUAIS"
SUPRIMENTO = "Natureza 339030 - Material de Consumo Valor Suprimento de Fundos 94 - DESPESAS MIÚDAS DE PRONTO PAGAMENTO"


@pytest.mark.parametrize("textos,esperado", [
    (["Natureza 339048 - Outros Auxílios", BANCO], ["339048", "tarifa bancária"]),        # aluguel social e a tarifa do banco
    (["Natureza 319011 - Vencimentos", "Natureza 339092 - Exercícios Anteriores"], ["319011"]),
    (["Natureza 339092 - Exercícios Anteriores"], []),                                    # sozinho pode ser fornecedor
    (["Natureza 339048 - Outros Auxílios", "Natureza 339039 - Serviços"], []),
])
def test_tarifa_e_exercicio_anterior_nao_quebram_a_folha(monkeypatch, textos, esperado):
    assert _nats(monkeypatch, *textos) == esperado


@pytest.mark.parametrize("textos,esperado", [
    (["Natureza 336045 - Subvenções Econômicas"], ["336045"]),
    (["Natureza 335043 - Subvenções Sociais"], ["335043"]),
    (["Natureza 339000 - A definir", DESCENTRALIZADO], ["regime descentralizado"]),
    ([DESCENTRALIZADO, "Natureza da Despesa: 339039.98"], ["regime descentralizado"]),
    ([SUPRIMENTO], ["adiantamento"]),
    ([DESCENTRALIZADO, "Natureza 339039 - Outros Serviços"], []),      # um serviço comum no meio: cobra o atesto
    (["Natureza 339093 - Indenizações e Restituições"], []),
    (["Natureza 339000 - A definir"], []),
    ([], []),
])
def test_repasse_se_prova_com_prestacao_de_contas(monkeypatch, textos, esperado):
    monkeypatch.setattr(processo_360, "_texto_de", lambda pasta, d, teto=None: d["texto"])
    assert processo_360._natureza_de_repasse(None, [{"texto": t} for t in textos]) == esperado


@pytest.mark.parametrize("cnaes,esperado", [
    (["3514000"], True), (["3600601", "3514000"], True),
    (["6110803"], False),                    # Infovia: contrato de dados, tem o que atestar
    (["3514000", "4120400"], False), ([None], False), ([], False),
])
def test_conta_de_concessionaria(monkeypatch, cnaes, esperado):
    from compliance_agent import credor_institucional
    monkeypatch.setattr(processo_360, "_credores_pagos", lambda n, coluna: [str(i) for i in range(len(cnaes))])
    monkeypatch.setattr(credor_institucional, "_receita", lambda c: ("2062", cnaes[int(c)]))
    assert processo_360._so_concessionaria("030002/000001/2026") is esperado


def test_dotacao_do_contrato_juntado_nao_e_a_natureza_do_pagamento(monkeypatch):
    """100001/002142/2026: a subvenção (336045) dos trens traz anexo o contrato da bilhetagem, com dotação 3390.39."""
    monkeypatch.setattr(processo_360, "_texto_de", lambda pasta, d, teto=None: d["texto"])
    ob = {"titulo": "Ordem Bancária - OB", "texto": "Natureza 336045 - Subvenções Econômicas"}
    outra = "Natureza da Despesa: 3390.39.82"
    assert processo_360._natureza_de_repasse(None, [ob, {"titulo": "Contrato 008/2026", "texto": outra}]) == ["336045"]
    assert processo_360._natureza_de_repasse(None, [ob, {"titulo": "Nota de Liquidação", "texto": outra}]) == []


@pytest.mark.parametrize("texto,acha,decidido", [
    # 65% comprovados liberam a parcela (Resolução Casa Civil 350/2014, art. 46): percentual sozinho não é falta
    ("foi identificada a comprovação de 76,30% do valor já repassado, conforme detalhamento abaixo", False, False),
    ("em razão da constatação de despesas no montante de R$ 500.687,97 (quinhentos mil seiscentos e oitenta e sete reais e "
     "noventa e sete centavos), não identificadas ou desacompanhadas de documentação suficiente", True, False),
    ("D.2. Despesas Não Comprovadas pela Entidade R$ 1.651.248,20", True, False),
    ("classificá-la como IRREGULAR, tendo ocorrido glosas no montante de R$ 1.014.311,70", True, True),
    ("identifica o projeto como IRREGULAR, no valor total de R$ 1.014.311,70", True, True),
    ("Relatório da Comissão de Sindicância que apurou danos ao erário praticado pelo ex-servidor", True, True),
    ("o gestor instaurará tomada de contas se houver dano ao erário ou glosas", False, False),                    # cláusula
    ("D.2. Despesas Não Comprovadas pela Entidade R$ 0,00", False, False),
    ("a entidade deverá devolver as despesas não comprovadas, na forma da Lei 13.019/2014", False, False),       # cláusula
])
def test_repasse_com_conta_reprovada_em_parte_nao_fica_brando(monkeypatch, texto, acha, decidido):
    monkeypatch.setattr(processo_360, "_texto_de", lambda pasta, d, teto=None: d["texto"])
    r, d = processo_360._conta_com_falta(None, [{"titulo": "Despacho", "texto": "x"}, {"titulo": "Pronunciamento", "texto": texto}])
    assert (bool(r), d) == (acha, decidido) and (not acha or r.startswith("Pronunciamento"))
