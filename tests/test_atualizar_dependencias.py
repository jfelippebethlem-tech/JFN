"""Bibliotecas Python em dia sem pedir a ninguém (24/12/2026): a trava, o ambiente de cada máquina e a prova do OCR."""
import json

import pytest

from tools import atualizar_dependencias as D
from tools import prova_rapidocr as O
from tools import sincronizar_venv as S

LOCK = """# x
duckdb==1.5.4 \\
    --hash=sha256:aa
colorama==0.4.6 ; sys_platform == 'win32' \\
    --hash=sha256:bb
Ruamel_Yaml==0.18 ; platform_python_implementation == 'CPython' \\
    --hash=sha256:cc
"""


def test_trava_so_cobra_o_que_vale_no_linux():
    assert S.da_trava(LOCK) == {"duckdb": "1.5.4", "ruamel-yaml": "0.18"}


def _arvore(tmp_path):
    (tmp_path / "requirements.lock").write_text(LOCK)
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "v").write_text("velho")
    return tmp_path


def _dublar(monkeypatch, raiz, falha=None):
    novo = raiz / ".venv.prova"

    def rodar(cmd, timeout=0):
        if cmd[0] == "cp":
            novo.mkdir()
            (novo / "v").write_text("novo")
        elif falha and falha in map(str, cmd):
            raise RuntimeError("a prova falhou")
        return ""
    monkeypatch.setattr(S, "_rodar", rodar)
    monkeypatch.setattr(S, "_instalar", lambda v: None)
    monkeypatch.setattr(S, "diferencas", lambda v, t: {} if (v / "v").read_text() == "novo" else {"duckdb": "1.5.3→1.5.4"})


@pytest.mark.parametrize("saude,fim,vale", [(True, "trocado", "novo"), (False, "voltou", "velho")])
def test_ambiente_novo_so_fica_se_o_servico_responde(tmp_path, monkeypatch, saude, fim, vale):
    raiz = _arvore(tmp_path)
    _dublar(monkeypatch, raiz)
    assert S.sincronizar(raiz, religar=lambda: saude)["resultado"] == fim
    assert (raiz / ".venv" / "v").read_text() == vale and not (raiz / ".venv.prova").exists()
    assert (raiz / ".venv.volta").exists() is saude


def test_prova_reprovada_deixa_o_ambiente_como_estava(tmp_path, monkeypatch):
    raiz = _arvore(tmp_path)
    _dublar(monkeypatch, raiz, falha="tools.prova_rapidocr")
    with pytest.raises(RuntimeError):
        S.sincronizar(raiz)
    assert (raiz / ".venv" / "v").read_text() == "velho" and not (raiz / ".venv.prova").exists()


def test_prova_do_ocr_acusa_numero_errado():
    certo = "\n".join(O.NUMEROS)
    assert O.faltam(certo) == [] and O.faltam(certo.replace("13/02/2024", "13/12/2024")) == ["13/02/2024"]


def test_mudancas_e_presos():
    assert D.mudancas("a==1\nb==2\n", "a==1\nb==3\nc==1\n") == {"b": "2→3", "c": "-→1"}
    req = "rapidocr==3.10.0     # motivo\npsycopg[binary]==3.3.9\npandas>=2\nplaywright==1.44.0\n"
    assert D.presos(req, {"rapidocr": "3.10.1", "psycopg": "3.3.9"}.get) == {"rapidocr": "3.10.0→3.10.1"}


@pytest.mark.parametrize("passa,fim", [(True, "publicada"), (False, "reprovada")])
def test_so_publica_o_que_o_portao_aprovou(tmp_path, monkeypatch, passa, fim):
    from subprocess import CompletedProcess as P
    for t in D.TRAVAS:
        (tmp_path / t).write_text("a==1\n")
    (tmp_path / "requirements.txt").write_text("")
    pedidos = []

    def git(arvore, *args, timeout=0):
        pedidos.append((arvore, args[0]))
        if args[0] == "push":
            return P(args, 0 if passa else 1, "", "abc -> main" if passa else "o portão reprovou: 1 failed")
        return P(["git"], 0, "abcdef1234567", "")
    monkeypatch.setattr(D, "ARVORE", tmp_path)
    monkeypatch.setattr(D, "_git", git)
    monkeypatch.setattr(D, "_preparar_arvore", lambda: "base")
    monkeypatch.setattr(D.subprocess, "run", lambda *a, **k: [(tmp_path / t).write_text("a==2\n") for t in D.TRAVAS] and P(["lock"], 0, "", ""))
    r = D.atualizar(simular=False)
    assert r["resultado"] == fim and r["pacotes"] == {"a": "1→2"}
    assert ((D.RAIZ, "merge") in pedidos) is passa and (passa or "1 failed" in r["motivo"])
    assert json.dumps(r)
