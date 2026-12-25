"""25/12/2026: cada leitor tinha a sua expressão do número do processo e perdia grafias que a regra única lê."""
import pytest

from compliance_agent import cge_confronto, foto_quantitativo
from compliance_agent.detectores import est_valor_contratual
from compliance_agent.padroes import _aditivos_comum

LEITORES = [cge_confronto.chave, foto_quantitativo.chave_processo, est_valor_contratual.processo_canonico, _aditivos_comum.chave_processo]


@pytest.mark.parametrize("ler", LEITORES)
@pytest.mark.parametrize("texto", ["SEI-040014/1296/2024", "SEI-040014/001296/24", "SEI-040014/001296/2/2024", "040014001296/24", "SEI-040014/001296B/2024"])
def test_todas_as_grafias_dao_o_mesmo_processo(ler, texto):
    assert ler(texto) == ler("SEI-040014/001296/2024") is not None


@pytest.mark.parametrize("ler", LEITORES)
def test_unidade_com_digito_faltando_nao_vira_palpite(ler):
    assert ler("02003/001595/24") is None
