# -*- coding: utf-8 -*-
"""contrato_acima_do_ato — Casa Civil × Imprensa Oficial (3,5 vezes o ato) e DEGASE × V&D (parcela à parte)."""
from compliance_agent.padroes import contrato_acima_do_ato as M

ATO = ("ATO DE INEXIGIBILIDADE processo SEI-150001/011978/2024 CONTRATANTE: ESTADO DO RIO DE JANEIRO, por intermédio da SECRETARIA DE ESTADO DA CASA CIVIL, CNPJ nº 03.161.283/0001-41; "
       "DA CONTRATADA: IMPRENSA OFICIAL DO ESTADO DO RIO DE JANEIRO - IOERJ, CNPJ nº 28.542.017/0001-90; VALOR TOTAL: R$ 24.793.610,70 (vinte e quatro milhões)")
CONTRATO = ("CONTRATO SECC Nº 009/2025 SEI-150001/011978/2024 CNPJ 03.161.283/0001-41 e IMPRENSA OFICIAL, CNPJ 28.542.017/0001-90 CLÁUSULA QUINTA – PREÇO "
            "5.1 O preço total do Contrato é no valor estimado de R$ 86.777.637,41 (oitenta e seis milhões)")
IOERJ = "28542017000190"


def test_positivo_imprensa_oficial_tres_vezes_e_meia_o_ato():
    """SEI-150001/004965/2025, 99135853 × 99135855."""
    a, c = M.ler_ato(ATO)[IOERJ], M.ler_contrato(CONTRATO)
    assert a["valores"] == {24793610.70} and a["contratante"] == {"03161283000141"} and a["processos"] & c["processos"]
    assert c["preco"] == 86777637.41 and IOERJ in c["cnpjs"]
    assert M.julgar(c["preco"], a["valores"], c["todos"]) == "forte"


def test_positivo_medio_parcela_somada_por_fora():
    """SEI-030002/004446/2024, 121460116 × 122814303: R$ 691.000,00 disputados e até R$ 360.000,00 de peças somados no contrato."""
    assert M.julgar(1051000.0, {691000.0}, {1051000.0, 691000.0, 360000.0}) == "medio"
    assert M.julgar(1051200.0, {964800.0}) == "medio", "SEI-180007/003506/2023, 83749979 × 142858174: 24 meses nos dois"


def test_negativo_igual_multiplo_lotes_ou_diferenca_pequena():
    assert M.julgar(1200000.0, {1200000.0}) is None
    assert M.julgar(1200000.0, {100000.0}) is None, "o ato traz o valor mensal; o contrato, os doze meses"
    assert M.julgar(900000.0, {400000.0, 500000.0}) is None, "dois lotes do mesmo fornecedor"
    assert M.julgar(103000.0, {100000.0}) is None


def test_negativo_termo_aditivo_e_ato_sem_valor():
    assert M.ler_contrato("SEGUNDO TERMO ADITIVO AO CONTRATO CLÁUSULA PRIMEIRA valor total do contrato R$ 5.000.000,00") is None
    assert M.ler_ato("ATO DE HOMOLOGAÇÃO empresa CNPJ 28.542.017/0001-90, sem valor") == {}


def _processo(monkeypatch, ato, contrato):
    textos = {"Ato de Inexigibilidade": ato, "Contrato SECC 009/2025": contrato}
    monkeypatch.setattr(M.C, "ler", lambda pasta, man, d, teto=None: textos[d["titulo"]])
    return M._do_processo(type("P", (), {"name": "150001_004965_2025"}), {}, [{"titulo": t, "i": i} for i, t in enumerate(textos)])


def test_processo_inteiro_acende_e_o_ato_de_outra_contratacao_nao(monkeypatch):
    achados, cob = _processo(monkeypatch, ATO, CONTRATO)
    assert [a["grau"] for a in achados] == ["forte"] and cob["processos_com_ato_e_contrato_comparados"] == 1
    achados, cob = _processo(monkeypatch, ATO.replace("011978", "000123"), CONTRATO)
    assert not achados and cob["processos_com_ato_e_contrato_comparados"] == 0, "página do DOERJ com o ato de outra contratação da mesma empresa"
    achados, _ = _processo(monkeypatch, ATO + " total do lote R$ 86.777.637,41", CONTRATO)
    assert not achados, "o ato traz o preço do contrato em outro ponto"
