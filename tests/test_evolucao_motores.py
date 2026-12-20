"""Evolução dos motores (Sistema › Esteira, dono 19/12/2026): séries por hora montadas do PG sem chute."""
from types import SimpleNamespace as NS

from tools import site_dados


class _Con:
    def __init__(self, feitos, filas):
        self._r = [feitos, filas]

    def execute(self, sql, params=None):
        return NS(fetchall=lambda r=self._r.pop(0): r)

    def close(self):
        pass


def _montar(monkeypatch, feitos, filas, horas=4):
    from compliance_agent.fluxo import fila, grafo
    est = {"E4": NS(tipo="texto", nome="Texto nativo"), "E5": NS(tipo="ocr", nome="OCR"), "E9": NS(tipo="x", nome="X")}
    monkeypatch.setattr(fila, "conectar", lambda: _Con(feitos, filas))
    monkeypatch.setattr(grafo, "carregar", lambda: NS(estagios=est))
    return site_dados.evolucao_motores(horas)


def test_hora_mais_recente_no_fim_e_hora_sem_leitura_e_none(monkeypatch):
    d = _montar(monkeypatch, feitos=[("texto", 0, 9), ("texto", 3, 2)], filas=[("texto", 1, 150), ("ocr", 0, 7)])
    e4, e5 = d["estagios"]
    assert (e4["id"], e4["feitos_h"], e4["fila"]) == ("E4", [2, 0, 0, 9], [None, None, 150, None])
    assert (e5["feitos_h"], e5["fila"]) == ([0, 0, 0, 0], [None, None, None, 7])   # sem conclusão = 0; sem leitura = None
    assert [x["id"] for x in d["estagios"]] == ["E4", "E5"]                        # estágio sem dado nenhum fica fora


def test_sem_pg_e_indisponivel_nunca_zero(monkeypatch):
    from compliance_agent.fluxo import fila

    def _cai():
        raise OSError("sem rede")
    monkeypatch.setattr(fila, "conectar", _cai)
    d = site_dados.evolucao_motores(4)
    assert d["estagios"] == [] and "inacessível" in d["erro"]
