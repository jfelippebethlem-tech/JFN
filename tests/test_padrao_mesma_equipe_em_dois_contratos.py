# -*- coding: utf-8 -*-
"""mesma_equipe_em_dois_contratos — DEGASE × K8.COM (26 CPFs iguais em 01/2025). CPFs daqui são fictícios."""
from compliance_agent.padroes import mesma_equipe_em_dois_contratos as M


def cpf(n: int) -> str:
    d = f"{n:09d}"
    for k in (10, 11):
        d += str(sum(int(c) * (k - i) for i, c in enumerate(d)) * 10 % 11 % 10)
    return d


def lista(contrato: str, periodo: str, faixa) -> str:
    return f"CONTRATANTE: Nº CONTRATO: {contrato} PERÍODO: {periodo} COLABORADOR FUNÇÃO C.P.F. CONTATO " + " ".join(f"FULANO PEDREIRO {cpf(100000000 + i)} 22 99958-6335" for i in faixa)


def _l(texto, tag):
    return {**M.ler(texto), "tag": tag, "doc": "doc"}


LOTE1, LOTE4 = "030002_000310_2025", "030002_000316_2025"


def test_positivo_k8com_mesma_equipe_no_mesmo_mes():
    """SEI-030002/000310/2025 (92474244) × SEI-030002/000316/2025 (92476739): 94 e 46 CPFs lidos, 26 iguais."""
    a, b = _l(lista("001/2024", "01/2025", range(94)), LOTE1), _l(lista("004/2024", "01/2025", range(68, 114)), LOTE4)
    assert (a["contrato"], a["mes"], len(a["pessoas"])) == ("001/2024", (2025, 1), 94)
    (g,) = M.cruzar([a, b])
    assert g["iguais"] == 26 and (g["a"]["contrato"], g["b"]["contrato"]) == ("001/2024", "004/2024")


def test_negativo_mes_diferente_mesmo_contrato_outro_orgao_ou_poucos():
    a = _l(lista("001/2024", "01/2025", range(94)), LOTE1)
    assert M.cruzar([a, _l(lista("004/2024", "02/2025", range(46)), LOTE4)]) == []
    assert M.cruzar([a, _l(lista("001/2024", "01/2025", range(94)), "030002_000525_2026")]) == [], "o mesmo contrato pago em dois processos"
    assert M.cruzar([a, _l(lista("004/2024", "01/2025", range(46)), "080002_000316_2025")]) == [], "órgãos diferentes"
    assert M.cruzar([a, _l(lista("004/2024", "01/2025", range(90, 130)), LOTE4)]) == [], "4 iguais"


def test_negativo_cabecalho_com_numero_errado_no_mesmo_contrato():
    """O processo do 004/2024 tem cabeçalhos de fevereiro com 003/2024 (94498839): o processo inteiro responde pelos dois números."""
    ls = [_l(lista("003/2024", "02/2025", range(46)), LOTE4), _l(lista("004/2024", "03/2025", range(46)), LOTE4), _l(lista("004/2024", "02/2025", range(46)), "030002_000527_2026")]
    assert M.cruzar(ls) == []


def test_negativo_lista_da_empresa_inteira_nao_entra():
    """SEI-030001/002583/2025 (91015967): quatro contratos na mesma relação."""
    assert M.ler(lista("004/2021", "01/2025", range(50)) + " Contrato 05/2021 LOTE 5") is None
    assert M.ler("Relação de funcionários da empresa " + " ".join(cpf(100000000 + i) for i in range(50))) is None


def test_mes_por_extenso_com_a_data_de_assinatura():
    t = "Ref: Contrato nº 022/2022 relação dos colaboradores do mês de março de 2024 " + " ".join(cpf(100000000 + i) for i in range(6)) + " Rio, 5 de abril de 2024"
    assert M.ler(t)["mes"] == (2024, 3)


def test_o_achado_nao_leva_cpf(monkeypatch):
    listas = [_l(lista("001/2024", "01/2025", range(94)), LOTE1), _l(lista("004/2024", "01/2025", range(68, 114)), LOTE4)]
    monkeypatch.setattr(M.C, "varrer_acervo", lambda *a, **k: (listas, {}, 2))
    monkeypatch.setattr(M.C, "completar_com_ob", lambda a: None)
    r = M.varrer()
    assert len(r["achados"]) == 1 and not M._CPF.search(str(r["achados"]).replace("/", "x"))
