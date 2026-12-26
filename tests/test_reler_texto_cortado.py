# -*- coding: utf-8 -*-
"""Releitura do texto cortado no teto antigo (26/12/2026)."""
import sqlite3

from compliance_agent.fluxo import fila
from compliance_agent.fluxo import grafo as G
from tools import reler_texto_cortado as R


class Con:
    def __init__(self):
        self.sql = []

    def execute(self, sql, par=()):
        self.sql.append((sql, par))


def test_laudo_vigente_vem_antes_do_valor_e_o_valor_antes_do_resto():
    docs = [("a", "1", None), ("b", "1", None), ("c", "2", None), ("c", "1", None)]
    assert R.ordenar(docs, {"a"}, {"b": 5.0, "c": 9.0}) == [("a", [("1", "")]), ("c", [("1", ""), ("2", "")]), ("b", [("1", "")])]


def test_legado_pede_a_recaptura_e_planilha_so_rele(monkeypatch):
    """O texto legado conta como captura: sem o pedido, reabrir a árvore não troca o documento cortado."""
    jobs = []
    monkeypatch.setattr(fila, "enfileirar", lambda con, tipo, chave, payload, **k: jobs.append((tipo, chave, k["reabrir"])) or 1)
    con, g = Con(), G.carregar()
    assert R.pedir(con, g, "legado", [("1/2/2026", [("sei:1", ""), ("sei:2", "")])]) == 1
    assert [p for _, p in con.sql] == [("1/2/2026", d, R.MOTIVO) for d in ("sei:1", "sei:2")]
    assert jobs == [("arvore", "arvore:1/2/2026", True)]
    con, sha = Con(), "ab" * 32
    jobs.clear()
    assert R.pedir(con, g, "planilha", [("1/2/2026", [("sei:1", sha), ("sei:9", "")])]) == 1      # sem original não há o que reler
    assert not con.sql and jobs == [("texto", f"texto:1/2/2026|sei:1|{sha[:16]}", True)]


def test_ob_paga_soma_as_grafias_e_ignora_a_cancelada(tmp_path):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (processo TEXT, valor REAL, status TEXT)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?)", [
        ("SEI-080001/000003/2025", 10.0, "Contabilizado"), ("SEI-080001/000003/2025", 99.0, "Cancelado")])
    con.commit()
    con.close()
    assert R.ob_paga(str(db), ["080001/000003/2025"]) == {"080001/000003/2025": 10.0}
