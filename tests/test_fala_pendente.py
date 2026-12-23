"""Vídeo lido em máquina sem transcritor volta uma vez, só para o it-campo."""
import json

from compliance_agent.fluxo import fila
from compliance_agent.sei import fala as F
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures


@precisa_pg
def test_reabre_uma_vez_e_so_o_que_ficou_pendente(con):  # noqa: F811
    for k, efeito in (("a", {"fala_pendente": True}), ("b", {"chars": 9})):
        fila.enfileirar(con, "texto", f"texto:{k}", {"processo": "P"})
        con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now(), efeito = %s::jsonb WHERE chave = %s",
                    (json.dumps(efeito), f"texto:{k}"))
    assert F.reabrir(con) == 1
    r = con.execute("SELECT estado, payload->'nos', payload->>'processo', no_preferido FROM jobs WHERE chave = 'texto:a'").fetchone()
    assert r == ("fila", ["itcampo"], "P", "itcampo")
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() WHERE chave = 'texto:a'")     # não deu nem lá: fica dito
    assert F.reabrir(con) == 0
