"""Painel dos motores (dono 31/12/2026): trabalhando, em dia, atrasado, pausado; feitas + faltam = total."""
from types import SimpleNamespace as NS

from tools import site_dados as S


def test_prazo():
    assert S.prazo_do_motor(100, 0, False, False, True) == ("em_dia", 0.0)
    assert S.prazo_do_motor(100, 100, True, False, True) == ("em_dia", 1.0)
    assert S.prazo_do_motor(100, 250, True, False, True) == ("atrasado", 2.5)
    assert S.prazo_do_motor(0, 5, False, True, True) == ("pausado", None)
    assert S.prazo_do_motor(0, 5, False, True, False) == ("atrasado", None)      # cota aberta: parado não é ordem do dono
    assert S.prazo_do_motor(0, 5, False, False, True) == ("atrasado", None)      # não é IA: a cota não explica


class _Con:
    def __init__(self, sempre):
        self.sempre, self.desde = sempre, []

    def execute(self, sql, params=None):
        if "interval '2 minutes'" in sql:
            r = [("agora",)]
        elif "coalesce(" in sql:
            self.desde.append(params[1]); r = self.sempre.pop(0)
        elif "15 minutes" in sql:
            r = [("texto", 100, 3), ("legado:vigia", 5, 0)]
        elif "'reservado'" in sql:
            r = [("texto", 300, 290, 2), ("periciar", 40, 40, 0), ("expandir:texto", 9, 9, 0)]
        elif "quarentena" in sql:
            r = [("texto", 7)]
        elif "sem_assinatura" in sql:
            r = [(True,)]
        else:
            r = [(params[0] == "periciar",)]
        return NS(fetchall=lambda: r, fetchone=lambda: r[0], __iter__=None) if "15 minutes" not in sql and "'reservado'" not in sql else r

    def close(self):
        pass


def test_contas_fecham_e_a_segunda_leitura_so_soma_o_novo(monkeypatch):
    from compliance_agent.fluxo import fila, grafo
    con = _Con([[("texto", 1000), ("legado:vigia", 50), ("periciar", 60), ("expandir:texto", 9)], [("texto", 10)]])
    monkeypatch.setattr(S, "_FEITOS_SEMPRE", {"ate": None, "por_tipo": S.Counter()})
    monkeypatch.setattr(fila, "conectar", lambda: con)
    monkeypatch.setattr(grafo, "carregar", lambda: NS(
        estagios={"E4": NS(tipo="texto", nome="Texto"), "E11": NS(tipo="periciar", nome="Periciar"), "E17": NS(tipo="manter", nome="Manter")},
        rotinas={"vigia": NS(estagio="E17")}))
    d = S.motores()
    e4, e11, e17 = d["motores"]
    assert (e4["feitas"], e4["faltam"], e4["total"], e4["falhas"], e4["prazo"], e4["dias"], e4["trabalhando"]) == (1000, 307, 1307, 7, "atrasado", 2.9, True)
    assert (e11["prazo"], e11["faltam"], e11["trabalhando"]) == ("pausado", 40, False)
    assert (e17["prazo"], e17["feitas"], e17["faltam"]) == ("em_dia", 50, 0)
    assert d["geral"]["feitas"] + d["geral"]["faltam"] == d["geral"]["total"] == 1457            # o desdobramento interno fica fora
    assert S.motores()["motores"][0]["feitas"] == 1010 and con.desde == [None, "agora"]


def test_banco_fora_do_ar_nao_vira_zero(monkeypatch):
    from compliance_agent.fluxo import fila

    def cai():
        raise OSError("sem rede")
    monkeypatch.setattr(fila, "conectar", cai)
    assert S.motores() == {"erro": "motor inacessível (OSError)", "motores": []}
