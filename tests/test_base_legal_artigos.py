"""Artigos da base legal conferidos no texto da lei (vault fontes/juridicas/txt, 24/12/2026)."""
from compliance_agent.knowledge import base_legal as B


def _arts(tipo):
    return " | ".join(f"{d.lei} {d.artigo}" for d in B.fundamentar_por_tipo(tipo))


def test_fracionamento_e_art_75_paragrafo_1():
    """O art. 8º, §1º, trata da responsabilidade do agente de contratação, não de fracionamento."""
    assert "art. 75, §1º" in _arts("fracionamento") and "art. 8º" not in _arts("fracionamento")
    assert not any("ao mesmo fornecedor" in d.resumo for d in B.fundamentar_por_tipo("fracionamento"))


def test_falta_de_processo_nao_vira_improbidade():
    assert "8.429" not in _arts("sem_processo") and "4.320" in _arts("sem_processo")
    assert "8.429" not in _arts("investigacao_web")


def test_concentracao_nao_e_fracionamento():
    assert B.fundamentar_por_tipo("concentracao") and "art. 75" not in _arts("concentracao")


def test_crimes_no_artigo_certo():
    assert "337-L, V" in _arts("superfaturamento") and "337-F" in _arts("cartel")
    assert any("REVOGADO" in d.resumo for d in B.fundamentar_por_tipo("cartel") if d.lei == "Lei 8.666/1993")


def test_conflito_e_contrato_verbal_tem_fundamento():
    assert "art. 14, IV" in _arts("conflito_interesse") and "art. 9º, §1º" in _arts("conflito_interesse")
    assert "art. 95, §2º" in _arts("sem_contrato") and "art. 149" in _arts("sem_contrato")
