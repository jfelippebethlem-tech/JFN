# -*- coding: utf-8 -*-
"""29/12/2026: 81% da fila de originais já estava guardada e cada um custava segundos. O lote faz as mesmas perguntas de uma vez."""
import time

import pytest

from compliance_agent import armazenamento as AR
from compliance_agent.aplicacao.estagios import arquivar as E7
from compliance_agent.aplicacao.estagios import arquivar_guardados as G
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture
from tests.test_arquivar_pacote import lote, porta  # noqa: F401 — fixtures
from tests.test_estagio_texto import PROC, pg  # noqa: F401 — fixture


def _reservar(con):
    return fila.reservar_lote(con, "itcampo", {"disco": 50}, 600, tipos=["arquivar"], liberacao=True, maximo=50)


@precisa_pg
def test_fecha_de_uma_vez_so_o_que_o_indice_confirma_e_ninguem_tem(lote, monkeypatch):  # noqa: F811
    for p, sha, _ in lote.arqs[:2]:                                     # o 3º, para o índice, só está na VM-2
        BO.registrar(lote.cap, sha, "itcampo", p, "teste", 1)
    lote.rodar()                                                        # os três vão ao pacote e saem do disco
    (p1, s1, _), (p2, s2, _), (p3, s3, _) = lote.arqs
    lote.pedir(p1, s1, "sei:a", arquivo=None)
    lote.pedir(p2, s2, "sei:b", arquivo=None)
    lote.cap.execute("DELETE FROM binario_onde WHERE sha256 = %s", (s3,))     # o E4 registra a cópia daqui
    BO.registrar(lote.cap, s3, "vm2", "/home/ubuntu/x/3.pdf", "teste", 1)
    lote.pedir(p3, s3, "sei:c", arquivo=None, nos=["itcampo", "vm2"])     # outro nó ainda tem o original
    lote.pedir(p3, "f" * 64, "sei:d", arquivo=None)                       # conteúdo que o índice não conhece
    lote.pedir(p1, s1, "sei:1", arquivo=None, x=1)                        # já tem registro: a fila nem o repete
    monkeypatch.setattr(AR, "obter", lambda *a, **k: pytest.fail("trouxe do pacote o que ia recusar"))
    idas = []
    real = AR.indices_para
    monkeypatch.setattr(AR, "indices_para", lambda *a, **k: idas.append(1) or real(*a, **k))
    n, resto = G.fechar(lote.con, _reservar(lote.con) + _reservar(lote.con), "itcampo")      # a fila só leva juntos os de mesmos nós
    assert n == 2 and len(idas) == 1
    assert {j.payload["doc_id"] for j in resto} == {"sei:c", "sei:d"}
    for doc, estado in (("sei:a", "feito"), ("sei:b", "feito"), ("sei:c", "reservado"), ("sei:d", "reservado")):
        assert lote.con.execute("SELECT estado FROM jobs WHERE payload->>'doc_id' = %s", (doc,)).fetchone()[0] == estado, doc
    ef = lote.con.execute("SELECT efeito FROM jobs WHERE payload->>'doc_id' = 'sei:a'").fetchone()[0]
    assert ef["ja_na_porta"] and ef["conferencia"]["ok"] and ef["porta"]["caminho"] == str(p1) and ef["liberado_bytes"] == 0


@precisa_pg
def test_original_no_disco_ou_ficha_vencida_nao_fecha(lote):  # noqa: F811
    p, sha, _ = lote.arqs[0]
    conteudo = p.read_bytes()
    BO.registrar(lote.cap, sha, "itcampo", p, "teste", 1)
    lote.rodar()
    p.write_bytes(conteudo)                                              # reapareceu: o E7 tem trabalho
    lote.pedir(p, sha, "sei:a", arquivo=None)
    jobs = _reservar(lote.con)
    assert G.fechar(lote.con, jobs, "itcampo") == (0, jobs)
    p.unlink()
    lote.con.execute("UPDATE jobs SET prazo = now() - interval '1 s' WHERE ficha = %s", (jobs[0].ficha,))
    assert G.fechar(lote.con, jobs, "itcampo") == (0, jobs)                # lease vencido: nada gravado


@precisa_pg
def test_corrente_usa_o_lote(lote):  # noqa: F811
    from compliance_agent.fluxo import corrente as C
    p, sha, _ = lote.arqs[0]
    BO.registrar(lote.cap, sha, "itcampo", p, "teste", 1)
    lote.rodar()
    lote.pedir(p, sha, "sei:a", arquivo=None)
    r = C.trabalhar("arquivar", "itcampo", time.time() + 60, dsn=DSN, esquema=lote.con.execute("SELECT current_schema()").fetchone()[0], esperar_s=0.1)
    assert r == {"feito": 1}
    assert lote.con.execute("SELECT efeito->>'em_lote' FROM jobs WHERE payload->>'doc_id' = 'sei:a'").fetchone()[0] == "true"


@precisa_pg
def test_so_a_copia_do_cache_nao_conta_como_original(lote, porta):  # noqa: F811
    """29/12/2026: metade dos já guardados tinha só a cópia do cache no disco e ia pelo caminho longo, um a um."""
    p, sha, _ = lote.arqs[0]
    conteudo = p.read_bytes()
    BO.registrar(lote.cap, sha, "itcampo", p, "teste", 1)
    lote.rodar()
    cache = porta / "jfn-frio" / "tmp" / "001.pdf"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(conteudo)
    lote.cap.execute("DELETE FROM binario_onde WHERE sha256 = %s", (sha,))
    BO.registrar(lote.cap, sha, "itcampo", cache, "nuvem", 1)
    lote.pedir(p, sha, "sei:a", arquivo=None)
    jobs = _reservar(lote.con)
    args = (lote.cap, PROC, "sei:a", sha, jobs[0].payload, "itcampo", "porta_unica")
    p.write_bytes(conteudo)                                  # o original voltou sem registro: o E7 tem o que apagar
    assert G.fechar(lote.con, jobs, "itcampo") == (0, jobs) and E7.ja_guardado_sem_original(*args) is None
    p.unlink()
    assert E7.ja_guardado_sem_original(*args)["caminho"] == str(p)
    assert G.fechar(lote.con, jobs, "itcampo") == (1, [])
