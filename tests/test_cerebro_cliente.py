# -*- coding: utf-8 -*-
"""Cliente único do segundo cérebro: o que sai da máquina, o que nunca sai, e a instalação que não estraga a configuração."""
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1] / "deploy/cerebro-cliente"


def _mod(nome):
    sp = importlib.util.spec_from_file_location(nome, RAIZ / f"{nome}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


@pytest.fixture
def g(tmp_path, monkeypatch):
    monkeypatch.setenv("CEREBRO_CLIENTE_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    return _mod("cerebro_gancho")


def _rodar(g, monkeypatch, capsys, **e):
    monkeypatch.setattr(g.sys, "argv", ["x"])
    monkeypatch.setattr(g.sys, "stdin", io.StringIO(json.dumps({"session_id": "sessao-1", "cwd": "/home/u/JFN", "hook_event_name": "UserPromptSubmit", **e})))
    assert g.main() == 0
    return capsys.readouterr().out


def test_segredo_cpf_e_email_nao_saem_e_cnpj_e_processo_saem(g):
    t = g.limpar("senha: abc123 cpf 123.456.789-00 a@b.com CNPJ 30.090.085/0001-07 SEI-080002/033451/2026")
    assert "abc123" not in t and "123.456" not in t and "a@b" not in t
    assert "30.090.085/0001-07" in t and "080002/033451/2026" in t


def test_lembranca_entra_como_contexto(g, monkeypatch, capsys):
    foi = []
    monkeypatch.setattr(g, "enviar", lambda rota, corpo, teto=4: foi.append((rota, corpo)) or {
        "lembrancas": [{"ref": "mem:7", "quando": "2026-12-22", "texto": "o dono decidiu X"}], "outras": []})
    ctx = json.loads(_rodar(g, monkeypatch, capsys, prompt="como ficou a decisão sobre X no painel?"))["hookSpecificOutput"]["additionalContext"]
    assert "mem:7" in ctx and "decidiu X" in ctx and foi[0][1]["buscar"]


def test_pericia_whatsapp_e_aviso_automatico_ficam_fora(g, monkeypatch, capsys):
    monkeypatch.setattr(g, "enviar", lambda *a, **k: pytest.fail("não podia chamar o cérebro"))
    assert _rodar(g, monkeypatch, capsys, prompt="<task-notification> terminou") == ""
    assert _rodar(g, monkeypatch, capsys, prompt="responda o fulano", cwd="/home/u/whatsapp-mcp/jfn") == ""
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")
    assert _rodar(g, monkeypatch, capsys, prompt="analise estas peças do processo") == ""


def test_cerebro_fora_do_ar_avisa_uma_vez_e_guarda_na_fila(g, monkeypatch, capsys, tmp_path):
    def cai(*a, **k):
        raise urllib.error.URLError("fora")
    monkeypatch.setattr(g, "enviar", cai)
    assert "INDISPONÍVEL" in _rodar(g, monkeypatch, capsys, prompt="qual o estado da captura?")
    assert _rodar(g, monkeypatch, capsys, prompt="e a leitura dos textos?") == ""
    assert len(list((tmp_path / "fila").glob("*.json"))) == 2
    monkeypatch.setattr(g, "enviar", lambda *a, **k: {})
    assert g.esvaziar() == 2 and not list((tmp_path / "fila").glob("*.json"))


def test_diario_da_sessao(g, tmp_path):
    def linha(*blocos):
        return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": list(blocos)}})
    p = tmp_path / "d.jsonl"
    p.write_text("\n".join([linha({"type": "tool_use", "name": "Edit", "input": {"file_path": "/x/a.py"}}),
                            linha({"type": "tool_use", "name": "Bash", "input": {"command": 'git commit -qm "fix: algo certo"'}}),
                            linha({"type": "text", "text": "Pronto."})]))
    assert g.do_diario(str(p)) == {"arquivos": ["/x/a.py"], "commits": ["fix: algo certo"], "desfecho": "Pronto."}
    p.write_text(linha({"type": "tool_use", "name": "mcp__whatsapp__list_messages", "input": {}}))
    assert g.do_diario(str(p)) is None


def test_instalar_preserva_o_que_existe_e_e_idempotente(tmp_path):
    i = _mod("instalar")
    (tmp_path / ".claude").mkdir()
    outro = {"hooks": [{"type": "command", "command": "python3 outro.py"}]}
    (tmp_path / ".claude/settings.json").write_text(json.dumps({"model": "opus", "hooks": {"UserPromptSubmit": [outro]}}))
    (tmp_path / ".claude.json").write_text(json.dumps({"conta": 1, "mcpServers": {"x": {"url": "y"}}}))
    (tmp_path / ".claude/CLAUDE.md").write_text("regras do dono; jfn-brain")
    assert i.faltas(tmp_path, "vm3")
    i.instalar(tmp_path, "vm3")
    um = (tmp_path / ".claude/settings.json").read_text()
    i.instalar(tmp_path, "vm3")
    assert i.faltas(tmp_path, "vm3") == [] and (tmp_path / ".claude/settings.json").read_text() == um
    cfg = json.loads(um)
    assert cfg["model"] == "opus" and outro in cfg["hooks"]["UserPromptSubmit"] and len(cfg["hooks"]["UserPromptSubmit"]) == 2
    c = json.loads((tmp_path / ".claude.json").read_text())
    assert c["conta"] == 1 and set(c["mcpServers"]) == {"x", "jfn-brain"}
    assert (tmp_path / ".claude/CLAUDE.md").read_text() == "regras do dono; jfn-brain"
