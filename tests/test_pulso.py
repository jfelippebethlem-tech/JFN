"""28/12/2026: a placa parou três vezes na mesma noite sem nenhum erro, e o aviso só viria horas depois."""
from tools import pulso as P


def test_acusa_a_corrente_parada_e_o_ritmo_baixo():
    r = P.avaliar([("ocr", 1000, 0, 0, False, 20.0, "recarga de código pendente neste nó"), ("texto", 1000, 900, 0, True, 1.0, None)], True)
    assert set(r) == {"corrente:ocr", "ritmo:ocr"} and "recarga de código" in r["corrente:ocr"]


def test_nao_acusa_fila_pequena_maquina_desligada_nem_intervalo_curto():
    assert P.avaliar([("ocr", 40, 0, 0, False, 500.0, None)], True) == {}
    assert P.avaliar([("ocr", 1000, 0, 0, False, 500.0, None)], False) == {}
    assert P.avaliar([("ocr", 1000, 50, 0, False, 4.0, None)], True) == {}


def test_registra_so_quando_abre_e_quando_fecha():
    e1, l1 = P.mudancas({}, {"ritmo:ocr": "x"}, "h1")
    e2, l2 = P.mudancas(e1, {"ritmo:ocr": "y"}, "h2")
    e3, l3 = P.mudancas(e2, {}, "h3")
    assert len(l1) == 1 and "ABRIU" in l1[0] and l2 == [] and e2["ritmo:ocr"]["desde"] == "h1"
    assert e3 == {} and "FECHOU" in l3[0] and "h1" in l3[0]


def test_poucos_documentos_longos_nao_e_parada():
    assert P.avaliar([("ocr", 1000, 7, 900, True, 1.0, None)], True) == {}
    r = P.avaliar([("ocr", 1000, 7, 90, True, 1.0, None)], True)
    assert list(r) == ["ritmo:ocr"] and "90)" in r["ritmo:ocr"]
