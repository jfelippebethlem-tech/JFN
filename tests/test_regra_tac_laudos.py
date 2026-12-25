"""Laudo pronto com serviço pago por TAC sobe a grave por regra, sem releitura (24/12/2026)."""
from compliance_agent.aplicacao.estagios import periciar as P
from tools import regra_tac_laudos as T


def _laudo(texto, grau=1):
    a = {"ponto": "C3", "grau": grau, "descricao": texto}
    return {"processo": "080002/000001/2026", "chave": "k1", "grau_global": grau, "estado_global": P.PROPOSTA, "ob_paga": None,
            "cobertura": {"fracao": 1.0}, "eixos": {"contratacao": {"grau": grau, "estado": P.PROPOSTA, "achados": [a]}}}


def test_sobe_guarda_a_nota_do_modelo_e_a_chave_da_leitura(monkeypatch):
    monkeypatch.setenv(P.ENV_TAC_REGRA, "1")
    velho = _laudo("Serviço prestado sem cobertura contratual, pago por Termo de Ajuste de Contas.")
    novo, n = T.laudo_com_regra(velho)
    a = novo["eixos"]["contratacao"]["achados"][0]
    assert n == 1 and novo["grau_global"] == 2 and a["grau_do_modelo"] == 1 and novo["chave_lida"] == "k1" != novo["chave"]
    assert velho["grau_global"] == 1 and "grau_do_modelo" not in velho["eixos"]["contratacao"]["achados"][0]
    assert T.laudo_com_regra(novo) is None                      # rodar de novo não cria versão


def test_laudo_sem_o_fato_fica_como_esta(monkeypatch):
    monkeypatch.setenv(P.ENV_TAC_REGRA, "1")
    assert T.laudo_com_regra(_laudo("Pesquisa de preços com um só orçamento.")) is None
