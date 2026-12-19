"""Dono 19/12/2026: «gasta a api toda primeiro» → depois «pericia usando cota ate 95%»."""
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.llm import claude_api as C


def _soma(monkeypatch, v):
    monkeypatch.setattr(C, "publicar_ciclo", lambda: v)
    monkeypatch.setattr(C, "credito_mensal_usd", lambda: 200.0)


def test_com_credito_segue_na_api(monkeypatch):
    _soma(monkeypatch, 120.0)
    assert P.api_do_ciclo_esgotada() is False


def test_credito_no_fim_passa_a_assinatura(monkeypatch):
    _soma(monkeypatch, 200.0 - C.MARGEM_USD - 0.5)
    assert P.api_do_ciclo_esgotada() is True


def test_soma_ilegivel_passa_a_assinatura(monkeypatch):
    _soma(monkeypatch, None)
    assert P.api_do_ciclo_esgotada() is True


def test_sem_so_api_o_juiz_nao_pede_autorizacao_paga(monkeypatch):
    monkeypatch.setenv(P.ENV_SO_API, "AUT-X")
    vistos = {}
    from compliance_agent.adaptadores.llm import gateway as G

    def chamar(*a, **k):
        vistos.update(k)
        raise G.SemProvedor("teste", [])
    monkeypatch.setattr(G, "chamar", chamar)
    monkeypatch.setattr(P, "motivo_assinatura", lambda cf: None)
    P.juiz_assinatura(None, so_api=False)("SIS", "PROCESSO X — fatia 1 de 1\\nctx", [])
    assert vistos["so_camadas"] == [2] and "autorizacao_paga" not in vistos
