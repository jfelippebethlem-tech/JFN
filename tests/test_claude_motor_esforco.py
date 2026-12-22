# -*- coding: utf-8 -*-
"""P4: teto de raciocínio por tarefa (`--effort`), desligado por padrão, nunca com --bare (assinatura)."""
from compliance_agent.llm import claude_motor as M


def test_sem_variavel_o_comando_e_o_de_antes(monkeypatch):
    monkeypatch.delenv("JFN_CLAUDE_ESFORCO", raising=False)
    assert M.esforco_da_tarefa("pericia_integral") is None
    cmd = M.montar_comando("claude-opus-5-5", "s", (), M.esforco_da_tarefa("pericia_integral"))
    assert "--effort" not in cmd and "--bare" not in cmd


def test_esforco_so_na_tarefa_listada(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_ESFORCO", "pericia_integral=medium, conferencia_opus=LOW")
    assert M.esforco_da_tarefa("pericia_integral") == "medium"
    assert M.esforco_da_tarefa("conferencia_opus") == "low"
    assert M.esforco_da_tarefa("juiz_qualidade") is None
    cmd = M.montar_comando("claude-opus-5-5", "s", (), "medium")
    assert cmd[cmd.index("--effort") + 1] == "medium" and "--bare" not in cmd


def test_nivel_invalido_e_ignorado(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_ESFORCO", "pericia_integral=turbo")
    assert M.esforco_da_tarefa("pericia_integral") is None


def test_sistema_longo_no_cli_do_windows_vai_por_arquivo(monkeypatch, tmp_path):
    """21/12/2026: 11 mil de regras + 21 mil de contexto passavam do limite da linha de comando do Windows."""
    visto = {}

    def rodar(cmd, entrada, env, cwd, timeout):
        nome = cmd[cmd.index("--system-prompt-file") + 1]
        visto.update(nome=nome, texto=(cwd / nome).read_text(encoding="utf-8"), cmd=cmd)
        return 0, "{}", ""
    monkeypatch.setattr(M, "_rodar_cli", rodar)
    sis = 'regra "ç"\n' * 3300
    cmd = ["nice", "-n", "10", "/mnt/c/x/claude", "-p", "--system-prompt", sis]
    M._executar_cli_uma_vez(cmd, "p", {}, tmp_path, 5)
    assert visto["texto"] == sis and "/" not in visto["nome"] and sis not in visto["cmd"]
    assert not list(tmp_path.iterdir())                         # o contexto do processo não fica no disco


def test_linux_ou_sistema_curto_segue_na_linha_de_comando(tmp_path):
    longo = ["/home/u/.local/bin/claude", "-p", "--system-prompt", "x" * 40_000]
    curto = ["/mnt/c/x/claude", "-p", "--system-prompt", "x" * 11_000]
    assert M._sistema_em_arquivo(longo, tmp_path) == (longo, None)
    assert M._sistema_em_arquivo(curto, tmp_path) == (curto, None)


def test_cli_do_windows_usa_a_ponte_do_init_e_nao_a_herdada(tmp_path, monkeypatch):
    from compliance_agent.llm import claude_motor as M
    ponte = tmp_path / "1_interop"
    monkeypatch.setattr(M, "PONTE_DO_WSL", ponte)
    env = {"WSL_INTEROP": "/run/WSL/999_interop"}
    win, linux = ["/mnt/c/x/claude.exe", "-p"], ["/usr/bin/claude", "-p"]
    assert M._com_ponte_viva(win, env) == env                                   # sem a ponte do init: não inventa
    ponte.touch()
    assert M._com_ponte_viva(win, env)["WSL_INTEROP"] == str(ponte)
    assert M._com_ponte_viva(linux, env) == env


def test_cli_do_windows_trabalha_em_pasta_do_windows(monkeypatch):
    """22/12/2026: com wsl.localhost fora do ar, pasta no disco do Linux dava «claude.exe: Invalid argument» em toda chamada."""
    monkeypatch.delenv("JFN_CLAUDE_CWD", raising=False)
    monkeypatch.setenv("JFN_CLAUDE_BIN", "/mnt/c/Users/fulano/AppData/Roaming/npm/claude")
    assert str(M._pasta_trabalho()) == "/mnt/c/Users/fulano/AppData/Local/jfn-claude-motor"
    monkeypatch.setenv("JFN_CLAUDE_BIN", "/home/ubuntu/.local/bin/claude")
    assert M._pasta_trabalho() == M.Path.home() / ".local" / "state" / "jfn-claude-motor"
    monkeypatch.setenv("JFN_CLAUDE_CWD", "/x/y")
    assert str(M._pasta_trabalho()) == "/x/y"


def test_motivo_mostra_o_fim_do_erro(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path))
    M._interpretar("t", "m", 1, "", "/mnt/c/" + "x" * 300 + "/claude.exe: Invalid argument\n", 1.0, None, "p")
    assert "Invalid argument" in M.ultimo_motivo
