# -*- coding: utf-8 -*-
"""Regra 3 do MotorCompliance (remuneração acima do teto) usa a régua honesta de `acima_do_teto`.

Pente fino 17/11/2026: 403 alertas "Remuneração acima do teto" abertos, TODOS de gravidade ALTA — 53% dos 767
"alta" do card de alertas do Início — e tipo `enriquecimento`, nomeando a pessoa. A regra comparava o LÍQUIDO
com o teto sem a composição do contracheque; a folha da base não traz as verbas, e indenizatórias, férias,
13º e retroativos (RRA) não contam para o teto (CF art. 37 §11). O detector da casa (`acima_do_teto.classificar`)
já dizia: sem composição é VERIFICAR, e ≥2,5× o teto é RRA provável — nunca indício. A regra do motor era a
cópia divergente. Base sintética: nenhum nome real."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from compliance_agent.database.models import Base, RegistroFolha
from compliance_agent.rules.engine import TETO_REMUNERATORIO_RJ, MotorCompliance


# contracheques reais de 12/2026 (rj.gov.br/remuneracao), sem nome, matrícula nem órgão
CASOS = json.loads((Path(__file__).parent / "fixtures" / "teto_contracheques_202612.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def dados(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))


@pytest.fixture()
def motor():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    t = TETO_REMUNERATORIO_RJ
    s.add_all([
        RegistroFolha(cpf="XX111111XXX", nome="SERVIDOR UM", orgao_nome="ORGAO A", competencia="2026-09",
                      remuneracao_bruta=t * 1.3, remuneracao_liquida=t * 1.1),
        RegistroFolha(cpf="XX222222XXX", nome="SERVIDOR DOIS", orgao_nome="ORGAO A", competencia="2026-09",
                      remuneracao_bruta=t * 4, remuneracao_liquida=t * 3),
        RegistroFolha(cpf="XX333333XXX", nome="SERVIDOR TRES", orgao_nome="ORGAO A", competencia="2026-09",
                      remuneracao_bruta=t * 0.9, remuneracao_liquida=t * 0.7),
    ])
    s.commit()
    m = MotorCompliance(s)
    m._alertas_novos = []
    m._regra_remuneracao_acima_teto("2026-09")
    return m


def test_sem_composicao_nao_e_alta_e_diz_por_que(motor):
    a = {x.titulo.split("— ")[-1]: x for x in motor._alertas_novos}
    assert set(a) == {"SERVIDOR UM", "SERVIDOR DOIS"}
    assert all(x.severidade != "alta" for x in a.values())
    um = a["SERVIDOR UM"]
    assert um.severidade == "média" and "VERIFICAR" in um.descricao and "indenizatória" in um.descricao


def test_muito_acima_do_teto_e_retroativo_provavel_baixa(motor):
    dois = next(x for x in motor._alertas_novos if "DOIS" in x.titulo)
    assert dois.severidade == "baixa" and "RRA" in dois.descricao


def _rodar(competencia, liquido):
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add(RegistroFolha(cpf="XX111111XXX", nome="SERVIDOR UM", orgao_nome="ORGAO A", competencia=competencia,
                        remuneracao_bruta=liquido, remuneracao_liquida=liquido))
    s.commit()
    m = MotorCompliance(s)
    m._alertas_novos = []
    m._regra_remuneracao_acima_teto(competencia)
    return m._alertas_novos


def test_regra_usa_o_teto_da_competencia():
    # 43.000 passa o teto de 2023 (41.650,92) e não o de 2025 (46.366,19): a constante única perdia o de 2023
    (a,) = _rodar("2023-05", 43000.0)
    assert "R$ 41.650,92" in a.descricao and "41650.92" in str(a.evidencias)
    assert _rodar("2025-05", 43000.0) == []


def test_competencia_sem_teto_conferido_nao_gera_alerta_e_avisa(caplog):
    with caplog.at_level("WARNING"):
        assert _rodar("2010-05", 90000.0) == []
    assert "INDISPONÍVEL" in caplog.text


def _com_verbas(casos, monkeypatch, consulta=None):
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for i, c in enumerate(casos):
        s.add(RegistroFolha(cpf="", nome=f"SERVIDOR {i}", orgao_nome="ORGAO A", competencia="2026-12", fonte="gesperj_estado",
                            remuneracao_bruta=c["bruto"], remuneracao_liquida=c["liquido"]))
    s.commit()
    pedidos = []

    def le(self, reg):
        pedidos.append(reg.nome)
        return consulta if consulta != "real" else casos[int(reg.nome.split()[1])]["folhas"]
    monkeypatch.setattr(MotorCompliance, "_contracheque", le, raising=False)
    m = MotorCompliance(s)
    m._regra_remuneracao_acima_teto("2026-12")
    return m, pedidos


def test_ferias_e_13o_no_mesmo_mes_nao_sao_teto_estourado(monkeypatch):
    m, pedidos = _com_verbas(CASOS["dentro"], monkeypatch, "real")
    assert m._alertas_novos == [] and len(pedidos) == 3
    m._regra_remuneracao_acima_teto("2026-12")
    assert len(pedidos) == 3                                    # o que coube no teto não é consultado de novo


def test_controle_positivo_quem_segue_acima_continua_saindo(monkeypatch):
    m, _ = _com_verbas(CASOS["seguem_acima"], monkeypatch, "real")
    assert len(m._alertas_novos) == len(CASOS["seguem_acima"]) == 14
    indicio = [a for a in m._alertas_novos if "INDICIO_SUPERSALARIO" in a.descricao]
    assert len(indicio) == 1 and all(a.titulo.startswith("Remuneração acima do teto") for a in indicio)
    assert all("a conferir com o teto" in a.titulo and "não detalha" in a.descricao for a in m._alertas_novos if a not in indicio)


def test_sem_consulta_sai_a_conferir_e_nunca_como_teto_estourado(monkeypatch):
    m, _ = _com_verbas(CASOS["dentro"][:2], monkeypatch, None)
    assert len(m._alertas_novos) == 2
    assert all("a conferir com o teto" in a.titulo and "não consultado" in a.descricao for a in m._alertas_novos)


def test_sem_tempo_fica_para_a_proxima_rodada_e_avisa(monkeypatch, caplog):
    monkeypatch.setattr("compliance_agent.rules.engine.PRAZO_CONTRACHEQUE_S", -1)
    m, pedidos = _com_verbas(CASOS["dentro"], monkeypatch, "real")
    assert m._alertas_novos == [] and pedidos == [] and "3 remunerações" in caplog.text


def test_duas_folhas_que_cabem_cada_uma_ficam_a_conferir():
    from compliance_agent.acima_do_teto import classificar_contracheque
    f = [{"folha": "Mensal", "vantagens": {"Vencimentos Basicos, Proventos": 30000.0}, "descontos": {}}] * 2
    r = classificar_contracheque(f, 46366.19)
    assert r["status"] == "VERIFICAR" and "mais de uma folha" in r["motivo"]
    f[1] = {**f[1], "vantagens": {"Vencimentos Basicos, Proventos": 50000.0}}
    assert classificar_contracheque(f, 46366.19)["status"] == "INDICIO_SUPERSALARIO"
