# -*- coding: utf-8 -*-
"""mesma_medicao_em_duas_unidades — RC Construções, abril de 2024, SEI-080002/019126/2024 (81845323 × 81845661)."""
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import mesma_medicao_em_duas_unidades as M

REAIS = [  # linhas presentes nas duas planilhas
    ("5001 RODIZIO EM LATAO OU ZAMAK UND", "6,00", "6,35", "38,10"), ("FITA ISOLANTE DE AUTO FUSAO UND", "150,00", "3,09", "463,50"),
    ("ASSENTO PLASTICO, PARA VASO SANITARIO, TIPO MEDIO LUXO UND", "7,00", "91,67", "641,69"), ("REPARO DE VALVULA DE DESCARGA, DE 1.1/2\" UND", "5,00", "25,65", "128,25"),
    ("FITA VEDA ROSCA, ROLO DE 18MMX50M UND", "23,00", "4,21", "96,83"), ("CAP DE PVC, SOLDAVEL, DE 50MM UND", "5,00", "7,48", "37,40"),
    ("INVERSOR DE SOLDA MONOFASICO, MATERIAIS NA OPERACAO H", "28,00", "4,72", "132,16"), ("PLACA ESPELHO CINZA, PARA TOMADA UND", "25,00", "1,75", "43,75"),
    ("CAIXA DE LUZ DE PVC, DE 4\"X2\" UND", "2,00", "1,10", "2,20"), ("CHUVEIRO ELETRICO, DE 110/220V UND", "7,00", "41,10", "287,70"),
    ("MAO-DE-OBRA DE AJUDANTE,INCLUSIVE ENCARGOS SOCIAIS MES", "1,00", "3.222,56", "3.222,56"),
]


def _planilha(unidade: str, linhas) -> str:
    return C.norm(" ".join(f"01.{i:02d} {unidade} - {d} {q} {p} {t}" for i, (d, q, p, t) in enumerate(linhas)))


def test_positivo_as_mesmas_linhas_em_duas_upas():
    a, b = _planilha("UPA CAMPO GRANDE I", REAIS), _planilha("UPA SANTA CRUZ", REAIS)
    assert M.unidade(a) == "upa campo grande i" and M.unidade(b) == "upa santa cruz"
    r = M.comparar(M.linhas(a), M.linhas(b))
    assert (r["grau"], r["iguais"], r["menor"]) == ("medio", 11, 11)


def test_forte_pede_linhas_fracao_e_valor():
    a = {(f"item {i} un", 2.5): 600.0 for i in range(40)}
    assert M.comparar(a, a)["grau"] == "forte"
    assert M.comparar(a, {**dict(list(a.items())[:21]), **{(f"outro {i} un", 1.0): 9.0 for i in range(20)}})["grau"] == "medio"
    barato = {k: 10.0 for k in a}
    assert M.comparar(barato, barato)["grau"] == "medio"


def test_negativo_mesma_tabela_de_precos_com_quantidades_proprias():
    outra = [(d, "3,00", p, C.fmt(3 * C.num(p))) for d, _, p, _ in REAIS]
    assert M.comparar(M.linhas(_planilha("UPA A", REAIS)), M.linhas(_planilha("UPA B", outra))) is None


def test_negativo_linha_cuja_conta_nao_fecha_nao_e_lida():
    assert M.linhas(C.norm("RALO SIFONADO UND 2,00 41,10 99,99")) == {}


def test_negativo_a_mesma_unidade_com_duas_grafias_e_orgao():
    """SEI-330001/000482/2024 (72851280 × 78947179): o mesmo hospital em duas versões do orçamento; SEI-070002/022924/2024: o próprio INEA."""
    assert not M.outra_unidade("hospital de oncologia a va", "hospital de oncologia processo")
    assert M.unidade("instituto estadual do ambiente - planilha; laboratorio de mecanica - total") is None
    assert M.outra_unidade("upa campo grande i", "upa santa cruz") and M.outra_unidade("upa campo grande i", "upa campo grande ii")
