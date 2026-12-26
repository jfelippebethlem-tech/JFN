"""A mesma conta em dois lugares dá o mesmo resultado (item F21, 26/12/2026): OB paga, máscara de CPF e preço lido."""
import sqlite3

import pytest

from compliance_agent import ob_processo as OP
from compliance_agent.governo_couto_regras import mascarar_doc_socio
from compliance_agent.padroes import _carona_comum as cc
from compliance_agent.qualidade import verificadores as V
from compliance_agent.resolucao_cpf import _dv_cpf
from compliance_agent.sei.extrator_precos import _num_br

PROC, SO_GUIA = "SEI-120001/000010/2025", "SEI-120001/000011/2025"
CPF = "529982247" + _dv_cpf("529982247")          # exemplo; o dígito é calculado para não versionar CPF inteiro


@pytest.fixture
def base(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_emitente, ug_liquidante, data_emissao, status, status_envio, nl, pd, gd, "
                "credor, nome_credor, processo, tipo_regularizacao, valor)")
    con.execute("CREATE TABLE gd_siafe (numero, ug_emitente, ob, status, valor)")
    for n, gd, proc, v in (("2025OB00001", "", PROC, 100.0), ("2025OB00002", "2025GD00001", PROC, 80.0),
                           ("2025OB00003", "2025GD00009", SO_GUIA, 50.0)):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,'120100','120100','02/01/2025','Contabilizado','Processado e Pago','','',?,"
                    "'11222333000181','EMPRESA X',?,'',?)", (n, gd, proc, v))
    con.execute("INSERT INTO gd_siafe VALUES ('2025GD00001','120100','2025OB00002','Contabilizado',30.0)")
    con.commit()
    monkeypatch.setattr(cc, "DB", db)
    monkeypatch.setattr(cc, "con_ro", lambda: sqlite3.connect(db))
    return con


def test_ob_paga_do_padrao_igual_a_da_pericia(base):
    ob = cc.ob_pagas({PROC, SO_GUIA})
    pericia = OP.obs_por_processo(base, [PROC, SO_GUIA], autos=False)
    for p in (PROC, SO_GUIA):
        assert ob[p]["total"] == pericia[OP.chave_processo(p)]["total"]
    assert ob[PROC]["total"] == 150.0                              # 100 + (80 − 30 devolvidos)
    assert {o["credor"] for o in ob[PROC]["obs"]} == {"EMPRESA X"}


def test_guia_sem_valor_e_indisponivel_e_nao_zero(base):
    ob = cc.ob_pagas({SO_GUIA})[SO_GUIA]
    c = cc.campos_ob([], ob)
    assert c["valor_pago_ob"] is None and c["valor_ob_devolucao_sem_valor"] == 50.0


def test_socio_tem_uma_mascara_so():
    assert mascarar_doc_socio(CPF) == mascarar_doc_socio("***982247**") == "***.982.247-**"
    assert mascarar_doc_socio("") is None


def test_mascara_cobre_o_que_o_sensor_acusa():
    t = f"FULANO DE TAL {CPF}"
    assert V.cpf_exposto(t)
    assert CPF not in V.mascarar_cpfs(t) and not V.cpf_exposto(V.mascarar_cpfs(t))


@pytest.mark.parametrize("v,esperado", [(1234.5, 1234.5), ("1234.56", 1234.56), ("R$ 1.234,56", 1234.56), ("1.234", 1234.0), ("", None)])
def test_preco_do_modelo_em_numero_ou_texto(v, esperado):
    assert _num_br(v) == esperado
