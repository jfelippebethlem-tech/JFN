# -*- coding: utf-8 -*-
"""Todo pacote de terceiros que o código importa tem de estar declarado.

Achado pela VM-2 em 2026-07-28, montando uma venv NOVA: a coleta do pytest morreu com 8
erros de import antes de rodar um único teste. Faltavam `fitz` (PyMuPDF, em 6 módulos),
`xlrd` e `requests` — nenhum declarado em `requirements.txt`. Na VM-1 nada disso aparece
porque a venv é antiga e já os tem: o requirements estava mentindo havia tempo, em
silêncio, e só uma instalação limpa denuncia.

O custo real não é o pytest: `fitz` é importado por `sei/pdf_texto.py` e `sei/ocr_docs.py`
— a leitura de PDF do SEI, espinha do acervo. Uma instalação nova quebraria exatamente ali.

A catraca é a mesma dos `except Exception`: o número não pode CRESCER. Import local (um
`.py` do próprio projeto) não conta; apelido de distribuição (`fitz` -> PyMuPDF, `cv2` ->
opencv, `PIL` -> pillow) é resolvido pelo mapa abaixo.
"""
from __future__ import annotations

import ast
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parent.parent
PACOTES = ("compliance_agent", "tools", "rotas")
# `site-packages`: a `.venv` dentro do repo (VM-1) tem `sympy/printing/numpy.py`, `jsonpickle/ext/yaml.py` etc., e o
# stem desses arquivos fazia `numpy`/`yaml` parecerem módulos LOCAIS — mascarou a falta de declaração até 15/11/2026.
IGNORA_CAMINHO = ("_arquivo", "_SANDBOX", "__pycache__", "site-packages")

# nome importado -> nome da distribuição no requirements
APELIDOS = {
    "fitz": "pymupdf", "cv2": "opencv-python-headless", "PIL": "pillow", "yaml": "pyyaml",
    "bs4": "beautifulsoup4", "dotenv": "python-dotenv", "sklearn": "scikit-learn",
    "dateutil": "python-dateutil", "docx": "python-docx", "fpdf": "fpdf2",
    "pdfminer": "pdfminer.six", "websocket": "websocket-client", "attr": "attrs",
    "zxingcpp": "zxing-cpp",
}

# Exceção NOMEADA e presa ao arquivo, nunca um baseline numérico: um número cego deixaria o
# próximo import não declarado entrar de graça no lugar deste. `oci` é o SDK da Oracle, pesado,
# usado só para provisionar VM — fora do caminho de análise. Se ele aparecer em qualquer outro
# arquivo, o teste falha, que é o comportamento desejado.
EXCECOES = {("oci", "tools/criar_vm_oracle2.py")}
# 18/11/2026 — scripts de render da abertura do painel (v68/v69): rodam DENTRO do Blender (bpy/bmesh/mathutils vêm
# do Python embutido dele) ou na GPU do it-campo (torch/diffusers/transformers da venv de lá), nunca na venv do JFN.
# Presos a cada arquivo: o mesmo import em qualquer outro lugar volta a falhar.
EXCECOES |= {(m, "tools/v68_blender_cenas.py") for m in ("bpy", "bmesh", "mathutils", "bpy_extras")}
EXCECOES |= {(m, "tools/v69_abertura_blender.py") for m in ("bpy", "bmesh", "mathutils")}
EXCECOES |= {(m, "tools/v68_abertura_ltx.py") for m in ("torch", "diffusers", "transformers")}
# 18/11/2026 — OCR de reserva: o motor (RapidOCR/ONNX) roda na venv própria dos nós (vm2:~/ocr-reserva/.venv,
# it-campo:~/jfn-gpu/ocr-cpu/.venv), importado só dentro de `motor_ocr()`; a venv do JFN na VM-1 nunca lê OCR.
EXCECOES |= {("rapidocr", "tools/sei_ocr_reserva.py")}
# 19/11/2026 — nó NATIVO do Windows do it-campo: `carga()` lê CPU/memória do Windows com psutil, só quando
# os.name == "nt" (venv C:\\JFN-Nativo\\venv); na VM-1/VM-2 o ramo nunca roda.
EXCECOES |= {("psutil", "tools/sei_ocr_reserva.py")}
# 23/11/2026 — renovação da sessão do MediaFire: o cron roda com /opt/stealth/venv (patchright + Chromium em xvfb),
# nunca com a venv do JFN.
EXCECOES |= {("patchright", "tools/zelador/mediafire_sessao.py")}
# 16/12/2026 — bancada do Gemini web (dono: «da um jeito de resolver o gemini com o que tiver logado»): roda com
# /opt/stealth/venv no Chromium logado da VM-1, nunca com a venv do JFN.
EXCECOES |= {("patchright", "tools/gemini_web.py")}
# 24/11/2026 — E5 (O3.4): o Surya roda na venv da GPU do it-campo (deploy/itcampo/ocr_gpu/setup_gpu.sh), importado só
# dentro do executor GPU; a volta CPU usa RapidOCR/Tesseract. Preso ao arquivo do estágio.
EXCECOES |= {("surya", "compliance_agent/aplicacao/estagios/ocr.py")}
# 25/11/2026 — sombra dos mistos (O3.6 retomada): roda no it-campo com a venv de OCR de lá (~/jfn-gpu/ocr-cpu/.venv,
# a mesma do OCR de reserva), import dentro do motor; a venv do JFN nunca lê OCR. Preso ao arquivo.
EXCECOES |= {("rapidocr", "tools/ocr_mistos_sombra.py")}


def _modulos_locais() -> set[str]:
    """Todo `.py` e todo diretório-pacote do projeto — import deles não pede requirements."""
    locais = {p.name for p in RAIZ.iterdir() if p.is_dir() and not p.name.startswith(".")}
    for py in RAIZ.rglob("*.py"):
        if not any(k in str(py) for k in IGNORA_CAMINHO):
            locais.add(py.stem)
    return locais


def _do_projeto() -> set[str] | None:
    """Arquivos que um clone NOVO teria (rastreados + não rastreados não ignorados). Arquivo do `.gitignore` não
    existe na venv nova que este teste protege — em 04/11/2026 ele acusava `tools/eleicao2026_*`, local e ignorado.
    Sem git: None, e o teste varre tudo (lado estrito)."""
    import subprocess
    try:
        r = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.py"], cwd=RAIZ,
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return set(r.stdout.splitlines()) if r.returncode == 0 else None


def _importados() -> set[tuple[str, str]]:
    """`(módulo, arquivo)` — o arquivo importa para prender a exceção ao seu único uso legítimo."""
    achados: set[tuple[str, str]] = set()
    projeto = _do_projeto()
    for pacote in PACOTES:
        for py in (RAIZ / pacote).rglob("*.py"):
            if any(k in str(py) for k in IGNORA_CAMINHO):
                continue
            if projeto is not None and str(py.relative_to(RAIZ)) not in projeto:
                continue
            try:
                arvore = ast.parse(py.read_text(encoding="utf-8", errors="ignore"))
            except SyntaxError:
                continue
            onde = str(py.relative_to(RAIZ))
            for no in ast.walk(arvore):
                if isinstance(no, ast.Import):
                    achados.update((a.name.split(".")[0], onde) for a in no.names)
                elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
                    achados.add((no.module.split(".")[0], onde))
    return achados


def _declarados() -> set[str]:
    decl: set[str] = set()
    for req in RAIZ.glob("requirements*.txt"):
        for linha in req.read_text(encoding="utf-8").splitlines():
            nome = linha.strip().split("#")[0].split("[")[0]
            for sep in ("==", ">=", "<=", "~=", ">", "<", ";"):
                nome = nome.split(sep)[0]
            nome = nome.strip().lower().replace("_", "-")
            if nome and not nome.startswith("-"):
                decl.add(nome)
    return decl


def nao_declarados() -> list[tuple[str, str]]:
    locais, declarados = _modulos_locais(), _declarados()
    fora = []
    for mod, onde in _importados():
        if mod in locais or mod in sys.stdlib_module_names or mod == "__future__":
            continue
        if (mod, onde) in EXCECOES:
            continue
        if APELIDOS.get(mod, mod).lower().replace("_", "-") not in declarados:
            fora.append((mod, onde))
    return sorted(fora)


def test_todo_import_de_terceiros_esta_declarado():
    fora = nao_declarados()
    assert not fora, (
        f"{len(fora)} import(s) de terceiros sem declaração em requirements*.txt: {fora}. "
        "Uma venv NOVA quebra nesses módulos — foi assim que a coleta do pytest morreu com "
        "8 erros na VM-2. Declare o pacote (com versão) ou registre o apelido em APELIDOS."
    )


def test_quem_monta_venv_nova_consegue_RODAR_a_suite():
    """Instalar tudo e mesmo assim não poder testar é meio defeito consertado.

    A VM-2 instalou `requirements.txt` com exit 0 e continuou sem conseguir rodar a suíte:
    `pytest` só existia como configuração no `pyproject.toml`, nunca como dependência.
    """
    dev = RAIZ / "requirements-dev.txt"
    assert dev.exists(), "requirements-dev.txt sumiu — a suíte volta a exigir adivinhação"
    texto = dev.read_text(encoding="utf-8").lower()
    for ferramenta in ("pytest", "pytest-timeout", "ruff"):
        assert ferramenta in texto, f"{ferramenta} não declarado em requirements-dev.txt"


def test_a_excecao_do_oci_vale_so_no_arquivo_que_a_justifica():
    """Se `oci` aparecer no caminho de análise, a exceção não pode cobri-lo."""
    render = ({(m, "tools/v68_blender_cenas.py") for m in ("bpy", "bmesh", "mathutils", "bpy_extras")}
              | {(m, "tools/v69_abertura_blender.py") for m in ("bpy", "bmesh", "mathutils")}
              | {(m, "tools/v68_abertura_ltx.py") for m in ("torch", "diffusers", "transformers")})
    ocr_reserva = {("rapidocr", "tools/sei_ocr_reserva.py"), ("psutil", "tools/sei_ocr_reserva.py")}
    outras_venvs = {("patchright", "tools/zelador/mediafire_sessao.py")}          # /opt/stealth/venv (23/11)
    outras_venvs |= {("patchright", "tools/gemini_web.py")}                      # /opt/stealth/venv (16/12)
    outras_venvs |= {("surya", "compliance_agent/aplicacao/estagios/ocr.py")}   # venv da GPU do it-campo (E5, 24/11)
    outras_venvs |= {("rapidocr", "tools/ocr_mistos_sombra.py")}           # venv de OCR do it-campo (mistos, 25/11)
    assert EXCECOES == {("oci", "tools/criar_vm_oracle2.py")} | render | ocr_reserva | outras_venvs, \
        "exceção nova em EXCECOES: justifique no comentário por que o pacote não é declarado"


def test_os_tres_que_quebraram_a_venv_nova_estao_declarados():
    """Regressão nomeada: PyMuPDF, xlrd e requests. `fitz` é a leitura de PDF do SEI."""
    declarados = _declarados()
    for pacote in ("pymupdf", "xlrd", "requests"):
        assert pacote in declarados, f"{pacote} sumiu do requirements — a venv nova quebra de novo"
