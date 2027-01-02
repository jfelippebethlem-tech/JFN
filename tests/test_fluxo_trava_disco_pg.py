"""Trava de disco entre nós (15/12/2026): E3 pausa com a VM-2 sem folga e volta sozinho — no PG temporário."""
import json

from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures

pytestmark = precisa_pg


def _no(con, livre, idade_s=0):
    con.execute("INSERT INTO nos(no, psi, heartbeat_em) VALUES ('vm2', %s, now() - make_interval(secs => %s)) "
                "ON CONFLICT (no) DO UPDATE SET psi = EXCLUDED.psi, heartbeat_em = EXCLUDED.heartbeat_em",
                (json.dumps({"disco_livre_pct": livre}), idade_s))


def _liberado(con):
    return con.execute("SELECT por FROM liberacao WHERE estagio = 'E3'").fetchone()


def test_pausa_sem_folga_e_devolve_a_linha_original_com_folga(con, monkeypatch):
    from compliance_agent.fluxo import trava_disco as T
    monkeypatch.setattr(T, "TRAVAS", {"E3": "vm2"})
    con.execute("INSERT INTO liberacao(estagio, por) VALUES ('E3', 'sonda original')")
    _no(con, 15.0)
    assert T.ciclo(con) == {} and _liberado(con)                 # entre os limites: nada muda
    _no(con, 10.0)
    assert "pausado" in T.ciclo(con)["E3"] and _liberado(con) is None
    _no(con, 15.0)
    assert T.ciclo(con) == {} and _liberado(con) is None         # folga: não religa antes dos 20%
    _no(con, 25.0)
    assert "devolvido" in T.ciclo(con)["E3"]
    assert _liberado(con) == ("sonda original",)
    assert con.execute("SELECT count(*) FROM pausas_disco").fetchone()[0] == 0


def test_nao_religa_o_que_outro_tirou_nem_decide_com_dado_velho(con, monkeypatch):
    from compliance_agent.fluxo import trava_disco as T
    monkeypatch.setattr(T, "TRAVAS", {"E3": "vm2"})
    _no(con, 5.0)                                                # E3 fora da liberação por outro motivo
    assert T.ciclo(con) == {} and _liberado(con) is None
    _no(con, 50.0)
    assert T.ciclo(con) == {} and _liberado(con) is None         # não foi esta trava: não devolve
    con.execute("INSERT INTO liberacao(estagio, por) VALUES ('E3', 'x')")
    _no(con, 5.0, idade_s=900)                                   # heartbeat velho: não pausa
    assert T.ciclo(con) == {} and _liberado(con) == ("x",)


def test_no_desligado_nao_segura_os_outros_e_volta_a_pausar_se_voltar_cheio(con, monkeypatch):
    """02/01/2027: o it-campo pausou o E3 com 1,3% livre e foi desligado; a VM-3, com 70 GB livres, parou de capturar por 13 h."""
    from compliance_agent.fluxo import trava_disco as T
    monkeypatch.setattr(T, "TRAVAS", {"E3": "vm2"})
    con.execute("INSERT INTO liberacao(estagio, por) VALUES ('E3', 'sonda original')")
    _no(con, 1.3)
    assert "pausado" in T.ciclo(con)["E3"]
    _no(con, 1.3, idade_s=900)                                   # um soluço da rede não é máquina desligada
    assert T.ciclo(con) == {} and _liberado(con) is None
    _no(con, 1.3, idade_s=T.DESLIGADO_S + 60)
    assert "desligado" in T.ciclo(con)["E3"] and _liberado(con) == ("sonda original",)
    assert T.ciclo(con) == {} and _liberado(con)                 # segue fora: nada muda
    _no(con, 1.3)                                                # voltou cheio
    assert "pausado" in T.ciclo(con)["E3"] and _liberado(con) is None
