"""Busca de memórias do segundo cérebro: a palavra rara manda, o vetor só resgata. As funções puras são lidas do arquivo do
deploy (o módulo inteiro exige o banco da VM-2)."""
import __future__
import ast
import math
from pathlib import Path

ARQ = Path(__file__).resolve().parents[1] / "deploy/vm2/brain/brain_core.py"
_fs = [n for n in ast.parse(ARQ.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name in ("bm25", "escolher")]
_ns = {"math": math}
exec(compile(ast.Module(_fs, []), str(ARQ), "exec", __future__.annotations.compiler_flag), _ns)  # noqa: S102
bm25, escolher = _ns["bm25"], _ns["escolher"]

DOCS = [(1, {"disc": "1", "vm2": "2", "banc": "3"}), (2, {"disc": "1", "perici": "2"}), (3, {"swap": "1,5", "disc": "2"})]


def test_pergunta_longa_acha_sem_exigir_todas_as_palavras():
    assert bm25(DOCS, {"swap", "disc", "inexist"})[0][0] == 3


def test_sem_termo_ou_sem_memoria_nao_inventa():
    assert bm25(DOCS, set()) == [] and bm25([], {"disc"}) == [] and bm25(DOCS, {"nada"}) == []


def test_vetor_resgata_so_no_fim_e_preenche_o_que_falta():
    p = [(i, 9.0 - i) for i in range(1, 9)]
    r = [i for i, _ in escolher(p, [3, 50, 51, 52], 8)]
    assert r == [1, 2, 3, 4, 5, 6, 50, 51]
    assert [i for i, _ in escolher([], [7, 8, 9], 2)] == [7, 8]
