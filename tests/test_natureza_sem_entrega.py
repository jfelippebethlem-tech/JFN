# -*- coding: utf-8 -*-
"""Medição e atesto só se cobram de despesa que tem o que receber (26/12/2026: 58 dos 259 processos críticos eram
folha, diária, tributo, dívida ou auxílio)."""
import pytest

from compliance_agent import processo_360


def _nats(monkeypatch, *textos):
    monkeypatch.setattr(processo_360, "_texto_de", lambda pasta, d, teto=None: d["texto"])
    return processo_360._natureza_sem_entrega(None, [{"texto": t} for t in textos])


@pytest.mark.parametrize("texto,codigo", [
    ("Classificação Natureza 339014 - Diárias - Civil", "339014"),
    ("Natureza da Despesa: 3.1.90.11 - Vencimentos", "319011"),
    ("Natureza 329021 - Juros sobre a Dívida por Contrato", "329021"),
    ("Natureza 339047 - Obrigações Tributárias", "339047"),
])
def test_despesa_sem_entrega_e_reconhecida(monkeypatch, texto, codigo):
    assert _nats(monkeypatch, texto, "Despacho sem natureza") == [codigo]


@pytest.mark.parametrize("textos", [
    ["Natureza 339039 - Outros Serviços de Terceiros"],
    ["Natureza 449052 - Equipamentos"],
    ["Natureza 339093 - Indenizações e Restituições"],          # TAC: serviço sem contrato tem entrega a provar
    ["Natureza 335043 - Subvenções Sociais"],
    ["Natureza 339014 - Diárias", "Natureza 339039 - Serviços"],  # mista: a cobrança continua
    ["Ordem bancária sem natureza"],
    [],
])
def test_na_duvida_a_cobranca_continua(monkeypatch, textos):
    assert _nats(monkeypatch, *textos) == []


@pytest.mark.parametrize("credores,esperado", [
    (["Aae Ce Santos Dias", "Associação de Apoio à Escola Rondonia"], True),
    (["Aae Ce Santos Dias", "Nbc Empreendimentos Ltda"], False),       # um fornecedor no meio: cobra o atesto
    (["Aae - Metalpartes Produtos E Servicos Ltda"], False),           # empresa com a sigla no nome
    ([], False),
])
def test_repasse_a_escola_pede_prestacao_de_contas(monkeypatch, tmp_path, credores, esperado):
    import sqlite3
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("create table ob_orcamentaria_siafe (processo, nome_credor, numero_ob, data_emissao, data_emissao_iso, status, status_envio)")
    con.executemany("insert into ob_orcamentaria_siafe values ('SEI-030001/000001/2024',?,'2024OB00001','02/01/2024','2024-01-02','Contabilizado','Processado e Pago')",
                    [(c,) for c in credores])
    con.commit()
    con.close()
    monkeypatch.setattr(processo_360, "_DB", db)
    assert processo_360._so_repasse_a_escola("030001/000001/2024") is esperado


@pytest.mark.parametrize("credores,esperado", [
    (["294200"], True),                          # UG da Fundação Saúde
    (["294200", "11222333000181"], False),       # um fornecedor no meio: cobra o atesto
    (["CG0014021"], False),                      # credor genérico não diz quem recebeu
    ([], False),
])
def test_repasse_a_unidade_do_estado_nao_tem_medicao(monkeypatch, credores, esperado):
    monkeypatch.setattr(processo_360, "_credores_pagos", lambda n, coluna: credores)
    monkeypatch.setattr(processo_360, "_e_ente_publico", lambda c: False)
    assert processo_360._so_transferencia_publica("080007/002208/2021") is esperado
