# -*- coding: utf-8 -*-
"""18/12/2026: o E8 barrado por captura ausente/incompleta pede o E3 sozinho (29 de 30 perícias novas esperavam um
processo sem nenhuma captura na fila)."""
from compliance_agent.aplicacao.estagios import fatos as F
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures


def test_outro_motivo_nao_pede_nada():
    assert F.pedir_captura(None, "1/2/2026", "documento de OCR ainda não confirmado") is None
    assert F.pedir_captura(None, "1/2/2026", None) is None


@precisa_pg
def test_sem_captura_pede_o_e3_pelo_contrato_e_nao_repete(con):  # noqa: F811
    assert F.pedir_captura(con, "1/2/2026", F.SEM_CAPTURA) == "pedida"
    tipo, pr, rec, pay = con.execute("SELECT tipo, prioridade, recursos, payload FROM jobs "
                                     "WHERE chave = 'capturar:1/2/2026'").fetchone()
    assert tipo == "capturar" and rec == ["navegador"] and pay["processo"] == "1/2/2026" and pay["estagio"] == "E3"
    assert F.pedir_captura(con, "1/2/2026", F.SEM_CAPTURA) is None            # já na fila: fica como está
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() WHERE chave = 'capturar:1/2/2026'")
    assert F.pedir_captura(con, "1/2/2026", "documentos faltando na captura") is None    # acabou de capturar
    con.execute("UPDATE jobs SET concluido_em = now() - interval '7 hours' WHERE chave = 'capturar:1/2/2026'")
    assert F.pedir_captura(con, "1/2/2026", "documentos faltando na captura") == "reaberta"
    assert con.execute("SELECT estado FROM jobs WHERE chave = 'capturar:1/2/2026'").fetchone()[0] == "fila"
