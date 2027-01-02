# -*- coding: utf-8 -*-
"""pesquisa_de_precos_vencida_reusada — frases de 080002/021573/2026, 080002/011126/2026 e avisos do Detran."""
from compliance_agent.padroes import pesquisa_de_precos_vencida_reusada as P

EU = "080002/021573/2026"


def _c(t):
    return [(x["pesquisa"], x["venceu"]) for x in P.citacoes(t, EU)]


def test_positivos_dos_autos():
    assert _c("dos valores oriundos da pesquisa de preços realizada no\\nprocesso SEI-080002/031709/2025, \\ncuja \\nvalidade \\nexpirou\\naproximadamente um mês antes da instrução") == [("080002/031709/2025", True)]
    assert _c("foi informado que a pesquisa de preços teria sido realizada nos autos do processo SEI-080007/004827/2022, o qual não se encontra") == [("080007/004827/2022", False)]


def test_negativos():
    assert not _c("informa que consta em fase de pesquisa de mercado o seguinte processo: PROCESSO N° SEI-150142/001270/2021 - coleta de biometria")
    assert not _c("Pesquisa de Preços - PNCP 1 (124409130) SEI SEI-080002/028066/2025 / pg. 3001")
    assert not _c("minuta aprovada pela IRJUR (Processo SEI-080007/011078/2022, doc. 39072487). A pesquisa de mercado foi realizada, conforme exposto")
    assert not _c("pesquisa de preços realizada no processo SEI-080002/021573/2026, cuja validade expirou")
    assert _c("pesquisa de preços do processo SEI-080002/031709/2025, que não está vencida, serve de base") == [("080002/031709/2025", False)]


def test_validade_superada():
    assert _c("valores oriundos da pesquisa de preços realizada no Processo SEI-080002/000408/2024, cuja validade havia sido superada quando da instrução") == [("080002/000408/2024", True)]


def test_grau():
    """Idade sozinha não acende: 080002/018469/2026 diz «não foi elaborada com base na pesquisa»."""
    assert [P.grau(*x) for x in ((True, True, 1), (True, False, 12), (True, False, 3), (False, True, 0), (False, False, 0))] == ["medio", "medio", "fraco", None, None]
    assert P.velha("080007/004827/2022", 2024) and not P.velha("080002/031709/2025", 2026) and not P.velha("080002/031709/2025", None)
