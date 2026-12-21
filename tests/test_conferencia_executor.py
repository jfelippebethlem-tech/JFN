# -*- coding: utf-8 -*-
"""O1.9 — 2º executor da conferência do Opus (it-campo | VM-2) com a MESMA trava de ritmo.
Tudo com dublês: nenhum ssh, nenhum `claude`, nenhum PostgreSQL de verdade."""
import json
import subprocess
import sys

import pytest

from compliance_agent.llm import claude_motor as M
from compliance_agent.llm import conferencia_executor as E
from compliance_agent.llm import conferencia_opus as Q
from compliance_agent.llm.claude_motor import Pensamento


@pytest.fixture(autouse=True)
def _isola(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path / "dados"))
    monkeypatch.setenv("JFN_CLAUDE_CWD", str(tmp_path / "cwd"))
    monkeypatch.setenv("JFN_CONFERENCIA_DB", str(tmp_path / "conf.db"))
    monkeypatch.setenv("JFN_CONFERENCIA_SO_CAPTURA_COMPLETA", "0")   # porta: test_conferencia_captura_completa
    monkeypatch.setenv("JFN_CRUZAMENTO_DB", str(tmp_path / "cruz.db"))
    monkeypatch.setenv("JFN_CLAUDE_API", "0")
    for v in ("JFN_CONFERENCIA_EXECUTOR", "JFN_CLAUDE_MOTOR", "JFN_CLAUDE_CONTINGENCIA", "JFN_EVIDENCIAS_DSN"):
        monkeypatch.delenv(v, raising=False)
    yield


_DESLIGADO = E.desligado


@pytest.fixture(autouse=True)
def _sem_interruptor_real(monkeypatch):
    monkeypatch.setattr(E, "desligado", lambda nome: False)      # o teste nunca lê o PG de produção


def _sonda(vivos):
    chamadas = []

    def s(nome):
        chamadas.append(nome)
        return nome in vivos
    s.chamadas = chamadas
    return s


# ── escolha ──────────────────────────────────────────────────────────────────────────────────────────
def test_heartbeat_fresco_do_itcampo_escolhe_itcampo_sem_sondar():
    s = _sonda(set())
    assert E.escolher(hb={"itcampo": 30.0, "vm2": 10.0}, sondar=s)[0] == "itcampo" and s.chamadas == []


def test_sem_itcampo_cai_na_vm2():
    s = _sonda({"vm2"})
    nome, porque = E.escolher(hb={"itcampo": 9999.0}, sondar=s)
    assert nome == "vm2" and "itcampo indisponível" in porque and s.chamadas == ["itcampo", "vm2"]


def test_no_vivo_mas_com_sem_assinatura_e_pulado():
    nome, porque = E.escolher(hb={"itcampo": 5.0, "vm2": 5.0}, sondar=_sonda(set()), sem_login=lambda n: n == "itcampo")
    assert nome == "vm2" and "sem_assinatura=1" in porque


def test_desligado_so_pelo_interruptor_do_proprio_no(monkeypatch):
    from compliance_agent.fluxo import interruptores as I
    for origem, espera in (("interruptor do nó itcampo", True), ("interruptor global", False)):
        monkeypatch.setattr(I, "ler", lambda *a, _o=origem, **k: ("1", _o))
        assert _DESLIGADO("itcampo") is espera


def test_sem_pg_o_teste_rapido_decide():
    assert E.escolher(hb=None, sondar=_sonda({"itcampo"}), ler_hb=lambda: None)[0] == "itcampo"
    assert E.escolher(hb={}, sondar=_sonda({"vm2"}))[0] == "vm2"


def test_negativo_nenhum_disponivel_nao_escolhe():
    nome, porque = E.escolher(hb={}, sondar=_sonda(set()))
    assert nome is None and "vm2 indisponível" in porque


def test_forcado_pela_variavel(monkeypatch):
    monkeypatch.setenv("JFN_CONFERENCIA_EXECUTOR", "vm2")
    assert E.escolher(hb={"itcampo": 1.0}, sondar=_sonda(set()))[0] == "vm2"
    monkeypatch.setenv("JFN_CONFERENCIA_EXECUTOR", "nuvem")
    assert E.escolher(hb={}, sondar=_sonda({"vm2"}))[0] is None


# ── execução ─────────────────────────────────────────────────────────────────────────────────────────
def _cmd():
    return M.montar_comando("claude-opus-5-5", "SISTEMA 'com aspas' e\nquebra", ())


def test_vm2_manda_args_e_prompt_pela_entrada_padrao_sem_bare():
    visto = {}

    def rodar(cmd, entrada, env, cwd, timeout):
        visto.update(cmd=cmd, entrada=entrada, timeout=timeout)
        return 0, "{}", ""
    E.executar_em("vm2", rodar)(_cmd(), "PROMPT SIGILOSO", {}, "/tmp", 600.0)
    assert visto["cmd"][-3:] == ["vm2", "python3", "-"]
    assert all("PROMPT" not in c and "SISTEMA" not in c for c in visto["cmd"])     # nada no argv do ssh
    assert "PROMPT SIGILOSO" in visto["entrada"] and "--bare" not in visto["entrada"]
    assert "ANTHROPIC_API_KEY" in visto["entrada"]                                  # o receptor tira a chave


def test_receptor_vm2_roda_localmente_com_binario_dublê(tmp_path):
    """O script que vai à VM-2 executa de verdade (com um `claude` falso no HOME) e devolve stdout/rc do CLI."""
    casa = tmp_path / "casa"
    b = casa / ".local" / "bin"
    b.mkdir(parents=True)
    falso = b / "claude"
    falso.write_text("#!/bin/sh\ncat >/dev/null\necho \"{\\\"args\\\": \\\"$1 $2 $3\\\", \\\"key\\\": \\\"${ANTHROPIC_API_KEY:-}\\\"}\"\n")
    falso.chmod(0o755)
    capturado = {}

    def rodar(cmd, entrada, env, cwd, timeout):
        capturado["script"] = entrada
        return 0, "", ""
    E.executar_em("vm2", rodar)(_cmd(), "oi", {}, str(tmp_path), 60.0)
    r = subprocess.run([sys.executable, "-"], input=capturado["script"], capture_output=True, text=True, timeout=60,
                       env={"HOME": str(casa), "PATH": "/usr/bin:/bin", "ANTHROPIC_API_KEY": "nao-pode"})
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert d["args"] == "-p --model claude-opus-5-5" and d["key"] == ""


def test_itcampo_troca_so_o_binario_pelo_wrapper():
    visto = {}
    E.executar_em("itcampo", lambda cmd, *a: visto.update(cmd=cmd) or (0, "", ""))(_cmd(), "x", {}, "/tmp", 60.0)
    assert visto["cmd"][3].endswith("tools/claude_no_itcampo.sh") and visto["cmd"][4] == "-p"


# ── trava de ritmo ───────────────────────────────────────────────────────────────────────────────────
def test_ritmo_do_pg_prevalece(monkeypatch):
    from compliance_agent.fluxo import ritmo
    monkeypatch.setattr(ritmo, "motivo", lambda con, t: "ritmo semanal da assinatura — contido")
    assert E.motivo_ritmo("conferencia_opus", con_pg=object()).startswith("ritmo semanal")
    monkeypatch.setattr(ritmo, "motivo", lambda con, t: None)
    assert E.motivo_ritmo("conferencia_opus", con_pg=object()) is None


def test_sem_pg_vale_o_arquivo_local_e_sem_medicao_a_porta_fecha():
    medido = lambda nivel: (lambda: {"medido": True, "nivel": nivel, "motivo": nivel})   # noqa: E731
    assert E.motivo_ritmo("conferencia_opus", nivel_local=medido("normal")) is None
    assert E.motivo_ritmo("conferencia_opus", nivel_local=medido("economia")) is None    # RESERVA_OPUS
    assert E.motivo_ritmo("conferencia_opus", nivel_local=medido("contido")).startswith("ritmo semanal")
    m = E.motivo_ritmo("conferencia_opus", nivel_local=lambda: {"medido": False, "motivo": "sem medição"})
    assert m.startswith("porta fechada")


# ── integração com a fila ────────────────────────────────────────────────────────────────────────────
def _fila_um():
    con = Q.conectar()
    Q.enfileirar("pericia_execucao", "sei:SEI-1/1/2025", "entrada",
                 motor="groq", resposta=json.dumps({"execucao_comprovada": "sim", "nota_risco_execucao": 1}), con=con)
    return con


def test_conferir_usa_o_executor_escolhido_e_registra():
    con = _fila_um()
    kw = {}

    def opus(t, e, **k):
        kw.update(k)
        return Pensamento(texto=json.dumps({"execucao_comprovada": "sim", "nota_risco_execucao": 1}),
                          modelo="claude-opus-5-5", segundos=1.0, tarefa=t)
    sentinela = object()
    f = Q.conferir(1, pensar=opus, con=con, ritmo=lambda t: None, escolher=lambda: ("vm2", "teste"),
                   executar_em=lambda nome: sentinela, piso=False)
    assert kw["executar"] is sentinela and kw["backend"] == "cli" and f[0]["executor"] == "vm2"


def test_negativo_ritmo_contido_nao_chama_o_opus_em_executor_nenhum():
    con = _fila_um()
    chamou = []
    f = Q.conferir(1, pensar=lambda *a, **k: chamou.append(1), con=con, ritmo=lambda t: "ritmo semanal — contido",
                   escolher=lambda: ("vm2", "x"), piso=False)
    assert f == [] and chamou == [] and Q.pendente("pericia_execucao", "sei:SEI-1/1/2025", con=con)


def test_negativo_sem_executor_a_fila_espera():
    con = _fila_um()
    chamou = []
    f = Q.conferir(1, pensar=lambda *a, **k: chamou.append(1), con=con, ritmo=lambda t: None,
                   escolher=lambda: (None, "ninguém"), piso=False)
    assert f == [] and chamou == []


def test_executor_que_e_o_proprio_no_roda_local_sem_ssh(monkeypatch):
    """28/11/2026: o E12 nativo roda NA VM-2; o ssh para «vm2» de dentro dela não resolvia e gastava o teto."""
    chamados = []
    monkeypatch.setenv("JFN_NO", "vm2")
    ex = E.executar_em("vm2", rodar=lambda cmd, *a: chamados.append(cmd) or (0, "{}", ""))
    ex(["claude", "-p"], "x", {}, "/tmp", 60)
    assert chamados == [["claude", "-p"]]                         # o comando local, sem ssh
    monkeypatch.setenv("JFN_NO", "vm1")
    ex2 = E.executar_em("vm2", rodar=lambda cmd, *a: chamados.append(cmd) or (0, "{}", ""))
    ex2(["claude", "-p"], "x", {}, "/tmp", 60)
    assert chamados[-1][0] == "ssh"                               # de outro nó: o ssh de sempre


def test_p3_sem_cache_atravessa_para_a_vm2(tmp_path):
    """29/11: o P3 (DISABLE_PROMPT_CACHING na conferência) valia no CLI local e NÃO no executor remoto — a conferência
    (75% da cota) seguia gravando ~10 mil tokens de cache por chamada. Só a lista fechada atravessa; chave nunca."""
    casa = tmp_path / "casa"
    b = casa / ".local" / "bin"
    b.mkdir(parents=True)
    falso = b / "claude"
    falso.write_text('#!/bin/sh\ncat >/dev/null\necho "{\\"cache\\": \\"${DISABLE_PROMPT_CACHING:-}\\", \\"x\\": \\"${JFN_SEGREDO:-}\\"}"\n')
    falso.chmod(0o755)
    capturado = {}
    E.executar_em("vm2", lambda cmd, entrada, *a: capturado.update(script=entrada) or (0, "", ""))(
        _cmd(), "oi", {"DISABLE_PROMPT_CACHING": "1", "JFN_SEGREDO": "nao-vai"}, str(tmp_path), 60.0)
    r = subprocess.run([sys.executable, "-"], input=capturado["script"], capture_output=True, text=True, timeout=60,
                       env={"HOME": str(casa), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"cache": "1", "x": ""}


def test_p3_sem_cache_atravessa_para_o_itcampo(tmp_path):
    """O wrapper do it-campo leva DISABLE_PROMPT_CACHING no JSON e o receptor do Windows o aplica (só a lista fechada)."""
    sh = (E._REPO / "tools" / "claude_no_itcampo.sh").read_text()
    assert "DISABLE_PROMPT_CACHING" in sh and "FORCE_PROMPT_CACHING_5M" in sh
    assert 'if [ -n "${ANTHROPIC_BASE_URL:-}" ] ||' in sh          # tarefa com proxy local não vai ao it-campo
    import importlib.util
    spec = importlib.util.spec_from_file_location("claude_remoto", E._REPO / "deploy" / "itcampo" / "claude" / "claude_remoto.py")
    rem = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rem)
    assert rem.ambiente({"DISABLE_PROMPT_CACHING": "1", "ANTHROPIC_API_KEY": "x", "OUTRA": "y"},
                        {"ANTHROPIC_API_KEY": "z", "PATH": "p"}) == {"PATH": "p", "DISABLE_PROMPT_CACHING": "1"}
