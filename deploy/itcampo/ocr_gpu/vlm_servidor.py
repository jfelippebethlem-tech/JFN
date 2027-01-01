"""Leitor de recortes na GPU do it-campo, de graça (24/12/2026, dono: «não é pra usar cota no OCR de jeito algum se há algo
gratuito»). Dois modelos abertos de famílias diferentes da do leitor principal; a bancada está em `~/vault/refatoracao/o36-ocr.md`.

  GET  /saude              → {"motores": {nome: versão}, "pronto": true, "conta": {lotes, imagens, pedidos, trocas, segundos, segundos_troca}}
  POST /ler?motor=<nome>   → {"textos", "motor"}      (corpo = {"imagens": [PNG em base64]}, até `LOTE`)
  POST /soltar             → devolve a memória da placa (o PP-OCRv6 chama antes de uma página gigante)
Os dois modelos ficam na placa enquanto couberem com folga; sem folga, um por vez. Nenhum depois de `OCIOSO` segundos parado: a placa tem 8 GB e o leitor principal vem
primeiro. Só 127.0.0.1. Uso: ~/ocr-vlm/.venv/bin/python vlm_servidor.py
"""
from __future__ import annotations

import base64
import contextlib
import gc
import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PORTA = int(os.environ.get("JFN_OCR_VLM_PORTA", "8793"))
RAIZ = Path(os.environ.get("JFN_OCR_VLM_MODELOS", str(Path.home() / "ocr-vlm" / "modelos")))
PEDIDO = {"paddleocr-vl": "OCR:", "glm-ocr": "Text Recognition:"}      # o texto fixo que cada modelo espera
OCIOSO = 900      # a página gigante e a prova pedem a placa por /soltar; parado por parado, reler custa até 26 s
MAX_TOKENS = 160
LADO_MAX = 2000
# 25/12/2026, medido: reler um modelo custa 2 s com ele no cache do sistema e 26 s sem (a memória da máquina vive apertada): 8
# trocas em 9 min eram ~60% do tempo. Troca-se quando o outro modelo tem um lote cheio, quando este ficou PAUSA sem pedido
# ou quando alguém já espera há ESPERA_MAX.
ESPERA_MAX = 90    # segundos
PAUSA = 10         # segundos
# 26/12/2026, medido: com a memória apertada foram 40 trocas de 51 s em 1 h (65% do tempo), ~2 GB relidos em cada uma, e o disco
# do nó inteiro parado. Os dois limites acima são o piso: esperar vale enquanto custar menos que a última troca.
# 28/12/2026, medido: 10 trocas em 17 lotes, 119 de 213 s só relendo pesos (20 GB do disco em 6 min), com 3,4 GB livres na placa.
FOLGA = 700 << 20      # bytes livres que sobram na placa depois de carregar o segundo modelo
TRABALHO = 500 << 20   # o que uma passada de `LOTE_PX` pede além dos pesos
SOZINHO = 600          # segundos com um modelo só depois de faltar memória com os dois
PRAZO_CLIENTE = 300    # segundos: o `timeout` do pedido em `ocr_recorte.LeitorVLM._pedir`
TURNO = 10         # segundos: até aqui, lotes prontos seguem na mesma vez da placa (cada vez espera as páginas em curso)
LOTE = 16          # um a um a fila parou (24/12/2026): 3 s por recorte e todo documento esperando a vez; em lote, 0,8 s
POR_IMAGEM = 0.26     # segundos de leitura por recorte (1º/01/2027: 14.383 em 3.713 s)
LOTE_PRESO = 120       # segundos: lote normal leva até 15, com a carga do modelo até 60; preso, o processo sai e o systemd religa
ESQUECIDO = PRAZO_CLIENTE + 120     # segundos sem ler nada, com pedido na fila
LOTE_PX = 2_500_000   # pixels por passada. 28/12/2026: 16 recortes grandes (8 Mpx) faziam o GLM reservar 5,9 GB; com o leitor de
                      # páginas passava dos 8, a placa ia à memória do computador e um lote levava mais de 4 minutos, sem erro
TETO_PLACA = 4_600 << 20     # teto duro deste servidor: passar dele vira «out of memory», que `_um_lote` trata, e não lentidão


def motores(raiz: Path = RAIZ) -> dict[str, str]:
    """{nome: versão} dos modelos presentes: `<raiz>/<nome>` aponta para a pasta da versão em uso."""
    return {n: (raiz / n).resolve().name for n in PEDIDO if (raiz / n / "config.json").is_file()}


class _Pedido:
    def __init__(self, nome: str, dados: list[bytes], quando: float):
        self.nome, self.dados, self.quando = nome, dados, quando
        self.textos: list[str] | None = None
        self.erro: Exception | None = None

    @property
    def pronto(self) -> bool:
        return self.textos is not None or self.erro is not None


class Placa:
    """Um LOTE por vez; o segundo modelo só entra ao lado do primeiro se `cabe(nome)`. 25/12/2026: cada documento entrava sozinho, com o lote meio vazio, e a vez trocava
    de modelo (~2 s) a cada pedido. Agora os pedidos que esperam pelo MESMO modelo enchem o lote (até `LOTE`, o de sempre), e
    a troca só vem com lote cheio do outro, `PAUSA` sem pedido deste ou alguém à espera há `ESPERA_MAX`."""

    def __init__(self, carregar, relogio=time.monotonic, dorme=time.sleep, cabe=lambda nome: False,
                 vez=contextlib.nullcontext, aquecer=lambda nome: None):
        self._carregar, self._relogio, self._trava, self._dorme = carregar, relogio, threading.Lock(), dorme
        self.nome, self._ler, self._uso, self._custo = None, None, 0.0, 0.0      # _custo: segundos da última troca
        self._cabe, self._vivos, self._sozinho_ate = cabe, {}, float("-inf")     # _vivos: {nome: ler} dos carregados
        self._vez, self._quem = vez, threading.Lock()                            # a vez na placa; uma thread a pede
        self._aquecer = aquecer                                                  # traz os pesos do disco, sem a placa
        self._fila: list[_Pedido] = []
        self._porta = threading.Lock()               # protege só a fila
        self._em_curso: float | None = None          # quando começou o lote que está na placa
        self.conta = {"lotes": 0, "imagens": 0, "pedidos": 0, "trocas": 0, "segundos": 0.0, "segundos_troca": 0.0}

    def ler(self, nome: str, dados: list[bytes]) -> list[str]:
        p = _Pedido(nome, dados, self._relogio())
        with self._porta:
            self._fila.append(p)
        while not p.pronto:                          # quem pega a trava lê o lote de todos; os outros acham o seu pronto
            with self._quem:
                leu = p.pronto or self._turno()
            if not leu:
                self._dorme(0.2)
        if p.erro is not None:
            raise p.erro
        return p.textos

    def _turno(self) -> bool:
        """Pede a vez só com lote a ler, e SEM a trava na mão: a página gigante chama `soltar` com a vez dela (28/12/2026)."""
        if not (lote := self._escolher(tirar=False)):
            return False
        if lote[0].nome not in self._vivos:
            self._aquecer(lote[0].nome)
        with self._vez():
            t0, leu = self._relogio(), False
            while True:
                with self._trava:
                    if not self._um_lote():
                        return leu
                leu = True
                if self._relogio() - t0 >= TURNO or not self._fila:
                    return True

    def preso(self) -> bool:
        """Lote parado, ou pedido esquecido na fila além do prazo de quem pediu (preso na vez ou ao devolver memória, 29/12/2026)."""
        agora, fila = self._relogio(), list(self._fila)
        return ((t0 := self._em_curso) is not None and agora - t0 > LOTE_PRESO) or \
            (bool(fila) and agora - max(fila[0].quando, self._uso) > ESQUECIDO)

    def pausa(self) -> float:
        return max(PAUSA, self._custo)

    def vale_trocar(self) -> float:
        """Recortes do outro modelo que pagam a troca. 1º/01/2027, medido: 16 recortes (4 s) bastavam para uma troca de 15 s; 150
        trocas em 4,8 h releram 456 GB, e o disco do nó passou 70% do tempo parado. Troca barata (2 s) continua em um lote."""
        return max(LOTE, self._custo / POR_IMAGEM)

    def espera_max(self) -> float:
        """Até 4 trocas de espera, com folga para a troca, o lote em curso e a resposta caberem no prazo do cliente."""
        return max(ESPERA_MAX, min(4 * self._custo, PRAZO_CLIENTE - 2 * self._custo - 30))

    def _escolher(self, tirar: bool = True) -> list[_Pedido]:
        """O próximo lote, ou [] se vale esperar mais um pouco antes de trocar de modelo. `tirar=False` só pergunta."""
        with self._porta:
            if not self._fila:
                return []
            velho, agora = self._fila[0], self._relogio()
            nome = velho.nome
            if self.nome is not None and nome not in self._vivos and agora - velho.quando < self.espera_max():
                do_outro = sum(len(p.dados) for p in self._fila if p.nome != self.nome)
                if any(p.nome == self.nome for p in self._fila):
                    nome = self.nome
                elif do_outro < self.vale_trocar() and agora - self._uso < self.pausa():
                    return []
            lote, n = [], 0
            for p in [p for p in self._fila if p.nome == nome]:
                if lote and n + len(p.dados) > LOTE:
                    continue
                lote.append(p)
                n += len(p.dados)
            if tirar:
                self._fila = [p for p in self._fila if p not in lote]
        return lote

    def _um_lote(self) -> bool:
        if not (lote := self._escolher()):
            return False
        t0 = self._em_curso = self._relogio()
        try:
            self._usar(lote[0].nome)
            dados = [d for p in lote for d in p.dados]
            try:
                textos = self._ler(dados)
            except RuntimeError as e:                # o OutOfMemoryError do torch; com os dois carregados, refaz com um só
                if len(self._vivos) < 2 or not sem_memoria(e):
                    raise
                textos = None
            if textos is None:                       # fora do except: a exceção segurava os tensores do lote que falhou
                self._sozinho_ate = self._relogio() + SOZINHO
                self._soltar()
                self._usar(lote[0].nome)
                textos = self._ler(dados)
            for p in lote:
                p.textos, textos = textos[:len(p.dados)], textos[len(p.dados):]
        except Exception as e:                       # noqa: BLE001 — vai a quem pediu, que responde 500
            for p in lote:
                p.erro = e
            if len(lote) > 1 and not sem_memoria(e):     # uma imagem ruim não derruba o pedido dos outros
                for p in lote:
                    try:
                        p.textos, p.erro = self._ler(p.dados), None
                    except Exception as e1:          # noqa: BLE001
                        p.erro = e1
        finally:
            self._uso, self._em_curso = self._relogio(), None
            self.conta["lotes"] += 1
            self.conta["pedidos"] += len(lote)
            self.conta["imagens"] += sum(len(p.dados) for p in lote)
            self.conta["segundos"] = round(self.conta["segundos"] + self._uso - t0, 1)
            if len(self._vivos) > 1:
                esvaziar_placa()                     # a sobra do lote volta ao leitor principal
            devolver_memoria()
        return True

    def _usar(self, nome: str) -> None:
        if nome not in self._vivos:
            t0 = self._relogio()
            if self._vivos and (t0 < self._sozinho_ate or not self._cabe(nome)):
                self._soltar()
            self._vivos[nome] = self._carregar(nome)
            self._custo = self._relogio() - t0
            self.conta["trocas"] += 1
            self.conta["segundos_troca"] = round(self.conta["segundos_troca"] + self._custo, 1)
        self.nome, self._ler = nome, self._vivos[nome]

    def soltar(self, ocioso: float = 0) -> bool:
        with self._trava:
            if self.nome is None or self._relogio() - self._uso < ocioso:
                return False
            self._soltar()
            return True

    def _soltar(self) -> None:
        self.nome = self._ler = None
        self._vivos.clear()
        gc.collect()
        esvaziar_placa()


def sem_memoria(e: Exception) -> bool:
    return "out of memory" in str(e) or "CUDA error" in str(e)


def esvaziar_placa() -> None:
    import sys
    if (torch := sys.modules.get("torch")) is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


def cabe_na_placa(nome: str, raiz: Path = RAIZ) -> bool:
    import torch
    livre, _ = torch.cuda.mem_get_info()
    peso = sum(a.stat().st_size for a in (raiz / nome).resolve().glob("*.safetensors"))
    return livre >= peso + FOLGA and torch.cuda.memory_allocated() + peso + TRABALHO <= TETO_PLACA


def aquecer(nome: str, raiz: Path = RAIZ) -> None:
    """Lê os pesos para o cache do sistema ANTES de pedir a vez. 29/12/2026, medido: 38 trocas de 7 s (276 dos 487 s deste
    servidor) eram leitura do SSD com a placa reservada e o leitor de páginas parado; com o arquivo no cache, 2 s."""
    with contextlib.suppress(OSError):
        for a in (raiz / nome).resolve().glob("*.safetensors"):
            with a.open("rb", buffering=0) as f:
                while f.read(8 << 20):
                    pass


def devolver_memoria() -> None:
    """25/12/2026: cada pedido vem numa thread nova, e o glibc guardava em 125 arenas o que os pesos e as imagens já tinham
    largado: 4,9 dos 6 GB do teto, e a máquina sem memória fechava as vagas do OCR. (Mesmo caso do trabalhador, 19/11.)"""
    import ctypes
    if trim := getattr(ctypes.CDLL(None), "malloc_trim", None):      # só a glibc tem
        trim(0)


def partes(pixels: list[int], teto: int = LOTE_PX) -> list[tuple[int, int]]:
    """Fatias [a, b) seguidas, cada uma até `teto` pixels; a imagem maior que o teto vai sozinha."""
    out, a, soma = [], 0, 0
    for i, n in enumerate(pixels):
        if i > a and soma + n > teto:
            out.append((a, i))
            a, soma = i, 0
        soma += n
    return [*out, (a, len(pixels))] if pixels else []


def carregar(nome: str, pasta: str | None = None):
    os.environ.setdefault("USE_HUB_KERNELS", "NO")      # com `accelerate`, o transformers procura peças na rede e a carga falha
    import torch
    torch.cuda.set_per_process_memory_fraction(min(1.0, TETO_PLACA / torch.cuda.get_device_properties(0).total_memory))
    from PIL import Image
    from transformers import AutoModelForImageTextToText, AutoProcessor
    pasta = pasta or str((RAIZ / nome).resolve())
    proc = AutoProcessor.from_pretrained(pasta, local_files_only=True)
    # direto na placa (`accelerate`), sem a cópia inteira na memória do computador; o modelo em 4 bits só entra assim
    modelo = AutoModelForImageTextToText.from_pretrained(pasta, dtype=torch.bfloat16, local_files_only=True, device_map={"": 0}).eval()
    esvaziar_placa()                              # a sobra da carga não pode barrar o segundo modelo

    proc.tokenizer.padding_side = "left"          # em lote, o texto gerado começa no mesmo ponto para todos

    def ler(dados: list[bytes]) -> list[str]:
        ims = []
        for d in dados:
            im = Image.open(io.BytesIO(d)).convert("RGB")
            im.thumbnail((LADO_MAX, LADO_MAX))
            ims.append(im)
        textos: list[str] = []
        for a, b in partes([im.width * im.height for im in ims]):
            textos += _passada(ims[a:b])
        if len(ims) > 1 and sum(im.width * im.height for im in ims) > LOTE_PX:
            esvaziar_placa()                         # a sobra das passadas grandes volta ao leitor de páginas
        return textos

    def _passada(ims: list) -> list[str]:
        msgs = []
        for im in ims:
            msgs.append([{"role": "user", "content": [{"type": "image", "image": im}, {"type": "text", "text": PEDIDO[nome]}]}])
        ent = proc.apply_chat_template(msgs, add_generation_prompt=True, tokenize=True, return_dict=True,
                                       return_tensors="pt", padding=True).to("cuda")
        ent.pop("token_type_ids", None)
        with torch.no_grad():
            # 28/12/2026: o config do PaddleOCR-VL traz use_cache=false, e cada letra relia a imagem e o texto inteiros do lote.
            # Com a memória, 213 → 55 ms por passo. O texto muda em ~1,6% dos recortes (hífen, espaço), mas o gabarito dá a mesma
            # nota: 201 certos e 4 inventados em 220, antes e depois
            s = modelo.generate(**ent, max_new_tokens=MAX_TOKENS, do_sample=False, use_cache=True)
        return [proc.decode(x[ent["input_ids"].shape[1]:], skip_special_tokens=True) for x in s]
    return ler


def main() -> None:
    from vez_da_placa import Vez                  # ao lado deste arquivo; o leitor de páginas usa a mesma
    placa = Placa(carregar, cabe=cabe_na_placa, vez=Vez().lote, aquecer=aquecer)

    def vigia():
        while True:
            time.sleep(15)
            placa.soltar(OCIOSO)
    threading.Thread(target=vigia, daemon=True).start()

    class H(BaseHTTPRequestHandler):
        def _json(self, cod: int, obj: dict) -> None:
            corpo = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(cod)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def do_GET(self):
            m = motores()
            self._json(200, {"motores": m, "pronto": bool(m), "conta": placa.conta}) if self.path == "/saude" else self._json(404, {})

        def do_POST(self):
            u = urlparse(self.path)
            dados = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if u.path == "/soltar":
                return self._json(200, {"soltou": placa.soltar()})
            nome = (parse_qs(u.query).get("motor") or [""])[0]
            versao = motores().get(nome)
            if u.path != "/ler" or not versao:
                return self._json(404, {"erro": f"motor ausente: {nome!r}"})
            try:
                imagens = [base64.b64decode(x) for x in json.loads(dados)["imagens"]]
                if not 0 < len(imagens) <= LOTE:
                    raise ValueError(f"{len(imagens)} imagens (de 1 a {LOTE})")
                self._json(200, {"textos": placa.ler(nome, imagens), "motor": versao})
            except (OSError, ValueError, KeyError, RuntimeError) as e:
                erro = f"{type(e).__name__}: {str(e)[:300]}"
                print(f"[vlm] /ler 500 — {erro}", flush=True)
                self._json(500, {"erro": erro})
                if sem_memoria(e):    # processo envenenado: o systemd religa limpo
                    os._exit(1)

        def log_message(self, *a):
            pass

    def vigiar() -> None:
        while not placa.preso():
            time.sleep(5)
        print("[vlm] placa presa: saio para o systemd religar", flush=True)
        os._exit(1)

    threading.Thread(target=vigiar, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORTA), H).serve_forever()


if __name__ == "__main__":
    main()
