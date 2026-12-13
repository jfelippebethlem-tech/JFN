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


def test_prefixo_do_processo_e_marcado_para_cache_e_documento_nao_move_o_corte():
    """12/12/2026: as instruções do processo (iguais em todas as fatias) viram um bloco com cache; a linha da fatia e os
    documentos seguem sem cache. Um documento que traga o texto do corte não muda nada: só vale antes do bloco de dados."""
    proc = "PROCESSO X — 9 fatias\n" + "ficha e sinais do processo\n" * 200
    resto = PC.CORTE + "fatia 3 de 9 do PROCESSO X\n\n<<<DADOS marcador=ABCDEFGHIJ>>>\nABCDEFGHIJ| peça" + PC.CORTE + "x"
    corpo = {"system": [{"type": "text", "text": "regras", "cache_control": {"type": "ephemeral"}}],
             "messages": [{"role": "user", "content": [{"type": "text", "text": proc + resto,
                                                        "cache_control": {"type": "ephemeral"}}]}]}
    assert PC.tirar_cache_da_ultima(corpo) == 1 and PC.marcar_prefixo_do_processo(corpo) == 1
    a, b = corpo["messages"][0]["content"]
    assert a == {"type": "text", "text": proc, "cache_control": {"type": "ephemeral"}}
    assert b == {"type": "text", "text": resto} and a["text"] + b["text"] == proc + resto      # nenhum caractere muda
    sem = {"messages": [{"role": "user", "content": "PROCESSO X — fatia 3 de 9\n\n<<<DADOS marcador=A>>>" + PC.CORTE}]}
    assert PC.marcar_prefixo_do_processo(sem) == 0                                             # sem o corte: intacto
    curto = {"messages": [{"role": "user", "content": "curto" + resto}]}
    assert PC.marcar_prefixo_do_processo(curto) == 0                                           # prefixo que não paga


def test_prompt_na_penultima_mensagem_e_marcado_e_perde_o_cache():
    """13/12/2026: o CLI 2.1.346 fecha o pedido com uma mensagem de papel `system`; o prompt fica na anterior."""
    from compliance_agent.llm import proxy_cache as P
    texto = "PROCESSO X — 3 fatias\n" + "premissa\n" * 400 + f"{P.CORTE}fatia 1 de 3\n\n{P._ABRE_DADOS}ab>>>\nab|doc"
    corpo = {"messages": [{"role": "user", "content": [{"type": "text", "text": "contexto"},
                                                        {"type": "text", "text": texto,
                                                         "cache_control": {"type": "ephemeral"}}]},
                          {"role": "system", "content": [{"type": "text", "text": "aviso"}]}]}
    assert P.tirar_cache_da_ultima(corpo) == 1 and P.marcar_prefixo_do_processo(corpo) == 1
    blocos = corpo["messages"][0]["content"]
    assert [("cache_control" in b) for b in blocos] == [False, True, False]
    assert blocos[1]["text"] + blocos[2]["text"] == texto and blocos[2]["text"].startswith(P.CORTE)
