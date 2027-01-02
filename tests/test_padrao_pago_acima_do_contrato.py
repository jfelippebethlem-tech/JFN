# -*- coding: utf-8 -*-
"""pago_acima_do_contrato — pago por OB no ano contra doze meses do contrato que está nos autos."""
import pytest

from compliance_agent.padroes import pago_acima_do_contrato as P

EVOLUTEC = ("CONTRATO Nº 010/2024 que celebram o ESTADO e a EMPRESA, CNPJ 11.111.111/0001-91. 2.1 O prazo de vigência do Contrato é de 24 (vinte e quatro) meses, contado da divulgação. "
            "5.1 O preço total estimado do Contrato é de R$2.664.390,29 (dois milhões), e de R$111.016,29 referente à parcela mensal. 6.1 deverá pagar o valor total de R$ 264.390,99 em 24 parcelas")
RAIZ = "11111111"


def test_positivo_evolutec_usa_o_maior_valor_escrito():
    c = P.ler_contrato(EVOLUTEC, RAIZ)
    assert c == {"numero": "10/2024", "valor": 2664390.29, "meses": 24, "teto": pytest.approx(1332195.15, abs=0.01)}
    assert P.julgar(2065739.39, c["teto"], True) == ("medio", 1.55)
    assert P.julgar(2065739.39, c["teto"], False) == ("fraco", 1.55)      # aditivo desconhecido: a conferir


def test_positivo_ideal_onze_vezes():
    assert P.julgar(1427460.79, 129321.72, False) == ("fraco", 11.04)


@pytest.mark.parametrize("pago, teto", [(1404127.96, 1332195.15), (1250000.0, 1000000.0), (1290000.0, 1000000.0), (40000.0, 10000.0), (100000.0, 0.0)])
def test_negativo_dentro_do_acrescimo_legal_ou_abaixo_do_piso(pago, teto):
    assert P.julgar(pago, teto, True) is None


def test_negativo_contrato_de_outra_empresa_ou_sem_prazo():
    assert P.ler_contrato(EVOLUTEC, "22222222") is None
    assert P.ler_contrato(EVOLUTEC.replace("24 (vinte e quatro) meses", "prazo do edital"), RAIZ) is None


@pytest.fixture
def autos(monkeypatch):
    def f(**textos):
        ds = [{"i": n, "titulo": t.replace("_", " "), "caminho": "x", "texto": x} for n, (t, x) in enumerate(textos.items())]
        monkeypatch.setattr(P.C, "documentos", lambda tag: (ds, {}))
        monkeypatch.setattr(P.C, "ler", lambda d, teto=None: d["texto"])
        monkeypatch.setattr(P.C, "eh_termo_aditivo", lambda d: False)
        return P._contrato_dos_autos("030002/000517/2026", RAIZ)[0]
    return f


def test_aditivo_nos_autos_e_indisponivel(autos):
    assert autos(Contrato=EVOLUTEC) == "ok"
    assert autos(Contrato=EVOLUTEC, Anexo_2º_Termo_Aditivo="") == "com_aditivo"
    assert autos(Contrato=EVOLUTEC, Anexo_1ª_Apostila="") == "com_aditivo"


def test_dois_contratos_do_mesmo_credor_e_contrato_de_funcionario(autos):
    assert autos(Contrato=EVOLUTEC, Contrato_2=EVOLUTEC.replace("010/2024", "011/2024")) == "mais_de_um_contrato"
    assert autos(Anexo_Contrato_dos_Funcionários=EVOLUTEC) == "sem_contrato"
    assert autos() == "sem_autos"


MENDES = EVOLUTEC.replace("010/2024", "015/2024").replace("2.664.390,29", "7.897.185,00").replace("24 (vinte e quatro)", "30 (trinta)")


@pytest.mark.parametrize("aditivos, grau", [({(RAIZ, "15/2024"): 0}, "medio"), ({(RAIZ, "15/2024"): 1}, "fraco"), ({}, "fraco")])
def test_soma_dos_processos_passa_do_valor_total(monkeypatch, aditivos, grau):
    """Degase × Mendes dos Santos: um processo por ano, o contrato estoura na soma; e quem não recebeu em dezembro também entra."""
    ob = lambda v, ug="210700": [{"numero_ob": "1", "ug": ug, "data": "2025-03-01", "valor": v, "competencia": "", "nome": "EMPRESA"}]
    pediu = []
    monkeypatch.setattr(P, "con_ro", lambda: type("X", (), {"close": lambda s: None})())
    monkeypatch.setattr(P.D, "_mes_a_mes", lambda con, com_dezembro=True: pediu.append(com_dezembro) or {
        ("030002/000309/2025", RAIZ + "000102", "2025"): ob(3900000.0), ("030002/000520/2026", RAIZ + "000102", "2026"): ob(4497185.0),
        ("999999/000001/2026", RAIZ + "000102", "2026"): ob(900000.0, "999999")})                  # mesmo número em outra unidade: não soma
    monkeypatch.setattr(P, "_aditivos_no_siafe", lambda con: aditivos)
    monkeypatch.setattr(P, "_contratos_da_unidade", lambda con: {(RAIZ, "210700"): [(2024, 7897185.0), (2017, 9e9)]})
    monkeypatch.setattr(P.C, "documentos", lambda tag: ([{"i": 0, "titulo": "Contrato Nº 015/2024", "caminho": "x"}], {}))
    monkeypatch.setattr(P.C, "ler", lambda d, teto=None: MENDES)
    monkeypatch.setattr(P.C, "eh_termo_aditivo", lambda d: False)
    monkeypatch.setattr(P.C, "resultado", lambda id_, n, cob, achados, funil=None: achados)
    r = P.varrer()
    assert pediu == [False]
    assert [(a["sinal"], a["grau"], a["pago_total"], a["acima_do_contrato"], a["processos"]) for a in r if a.get("sinal")] == [
        ("acima_do_total", grau, 8397185.0, 500000.0, ["030002/000309/2025", "030002/000520/2026"])]


def test_soma_igual_ao_contrato_nao_acende():
    assert P.julgar_a_soma(7897185.00, 7897185.00, True) is None
    assert P.julgar_a_soma(10436269.35, 7897185.00, True) == ("medio", 1.32)


def test_outro_contrato_da_empresa_explica_a_diferenca():
    """PM × Emporium: R$ 17,3 milhões no processo do contrato 010/2025 (R$ 4,7 milhões), com uma OB do 046/2025."""
    contratos = [(2025, 4718602.0), (2025, 12827786.41), (2024, 99.0)]
    assert P.sobra_depois_dos_outros({2025: 17335831.5}, {2025: 17335831.5}, contratos, 2025) < 0
    assert P.sobra_depois_dos_outros({2024: 9e6, 2025: 9.3e6, 2026: 11.8e6}, {2025: 4.4e6, 2026: 5.9e6}, [(2024, 9875997.0), (2024, 7897185.0)], 2024) > 0      # Mendes: o pago em 2024 é de contrato antigo
    assert P.sobra_depois_dos_outros({2025: 1.0}, {2025: 1.0}, [], 2025) is None


def test_aditivo_juntado_no_arquivo_do_contrato_e_dois_contratos_no_titulo(autos):
    assert autos(Contrato=EVOLUTEC + " CLÁUSULA QUINTA: Em razão deste Termo Aditivo, o CONTRATANTE deverá pagar") == "com_aditivo"
    assert autos(Contrato=EVOLUTEC, **{"Contrato_Nº_085/2023_(65023238)": "sem prazo legível"}) == "mais_de_um_contrato"
    assert autos(**{"Contrato_12/2020_até_o_5º_TA": EVOLUTEC}) == "com_aditivo"


def test_compra_paga_de_uma_vez_nao_e_excesso():
    assert P.parcela_unica(1, 164205.60, 166200.0)                  # Alcala: cozinha entregue e paga, contrato de 28 meses por causa da garantia
    assert not P.parcela_unica(1, 200000.0, 166200.0)
    assert not P.parcela_unica(23, 2065739.39, 2664390.29)          # Evolutec: mensal
