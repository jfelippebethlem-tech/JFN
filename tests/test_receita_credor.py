# -*- coding: utf-8 -*-
"""O cadastro da Receita viaja com a fonte (25/12/2026): situação, idade e porte davam INDISPONÍVEL em 1.694 de 1.694
laudos porque a perícia roda em nó sem `receita_estab.db`."""
from __future__ import annotations

import datetime as dt
import sqlite3
from functools import partial

import pytest

from compliance_agent import pericia_regras as PR
from compliance_agent import receita_credor as R
from compliance_agent.aplicacao.estagios import pericia_funil as F

BAIXADA, FILIAL, FORA = "11222333000181", "44555666000299", "77888999000100"


@pytest.fixture()
def fonte(tmp_path):
    estab = sqlite3.connect(":memory:")
    estab.execute("create table estabelecimentos (cnpj text primary key, situacao_cadastral, data_situacao, motivo_situacao, data_inicio_atividade, cnae_principal)")
    estab.executemany("insert into estabelecimentos values (?,?,?,?,?,?)", [
        (BAIXADA, "08", "20260110", "01", "20250901", "4120400"), (FILIAL, "02", "20240301", "00", "20240301", "7911200"),
        ("44555666000100", "02", "19670101", "00", "19670101", "7911200")])
    p = tmp_path / "compliance.db"
    con = sqlite3.connect(p)
    con.execute("create table ob_orcamentaria_siafe (credor, data_emissao, valor, status)")
    con.executemany("insert into ob_orcamentaria_siafe values (?,?,?,'Contabilizado')",
                    [(BAIXADA, "01/03/2026", 6_000_000.0), (FILIAL, "01/03/2026", 900_000.0), (FORA, "01/03/2026", 10.0), ("133100", "01/03/2026", 1.0)])
    con.execute("create table empresas_cadastro (cnpj_basico, porte_txt)")
    con.execute("insert into empresas_cadastro values ('11222333', 'Empresa de Pequeno Porte')")
    con.commit()
    assert R.materializar(con, estab) == {"cnpjs": 3, "na_receita": 2, "fora_da_receita": 1}
    con.close()
    return p


def _regras(fonte, cnpj, valor):
    rs = F.regras_processo([], ob_paga=valor, datas_ob=["01/03/2026"], obs_valores=[valor],
                           ob_por_credor={cnpj: [("01/03/2026", valor)]}, sancoes=lambda c: [], suja=lambda c: None,
                           cadastro=partial(F.cadastro_da_fonte, str(fonte)) if fonte else None)
    return {r.regra: r for r in rs if r.regra in ("R_SITUACAO_NA_DATA", "R_IDADE_FORNECEDOR", "R_PORTE_FATURAMENTO")}


def test_as_tres_regras_medem_com_o_cadastro_da_fonte(fonte):
    r = _regras(fonte, BAIXADA, 6_000_000.0)
    assert [r[k].sinal for k in ("R_SITUACAO_NA_DATA", "R_IDADE_FORNECEDOR", "R_PORTE_FATURAMENTO")] == [True, True, True]


def test_filial_nova_de_empresa_antiga_nao_e_empresa_nova(fonte):
    """Controle negativo: aberta em 1967, ativa e sem teto de porte."""
    r = _regras(fonte, FILIAL, 900_000.0)
    assert r["R_IDADE_FORNECEDOR"].sinal is False and r["R_SITUACAO_NA_DATA"].sinal is False


def test_fora_da_receita_fica_indisponivel(fonte):
    r = _regras(fonte, FORA, 10.0)
    assert {x.estado for x in r.values()} == {PR.INDISPONIVEL}


def test_no_com_copia_velha_falha_alto_em_vez_de_calar(fonte):
    sqlite3.connect(fonte).execute(f"drop table {R.TABELA}").connection.commit()
    with pytest.raises(sqlite3.OperationalError, match=R.TABELA):
        _regras(fonte, BAIXADA, 1.0)


def test_dump_vazio_nao_apaga_a_tabela_boa(fonte):
    vazio = sqlite3.connect(":memory:")
    vazio.execute("create table estabelecimentos (cnpj text primary key, situacao_cadastral, data_situacao, motivo_situacao, data_inicio_atividade, cnae_principal)")
    con = sqlite3.connect(fonte)
    with pytest.raises(RuntimeError):
        R.materializar(con, vazio)
    assert con.execute(f"select count(*) from {R.TABELA}").fetchone() == (2,)


@pytest.mark.parametrize("bruta,esperada", [("20260110", dt.date(2026, 1, 10)), ("00000000", None), ("20260230", None), (None, None)])
def test_data_da_receita(bruta, esperada):
    assert R.data_receita(bruta) == esperada


def test_agencia_de_viagens_repassa_e_nao_e_marcada_pelo_porte(fonte):
    """Webtrip (28 perícias): o pago é a passagem, a receita dela é a comissão. A construtora ao lado segue marcada."""
    con = sqlite3.connect(fonte)
    con.execute("insert into empresas_cadastro values ('44555666', 'Microempresa')")
    con.commit()
    assert R.conta_alheia(con) == {"44555666"}
    r = _regras(fonte, FILIAL, 900_000.0)["R_PORTE_FATURAMENTO"]
    assert (r.estado, r.sinal) == (PR.PENDENTE, None) and "comissão" in r.resumo
    assert _regras(fonte, BAIXADA, 6_000_000.0)["R_PORTE_FATURAMENTO"].sinal is True


def test_tabela_de_antes_da_atividade_ganha_a_coluna_e_o_detector_deixa_a_agencia_fora():
    from tools import porte_incompativel as P
    estab, con = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
    estab.execute("create table estabelecimentos (cnpj text primary key, situacao_cadastral, data_situacao, motivo_situacao, "
                  "data_inicio_atividade, cnae_principal)")
    estab.executemany("insert into estabelecimentos values (?,'02','20240301','00','20240301',?)", [(BAIXADA, "4120400"), (FILIAL, "7311400")])
    con.executescript(f"""create table {R.TABELA} (cnpj text primary key, situacao, data_situacao, motivo, abertura_empresa, atualizado_em);
      create table empresas_cadastro (cnpj_basico, porte_txt, capital_social, razao_social, natureza_cod);
      insert into empresas_cadastro values ('11222333','Microempresa',1,'OBRA','2062'), ('44555666','Microempresa',1,'ANUNCIO','2062');
      create table socios_receita (cnpj_basico);
      create table ob_orcamentaria_siafe (credor, data_emissao, valor, ug_emitente, status);""")
    con.executemany("insert into ob_orcamentaria_siafe values (?,'01/03/2026',900000,'133100','Contabilizado')", [(BAIXADA,), (FILIAL,)])
    assert R.conta_alheia(con) == set()                      # base antiga: avisa e segue
    R.materializar(con, estab)
    assert R.conta_alheia(con) == {"44555666"}
    assert [x["razao_social"] for x in P.incompativeis(con)] == ["OBRA"]


def test_copia_sem_a_coluna_cnae_nao_derruba_a_pericia_nem_acusa_pelo_porte(fonte):
    """25/12/2026: 15 perícias caíram com «no such column: cnae» porque o código chegou ao nó antes da cópia da fonte."""
    con = sqlite3.connect(fonte)
    con.execute("alter table receita_credor drop column cnae")
    con.commit()
    r = R.ler(con, BAIXADA)
    assert r["situacao"][0] == "08" and r["porte"] == "Empresa de Pequeno Porte" and r["cnae"] is None and r["pico"] is None
    assert PR.porte_faturamento(r["porte"], r["pico"], r["cnae"]).estado == PR.PENDENTE
    con.execute("drop table receita_credor")
    with pytest.raises(sqlite3.OperationalError):
        R.ler(con, BAIXADA)
