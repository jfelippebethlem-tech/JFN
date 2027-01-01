"""Atualização SEMANAL dos leitores de OCR do it-campo, sem pedir a ninguém (E17; dono 24/12/2026: «sempre temos que buscar
atualizações de tudo que usamos e fazer automaticamente»). Roda NO it-campo.

Para cada leitor: copia o ambiente (links físicos, não ocupa disco), atualiza a CÓPIA com o que já tem `DIAS` dias de
publicado, lê o mesmo gabarito com a versão em uso e com a nova, e só troca se a nova acerta igual ou mais E inventa igual ou
menos. Depois da troca o serviço tem de voltar e responder; senão, volta sozinho o ambiente anterior (`<venv>.volta`).
Os modelos abertos seguem a mesma regra: modelo novo da mesma linha é baixado, medido e trocado. Modelo de OUTRA linha só é
anunciado (`outros_modelos`): entrar exige bancada.

    python -m tools.atualizar_ocr [--simular]      → última linha: `atualizar_ocr: {json}`
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.sincronizar_venv import enderecar

RAIZ = Path(__file__).resolve().parents[1]
CASA = Path.home()
GABARITO = CASA / "ocr-gabarito"
MODELOS = CASA / "ocr-vlm" / "modelos"
DIAS = 7                              # versão recém-publicada espera: defeito e pacote adulterado aparecem nos primeiros dias
TETO_MODELO = 8_000_000_000
SO_DADOS = ("*.safetensors", "*.json", "*.txt", "*.jinja", "*.model")      # nada que execute código


@dataclass(frozen=True)
class Leitor:
    motor: str
    venv: Path
    pacotes: tuple[str, ...]
    servico: str
    saude: str


LEITORES = (
    Leitor("ppocrv6", CASA / "ocr-ppocrv6", ("paddleocr", "paddlex"), "jfn-ppocrv6", "http://127.0.0.1:8792/saude"),
    Leitor("paddleocr-vl", CASA / "ocr-vlm" / ".venv", ("transformers",), "jfn-ocr-vlm", "http://127.0.0.1:8793/saude"),
    Leitor("glm-ocr", CASA / "ocr-vlm" / ".venv", ("transformers",), "jfn-ocr-vlm", "http://127.0.0.1:8793/saude"),
)
LINHA = {"paddleocr-vl": ("PaddlePaddle", "PaddleOCR-VL", re.compile(r"PaddleOCR-VL-[\d.]+")),
         "glm-ocr": ("zai-org", "GLM-OCR", re.compile(r"GLM-OCR(-[\d.]+)?"))}


def nota(textos: dict[str, str], gabarito: list[dict]) -> dict:
    """{certo, inventou, n}: certo = o número do gabarito está na leitura; inventou = leu OUTRO número no lugar dele."""
    from compliance_agent.aplicacao.estagios import ocr_recorte as R
    from compliance_agent.sei import ocr_ia_prova as P
    from tools.sei_ocr_reserva import corrigir
    r = {"certo": 0, "inventou": 0, "n": 0}
    for x in gabarito:
        norma = next((y["norma"] for y in P.extrair(x["certo"]) if y["tipo"] == x["tipo"]), None)
        if norma is None:
            continue
        t = corrigir(textos.get(x["img"]) or "")
        certo = R.confirma(x["tipo"], norma, t)
        r["n"] += 1
        r["certo"] += certo
        r["inventou"] += not certo and any(y["tipo"] == x["tipo"] for y in P.extrair(t, tolerante=True))
    return r


def aprova(antes: dict, depois: dict) -> bool:
    return depois["n"] == antes["n"] > 0 and depois["certo"] >= antes["certo"] and depois["inventou"] <= antes["inventou"]


def _uv() -> str:
    return shutil.which("uv") or str(CASA / ".local" / "bin" / "uv")


def _rodar(cmd: list, timeout: int = 1800, **env) -> str:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace", timeout=timeout, cwd=RAIZ,
                       env={**os.environ, **env})
    if r.returncode:
        raise RuntimeError(f"{Path(str(cmd[0])).name} {cmd[1] if len(cmd) > 1 else ''}: {(r.stderr or r.stdout)[-300:]}")
    return r.stdout


def _versoes(venv: Path) -> dict[str, str]:
    return {p["name"]: p["version"]
            for p in json.loads(_rodar([_uv(), "pip", "list", "--format", "json", "-p", venv / "bin/python"]))}


def provar(venv: Path, motor: str, modelo: Path | None = None) -> dict:
    saida = CASA / "ocr-vlm" / f"prova-{motor}.json"
    # o PP-OCRv6 é medido na CPU (mesma leitura): a placa está com o serviço em produção. Os outros esperam a vez na placa e
    # tiram dela o modelo da produção, que volta sozinho no próximo lote
    from compliance_agent.aplicacao.estagios import ocr_recorte as R
    with contextlib.nullcontext() if motor == "ppocrv6" else R.vez_na_placa(sozinho=True):
        if motor != "ppocrv6":
            R.soltar_vlm()
        _rodar(["nice", venv / "bin/python", "-W", "ignore", "tools/prova_ocr.py", motor, GABARITO, saida,
                *([modelo] if modelo else [])],
               timeout=5400, PYTHONPATH=str(RAIZ), JFN_PPOCRV6_DEVICE="cpu", HF_HUB_OFFLINE="1",
               PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT="False")        # oneDNN do paddle 3.3 quebra nesta CPU (medido)
    return nota(json.loads(saida.read_text(encoding="utf-8")),
                json.loads((GABARITO / "gab.json").read_text(encoding="utf-8")))


def no_ar(url: str, espera: int = 240) -> bool:
    fim = time.monotonic() + espera
    ultimo = ""
    while time.monotonic() < fim:
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if json.loads(r.read().decode()).get("pronto"):
                    return True
        except (OSError, ValueError) as e:       # ainda subindo; se não subir, o motivo sai no fim
            ultimo = f"{type(e).__name__}: {e}"
        time.sleep(5)
    print(f"atualizar_ocr: {url} não ficou pronto ({ultimo})")
    return False


def _religar(le: Leitor) -> bool:
    _rodar(["systemctl", "--user", "restart", le.servico])
    return no_ar(le.saude)


def _descartar(copia: Path) -> None:
    """Só apaga o que esta rotina criou: a cópia de prova e a volta da semana anterior."""
    if copia.name.endswith((".prova", ".volta")) and copia.is_dir():
        shutil.rmtree(copia)


def trocar(venv: Path, novo: Path, religar) -> bool:
    """`novo` entra no lugar de `venv`; se o serviço não responde, o anterior volta."""
    volta = venv.with_name(venv.name + ".volta")
    _descartar(volta)
    enderecar(novo, venv)
    venv.rename(volta)
    novo.rename(venv)
    if religar():
        return True
    venv.rename(novo)
    volta.rename(venv)
    religar()
    return False


def atualizar_pacotes(leitores: tuple[Leitor, ...], simular: bool) -> dict:
    """Um ambiente (e todos os leitores que moram nele)."""
    le, ate = leitores[0], (datetime.now(timezone.utc) - timedelta(days=DIAS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    novo = le.venv.with_name(le.venv.name + ".prova")
    _descartar(novo)
    try:
        _rodar(["cp", "-al", le.venv, novo])
        antes = _versoes(le.venv)
        alvo = [f"{p}>={antes[p]}" for p in le.pacotes]          # nunca para trás
        _rodar([_uv(), "pip", "install", "-q", "-p", novo / "bin/python", "--link-mode", "copy", "--exclude-newer", ate,
                *(x for p in le.pacotes for x in ("--upgrade-package", p)), *alvo])
        depois = _versoes(novo)
        mudou = {p: f"{antes.get(p, '-')}→{v}" for p, v in depois.items() if antes.get(p) != v}
        r = {"mudou": mudou}
        if not mudou:
            return r | {"resultado": "em_dia"}
        if any(p.startswith(("torch", "paddlepaddle")) for p in mudou):
            return r | {"resultado": "recusada", "motivo": "mexeria no motor da placa (torch/paddle): só com a bancada"}
        r["notas"] = {x.motor: [provar(le.venv, x.motor), provar(novo, x.motor)] for x in leitores}
        if not all(aprova(a, d) for a, d in r["notas"].values()):
            return r | {"resultado": "recusada", "motivo": "a versão nova leu pior o gabarito"}
        if simular:
            return r | {"resultado": "aprovada_simulada"}
        return r | {"resultado": "trocada" if trocar(le.venv, novo, lambda: _religar(le)) else "voltou"}
    finally:
        _descartar(novo)


def _hf(caminho: str):
    with urllib.request.urlopen(f"https://huggingface.co/api/models{caminho}", timeout=60) as r:
        return json.loads(r.read().decode())


def candidatos(achados: list[dict], em_uso: str, linha: re.Pattern, agora: datetime) -> list[str]:
    """Modelos da mesma linha publicados DEPOIS do que está em uso e há pelo menos `DIAS` dias, do mais novo ao mais velho."""
    def quando(x):
        return datetime.fromisoformat(x["createdAt"].replace("Z", "+00:00"))
    da_linha = [x for x in achados if linha.fullmatch(x["id"].split("/")[-1])]
    atual = next((quando(x) for x in da_linha if x["id"].split("/")[-1] == em_uso), None)
    if atual is None:
        raise ValueError(f"{em_uso} não aparece mais na lista do autor: conferir à mão")
    return [x["id"] for x in sorted(da_linha, key=quando, reverse=True) if atual < quando(x) <= agora - timedelta(days=DIAS)]


def atualizar_modelo(le: Leitor, simular: bool) -> dict:
    autor, busca, linha = LINHA[le.motor]
    elo = MODELOS / le.motor
    em_uso = elo.resolve().name.removesuffix("-4bit")      # comprimido por nós (`ocr_gpu/comprimir.py`): a versão é a do autor
    novos = candidatos(_hf(f"?author={autor}&search={busca}&limit=100&full=true"), em_uso, linha, datetime.now(timezone.utc))
    if not novos:
        return {"em_uso": em_uso, "resultado": "em_dia"}
    r = {"em_uso": em_uso, "novo": novos[0]}
    pasta = MODELOS / novos[0].split("/")[-1]
    if (pasta / "reprovado.json").is_file():
        return r | {"resultado": "ja_reprovado"}
    peso = sum(s.get("size") or 0 for s in _hf(f"/{novos[0]}?blobs=true").get("siblings") or [])
    if not 0 < peso <= TETO_MODELO:
        return r | {"resultado": "recusada", "motivo": f"tamanho {peso} fora do que cabe na placa"}
    _rodar([le.venv / "bin/python", "-c", "import sys; from huggingface_hub import snapshot_download as d; "
            "d(sys.argv[1], local_dir=sys.argv[2], allow_patterns=sys.argv[3:])", novos[0], pasta, *SO_DADOS], timeout=7200)
    r["notas"] = [provar(le.venv, le.motor), provar(le.venv, le.motor, pasta)]
    if not aprova(*r["notas"]):
        for f in pasta.glob("*.safetensors"):    # os pesos do reprovado saem; a marca fica e evita baixar de novo
            f.unlink()
        (pasta / "reprovado.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        return r | {"resultado": "recusada", "motivo": "o modelo novo leu pior o gabarito"}
    if simular:
        return r | {"resultado": "aprovada_simulada"}
    velho = elo.resolve()
    apontar(elo, pasta)
    if _religar(le):
        return r | {"resultado": "trocada"}
    apontar(elo, velho)
    _religar(le)
    return r | {"resultado": "voltou"}


def apontar(elo: Path, pasta: Path) -> None:
    tmp = elo.with_name(elo.name + ".novo")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(pasta)
    tmp.replace(elo)


def outros_modelos() -> list[str]:
    """Os mais procurados de OCR hoje, de outras linhas: para a próxima bancada, não para uso."""
    vistos = [x["id"] for x in _hf("?search=OCR&sort=trendingScore&direction=-1&limit=15")]
    return [i for i in vistos if not any(i.startswith(a + "/") for a, *_ in LINHA.values())][:8]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--simular", action="store_true", help="baixa e mede, mas não troca nada")
    simular = ap.parse_args(argv).simular
    por_venv: dict[Path, list[Leitor]] = {}
    for le in LEITORES:
        por_venv.setdefault(le.venv, []).append(le)
    passos = [("+".join(x.motor for x in ls), lambda ls=ls: atualizar_pacotes(tuple(ls), simular)) for ls in por_venv.values()]
    passos += [(f"modelo {le.motor}", lambda le=le: atualizar_modelo(le, simular)) for le in LEITORES if le.motor in LINHA]
    passos.append(("outros_modelos", outros_modelos))
    saida, erros = {}, []
    for nome, passo in passos:                    # um leitor com problema não impede os outros
        try:
            saida[nome] = passo()
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as e:
            saida[nome] = {"resultado": "erro", "motivo": f"{type(e).__name__}: {str(e)[:300]}"}
            erros.append(nome)
        print(nome, json.dumps(saida[nome], ensure_ascii=False), flush=True)
    print("atualizar_ocr: " + json.dumps({"simular": simular, "erros": erros, **saida}, ensure_ascii=False))
    return 1 if erros else 0


if __name__ == "__main__":
    raise SystemExit(main())
