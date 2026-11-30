# -*- coding: utf-8 -*-
"""Travas do freebuff no estilo `claude -p` (tools/freebuff_p.py): aviso de política desliga o dia, teto diário,
pedido diferente a cada chamada, CPF mascarado e o contrato de `pensar` da conferência do Opus."""
from tools import freebuff_p as F


def _montar(monkeypatch, tmp_path, tela="", resposta='{"ok": 1}'):
    enviados = []
    monkeypatch.setattr(F, "PASTA", tmp_path / "fila")
    monkeypatch.setattr(F, "ESTADO", tmp_path / "estado")
    monkeypatch.setattr(F, "_viva", lambda: True)
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    monkeypatch.setenv("JFN_FREEBUFF_INTERVALO", "0")

    def tmux(*a):
        if a[0] == "send-keys":
            enviados.append(a[3])
            if a[3] != "/new" and resposta is not None:
                (tmp_path / "fila" / "resposta.txt").write_text(resposta)
        return tela if a[0] == "capture-pane" else ""
    monkeypatch.setattr(F, "_tmux", tmux)
    return enviados


def test_resposta_volta_e_cpf_sai_mascarado(monkeypatch, tmp_path):
    enviados = _montar(monkeypatch, tmp_path)
    rc, txt = F.perguntar("sócio 123.456.789-00 do processo", "SEI-1")
    assert rc == 0 and txt == '{"ok": 1}'
    tarefa = next((tmp_path / "fila").glob("tarefa_*.txt")).read_text()
    assert "123.456.789-00" not in tarefa
    assert "SEI-1" in enviados[1]


def test_pedidos_seguidos_nunca_sao_identicos(monkeypatch, tmp_path):
    enviados = _montar(monkeypatch, tmp_path)
    F.perguntar("a", "X")
    F.perguntar("b", "X")
    pedidos = [e for e in enviados if e != "/new"]
    assert len(pedidos) == 2 and pedidos[0] != pedidos[1]


def test_aviso_de_politica_desliga_o_dia(monkeypatch, tmp_path):
    _montar(monkeypatch, tmp_path, tela="This breaks the usage policy (Scripted or automated use): strike 2",
            resposta=None)
    rc, _ = F.perguntar("a")
    assert rc == 3
    rc2, motivo = F.perguntar("b")
    assert rc2 == 4 and "desligado" in motivo


def test_teto_do_dia(monkeypatch, tmp_path):
    _montar(monkeypatch, tmp_path)
    monkeypatch.setenv("JFN_FREEBUFF_TETO_DIA", "1")
    assert F.perguntar("a")[0] == 0
    assert F.perguntar("b")[0] == 4


def test_pensar_no_contrato_da_conferencia(monkeypatch, tmp_path):
    from compliance_agent.llm import claude_motor
    _montar(monkeypatch, tmp_path)
    p = F.pensar("conferencia_opus", "entrada", sistema="sis", timeout=30, modelo="x", backend="cli", espera=1)
    assert p.texto == '{"ok": 1}' and p.modelo.startswith("freebuff:")
    monkeypatch.setattr(F, "perguntar", lambda *a, **k: (2, ""))
    assert F.pensar("t", "e") is None and "passou do prazo" in claude_motor.ultimo_motivo
    monkeypatch.setattr(F, "perguntar", lambda *a, **k: (3, "aviso"))
    assert F.pensar("t", "e") is None and "passou do prazo" not in claude_motor.ultimo_motivo


def test_remoto_vai_e_volta_por_arquivo_e_mascara_antes_de_sair(monkeypatch, tmp_path):
    chamadas, enviado = [], {}

    class R:
        def __init__(self, rc=0, out=""):
            self.returncode, self.stdout = rc, out

    def rodar(cmd, **kw):
        chamadas.append(cmd)
        if cmd[0] == "scp" and cmd[-1].startswith("it-campo:"):
            enviado["q"] = open(cmd[-2], encoding="utf-8").read()
        elif cmd[0] == "scp":
            open(cmd[-1], "w", encoding="utf-8").write("resposta ção")
        return R(out="RC=0\n" if cmd[0] == "ssh" and "freebuff_p" in cmd[-1] else "")
    rc, txt = F.perguntar_remoto("it-campo", "CPF 123.456.789-00", "pericia/x y", 30, rodar=rodar)
    assert rc == 0 and txt == "resposta ção"
    assert "123.456.789-00" not in enviado["q"]
    assert "pericia/x_y" in chamadas[1][-1]


def test_remoto_linux_pelo_stdin_ja_mascarado(monkeypatch):
    visto = {}

    class R:
        returncode, stdout, stderr = 0, "ok", ""

    def rodar(cmd, **kw):
        visto["cmd"], visto["input"] = cmd, kw.get("input")
        return R()
    assert F.perguntar_remoto("vm3", "CPF 123.456.789-00", "t", 30, rodar=rodar) == (0, "ok")
    assert "--ja-mascarado" in visto["cmd"][-1] and "123.456.789-00" not in visto["input"]
