# Notebook do Kaggle (GPU T4, grátis) da pré-leitura do E5 — ver tools/ocr_kaggle.py. Entrada: dataset com
# manifesto.json, pdfs/ e jfn/ (deploy/itcampo/ocr_gpu/ppocrv6_servidor.py + tools/sei_ocr_reserva.py). Saída:
# /kaggle/working/resultados.jsonl, um registro por página: {arquivo, pagina, img_sha, texto, linhas, largura, altura}.
# Ambiente isolado (virtualenv): o torch da imagem do Kaggle quebra o import do paddlex (ncclCommWindowDeregister).
import os
import subprocess
import sys

V = "/tmp/v"                                       # fora de /kaggle/working: a saída fica só com os resultados


def sh(c):
    print("$", c, flush=True)
    r = subprocess.run(c, shell=True, capture_output=True, text=True)
    print(r.stdout[-800:], r.stderr[-1500:], flush=True)
    return r.returncode


if not os.environ.get("JFN_DENTRO_DO_VENV"):
    sh(f"{sys.executable} -m pip install -q virtualenv")
    sh(f"{sys.executable} -m virtualenv -q {V}")
    sh(f"{V}/bin/pip install -q paddlepaddle-gpu==3.3.1 -i https://www.paddlepaddle.org.cn/packages/stable/cu126/")
    sh(f"{V}/bin/pip install -q paddleocr==3.7.0 paddlex==3.7.2 pymupdf==2.1 numpy==2.3.5 pillow==13.0.0")
    os.environ["JFN_DENTRO_DO_VENV"] = "1"
    sys.exit(sh(f"{V}/bin/python {os.path.abspath(__file__)}"))

import hashlib  # noqa: E402
import importlib.util  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402

import pymupdf as fitz  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

ACHADOS = {f: os.path.join(r, f) for r, _, fs in os.walk("/kaggle/input") for f in fs}   # o Kaggle extrai zip em pasta
SRV = ACHADOS["ppocrv6_servidor.py"]                                                      # com nível a mais às vezes
sys.path.insert(0, os.path.dirname(os.path.dirname(ACHADOS["sei_ocr_reserva.py"])))
spec = importlib.util.spec_from_file_location("srv", SRV)
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)
from paddleocr import PaddleOCR  # noqa: E402
from importlib.metadata import version  # noqa: E402

print("pymupdf", fitz.VersionBind, fitz.version, flush=True)
eng = PaddleOCR(text_detection_model_name="PP-OCRv6_medium_det", text_recognition_model_name="PP-OCRv6_medium_rec",
                use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
                device="gpu:0")
ler = srv.montar(eng)
MOTOR = f"ppocrv6@paddleocr{version('paddleocr')} medium det+rec (GPU Kaggle T4, paddle {version('paddlepaddle-gpu')})"
man = json.load(open(ACHADOS["manifesto.json"]))
DPI = int(man["dpi"])
LIMITE_S = float(os.environ.get("JFN_LIMITE_S", 11 * 3600))     # a sessão do Kaggle cai em 12 h
ini, n = time.time(), 0
with open("/kaggle/working/resultados.jsonl", "w") as out:
    for it in man["itens"]:
        if time.time() - ini > LIMITE_S:
            break
        with fitz.open(ACHADOS[it["arquivo"]]) as doc:
            for p in it["paginas"]:
                pix = doc.load_page(p - 1).get_pixmap(dpi=DPI)             # = ocr._imagens
                img = np.ascontiguousarray(
                    np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3])
                h = hashlib.sha256(str(tuple(img.shape)).encode("ascii"))  # = ocr.sha_imagem
                h.update(img.tobytes())
                buf = io.BytesIO()
                Image.fromarray(img).save(buf, format="PNG")              # = ExecutorPPOCRv6.ler_img
                im, fator, (larg, alt) = srv.abrir(buf.getvalue())
                r = ler(im)
                out.write(json.dumps({"lote": man.get("lote"), "arquivo": it["arquivo"], "pagina": p, "img_sha": h.hexdigest(),
                                      "texto": r["texto"], "linhas": srv.reescalar(r["linhas"], fator),
                                      "largura": int(larg), "altura": int(alt), "motor_kaggle": MOTOR},
                                     ensure_ascii=False) + "\n")
                n += 1
        out.flush()
print("RESUMO", json.dumps({"paginas": n, "s": round(time.time() - ini), "s_pagina": round((time.time() - ini) / max(n, 1), 2)}), flush=True)
