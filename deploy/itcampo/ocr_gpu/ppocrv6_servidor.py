"""Servidor local do PP-OCRv6 na GPU do it-campo (27/11/2026) — o motor principal do E5 escolhido pela bancada O3.6/O3.7
no controle nativo (verdade = texto do PDF, 200 páginas): PP-OCRv6 97,07% de acerto · RapidOCR 94,67% · Surya 69,42%;
na GPU (RTX 5070, paddlepaddle-gpu cu129) 1,19 s/página (p50) contra 4,4 s do Surya, MESMO acerto da CPU.

Roda no ambiente isolado ~/ocr-ppocrv6 (paddle com CUDA), fora do worker do JFN — o executor do E5
(`aplicacao/estagios/ocr.ExecutorPPOCRv6`) é só o cliente, como o do Surya é do vLLM. Montagem do texto = a da bancada
(`tools.sei_ocr_reserva._linhas` + `corrigir`), para o motor de produção ser exatamente o medido.

  GET  /saude          → {"motor": "...", "pronto": true, "conta": {paginas, segundos (de leitura), desde (epoch),
                          gigantes, tomou_placa, segundos_gigantes, espera (segundos à espera de leitor ou da placa)}}
  POST /ler  (PNG)     → {"texto", "linhas": [{"texto","bbox","conf"}], "largura", "altura", "motor"}
Escuta só em 127.0.0.1. `JFN_PPOCRV6_PROCESSOS` leitores (padrão 1), cada um com o seu motor na mesma placa. 23/12/2026,
medido em 40 páginas, texto idêntico: 1 leitor 1,30 s/página, 2 leitores 0,77 (o pós-processamento prende 1 núcleo e a
placa espera); 3 não cabem na placa de 8 GB. 27/12/2026: o leitor passou a usar a cópia do reconhecedor que devolve só
o maior valor (`reconhecedor_curto`): 26 páginas idênticas em texto, caixa e confiança, 30% a 59% menos tempo.
Uso: PYTHONPATH=~/JFN-worker python ppocrv6_servidor.py
"""
from __future__ import annotations

import contextlib
import json
import multiprocessing
import os
import queue
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version

import numpy as np

PORTA = int(os.environ.get("JFN_PPOCRV6_PORTA", "8792"))
DPI = int(os.environ.get("JFN_OCR_DPI", "200"))
PROCESSOS = max(1, int(os.environ.get("JFN_PPOCRV6_PROCESSOS", "1")))
PAGINAS_POR_PROCESSO = 3000     # o paddle vaza ~0,2 GB/h (18/12/2026): o leitor é trocado sem parar o servidor
MB_POR_LEITOR = int(os.environ.get("JFN_PPOCRV6_MB_LEITOR", "1900"))     # passou disso, só ele é trocado
PIXELS_JUNTOS = 4_200_000       # A4 a 200 dpi (3,9 Mpx) pede 2,5 GB da placa; a de 4000 px pede 6,4 GB: essa lê sozinha
_ler = None                     # motor do processo leitor


class Porta:
    """Página comum entra junto com outras; a grande espera a placa vazia e entra só (e as comuns esperam por ela)."""

    def __init__(self):
        self._c, self._dentro, self._grandes = threading.Condition(), 0, 0

    @contextlib.contextmanager
    def passar(self, grande: bool):
        with self._c:
            self._grandes += grande
            self._c.wait_for(lambda: self._dentro == 0 if grande else self._grandes == 0)
            self._dentro += 1
        try:
            yield
        finally:
            with self._c:
                self._dentro -= 1
                self._grandes -= grande
                self._c.notify_all()


def grande(dados: bytes) -> bool:
    import io
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = PIXELS_MAX
    larg, alt = Image.open(io.BytesIO(dados)).size
    return larg * alt > PIXELS_JUNTOS


def pedir_a_placa(url: str = os.environ.get("JFN_OCR_VLM_URL", "http://127.0.0.1:8793")) -> None:
    """Página gigante pede 6,4 GB da placa: o leitor de recortes devolve a memória dele antes (sem ele no ar, nada a fazer)."""
    import urllib.request
    with contextlib.suppress(OSError):
        urllib.request.urlopen(urllib.request.Request(f"{url}/soltar", data=b""), timeout=60).close()


def livre_na_placa() -> int | None:
    """MB livres na placa; None se não dá para saber."""
    import shutil
    import subprocess
    exe = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
    try:
        r = subprocess.run([exe, "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(r.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def cabe_ao_lado(pixels: int, livre: int | None) -> bool:
    """29/12/2026, medido: 69 de 286 páginas passavam de `PIXELS_JUNTOS` (folha ofício a 200 dpi tem 4,8 Mpx) e cada uma derrubava os
    modelos da conferência, que gastava 111 de 199 s recarregando. Reta entre os dois pontos conhecidos (3,9 Mpx = 2,5 GB;
    11,3 Mpx = 6,4 GB) mais 600 MB; sem saber quanto há livre, não cabe."""
    return livre is not None and livre >= 450 + pixels / 1e6 * 530 + 600


def _motor_nome() -> str:
    return f"ppocrv6@paddleocr{version('paddleocr')} medium det+rec (GPU it-campo, paddle {version('paddlepaddle-gpu')}) dpi{DPI}"


def montar(eng):
    from tools import sei_ocr_reserva as R

    def ler(img) -> dict:
        itens, linhas = [], []
        for res in eng.predict(img):
            scores = list(res.get("rec_scores") or [])
            for k, (b, t) in enumerate(zip(res["rec_polys"], res["rec_texts"])):
                b = np.asarray(b)
                itens.append(((b[:, 1].min() + b[:, 1].max()) / 2, b[:, 0].min(), b[:, 1].max() - b[:, 1].min(), t))
                linhas.append({"texto": t, "bbox": [round(float(b[:, 0].min()), 1), round(float(b[:, 1].min()), 1),
                                                    round(float(b[:, 0].max()), 1), round(float(b[:, 1].max()), 1)],
                               "conf": round(float(scores[k]), 4) if k < len(scores) else None})
        return {"texto": R.corrigir(R._linhas(itens)), "linhas": linhas}
    return ler


LADO_MAX = 4000            # o PP-OCR já reduz a este lado maior (max_side_limit) — reduzir antes não muda a leitura
PIXELS_MAX = 2_000_000_000  # trava de verdade contra arquivo absurdo; o limite padrão do Pillow (179 Mpx) barrava scan A0


def abrir(dados: bytes, lado_max: int = LADO_MAX):
    """(ndarray RGB com lado maior ≤ `lado_max`, fator original/reduzida, (largura, altura) originais). 5/12/2026:
    página de 228.922.500 px dava DecompressionBombError (500) — e, aberta inteira, ~690 MB de RGB por pedido."""
    import io
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = PIXELS_MAX
    im = Image.open(io.BytesIO(dados))
    larg, alt = im.size
    fator = max(larg, alt) / lado_max if max(larg, alt) > lado_max else 1.0
    if fator > 1:
        im.draft("RGB", (int(larg / fator), int(alt / fator)))      # JPEG decodifica já reduzido
        im.thumbnail((lado_max, lado_max))
    return np.asarray(im.convert("RGB")), fator, (larg, alt)


def reescalar(linhas: list[dict], fator: float) -> list[dict]:
    """Caixas de volta à escala da imagem ENVIADA (o cliente não percebe a redução)."""
    if fator == 1.0:
        return linhas
    return [{**ln, "bbox": [round(v * fator, 1) for v in ln["bbox"]]} for ln in linhas]


def _falha(h, e: Exception, sair=os._exit) -> None:
    """500 com o motivo no corpo e no log. 5/12/2026: CUDA sem memória ENVENENA o processo — depois do 1º OOM até imagem
    de 200×100 falhava (12 jobs na quarentena) enquanto um processo novo alocava 5 GB na mesma placa; só religar cura.
    Então o processo sai e o systemd (Restart=always) o religa em 15 s; o job tenta de novo (ErroInferencia)."""
    erro = f"{type(e).__name__}: {str(e)[:300]}"
    print(f"[ppocrv6] /ler 500 — {erro}", flush=True)
    h._json(500, {"erro": erro})
    # 11/12/2026: «CUDA error(999), unknown error» depois da troca do driver também envenena — qualquer erro de CUDA sai
    if "out of memory" in str(e) or "CUDA error" in str(e):
        print("[ppocrv6] erro de CUDA: processo envenenado, saindo para o systemd religar", flush=True)
        sair(1)


def reconhecedor_curto(origem: str, destino: str) -> None:
    """Grava em `destino` o reconhecedor com argmax e max no fim. O original devolve a probabilidade dos 18.710 símbolos
    em cada posição da linha, e copiar isso da placa para achar o maior no processador levava ~30% da página."""
    import shutil
    import paddle
    paddle.enable_static()
    exe = paddle.static.Executor(paddle.CPUPlace())
    prog, _, (prob,) = paddle.static.load_inference_model(f"{origem}/inference", exe)
    with paddle.static.program_guard(prog):
        saidas = [paddle.argmax(prob, axis=-1, dtype="int32"), paddle.max(prob, axis=-1)]
        entrada = next(op for op in prog.global_block().ops if op.name() in ("pd_op.data", "pd_op.feed")).results()[0]
        pronto = f"{destino}.novo{os.getpid()}"
        os.makedirs(pronto)
        paddle.static.save_inference_model(f"{pronto}/inference", [entrada], saidas, exe, program=prog)
    shutil.copy(f"{origem}/inference.yml", pronto)
    os.rename(pronto, destino)                     # só existe inteiro


def preparar_reconhecedor() -> str | None:
    """Pasta do reconhecedor curto, gerada uma vez em processo à parte (sem a placa). Sem ela, vale o original."""
    origem = os.path.expanduser("~/.paddlex/official_models/PP-OCRv6_medium_rec")
    if not os.path.exists(f"{origem}/inference.pdiparams"):
        return None                                # 1ª subida da máquina: o paddleocr ainda vai baixar o modelo
    destino = f"{origem}_curto_{int(os.path.getmtime(f'{origem}/inference.pdiparams'))}"
    if not os.path.exists(destino):
        p = multiprocessing.get_context("spawn").Process(target=reconhecedor_curto, args=(origem, destino))
        p.start()
        p.join(300)
        if p.exitcode != 0:
            p.kill()
            print(f"[ppocrv6] reconhecedor curto não saiu (código {p.exitcode}): segue o original", flush=True)
            return None
    return destino


def decodificar_curto(self, pred, return_word_box=False, **_):
    """CTCLabelDecode.__call__ para a saída (índice, confiança) do reconhecedor curto."""
    indice, conf = sorted(pred, key=lambda a: a.dtype.kind != "i")
    linhas = self.decode(indice, conf, is_remove_duplicate=True)
    return [t for t, _ in linhas], [c for _, c in linhas]


def devolver_memoria() -> int:
    """Devolve ao sistema o que a página já não usa e diz quantos MB o processo ainda ocupa. 29/12/2026: a memória de uma página
    grande nunca voltava; os dois leitores encheram o teto de 5 GB do serviço, sobraram 185 MB para as bibliotecas, e elas
    eram relidas do SSD sem parar (500 MB/s, com as outras tarefas do it-campo metade do tempo à espera do disco)."""
    import ctypes
    import gc
    gc.collect()
    ctypes.CDLL("libc.so.6").malloc_trim(0)
    with open("/proc/self/status") as f:
        return next(int(ln.split()[1]) for ln in f if ln.startswith("RssAnon")) // 1024


class Leitores:
    """Um processo por vaga. Quem passa de MB_POR_LEITOR ou de PAGINAS_POR_PROCESSO é trocado sozinho; o outro segue lendo."""

    def __init__(self, n: int, novo):
        self._novo, self._livres, self.vivos = novo, queue.Queue(), []
        for _ in range(n):
            self._abrir()

    def _abrir(self) -> None:
        ex = self._novo()
        if not ex.submit(_pronto).result():
            raise RuntimeError("motor não carregou")
        self.vivos.append(ex)
        self._livres.put([ex, 0])

    @contextlib.contextmanager
    def vaga(self):
        """O leitor da vez. A troca acontece depois da saída, em segundo plano: quem pediu a página não espera por ela."""
        eu = self._livres.get()
        eu.append(0)                               # MB depois da página
        try:
            yield eu
        finally:
            ex, paginas, mb = eu
            if mb > MB_POR_LEITOR or paginas + 1 >= PAGINAS_POR_PROCESSO:
                print(f"[ppocrv6] leitor com {mb} MB e {paginas + 1} páginas: trocado", flush=True)
                threading.Thread(target=self._trocar, args=(ex,), daemon=True).start()
            else:
                self._livres.put([ex, paginas + 1])

    def _trocar(self, ex) -> None:
        try:
            ex.shutdown(wait=True)
            self.vivos.remove(ex)
            self._abrir()
        except Exception as e:                     # sem leitor novo a vaga sumiria em silêncio: o systemd religa tudo
            print(f"[ppocrv6] leitor novo não abriu ({type(e).__name__}: {e}): saindo para o systemd religar", flush=True)
            os._exit(1)


def _carregar(curto: str | None = None) -> None:
    global _ler
    from paddleocr import PaddleOCR
    if curto:
        from paddlex.inference.models.text_recognition.processors import CTCLabelDecode
        CTCLabelDecode.__call__ = decodificar_curto
    _ler = montar(PaddleOCR(text_detection_model_name="PP-OCRv6_medium_det",
                            text_recognition_model_name="PP-OCRv6_medium_rec",
                            text_recognition_model_dir=curto, use_doc_orientation_classify=False,
                            use_doc_unwarping=False, use_textline_orientation=False,
                            device=os.environ.get("JFN_PPOCRV6_DEVICE", "gpu:0")))


def _ler_pagina(dados) -> dict:
    img, fator, (larg, alt) = abrir(dados) if isinstance(dados, bytes) else dados
    out = _ler(img)
    if PROCESSOS > 1:                              # o paddle guarda a memória que usou; o outro leitor precisa dela
        import paddle
        paddle.device.cuda.empty_cache()
    del img
    return {"texto": out["texto"], "linhas": reescalar(out["linhas"], fator), "largura": int(larg), "altura": int(alt),
            "mb": devolver_memoria()}


def _pronto() -> bool:
    return _ler is not None


def main() -> None:
    nome = _motor_nome()
    curto = preparar_reconhecedor()
    leitores = Leitores(PROCESSOS, lambda: ProcessPoolExecutor(                  # só abre a porta com os motores carregados
        1, mp_context=multiprocessing.get_context("spawn"), initializer=_carregar, initargs=(curto,)))

    from vez_da_placa import Relogio, Vez         # ao lado deste arquivo; o outro servidor usa a mesma
    porta, vez, em_curso = Porta(), Vez(), Relogio()
    # 28/12/2026: a página só aparecia no banco quando o documento inteiro acabava, e o ritmo medido por lá enganou duas vezes
    conta, soma = {"paginas": 0, "segundos": 0.0, "desde": round(time.time()),
                    "gigantes": 0, "tomou_placa": 0, "segundos_gigantes": 0.0, "espera": 0.0}, threading.Lock()
    uma_por_vez = threading.Lock()                 # reduzir a página de 67 Mpx pede ~400 MB

    class H(BaseHTTPRequestHandler):
        def _json(self, cod: int, obj: dict) -> None:
            corpo = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(cod); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo))); self.end_headers(); self.wfile.write(corpo)

        def do_GET(self):
            self._json(200, {"motor": nome, "pronto": True, "conta": conta}) if self.path == "/saude" else self._json(404, {})

        def do_POST(self):
            if self.path != "/ler":
                return self._json(404, {})
            n = int(self.headers.get("Content-Length") or 0)
            try:
                dados = self.rfile.read(n)
                gigante = grande(dados)
                if gigante:                        # 29/12/2026: 201 MB iam ao leitor e eram reduzidos com a placa já reservada
                    with uma_por_vez:
                        dados = abrir(dados)
                chegou = time.monotonic()
                with porta.passar(gigante), leitores.vaga() as eu, vez.pagina():      # a vaga antes da vez: quem só espera leitor não a segura
                    toma = gigante and not cabe_ao_lado(dados[0].shape[0] * dados[0].shape[1], livre_na_placa())
                    if toma:
                        pedir_a_placa()
                    t0 = time.monotonic()
                    with em_curso.medir():
                        out = eu[0].submit(_ler_pagina, dados).result()
                    eu[2] = out.pop("mb")
                with soma:
                    leu = time.monotonic() - t0
                    conta["paginas"] += 1
                    conta["segundos"] = round(conta["segundos"] + leu, 1)
                    conta["espera"] = round(conta["espera"] + t0 - chegou, 1)
                    if gigante:
                        conta["gigantes"] += 1
                        conta["tomou_placa"] += toma
                        conta["segundos_gigantes"] = round(conta["segundos_gigantes"] + leu, 1)
                self._json(200, {**out, "motor": nome})
            except BrokenProcessPool as e:                            # leitor morto (memória): religa tudo
                _falha(self, e)
                os._exit(1)
            except (OSError, ValueError, RuntimeError) as e:          # imagem ilegível / falha do motor: o cliente vê
                _falha(self, e)

        def log_message(self, *a):                                    # sem log por pedido
            pass

    def vigiar() -> None:
        while not em_curso.preso():
            time.sleep(5)
        print("[ppocrv6] página presa na placa: saio para o systemd religar", flush=True)
        for p in [p for ex in leitores.vivos for p in ex._processes.values()]:      # filho preso seguraria a memória da placa
            p.kill()
        os._exit(1)

    threading.Thread(target=vigiar, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORTA), H).serve_forever()


if __name__ == "__main__":
    main()
