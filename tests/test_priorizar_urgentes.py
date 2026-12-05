# -*- coding: utf-8 -*-
"""Urgente do dono em toda a cadeia (4/12/2026): o job em fila de processo urgente fica 1 ponto à frente do seu
estágio; o resto, o que já andou e o que o dono ajustou à mão ficam como estão. Esquema TEMPORÁRIO (tests/fluxo_pg)."""
from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import priorizar_urgentes as PU

pytestmark = precisa_pg
BASE = {"arvore": 50, "periciar": 40}


def _pr(con, chave):
    return con.execute("SELECT prioridade FROM jobs WHERE chave = %s", (chave,)).fetchone()[0]


def test_urgente_um_ponto_a_frente_e_controle_negativo(con):
    fila.enfileirar(con, "arvore", "arvore:vig", {"processo": "vig"}, prioridade=50)
    fila.enfileirar(con, "arvore", "arvore:comum", {"processo": "comum"}, prioridade=50)
    fila.enfileirar(con, "periciar", "periciar:vig", {"processo": "vig"}, prioridade=40)
    fila.enfileirar(con, "arvore", "arvore:mao", {"processo": "vig2"}, prioridade=10)       # ajuste do dono à mão
    fila.enfileirar(con, "arvore", "arvore:feito", {"processo": "vig3"}, prioridade=50)
    con.execute("UPDATE jobs SET estado = 'feito' WHERE chave = 'arvore:feito'")
    r = PU.aplicar(con, {"vig", "vig2", "vig3"}, BASE)
    assert r == {"arvore": 1, "periciar": 1}
    assert (_pr(con, "arvore:vig"), _pr(con, "periciar:vig")) == (49, 39)
    assert (_pr(con, "arvore:comum"), _pr(con, "arvore:mao"), _pr(con, "arvore:feito")) == (50, 10, 50)
    assert PU.aplicar(con, {"vig", "vig2", "vig3"}, BASE) == {}                             # idempotente
    assert PU.aplicar(con, {"vig"}, BASE) == {}                     # vig2 (ajuste à mão, 10) não é tocado
    fila.enfileirar(con, "arvore", "arvore:saiu", {"processo": "saiu"}, prioridade=50)
    assert PU.aplicar(con, {"vig", "saiu"}, BASE) == {"arvore": 1}
    assert PU.aplicar(con, {"vig"}, BASE) == {"arvore:devolvidos": 1}   # deixou de ser urgente: volta a 50
    assert _pr(con, "arvore:saiu") == 50
    assert PU.aplicar(con, set(), BASE, desfazer=True) == {"arvore": 1, "periciar": 1}
    assert (_pr(con, "arvore:vig"), _pr(con, "periciar:vig")) == (50, 40)


def test_menos_um_nunca_passa_outro_estagio_e_so_a_cadeia_da_pericia():
    base = PU.prioridades_base()
    assert all(p % 5 == 0 for p in base.values()), base
    assert {"arvore", "capturar", "texto", "fatos", "periciar"} <= set(base) and "arquivar" not in base


def test_citado_por_urgente_tambem_sobe(con):
    """5/12 (perícia passo 1): a contratação de origem mora no processo CITADO pelo de pagamento; com o citado no fim da
    FIFO do E2 (8,6 mil na frente), a família do vigente nunca chegava ao acervo e a perícia lia só o pagamento."""
    fila.enfileirar(con, "arvore", "arvore:origem", {"processo": "orig", "citado_por": "vig"}, prioridade=50)
    fila.enfileirar(con, "arvore", "arvore:alheio", {"processo": "x", "citado_por": "outro"}, prioridade=50)
    assert PU.aplicar(con, {"vig"}, BASE) == {"arvore": 1}
    assert (_pr(con, "arvore:origem"), _pr(con, "arvore:alheio")) == (49, 50)
    assert PU.aplicar(con, {"vig"}, BASE) == {}                                             # idempotente
    assert PU.aplicar(con, set(), BASE) == {"arvore:devolvidos": 1}                        # vig saiu: o citado volta
    assert _pr(con, "arvore:origem") == 50
