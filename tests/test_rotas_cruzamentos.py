"""As três telas de cruzamento (29/12/2026): as rotas entregam só contagens, sem nome, e a falta do cálculo é erro, nunca zero."""
import json

from rotas import pcrj, vencimentos


def test_beneficios_em_contagens_sem_nome(monkeypatch):
    casos = [{"nome": "FULANO", "certeza": "ALTA", "natureza": "Câmara: NOMEADO | Pref.: EFETIVO"},
             {"nome": "BELTRANO", "certeza": "MÉDIA", "natureza": "NÃO INFORMADO"}]
    monkeypatch.setattr("compliance_agent.cruzamentos_intel.ler_cache_intel", lambda nome: {"casos": casos, "resumo": {}})
    r = pcrj.api_pcrj_beneficios_vinculo(resumo=True).body.decode()
    d = json.loads(r)
    assert d["por_vinculo"] == {"nomeado": {"ALTA": 1, "MÉDIA": 0}, "nao_informado": {"ALTA": 0, "MÉDIA": 1}}
    assert d["pessoas"] == 2 and d["calculo_antigo"] is True and "FULANO" not in r


def test_sem_calculo_e_indisponivel(monkeypatch, tmp_path):
    monkeypatch.setattr(pcrj, "dir_dados", lambda: tmp_path)
    monkeypatch.setattr(vencimentos, "dir_dados", lambda: tmp_path)
    assert pcrj.api_pcrj_comissionados_candidatos(resumo=True).status_code == 503
    assert vencimentos.api_credor_sem_beneficiario().status_code == 503


def test_credor_nao_entrega_rotulo_de_conta(monkeypatch, tmp_path):
    (tmp_path / "credor_sem_beneficiario.json").write_text(json.dumps(
        {"ugs": {"133100": {"ordens": 1}}, "indicios": [{"ug": "133100", "processo": "p", "credores": ["CONTA X"]}]}))
    monkeypatch.setattr(vencimentos, "dir_dados", lambda: tmp_path)
    r = vencimentos.api_credor_sem_beneficiario().body.decode()
    assert "CONTA X" not in r and json.loads(r)["indicios"][0]["n_contas"] == 1
