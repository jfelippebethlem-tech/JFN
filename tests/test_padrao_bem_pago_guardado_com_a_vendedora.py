# -*- coding: utf-8 -*-
"""bem_pago_guardado_com_a_vendedora — frases dos autos de 080005/000631/2022, 220005/000593/2025, 030001/056588/2025 e 510001/001505/2025, sem nomes."""
from compliance_agent.padroes import bem_pago_guardado_com_a_vendedora as B


def _f(t):
    return [g["forma"] for g in B.guardas(t)]


def test_positivos_dos_autos():
    assert _f("Considerando a segurança dos componentes durante o período de armazenamento; Recomendamos que os equipamentos sejam transferidos para a empresa fornecedora ALFA MÁQUINAS") == ["guarda com a fornecedora"]
    assert _f("foi deliberado que a Contratada fosse a fiel depositária dos itens, visto que a obra civil do local de destino ainda exige que tais espaços não sejam ocupados") == ["fiel depositária"]
    assert _f("a empresa contratada apresentou a garantia contratual dos livros entregues e firmou-se como fiel depositário até início da distribuição do material") == ["fiel depositária"]
    assert _f("na qualidade de contratada, firma compromisso de fiel depositário do material abaixo: ESTRUTURA METALICA EM ACO") == ["fiel depositária"]


def test_negativos():
    assert not _f("dar bens móveis em alienação fiduciária em garantia e assumir compromissos de fiel depositário dos bens entregues à sua guarda da empresa")
    assert not _f("assumindo o encargo de fiel depositário dos bens recebidos, até a aprovação de contas pelo Ministério Público do Trabalho, a empresa")
    assert not _f("os equipamentos locados ficarão armazenados na contratada")
    assert not _f("Verificar se o CNPJ da contratada contido na Nota Fiscal é o mesmo; o material fornecido guarda consonância com o contido na proposta da contratada")
    assert not _f("medidas para que o equipamento seja depositado no local definido pelo CONTRATANTE é de responsabilidade da CONTRATADA")
    assert not _f("os veículos foram transferidos para o pátio do batalhão")


def test_grau_pelo_que_foi_pago():
    assert [B.grau(x) for x in (None, 50_000.0, 300_000.0, 30131810.59)] == ["medio", None, "medio", "forte"]
    assert B.grau(18_939_628.96, obra=True) == "medio" and B.grau(50_000.0, obra=True) is None
    assert B._OBRA.search("ESTRUTURA METALICA EM ACO ESPECIAL") and not B._OBRA.search("entrega de 26.022 livros de apoio pedagógico")
    assert B._ATE.search("firmou-se como fiel depositário até início da distribuição do material") and not B._ATE.search("a fiel depositária dos itens, até o momento que a Fiscalização determinar")
