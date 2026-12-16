"""Proxy local do cache (caminho A, 11/12/2026) — só 127.0.0.1, dentro do processo que chama o `claude -p`.

MEDIDO 11/12: na perícia/leitura fatia a fatia, os DOCUMENTOS vão na última mensagem e o CLI marca `cache_control`
nela — são gravados no cache (1,25 × com FORCE_PROMPT_CACHING_5M) e nunca relidos. Este proxy tira o `cache_control`
SÓ dos blocos da ÚLTIMA mensagem de POST /v1/messages: os documentos passam a custar 1 × (entrada comum) e o system
(regras + prefixo do processo) segue gravado e relido (teste: 2ª chamada cr=24.545, docs input=11.043).
Não mexe em prompt, modelo, saída nem credencial; não registra cabeçalho nem corpo.
Sobe uma vez por processo (thread daemon, porta livre). Se não subir, `url()` devolve None e o CLI vai direto.
Interruptor: JFN_CLAUDE_PROXY_CACHE=0 (sem deploy)."""
from __future__ import annotations

import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger(__name__)

ALVO = os.environ.get("JFN_CLAUDE_PROXY_ALVO", "https://api.anthropic.com")
TAREFAS_PADRAO = "pericia_integral,leitura_integral"
_PULA = {"host", "content-length", "connection", "accept-encoding", "transfer-encoding", "keep-alive"}

_trava = threading.Lock()
_estado: dict = {"url": None, "falhou": None, "pedidos": 0, "tirados": 0, "pid": None, "motivo": None}


def tirar_cache_da_ultima(corpo: dict) -> int:
    """Remove `cache_control` dos blocos da última mensagem; devolve quantos tirou. System e mensagens anteriores ficam."""
    n = 0
    for m in _do_pedido(corpo):
        cont = m.get("content")
        for b in cont if isinstance(cont, list) else []:
            if isinstance(b, dict) and b.pop("cache_control", None) is not None:
                n += 1
    return n


# Ideia 4 da cota (15/12/2026, risco zero): o system da perícia é «regras (iguais em todo processo)» + o contexto do
# processo (periciar.prefixo_do_processo, a partir deste marcador). Com o único ponto de cache no fim do system, a 1ª
# fatia de cada processo regravava as regras; com um ponto também no fim das regras, ela as LÊ do cache (0,1 × em vez
# de 1,25 ×). O texto enviado é o mesmo. Interruptor: JFN_CLAUDE_CACHE_REGRAS=0.
MARCA_CONTEXTO = "\n\n=== CONTEXTO DO "
MAX_PONTOS = 4                                          # limite de cache_control por pedido na API


def _pontos(corpo: dict) -> int:
    blocos = [*(corpo.get("system") if isinstance(corpo.get("system"), list) else []), *(corpo.get("tools") or [])]
    for m in corpo.get("messages") or []:
        c = m.get("content") if isinstance(m, dict) else None
        blocos += c if isinstance(c, list) else []
    return sum(1 for b in blocos if isinstance(b, dict) and "cache_control" in b)


def cache_nas_regras_comuns(corpo: dict) -> int:
    """Separa o bloco do system que traz o contexto do processo em «regras» (com ponto de cache próprio) + «contexto»;
    devolve 1 se separou."""
    sis = corpo.get("system")
    if os.environ.get("JFN_CLAUDE_CACHE_REGRAS", "1") == "0" or not isinstance(sis, list) or _pontos(corpo) >= MAX_PONTOS:
        return 0
    for i, b in enumerate(sis):
        txt = b.get("text") if isinstance(b, dict) and b.get("type") == "text" else None
        k = txt.find(MARCA_CONTEXTO) if txt and "cache_control" in b else -1
        if k > 0:
            regras = {**b, "text": txt[:k]}
            sis[i:i + 1] = [regras, {**b, "text": txt[k:]}]
            return 1
    return 0


# Ideia 2 da cota (16/12/2026): com `pericia_linha_cache`, a mensagem da fatia começa pela linha do tempo do processo
# (igual em todas as fatias) e a marca abaixo fecha esse trecho: um ponto de cache nela faz a 2ª fatia em diante ler a
# linha do tempo do cache. Mesmo TTL do ponto do system. Interruptor: JFN_CLAUDE_CACHE_LINHA=0.
MARCA_FIM_PREFIXO = "=== FIM DO PREFIXO DO PROCESSO ===\n"


def cache_no_prefixo_da_fatia(corpo: dict) -> int:
    """Separa o bloco de texto do pedido que traz MARCA_FIM_PREFIXO em «prefixo» (com ponto de cache) + resto; 1 se
    separou."""
    sis = corpo.get("system")
    cc = next((b["cache_control"] for b in (sis if isinstance(sis, list) else [])
               if isinstance(b, dict) and "cache_control" in b), None)
    if os.environ.get("JFN_CLAUDE_CACHE_LINHA", "1") == "0" or cc is None or _pontos(corpo) >= MAX_PONTOS:
        return 0
    for m in _do_pedido(corpo)[:1]:
        cont = m.get("content")
        if isinstance(cont, str):
            cont = m["content"] = [{"type": "text", "text": cont}]
        for i, b in enumerate(cont if isinstance(cont, list) else []):
            txt = b.get("text") if isinstance(b, dict) and b.get("type") == "text" and "cache_control" not in b else None
            k = txt.find(MARCA_FIM_PREFIXO) if txt else -1
            if k > 0:
                k += len(MARCA_FIM_PREFIXO)
                cont[i:i + 1] = [{**b, "text": txt[:k], "cache_control": dict(cc)}, {**b, "text": txt[k:]}]
                return 1
    return 0


def _do_pedido(corpo: dict) -> list:
    """A última mensagem do usuário e o que vem depois dela. 13/12/2026 MEDIDO: o CLI 2.1.346 manda o prompt na
    PENÚLTIMA mensagem e fecha com uma de papel `system` — `messages[-1]` sozinho não é o pedido."""
    msgs = [m for m in corpo.get("messages") or [] if isinstance(m, dict)]
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i].get("role") == "user":
            return msgs[i:]
    return msgs[-1:]


def reescrever(caminho: str, dados: bytes | None) -> bytes | None:
    if not dados or not caminho.split("?")[0].endswith("/v1/messages"):
        return dados
    try:
        corpo = json.loads(dados)
    except ValueError:
        return dados                                    # não-JSON: repassa intacto
    n = tirar_cache_da_ultima(corpo)
    r = cache_nas_regras_comuns(corpo)
    lt = cache_no_prefixo_da_fatia(corpo)
    _estado["pedidos"] += 1
    _estado["tirados"] += n
    _estado["regras"] = _estado.get("regras", 0) + r
    _estado["linha"] = _estado.get("linha", 0) + lt
    return json.dumps(corpo, ensure_ascii=False).encode() if n or r or lt else dados


def _handler(cliente):
    import httpx

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _repassar(self, metodo: str):
            n = int(self.headers.get("content-length") or 0)
            dados = reescrever(self.path, self.rfile.read(n) if n else None)
            cab = {k: v for k, v in self.headers.items() if k.lower() not in _PULA}
            try:
                with cliente.stream(metodo, ALVO + self.path, headers=cab, content=dados) as r:
                    self.send_response(r.status_code)
                    for k, v in r.headers.items():
                        if k.lower() not in _PULA:
                            self.send_header(k, v)
                    self.send_header("connection", "close")
                    self.end_headers()
                    for pedaco in r.iter_raw():
                        self.wfile.write(pedaco)
                        self.wfile.flush()
            except (httpx.HTTPError, OSError) as e:     # o CLI vê 502 e aplica o próprio retry
                log.warning("proxy_cache: falha ao repassar (%s)", type(e).__name__)
                try:
                    self.send_error(502)
                except OSError as e2:                   # o CLI já fechou a conexão
                    log.debug("proxy_cache: 502 não entregue (%s)", type(e2).__name__)
            self.close_connection = True

        def do_POST(self):
            self._repassar("POST")

        def do_GET(self):
            self._repassar("GET")

    return H


def ligado(tarefa: str) -> bool:
    if os.environ.get("JFN_CLAUDE_PROXY_CACHE", "1") == "0":
        return False
    tarefas = {t.strip() for t in os.environ.get("JFN_CLAUDE_PROXY_TAREFAS", TAREFAS_PADRAO).split(",") if t.strip()}
    return tarefa in tarefas


# 12/12/2026 MEDIDO: os jobs rodam na fatia jfn-coletor.slice, cujo filtro de saída (deploy/seguranca/
# nftables-egress.nft, conjunto loopback_tcp) só libera portas FIXAS de 127.0.0.1 — com porta 0 (aleatória) o CLI
# dentro do job levava reject e a chamada ia direto (log px=-(porta_nao_conecta)), embora fora da fatia funcionasse.
# A faixa abaixo é a que o filtro libera; um proxy por processo, então cabem 40 jobs simultâneos por nó.
PORTAS = range(18740, 18780)


def _abrir(handler) -> ThreadingHTTPServer:
    for porta in PORTAS:
        try:
            return ThreadingHTTPServer(("127.0.0.1", porta), handler)
        except OSError:
            continue
    raise OSError(f"nenhuma porta livre em {PORTAS.start}-{PORTAS.stop - 1}")


def _escutando(u: str) -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(u.rsplit(":", 1)[1])), timeout=1.0):
            return True
    except OSError:
        return False


def url() -> str | None:
    """URL do proxy deste processo (sobe na 1ª vez); None se não subiu — o chamador segue direto."""
    with _trava:
        if _estado.get("pid") != os.getpid():
            # 11/12/2026 (ECONNREFUSED na VM-1): processo FILHO de um fork herda a URL mas não a thread que escuta —
            # cada processo sobe o seu
            _estado.update(url=None, falhou=None, pid=os.getpid())
        if _estado["url"] and not _escutando(_estado["url"]):
            log.warning("proxy_cache: %s não responde — subindo de novo", _estado["url"])
            _estado["url"] = None
        if _estado["url"] or _estado["falhou"]:
            return _estado["url"]
        try:
            import httpx
            cliente = httpx.Client(timeout=httpx.Timeout(3600.0, connect=30.0))
            srv = _abrir(_handler(cliente))
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, name="proxy_cache", daemon=True).start()
            u = f"http://127.0.0.1:{srv.server_address[1]}"
            if _escutando(u):
                _estado.update(url=u, motivo=None)
            else:
                srv.server_close()
                _estado.update(url=None, motivo="porta_nao_conecta")
                log.warning("proxy_cache: %s não conecta logo após subir — chamadas vão direto", u)
        except (ImportError, OSError) as e:
            _estado["falhou"] = type(e).__name__
            _estado["motivo"] = f"nao_subiu_{type(e).__name__}"
            log.warning("proxy_cache: não subiu (%s) — chamadas vão direto", _estado["falhou"])
        return _estado["url"]


def anotar(motivo: str) -> None:
    """Por que a última chamada deste processo NÃO passou pelo proxy (vai no log do motor: px=-(motivo))."""
    if _estado.get("pid") != os.getpid():
        _estado.update(url=None, falhou=None, pid=os.getpid())
    _estado["motivo"] = motivo


def estado() -> dict:
    return dict(_estado)
