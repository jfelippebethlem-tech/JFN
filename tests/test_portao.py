

def test_mensagem_de_bloqueio_lista_as_falhas_desta_rodada():
    """5/12: o bloqueio sem nomes mandava ler o log acumulado (falhas de rodadas antigas tomadas como atuais)."""
    from tools import portao as PT
    v = PT.Veredito("reprovado", [PT.Resultado("falhou", "itcampo", ["a"], ["FAILED tests/a.py::t1", "FAILED tests/a.py::t1"]),
                                 PT.Resultado("ok", "vm2", ["b"], [])])
    assert PT.falhas_da_rodada(v) == ["itcampo: FAILED tests/a.py::t1"]
    muitas = PT.Veredito("reprovado", [PT.Resultado("falhou", "vm2", ["a"], [f"F{i}" for i in range(15)])])
    assert PT.falhas_da_rodada(muitas)[-1] == "… e mais 3" and len(PT.falhas_da_rodada(muitas)) == 13


def test_todo_corte_de_tempo_do_no_termina_em_kill():
    """28/12/2026: um `git fetch` ignorou o sinal do `timeout 900` e segurou o espelho do it-campo por 1 h 54 min."""
    import re
    from pathlib import Path
    sh = (Path(__file__).resolve().parents[1] / "tools" / "portao_no.sh").read_text(encoding="utf-8")
    linhas = [x.strip() for x in sh.splitlines() if re.search(r"\btimeout\b.*\bgit\b", x) and not x.strip().startswith("#")]
    assert linhas and all("timeout -k" in x for x in linhas), linhas
