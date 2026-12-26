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


def _c(vantagens, corte=0.0, anteriores=None):
    from compliance_agent.acima_do_teto import classificar_contracheque
    return classificar_contracheque([{"folha": "Mensal", "vantagens": vantagens, "descontos": {"Desconto Excedente": corte}}], 46366.19, anteriores)


def test_excesso_nao_inclui_o_que_a_fonte_nao_detalha():
    r = _c({"Férias": 18802.58, "Adicionais De Tempo De Serviço": 16293.28, "Outras Vantagens": 15455.4,
            "Vencimentos Basicos, Proventos": 14550.62, "Gratificações/adicionais Inerentes Ao Cargo": 26118.15}, 8365.12)
    assert r["status"] == "INDICIO_SUPERSALARIO" and r["excesso_sobre_teto"] == 2230.74 and "2.230,74" in r["motivo"]


def test_abate_teto_lancado_como_vantagem_nao_e_ganho():
    r = _c({"Férias": 10456.67, "Adicionais De Tempo De Serviço": 19914.01, "Abate Teto - Ec41/2003": 575.67, "Outras Vantagens": 15455.4,
            "Vencimentos Basicos, Proventos": 11604.9, "Gratificações/adicionais Inerentes Ao Cargo": 24602.39}, 9755.11)
    assert r["status"] == "VERIFICAR"


def test_rotulo_que_absolve_tem_limite():
    for v, corte in (({"Férias": 55793.96, "Vencimentos Basicos, Proventos": 41845.48}, 0), ({"Vencimentos Basicos, Proventos": 60000.0}, 15876.5),
                     ({"Auxílios/ajuda De Custo": 67689.08, "Vencimentos Basicos, Proventos": 2000.0}, 0)):
        assert _c(v, corte)["status"] == "VERIFICAR"
    assert _c({"Férias": 13948.49, "Vencimentos Basicos, Proventos": 60000.0}, 18154.52)["status"] == "DENTRO_APOS_EXCLUSAO"      # auditor fiscal


def test_exercicios_anteriores_seguem_reconhecidos_e_vizinhos_dos_dois_lados():
    from compliance_agent.acima_do_teto import _INDENIZATORIAS, meses_vizinhos
    assert "exercicios anteriores" in _INDENIZATORIAS
    assert meses_vizinhos("2026-02", 2) == ["2025-12", "2026-01", "2026-03", "2026-04"]


def test_mes_que_dobra_os_vizinhos_e_atrasado_provavel():
    v = {"Vencimentos Basicos, Proventos": 200000.0}
    assert _c(v, 0, [20000.0, 21000.0, 20500.0])["status"] == "RRA_RETROATIVO_PROVAVEL"
    assert _c(v, 0, [20000.0])["status"] == "INDICIO_SUPERSALARIO"                       # um mês só não prova o padrão
    assert _c(v, 0, [190000.0, 200000.0])["status"] == "INDICIO_SUPERSALARIO"            # todo mês acima: não é atrasado
