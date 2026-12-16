from tools import estado_sessao as E


def test_disco_que_nao_responde_e_indisponivel_nao_zero():
    assert E._disco(["false"]).startswith("INDISPONÍVEL")
    assert E._disco(["df", "-h", "/"]).endswith("%")
