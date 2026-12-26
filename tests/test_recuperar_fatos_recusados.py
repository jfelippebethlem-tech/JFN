# -*- coding: utf-8 -*-
"""Fato recusado que volta por código fica fora da perícia até ser promovido, e a linha antiga é guardada."""
import io
import json

from compliance_agent.aplicacao.estagios import fatos as F
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_fatos import PROC, _acervo, pg  # noqa: F401  (pg é a fixture)
from tools import recuperar_fatos_recusados as R

TEXTO = "Declaro que a instituição não possui parceria vigente, na forma da Lei. Pagamento de R$ 10.000,00 em 14/08/26 às 15:10."


@precisa_pg
def test_ensaio_nao_grava_execucao_nao_chega_a_pericia_e_promocao_chega(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    _acervo(tmp_path, monkeypatch, [("Declaração (123456789)", TEXTO)])
    for citacao, valor, tipo in (("a instituicao nao possui parceria vigente na forma da lei", "", "condicao"),
                                 ("Pagamento de R$ 99.000,00 em 14/08/26", "99.000,00", "valor")):
        con.execute("INSERT INTO fatos(processo, doc_id, tipo, valor, citacao, estado, motivo, versao, motor, em) VALUES (%s, 'sei:123456789', %s, "
                    "%s, %s, %s, 'x', %s, 'falso', '2026-12-26')", (PROC, tipo, valor, citacao, F.FALHA_CITACAO, F.PROMPT_VERSION))
    copia = io.StringIO()

    def estados():
        return dict(con.execute("SELECT estado, count(*) FROM fatos GROUP BY 1").fetchall())
    r = R.do_processo(con, None, PROC, False, copia)
    assert (r["recusados"], r["voltam"], r["gravado"]) == (2, 1, False) and estados() == {F.FALHA_CITACAO: 2} and not copia.getvalue()
    R.do_processo(con, None, PROC, True, copia)
    assert estados() == {F.FALHA_CITACAO: 1, R.RECUPERADO: 1}
    assert json.loads(copia.getvalue())["citacao"] == "a instituicao nao possui parceria vigente na forma da lei"
    ini, fim, cit = con.execute("SELECT inicio, fim, citacao FROM fatos WHERE estado = %s", (R.RECUPERADO,)).fetchone()
    assert TEXTO[ini:fim] == cit
    R.promover(con, PROC, False)
    assert F.VERIFICADO not in estados()
    R.promover(con, PROC, True)
    assert estados() == {F.FALHA_CITACAO: 1, F.VERIFICADO: 1}
