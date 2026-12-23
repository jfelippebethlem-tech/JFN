"""O indexador do cérebro só calcula vetor de trecho que mudou (22/12/2026)."""
import importlib.util
import sys
import types
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1] / "deploy" / "vm2" / "brain"


def _modulo(monkeypatch, pedidos):
    nucleo = types.ModuleType("brain_core")
    nucleo.HOME = Path("/nao-existe")
    nucleo.embed = lambda ts: pedidos.extend(ts) or [f"v:{t}" for t in ts]
    nucleo.pool = nucleo.slugify = None
    monkeypatch.setitem(sys.modules, "brain_core", nucleo)
    monkeypatch.setitem(sys.modules, "brain_notas", types.ModuleType("brain_notas"))
    spec = importlib.util.spec_from_file_location("brain_indexer_teste", RAIZ / "indexer.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _Con:
    def __init__(self, titulo, trechos):
        self.titulo, self.trechos = titulo, trechos

    def execute(self, sql, _p):
        linhas = [(self.titulo,)] if "FROM notes" in sql else self.trechos
        return types.SimpleNamespace(fetchone=lambda: linhas[0], __iter__=None) if "FROM notes" in sql else iter(linhas)


def test_so_o_trecho_novo_e_calculado_e_a_ordem_se_mantem(monkeypatch):
    pedidos = []
    m = _modulo(monkeypatch, pedidos)
    con = _Con("Nota", [("A", "um", "velho-um"), ("B", "dois", "velho-dois")])
    r = m.vetores(con, 7, "Nota", [("A", "um"), ("B", "dois mudou"), ("B", "dois")])
    assert r == ["velho-um", "v:Nota — B\ndois mudou", "velho-dois"]
    assert pedidos == ["Nota — B\ndois mudou"]


def test_titulo_mudou_ou_nota_nova_recalcula_tudo(monkeypatch):
    pedidos = []
    m = _modulo(monkeypatch, pedidos)
    con = _Con("Nota", [("A", "um", "velho-um")])
    assert m.vetores(con, 7, "Outro título", [("A", "um")]) == ["v:Outro título — A\num"]
    assert m.vetores(con, None, "Nota", [("A", "um")]) == ["v:Nota — A\num"]
    assert m.vetores(con, None, "Nota", []) == [] and len(pedidos) == 2


def test_comunidade_renumerada_pelo_graphify_nao_recalcula(monkeypatch):
    pedidos = []
    m = _modulo(monkeypatch, pedidos)
    con = _Con("GRAPH", [('Community 474 - "a.py"', "Nodes", "velho")])
    assert m.vetores(con, 7, "GRAPH", [('Community 501 - "a.py"', "Nodes")]) == ["velho"] and not pedidos


def test_relatorio_do_graphify_nao_gasta_vetor(monkeypatch):
    pedidos = []
    m = _modulo(monkeypatch, pedidos)
    assert m.vetores(None, 7, "GRAPH_REPORT", [("A", "um"), ("B", "dois")], "graphify") == [None, None] and not pedidos
