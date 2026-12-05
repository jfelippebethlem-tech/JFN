

def test_mensagem_de_bloqueio_lista_as_falhas_desta_rodada():
    """5/12: o bloqueio sem nomes mandava ler o log acumulado (falhas de rodadas antigas tomadas como atuais)."""
    from tools import portao as PT
    v = PT.Veredito("reprovado", [PT.Resultado("falhou", "itcampo", ["a"], ["FAILED tests/a.py::t1", "FAILED tests/a.py::t1"]),
                                 PT.Resultado("ok", "vm2", ["b"], [])])
    assert PT.falhas_da_rodada(v) == ["itcampo: FAILED tests/a.py::t1"]
    muitas = PT.Veredito("reprovado", [PT.Resultado("falhou", "vm2", ["a"], [f"F{i}" for i in range(15)])])
    assert PT.falhas_da_rodada(muitas)[-1] == "… e mais 3" and len(PT.falhas_da_rodada(muitas)) == 13
