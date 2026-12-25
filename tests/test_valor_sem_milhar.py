"""25/12/2026: «R$ 15000,00» virava 0,00 (só o fim cabia na expressão) ou sumia, em cada leitor que tinha a sua cópia da expressão."""
import re

import pytest

from compliance_agent import coerencia_valores, ob_processo, precos_extract, vault_retratos
from compliance_agent.collectors import alerj_transparencia
from compliance_agent.padroes import _aditivos_comum, _pagamento_comum, empenho_acima_do_credito
from compliance_agent.qualidade import juiz

LEITORES = {
    "juiz": juiz._RE_REAIS, "retratos": vault_retratos._RE_RS, "ob": ob_processo._RE_MOEDA, "credito": empenho_acima_do_credito._RE_VALOR,
    "precos": re.compile(precos_extract._VALOR), "coerencia": coerencia_valores._RE_VALOR, "pagamento": re.compile(_pagamento_comum.MOEDA),
}


@pytest.mark.parametrize("nome", LEITORES)
@pytest.mark.parametrize("valor", ["15000,00", "1.234.567,89", "7,90", "341785,47"])
def test_valor_sai_inteiro_com_ou_sem_ponto_de_milhar(nome, valor):
    m = LEITORES[nome].search(f"no valor de R$ {valor} (")
    assert m and valor in m[0]


def test_valor_por_extenso_do_aditivo_sem_ponto():
    assert _aditivos_comum.RE_VALOR_EXTENSO.search("R$ 15000,00 (quinze mil reais)")[1] == "15000,00"


def test_alerj_tem_a_mesma_grafia():
    assert r"\d+),\d{2}" in "".join(v.pattern for v in vars(alerj_transparencia).values() if isinstance(v, re.Pattern))
