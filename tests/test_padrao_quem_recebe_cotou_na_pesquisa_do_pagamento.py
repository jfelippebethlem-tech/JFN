# -*- coding: utf-8 -*-
"""quem_recebe_cotou_na_pesquisa_do_pagamento — cabeçalhos das planilhas de 080002/014097/2026 e 080002/029690/2026."""
from compliance_agent.padroes import quem_recebe_cotou_na_pesquisa_do_pagamento as P

ECO, IDESI, SALUS = "14625837000130", "28470707000180", "29012839000121"
A = ("VALOR MENSAL PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/028066/2025 - ECO RIO COMÉRCIO E SERVIÇOS LTDA CNPJ: 14.625.837/0001-30 PESQUISA DE\\nPREÇOS DO PROCESSO SEI- 080002/028066/2025 - IDESI - "
     "INSTITUTO DE DESENVOLVIMENTO PARA EDUCAÇÃO, SAÚDE E INTEGRAÇÃO SOCIAL CNPJ: 28.470.707/0001-80 CARGA HORÁRIA")
B = "PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/029338/2025 PROPOSTA DA EMPRESA SALUS SERVICOS MEDICOS E DIAGNOSTICOS LTDA CNPJ: 29.012.839/0001-21 DESVIO PADRÃO"


def test_le_quem_cotou():
    assert P.cotantes(A) == {("080002/028066/2025", ECO), ("080002/028066/2025", IDESI)}
    assert P.cotantes(B) == {("080002/029338/2025", SALUS)}


def test_contrato_do_pncp_nao_e_cotacao():
    """A planilha também lista contratos de outros órgãos: preço de contrato público não é cotação de quem recebe."""
    assert P.cotantes("PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/029338/2025 PNCP - CONTRATO 2026.000031.44901.01 VISANE LTDA CNPJ: 11.432.160/0001-26 VARIAÇÃO") == set()
    assert P.cotantes("PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/029338/2025 - BANCO DE PREÇOS - CONTRATO 12 DA X LTDA CNPJ: 11.432.160/0001-26") == set()


def test_cnpj_de_outro_bloco_nao_entra():
    assert P.cotantes("PESQUISA DE PREÇOS DO PROCESSO SEI- 080002/028066/2025 CARGA HORÁRIA " + "X " * 120 + "CNPJ: 14.625.837/0001-30") == set()


def test_grau():
    """Cotou e recebe: médio. Nunca forte: a lei não proíbe pedir cotação a quem já presta."""
    assert P.grau(ECO, {ECO, IDESI, SALUS}) == "medio"
    assert P.grau(ECO, {ECO, IDESI}) == "medio"
    assert P.grau(ECO, {IDESI, SALUS}) is None
    assert P.grau(None, {ECO}) is None
