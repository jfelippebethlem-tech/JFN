"""Caminho A (11/12/2026): o proxy tira cache_control só da ÚLTIMA mensagem e repassa o resto intacto."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from compliance_agent.llm import proxy_cache as PC


def test_tira_so_da_ultima_mensagem():
    corpo = {"system": [{"type": "text", "text": "regras", "cache_control": {"type": "ephemeral"}}],
             "messages": [{"role": "user", "content": [{"type": "text", "text": "a", "cache_control": {"type": "ephemeral"}}]},
                          {"role": "assistant", "content": "ok"},
                          {"role": "user", "content": [{"type": "text", "text": "docs", "cache_control": {"type": "ephemeral"}}]}]}
    assert PC.tirar_cache_da_ultima(corpo) == 1
    assert "cache_control" in corpo["system"][0]
    assert "cache_control" in corpo["messages"][0]["content"][0]
    assert "cache_control" not in corpo["messages"][-1]["content"][0]
    assert corpo["messages"][-1]["content"][0]["text"] == "docs"


def test_outros_caminhos_e_nao_json_passam_intactos():
    assert PC.reescrever("/v1/models", b'{"x":1}') == b'{"x":1}'
    assert PC.reescrever("/v1/messages", b"nao-json") == b"nao-json"
    assert PC.reescrever("/v1/messages", None) is None


def test_ligado_por_tarefa_e_interruptor(monkeypatch):
    monkeypatch.delenv("JFN_CLAUDE_PROXY_TAREFAS", raising=False)
    monkeypatch.delenv("JFN_CLAUDE_PROXY_CACHE", raising=False)
    assert PC.ligado("pericia_integral") and PC.ligado("leitura_integral")
    assert not PC.ligado("conferencia_opus")
    monkeypatch.setenv("JFN_CLAUDE_PROXY_CACHE", "0")
    assert not PC.ligado("pericia_integral")


def test_repasse_ponta_a_ponta(monkeypatch):
    recebido = {}

    class Alvo(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            recebido["corpo"] = json.loads(self.rfile.read(int(self.headers["content-length"])))
            recebido["auth"] = self.headers.get("authorization")
            out = b'{"ok":true}'
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Alvo)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(PC, "ALVO", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setattr(PC, "_estado", {"url": None, "falhou": None, "pedidos": 0, "tirados": 0, "pid": None})
    import httpx
    u = PC.url()
    corpo = {"messages": [{"role": "user", "content": [{"type": "text", "text": "d", "cache_control": {"type": "ephemeral"}}]}]}
    r = httpx.post(u + "/v1/messages", json=corpo, headers={"authorization": "Bearer t"})
    srv.shutdown()
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert "cache_control" not in recebido["corpo"]["messages"][-1]["content"][0]
    assert recebido["auth"] == "Bearer t"


def test_motor_aponta_o_cli_para_o_proxy(monkeypatch):
    from compliance_agent.llm import claude_motor as M
    monkeypatch.delenv("JFN_CLAUDE_SEM_CACHE", raising=False)
    monkeypatch.delenv("JFN_CLAUDE_PROXY_CACHE", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.setattr(PC, "url", lambda: "http://127.0.0.1:9")
    assert M.ambiente_da_tarefa("pericia_integral")["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:9"
    assert "ANTHROPIC_BASE_URL" not in M.ambiente_da_tarefa("conferencia_opus")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://gw")
    assert M.ambiente_da_tarefa("pericia_integral")["ANTHROPIC_BASE_URL"] == "http://gw"
    monkeypatch.delenv("ANTHROPIC_BASE_URL")
    monkeypatch.setattr(PC, "url", lambda: None)
    assert "ANTHROPIC_BASE_URL" not in M.ambiente_da_tarefa("pericia_integral")


def test_processo_filho_de_fork_sobe_o_proprio_proxy():
    """11/12/2026: na VM-1 um filho de fork herdou a URL sem a thread que escuta (ECONNREFUSED no CLI)."""
    import os
    u = PC.url()
    assert u and PC._escutando(u)
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r)
        filho = PC.url()
        os.write(w, f"{filho}|{PC._escutando(filho) if filho else False}".encode())
        os._exit(0)
    os.close(w)
    os.waitpid(pid, 0)
    filho, ok = os.read(r, 200).decode().split("|")
    assert filho != u and ok == "True"


def test_porta_morta_nao_vai_para_o_cli(monkeypatch):
    import os
    monkeypatch.setattr(PC, "_estado", {"url": "http://127.0.0.1:9", "falhou": None, "pedidos": 0, "tirados": 0,
                                        "pid": os.getpid()})
    u = PC.url()
    assert u != "http://127.0.0.1:9" and PC._escutando(u)


def test_no_wsl_as_variaveis_do_cache_atravessam_para_o_cli_do_windows(monkeypatch):
    """12/12/2026: o CLI do it-campo é o do Windows; sem WSLENV o proxy e o cache de 5 min não chegavam."""
    import os
    from compliance_agent.llm import claude_motor as M, proxy_cache as PC
    monkeypatch.setattr(os, "uname", lambda: os.uname_result(("Linux", "h", "6.6.87.2-microsoft-standard-WSL2", "", "x")))
    monkeypatch.setattr(PC, "url", lambda: "http://127.0.0.1:18740")
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.setenv("WSLENV", "USERPROFILE/p")
    e = M.ambiente_da_tarefa("pericia_integral")
    assert e["WSLENV"].split(":") == ["USERPROFILE/p", "ANTHROPIC_BASE_URL", "FORCE_PROMPT_CACHING_5M",
                                    "DISABLE_AUTOUPDATER"]


def test_prompt_na_penultima_mensagem_perde_o_cache():
    """13/12/2026: o CLI 2.1.346 fecha o pedido com uma mensagem de papel `system`; o prompt fica na anterior."""
    from compliance_agent.llm import proxy_cache as P
    texto = "PROCESSO X — fatia 1 de 3\n\n<<<DADOS marcador=ab>>>\nab|doc"
    corpo = {"messages": [{"role": "user", "content": [{"type": "text", "text": "contexto"},
                                                        {"type": "text", "text": texto,
                                                         "cache_control": {"type": "ephemeral"}}]},
                          {"role": "system", "content": [{"type": "text", "text": "aviso"}]}]}
    assert P.tirar_cache_da_ultima(corpo) == 1
    blocos = corpo["messages"][0]["content"]
    assert [("cache_control" in b) for b in blocos] == [False, False] and blocos[1]["text"] == texto


def test_regras_comuns_ganham_ponto_de_cache_proprio():
    """Ideia 4 (15/12/2026): o system é «regras (iguais em todo processo) + CONTEXTO DO PROCESSO». Com um ponto de cache
    só no fim, a 1ª fatia de cada processo regravava as regras. Separadas em bloco próprio com cache_control, a 1ª
    fatia do processo seguinte as LÊ. O texto enviado é o mesmo; sem o marcador, ou já com 4 pontos, nada muda."""
    ttl = {"type": "ephemeral"}
    regras, ctx = "REGRAS DA PERÍCIA", "\n\n=== CONTEXTO DO PROCESSO X (o mesmo) ===\nficha"
    corpo = {"system": [{"type": "text", "text": "cabeçalho do CLI"},
                        {"type": "text", "text": regras + ctx, "cache_control": ttl}],
             "messages": [{"role": "user", "content": [{"type": "text", "text": "docs"}]}]}
    assert PC.cache_nas_regras_comuns(corpo) == 1
    s = corpo["system"]
    assert [b["text"] for b in s] == ["cabeçalho do CLI", regras, ctx]
    assert s[1]["cache_control"] == ttl and s[2]["cache_control"] == ttl and "cache_control" not in s[0]
    assert "".join(b["text"] for b in s[1:]) == regras + ctx                     # texto idêntico
    assert PC.cache_nas_regras_comuns(corpo) == 0                                  # idempotente
    sem = {"system": [{"type": "text", "text": "sem marcador", "cache_control": ttl}], "messages": []}
    assert PC.cache_nas_regras_comuns(sem) == 0
    cheio = {"system": [{"type": "text", "text": regras + ctx, "cache_control": ttl}],
             "messages": [{"role": "user", "content": [{"type": "text", "text": str(i), "cache_control": ttl}
                                                        for i in range(3)]}]}
    assert PC.cache_nas_regras_comuns(cheio) == 0                                  # já com 4 pontos: o limite da API


def test_prefixo_da_fatia_ganha_ponto_de_cache_com_o_ttl_do_system(monkeypatch):
    """16/12/2026, ideia 2 da cota: o trecho até a marca de fim do prefixo (linha do tempo do processo) ganha ponto de
    cache; o resto da mensagem (a fatia) segue sem."""
    cc = {"type": "ephemeral", "ttl": "5m"}
    corpo = {"system": [{"type": "text", "text": "regras", "cache_control": cc}],
             "messages": [{"role": "user", "content": [{"type": "text", "text": "<<<DADOS>>>\nlinha\n"
                           + PC.MARCA_FIM_PREFIXO + "PROCESSO X — fatia 2 de 3\n<<<DADOS>>>doc"}]},
                          {"role": "system", "content": "fim"}]}
    assert PC.cache_no_prefixo_da_fatia(corpo) == 1
    a, b = corpo["messages"][0]["content"]
    assert a["text"].endswith(PC.MARCA_FIM_PREFIXO) and a["cache_control"] == cc and "cache_control" not in b
    assert b["text"].startswith("PROCESSO X — fatia 2 de 3")
    assert PC.cache_no_prefixo_da_fatia(corpo) == 0                   # já separado: a marca não está mais no meio
    monkeypatch.setenv("JFN_CLAUDE_CACHE_LINHA", "0")
    sem = {"system": corpo["system"], "messages": [{"role": "user", "content": "x" + PC.MARCA_FIM_PREFIXO + "y"}]}
    assert PC.cache_no_prefixo_da_fatia(sem) == 0
