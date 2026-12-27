# -*- coding: utf-8 -*-
"""Motor Claude: todo teste usa um EXECUTOR DUBLÊ — nenhum chama o `claude` de verdade."""
import json
import subprocess

import pytest

from compliance_agent.llm import arquivo_estado
from compliance_agent.llm import claude_motor as M
from compliance_agent.llm import orcamento


@pytest.fixture(autouse=True)
def _isola(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path / "dados"))
    monkeypatch.setenv("JFN_CLAUDE_CWD", str(tmp_path / "cwd"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-nao-pode-vazar")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-nao-pode-vazar")
    for v in ("JFN_CLAUDE_MOTOR", "JFN_CLAUDE_MAX_CHAMADAS_DIA", "JFN_CLAUDE_MAX_SEGUNDOS_DIA"):
        monkeypatch.delenv(v, raising=False)
    yield


class Duble:
    def __init__(self, resultado="ok", is_error=False, rc=0, saida=None, erro=""):
        self.chamadas = []
        self.resultado, self.is_error, self.rc, self.saida, self.erro = resultado, is_error, rc, saida, erro

    def __call__(self, cmd, entrada, env, cwd, timeout):
        self.chamadas.append({"cmd": cmd, "entrada": entrada, "env": env, "cwd": cwd, "timeout": timeout})
        if self.saida is not None:
            return self.rc, self.saida, self.erro
        return self.rc, json.dumps({"type": "result", "subtype": "success", "is_error": self.is_error,
                                    "result": self.resultado}), self.erro


def test_comando_usa_assinatura_sem_bare_e_sem_chave():
    d = Duble("resposta")
    r = M.pensar("pericia_execucao", "PROMPT-SECRETO", executar=d, espera=0)
    assert r and r.texto == "resposta" and r.modelo == M.MODELO_VOLUME
    c = d.chamadas[0]
    assert "--bare" not in c["cmd"]
    for flag in ("-p", "--output-format", "--strict-mcp-config", "--setting-sources", "--no-session-persistence"):
        assert flag in c["cmd"]
    assert c["cmd"][c["cmd"].index("--tools") + 1] == ""          # sem ferramenta nenhuma por padrão
    assert c["cmd"][:3] == ["nice", "-n", "10"]
    assert "ANTHROPIC_API_KEY" not in c["env"] and "ANTHROPIC_AUTH_TOKEN" not in c["env"]
    assert "PROMPT-SECRETO" in c["entrada"] and "PROMPT-SECRETO" not in " ".join(c["cmd"])   # prompt pela entrada
    assert "JFN" not in str(c["cwd"]) or "worktrees" not in str(c["cwd"])


def test_ferramentas_e_modelo_de_juizo():
    d = Duble()
    M.pensar("parecer_juridico", "x", modelo=M.MODELO_JUIZO, ferramentas=("Read",), executar=d, espera=0)
    cmd = d.chamadas[0]["cmd"]
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-6"               # 22/12/2026, dono: mesmo preço, usar o atual
    assert cmd[cmd.index("--tools") + 1] == "Read"


@pytest.mark.parametrize("duble,trecho", [
    (Duble(is_error=True, resultado="algo deu errado"), "erro"),
    (Duble(resultado="   "), "erro"),
    (Duble(saida="isto não é json", rc=1), "sem JSON"),
])
def test_corpo_invalido_vira_none_com_motivo(duble, trecho):
    assert M.pensar("pericia_execucao", "p", executar=duble, espera=0) is None
    assert trecho in M.ultimo_motivo
    u = M.ler_uso()
    assert u["total"]["erros"] == 1 and u["ultimo_erro"]["tarefa"] == "pericia_execucao"


def test_erro_de_limite_pausa_o_motor():
    d = Duble(is_error=True, resultado="Claude AI usage limit reached|1731500000")
    assert M.pensar("pericia_execucao", "p", executar=d, espera=0) is None
    assert "limite" in M.ultimo_motivo
    assert M.motivo_desligado().startswith("limite de uso")
    d2 = Duble()
    assert M.pensar("pericia_execucao", "p", executar=d2, espera=0) is None
    assert d2.chamadas == []                      # nem chamou: está em pausa


def test_teto_por_tarefa_e_total(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_MAX_PERICIA_EXECUCAO", "2")
    d = Duble()
    assert M.pensar("pericia_execucao", "a", executar=d, espera=0)
    assert M.pensar("pericia_execucao", "b", executar=d, espera=0)
    assert M.pensar("pericia_execucao", "c", executar=d, espera=0) is None
    assert "teto diário da tarefa" in M.ultimo_motivo
    assert len(d.chamadas) == 2
    monkeypatch.setenv("JFN_CLAUDE_MAX_CHAMADAS_DIA", "3")
    assert M.pensar("triagem_alertas", "d", executar=d, espera=0)
    assert M.pensar("triagem_alertas", "e", executar=d, espera=0) is None
    assert "teto diário total" in M.ultimo_motivo


def test_teto_de_segundos(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_MAX_SEGUNDOS_DIA", "5")
    orcamento.mutar_uso(lambda d: d["total"].__setitem__("segundos", 6.0))
    assert M.pensar("pericia_execucao", "a", executar=Duble(), espera=0) is None
    assert "tempo" in M.ultimo_motivo


def test_kill_switch_env_e_arquivo(monkeypatch, tmp_path):
    monkeypatch.setenv("JFN_CLAUDE_MOTOR", "0")
    assert M.pensar("x", "p", executar=Duble(), espera=0) is None
    monkeypatch.delenv("JFN_CLAUDE_MOTOR")
    M._pausa_arq().parent.mkdir(parents=True, exist_ok=True)
    M._pausa_arq().touch()
    assert M.pensar("x", "p", executar=Duble(), espera=0) is None
    assert "pausado" in M.ultimo_motivo


def test_trava_ocupada_devolve_none(tmp_path):
    with arquivo_estado.trava(M._trava_arq(), 0):
        assert M.pensar("x", "p", executar=Duble(), espera=0) is None
    assert "ocupado" in M.ultimo_motivo


def test_prazo_estourado():
    def lento(*a, **k):
        raise subprocess.TimeoutExpired("claude", 1)
    assert M.pensar("x", "p", executar=lento, espera=0) is None
    assert "prazo" in M.ultimo_motivo


def test_schema_extrai_json_e_confere_chaves():
    d = Duble('Claro:\n```json\n{"risco": "alto", "citacao": "x"}\n```')
    r = M.pensar("investigacao_risco", "p", schema={"required": ["risco"]}, executar=d, espera=0)
    assert r.dados == {"risco": "alto", "citacao": "x"}
    assert "JSON" in d.chamadas[0]["entrada"]
    d2 = Duble('{"outra": 1}')
    assert M.pensar("investigacao_risco", "p", schema={"required": ["risco"]}, executar=d2, espera=0) is None
    assert "faltam risco" in M.ultimo_motivo


def test_uso_nao_guarda_prompt_nem_resposta():
    M.pensar("pericia_execucao", "CPF 12345678901 segredo", executar=Duble("RESPOSTA-SIGILOSA"), espera=0)
    M.pensar("pericia_execucao", "CPF 12345678901 segredo", executar=Duble(is_error=True, resultado="CPF 12345678901 segredo"), espera=0)
    bruto = orcamento.arquivo().read_text() + M._log_arq().read_text()
    assert "12345678901" not in bruto and "RESPOSTA-SIGILOSA" not in bruto


def test_executor_que_explode_nao_derruba():
    def bomba(*a, **k):
        raise ValueError("x")
    assert M.pensar("x", "p", executar=bomba, espera=0) is None


def test_canario_ok_falha_e_religa():
    avisos = []
    r = M.canario(executar=Duble("OK"), avisar=avisos.append)
    assert r["ok"] and avisos == [] and M.motivo_desligado() is None
    r = M.canario(executar=Duble(is_error=True, resultado="Invalid API key · Please run /login"), avisar=avisos.append)
    assert not r["ok"] and len(avisos) == 1 and "desligado" in avisos[0]
    assert M.motivo_desligado().startswith("desligado pelo canário")
    assert M.pensar("pericia_execucao", "p", executar=Duble(), espera=0) is None
    r = M.canario(executar=Duble("OK."), avisar=avisos.append)
    assert r["ok"] and "religado" in avisos[-1] and M.motivo_desligado() is None


def test_pausa_do_dono_nao_reprova_o_canario(monkeypatch):
    monkeypatch.setenv("JFN_SEM_ASSINATURA", "1")
    avisos, duble = [], Duble("OK")
    r = M.canario(executar=duble, avisar=avisos.append)
    assert r["ok"] is None and "sem_assinatura" in r["motivo"] and avisos == []
    monkeypatch.delenv("JFN_SEM_ASSINATURA")
    assert M.motivo_desligado() is None          # religada a cota, o motor volta na hora


def test_painel_resume_sem_conteudo():
    M.pensar("triagem_alertas", "p", executar=Duble(), espera=0)
    p = M.painel()
    assert p["hoje"] == 1 and p["por_tarefa"]["triagem_alertas"]["teto"] == orcamento.TETOS_TAREFA["triagem_alertas"]
    assert p["teto"] == orcamento.TETO_CHAMADAS_DIA and p["ligado"] is True


def test_binario_achado_fora_do_path_do_cron(monkeypatch, tmp_path):
    # 13/11/2026: o cron roda com PATH mínimo e o `claude` mora em ~/.npm-global/bin — toda
    # chamada da assinatura saía com rc=127 ('nice: claude: No such file or directory') e a
    # verificação Opus da triagem NUNCA rodou (176 itens parados). O binário é resolvido por caminho.
    falso = tmp_path / ".npm-global" / "bin" / "claude"
    falso.parent.mkdir(parents=True)
    falso.write_text("#!/bin/sh\n")
    falso.chmod(0o755)
    monkeypatch.delenv("JFN_CLAUDE_BIN", raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert M._bin() == [str(falso)]
    monkeypatch.setenv("JFN_CLAUDE_BIN", "/opt/x/claude")
    assert M._bin() == ["/opt/x/claude"]          # variável explícita sempre vence


def test_instalacao_do_usuario_vence_o_claude_de_sistema_no_path(monkeypatch, tmp_path):
    # 14/11/2026: na VM-2 o PATH trazia /usr/bin/claude (2.1.296) e o do usuário (~/.local/bin, 2.1.325) era ignorado
    monkeypatch.delenv("JFN_CLAUDE_BIN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    usuario = tmp_path / ".local" / "bin" / "claude"
    usuario.parent.mkdir(parents=True)
    usuario.write_text("#!/bin/sh\n")
    usuario.chmod(0o755)
    import shutil
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/claude")
    assert M._bin() == [str(usuario)]


def test_log_registra_tokens_do_usage_do_cli():
    """22/11/2026: o log do motor só tinha segundos; o custo por tarefa saía de regressão sobre a cota semanal."""
    corpo = {"type": "result", "subtype": "success", "is_error": False, "result": "ok",
             "usage": {"input_tokens": 3, "cache_creation_input_tokens": 70000, "cache_read_input_tokens": 9000,
                       "output_tokens": 1234}}
    r = M.pensar("pericia_integral", "P", executar=Duble(saida=json.dumps(corpo)), espera=0)
    assert r and r.texto == "ok"
    linha = [l for l in M._log_arq().read_text(encoding="utf-8").splitlines() if "tarefa=pericia_integral ok" in l][-1]
    assert "s tok in=3 cw=70000 cr=9000 out=1234 w1h=0 px=" in linha    # 11/12: + TTL de 1 h e proxy
    assert " job=" in linha                                              # 25/12: de qual processo foi a chamada


@pytest.mark.parametrize("usage", [None, "x", {"input_tokens": "nao-numero"}])
def test_usage_ausente_ou_torto_nao_derruba_a_chamada(usage):
    corpo = {"type": "result", "subtype": "success", "is_error": False, "result": "ok"}
    if usage is not None:
        corpo["usage"] = usage
    r = M.pensar("pericia_integral", "P", executar=Duble(saida=json.dumps(corpo)), espera=0)
    assert r and r.texto == "ok"
    linha = [l for l in M._log_arq().read_text(encoding="utf-8").splitlines() if "tarefa=pericia_integral ok" in l][-1]
    assert " tok " not in linha


def test_p3_sem_cache_so_nas_tarefas_de_prompt_unico(monkeypatch):
    """P3 (28/11/2026): conferência/perícia integral/juiz sem cache (gravação 1,25 × nunca relida); o resto com cache."""
    from compliance_agent.llm import claude_motor as M
    monkeypatch.delenv("JFN_CLAUDE_SEM_CACHE", raising=False)
    monkeypatch.delenv("DISABLE_PROMPT_CACHING", raising=False)
    assert M.ambiente_da_tarefa("conferencia_opus")["DISABLE_PROMPT_CACHING"] == "1"
    assert M.ambiente_da_tarefa("conferencia_e12")["DISABLE_PROMPT_CACHING"] == "1"    # 12/12: gravava 1 h, relia 4%
    assert M.ambiente_da_tarefa("ocr_visao")["DISABLE_PROMPT_CACHING"] == "1"          # 24/12: gravava 3,7 M, relia 13 mil
    assert "DISABLE_PROMPT_CACHING" not in M.ambiente_da_tarefa("pericia_execucao")
    # a perícia fatia a fatia repete o mesmo sistema em cada chamada: tem de ir COM cache (11/12/2026)
    assert "DISABLE_PROMPT_CACHING" not in M.ambiente_da_tarefa("pericia_integral")
    monkeypatch.setenv("JFN_CLAUDE_SEM_CACHE", "")
    assert "DISABLE_PROMPT_CACHING" not in M.ambiente_da_tarefa("conferencia_opus")


def test_cache_de_5_min_onde_ha_cache(monkeypatch):
    """11/12/2026: o CLI grava cache de 1 h (2 × a entrada) na assinatura; com cache ligado vai FORCE_PROMPT_CACHING_5M
    (1,25 ×); sem cache não vai; JFN_CLAUDE_CACHE_5M=0 desliga sem deploy."""
    from compliance_agent.llm import claude_motor as M
    monkeypatch.delenv("JFN_CLAUDE_SEM_CACHE", raising=False)
    monkeypatch.delenv("JFN_CLAUDE_CACHE_5M", raising=False)
    monkeypatch.delenv("FORCE_PROMPT_CACHING_5M", raising=False)
    assert M.ambiente_da_tarefa("pericia_integral")["FORCE_PROMPT_CACHING_5M"] == "1"
    assert "FORCE_PROMPT_CACHING_5M" not in M.ambiente_da_tarefa("conferencia_opus")
    monkeypatch.setenv("JFN_CLAUDE_CACHE_5M", "0")
    assert "FORCE_PROMPT_CACHING_5M" not in M.ambiente_da_tarefa("pericia_integral")


def test_motor_nao_dispara_a_autoatualizacao_do_cli():
    """12/12/2026: o `npm install` da autoatualização tira o binário do ar por segundos (rc=127 na chamada seguinte)."""
    assert M.ambiente_da_tarefa("pericia_integral")["DISABLE_AUTOUPDATER"] == "1"


def test_binario_do_cli_ausente_espera_e_repete(monkeypatch):
    """12/12/2026: `npm install` da autoatualização tira o `claude` do ar; rc=127 não pode virar «não respondeu»."""
    saidas = [(127, "", "nice: 'claude': No such file or directory"), (0, "{}", "")]
    monkeypatch.setattr(M, "_executar_cli_uma_vez", lambda *a: saidas.pop(0))
    monkeypatch.setattr(M, "ESPERA_BINARIO_S", 0.0)
    assert M._executar_cli(["nice", "claude"], "", {}, None, 1) == (0, "{}", "") and not saidas
    saidas[:] = [(127, "", "outro erro")]                                   # controle: 127 de outra causa não repete
    assert M._executar_cli(["x"], "", {}, None, 1)[0] == 127 and not saidas


def test_imagem_vai_na_mensagem_e_o_resultado_sai_da_ultima_linha():
    """22/12/2026: leitura de recortes de OCR — stream-json, sem ferramenta e sem caminho de arquivo."""
    visto = {}

    def executar(cmd, entrada, env, cwd, timeout):
        visto.update(cmd=cmd, msg=json.loads(entrada))
        return 0, '{"type":"system"}\n' + json.dumps({"type": "result", "is_error": False, "result": "#1: ok"},
                                                     separators=(",", ":")) + "\n", ""
    p = M.pensar("ocr_visao", "transcreva", executar=executar, espera=0, imagens=(b"\x89PNGx",))
    assert p.texto == "#1: ok"
    assert visto["cmd"][visto["cmd"].index("--input-format") + 1] == "stream-json" and "--verbose" in visto["cmd"]
    assert [b["type"] for b in visto["msg"]["message"]["content"]] == ["image", "text"]

