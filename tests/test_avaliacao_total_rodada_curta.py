"""`sweep_avaliacao_total` (26/12/2026): o passo que estoura o tempo não perde o que já apurou nem refaz o que não mudou."""
import sqlite3

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from compliance_agent import anomalias as AN
from compliance_agent import varredura_orgaos as V
from compliance_agent.database.models import Alerta, Base, PublicacaoDOERJ, RegistroFolha
from compliance_agent.rules.engine import MotorCompliance
from tests.test_doerj_anomalia_mesmo_ato import _alertas, _ob, _pub, sessao  # noqa: F401 — fixture


def _criar(motor, titulo):
    return motor._lote.criar("t", "baixa", titulo, "d", {})


def test_regra_que_morre_nao_leva_as_anteriores(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'a.db'}")
    Base.metadata.create_all(eng)
    motor = MotorCompliance(sessionmaker(bind=eng)())
    monkeypatch.setattr(motor, "_regra_ob_valor_redondo", lambda: _criar(motor, "apurado antes"))

    def morre():
        raise KeyboardInterrupt                                     # o `timeout` da rotina
    monkeypatch.setattr(motor, "_regra_ob_favorecido_doerj_cruzado", morre)
    monkeypatch.setattr(motor, "_regra_ob_empresa_nova", lambda: None)
    morre.__name__ = "morre"
    with pytest.raises(KeyboardInterrupt):
        motor.executar_todas_as_regras()
    outra = sessionmaker(bind=eng)()
    assert [a.titulo for a in outra.query(Alerta)] == ["apurado antes"]


def test_regra_larga_demais_nao_grava_sozinha(sessao, monkeypatch, caplog):  # noqa: F811
    motor = MotorCompliance(sessao)
    monkeypatch.setattr("compliance_agent.rules.engine.TETO_GRAVAR", 2)
    monkeypatch.setattr(motor, "_regra_ob_valor_redondo", lambda: [_criar(motor, f"r{i}") for i in range(3)])
    motor._regra_ob_valor_redondo.__name__ = "larga"
    motor.executar_todas_as_regras()
    assert sessao.query(Alerta).count() == 0 and "larga: 3 alertas" in caplog.text
    monkeypatch.setenv("JFN_ALERTAS_SEM_TETO", "1")
    motor.executar_todas_as_regras()
    assert sessao.query(Alerta).count() == 3


def test_pensao_nao_e_cargo(sessao):  # noqa: F811
    for cpf, orgaos in (("XX111111XXX", ("SECRETARIA A", "RIOPREVIDENCIA PENSÕES")), ("XX222222XXX", ("SECRETARIA A", "FUNDACAO B"))):
        for o in orgaos:
            sessao.add(RegistroFolha(cpf=cpf, nome="FULANO " + cpf[2], orgao_nome=o, orgao_codigo=o, competencia="2026-12", remuneracao_bruta=10))
    sessao.commit()
    motor = MotorCompliance(sessao)
    motor._regra_emprego_multiplo_orgaos("2026-12")
    assert ["XX222222XXX" in a.titulo for a in motor._alertas_novos] == [True]


def test_titulo_do_banco_nao_repete_e_custa_uma_leitura(sessao):  # noqa: F811
    sessao.add(Alerta(tipo="t", titulo="já existe"))
    sessao.commit()
    motor, lidas = MotorCompliance(sessao), []
    event.listen(sessao.get_bind(), "before_cursor_execute", lambda c, cur, sql, *a: lidas.append(sql) if "alertas" in sql else None)
    assert _criar(motor, "já existe") is None and _criar(motor, "novo") is not None and _criar(motor, "novo") is None
    assert len(lidas) == 1


def test_doerj_le_as_publicacoes_uma_vez_para_todos_os_favorecidos(sessao):  # noqa: F811
    for i in range(5):
        _ob(sessao, nome=f"FORNECEDOR NUMERO {i} LTDA", cnpj=f"1122233300{i:04d}", numero=f"2026OB{i:05d}")
    _pub(sessao, "Termo de contrato com CNPJ 11222333000002.")
    sessao.commit()
    lidas = []
    event.listen(sessao.get_bind(), "before_cursor_execute",
                 lambda c, cur, sql, *a: lidas.append(sql) if "FROM publicacoes_doerj" in sql else None)
    _alertas(sessao)
    assert sum("WHERE publicacoes_doerj.id" not in s for s in lidas) == 1 and len(lidas) == 2


def test_doerj_pelo_indice_de_texto_acha_as_mesmas_publicacoes(sessao):  # noqa: F811
    for dia in range(1, 9):
        _pub(sessao, f"Contrato {dia} com a empresa de CNPJ {'11.222.333/0001-81' if dia % 2 else '11222333000181'}.", dia=dia)
    _pub(sessao, "Contrato com CNPJ 44.555.666/0001-81.", dia=9)
    for p in sessao.query(PublicacaoDOERJ):
        p.cnpjs_extraidos = '["44555666000181"]' if "44.555" in p.texto else '["11222333000181"]'
    sessao.commit()
    motor, pedidos = MotorCompliance(sessao), {"11222333000181", "44555666000181", "99888777000166", "", "12345678901"}
    sem_indice = motor._publicacoes_por_cnpj(pedidos)
    sessao.execute(text("CREATE VIRTUAL TABLE fts_doerj USING fts5(titulo, texto, orgao, tipo_ato, content=publicacoes_doerj, content_rowid=id)"))
    sessao.execute(text("INSERT INTO fts_doerj(fts_doerj) VALUES ('rebuild')"))
    assert motor._publicacoes_por_cnpj(pedidos) == sem_indice and [len(v) for v in sem_indice.values()] in ([5, 1], [1, 5])


def test_anomalias_nao_refaz_a_base_que_nao_mudou(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, data_emissao, credor, nome_credor, valor REAL, "
                "exercicio INTEGER, status, coletado_em)")
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('1','1','10/03/2026','11222333000181','X',10,2026,'Contabilizado','a')")
    con.commit()
    monkeypatch.setattr(AN, "_DB", str(db))
    feitas = []

    def score(df, c, dh):
        feitas.append(dh)
        c.execute("DELETE FROM ob_anomaly_siafe")
        c.execute("INSERT INTO ob_anomaly_siafe VALUES ('1','1',2026,0.1,'[]',?,?,'')", (AN.MODELO_VERSAO, dh))
        c.commit()
        return 1
    monkeypatch.setattr(AN, "regras", lambda df, c: 0)
    monkeypatch.setattr(AN, "quarentena", lambda df, c: df)
    monkeypatch.setattr(AN, "score", score)
    assert "sem_mudanca" not in AN.rodar() and AN.rodar()["sem_mudanca"] and len(feitas) == 1
    con.execute("UPDATE ob_orcamentaria_siafe SET coletado_em = 'b'")
    con.commit()
    assert "sem_mudanca" not in AN.rodar() and len(feitas) == 2     # base nova: refaz
    AN.rodar(limite=1)
    assert "sem_mudanca" not in AN.rodar()                          # a amostra não vale como a base inteira


def test_orgaos_para_de_comecar_ug_quando_o_tempo_acaba(monkeypatch):
    relogio = iter([0, 1, 700, 701])
    monkeypatch.setattr(V.time, "monotonic", lambda: next(relogio))
    monkeypatch.setattr(V, "ugs_com_pagamento", lambda con, exercicio=None: ["a", "b", "c"])
    monkeypatch.setattr(V, "varrer_ug", lambda con, ug, **k: {"ug": ug, "n_confirmados": 0})
    dito = []
    r = V.varrer_todas(None, limite_ugs=3, segundos=600, log=dito.append)
    assert r["n_ugs"] == 1 and "2 de 3" in dito[-1]
