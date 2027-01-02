"""28/12/2026: a placa parou três vezes na mesma noite sem nenhum erro, e o aviso só viria horas depois."""
from tools import pulso as P
from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture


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


SUMIU = ("RuntimeError: 1/2/2025 sei:9: binário a9 não está no disco (procurei 0) nem no índice; rsync falhou: vm2-ts rc=23 nc error (code 23)\n"
         "rsync: [Receiver] write error: Broken pipe (32) | vm3-ts rc=23 nc error\nrsync: [Receiver] write error: Broken pipe (32)")


def test_original_sumido_mostra_a_causa_e_nao_o_eco_da_copia():
    (v,) = P.avaliar_falhas([("texto", SUMIU, "quarentena")], {"texto"}).values()
    assert "não está no disco" in v and "Broken pipe" not in v


@precisa_pg
def test_original_sumido_so_avisa_se_a_triagem_nao_resolver(esquema_tmp):  # noqa: F811
    from compliance_agent.fluxo import fila
    with fila.conectar(DSN, esquema_tmp) as con:
        for chave, erro, idade in (("novo", SUMIU, 5), ("velho", SUMIU, 140), ("outro", "ValueError: x", 5)):
            con.execute("INSERT INTO jobs (tipo, chave, estado, erro_resumo, concluido_em) "
                        "VALUES ('texto', %s, 'quarentena', %s, now() - make_interval(mins => %s))", (chave, erro, idade))
        erros = [e for _, e, _ in con.execute(P._SQL_FALHAS, {"tentativas": 3}).fetchall()]
    assert sorted(erros) == sorted([SUMIU, "ValueError: x"])


def test_acusa_a_fila_em_que_nada_sai_ha_horas():
    r = P.avaliar_sem_saida([("capturar", 1000, False, "estágio fechado pela trava de disco: itcampo com 1.3% livre"), ("arvore", 500, True, None), ("arquivar", 0, False, None)])
    assert list(r) == ["parada:capturar"] and "trava de disco" in r["parada:capturar"] and "1.000 ou mais" in r["parada:capturar"]
