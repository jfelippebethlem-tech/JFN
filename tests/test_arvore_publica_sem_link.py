# -*- coding: utf-8 -*-
"""24/12/2026: ~2.680 processos restritos cuja árvore a pesquisa pública mostra SEM link. Liamos 104.753 títulos e jogávamos
tudo fora. A árvore fica guardada, toda restrita, e o processo segue «fora de alcance»: nada é pedido à captura."""
import pytest

from compliance_agent.aplicacao.estagios import Contexto
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import fatos as F
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.sei import pesquisa_publica as PP
from tests.fluxo_pg import DSN, precisa_pg
from tests.sei_falso import SEIFalso, arvore_falsa
from tests.test_captura_falhas_caladas import PROC, _e2, _NavRestrito
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura

SO_ARVORE = PP.Arvore([PP.Documento("90000003", "Parecer", "01/02/2025", "02/02/2025", "PGE/PG-15", None),
                       PP.Documento("90000004", "Contrato", "03/02/2025", "03/02/2025", "SES/SUPLOG", None)])


def _ler(nome, ficha):
    with pytest.raises(A.ForaDeAlcance, match="só mostra a árvore"):
        A._handler({"processo": PROC, "dsn": DSN, "esquema": nome}, Contexto("vm2", "arvore", f"arvore:{PROC}", ficha, 1))


@pytest.fixture()
def so_arvore(monkeypatch):
    monkeypatch.setattr(A, "obter_navegador", lambda: _NavRestrito())
    monkeypatch.setattr(A, "obter_navegador_publico", lambda pares=None: PP.NavegadorPublico(
        sessao=object(), pares=pares, consultar_fn=lambda s, p: (PP.classificar(SO_ARVORE), SO_ARVORE)))


@precisa_pg
def test_arvore_publica_sem_link_fica_guardada_toda_restrita(pg, monkeypatch, so_arvore):  # noqa: F811
    c, nome = pg
    _ler(nome, 1)
    assert c.execute("SELECT doc_id, titulo, restrito FROM documentos WHERE processo = %s ORDER BY posicao", (PROC,)).fetchall() == [
        ("sei:90000003", "Parecer (90000003)", True), ("sei:90000004", "Contrato (90000004)", True)]
    via, docs = c.execute("SELECT via, docs FROM arvore_leitura WHERE processo = %s", (PROC,)).fetchone()
    assert via == PP.VIA and [(d["data"], d["unidade"], d["restrito"]) for d in docs] == [
        ("01/02/2025", "PGE/PG-15", True), ("03/02/2025", "SES/SUPLOG", True)]
    from compliance_agent.aplicacao.estagios import capturar as C
    assert C.pendentes(c)["processos"] == 0                               # nada a capturar
    a = F.acervo_do_estagio(c, PROC)
    assert a.fora_da_porta == F.SO_RESTRITOS and len(a.inobteniveis) == 2
    # a perícia pedida conclui sem laudo com grau, como antes de haver a árvore: não volta à fila de 6 em 6 horas
    monkeypatch.setattr(P, "laudo_vigente", lambda con, p: None)
    assert "esperando_texto" not in P.conferir(None, {"fora_da_porta": F.SO_RESTRITOS})
    assert P.conferir(None, {"fora_da_porta": "documentos faltando na captura"})["esperando_texto"]


@precisa_pg
def test_arvore_sem_link_nao_apaga_a_que_ja_tinha_documento(pg, monkeypatch, so_arvore):  # noqa: F811
    c, nome = pg
    monkeypatch.setattr(A, "obter_navegador", lambda: SEIFalso(arvore_falsa(5)))
    _e2(nome, 1)
    monkeypatch.setattr(A, "obter_navegador", lambda: _NavRestrito())
    _ler(nome, 2)
    assert c.execute("SELECT count(*), count(*) FILTER (WHERE restrito) FROM documentos WHERE processo = %s",
                     (PROC,)).fetchone() == (5, 0)
    assert c.execute("SELECT count(*) FROM arvore_leitura WHERE processo = %s", (PROC,)).fetchone()[0] == 1
