# -*- coding: utf-8 -*-
"""A folha da Prefeitura soma todas as linhas da pessoa no mês; o benefício que falta é cobrado por benefício, não por mês."""
import csv
import json
import sqlite3

import compliance_agent.pcrj.beneficio_pcrj as B
from compliance_agent import teto_orgaos as T
from compliance_agent.pcrj import folha_pref as F

CAB = "NOME;MATRICULA;SIGLA_UA;TIPO_FOLHA;REMUNERAÇÃO BRUTA;DESCONTOS DE PREVIDÊNCIA;DESCONTOS DE IR;OUTROS DESCONTOS;DESCONTOS EXCEDENTE DE TETO;REMUNERAÇÃO LÍQUIDA"


def _juntar(*linhas):
    return F.juntar(csv.reader([CAB, *linhas], delimiter=";"))


def test_soma_ferias_e_suplemento_com_a_folha_normal():
    d = _juntar("A;1;SME;AD FERIAS;10.000,50;0,00;0,00;0,00;0,00;1,00", "A;1;SME;NORMAL;5000,25;0,00;0,00;0,00;100,00;1,00",
                "A;1;SMS;NORMAL;7,00;0,00;0,00;0,00;0,00;7,00", "B;2;SME;PREVNORMAL;1,00;0,00;0,00;0,00;0,00;1,00")
    assert d[("1", "SME")]["bruto"] == 15000.75 and d[("1", "SME")]["desc_teto"] == 100.0
    assert d[("1", "SME")]["tipo"] == "NORMAL"                       # quem estava só com a 1ª linha virava «férias»
    assert json.loads(d[("1", "SME")]["folhas"])[0] == ["AD FERIAS", 10000.5, 0.0]
    assert len(d) == 3 and d[("2", "SME")]["folhas"] is None         # duas unidades continuam duas linhas


def test_arquivo_vazio_nao_vira_mes():
    assert F.juntar(iter([])) == {} and _juntar() == {}


def test_teto_da_prefeitura_nunca_acusa_sem_a_verba_aberta():
    teto = 46366.19
    ferias = T._composicao_prefeitura("NORMAL", 60000, 0, json.dumps([["NORMAL", 40000, 0], ["AD FERIAS", 20000, 0]]))
    assert T.repartir(60000, teto, ferias, []) == {"fora_do_limite": 13633.81}
    decimo = T._composicao_prefeitura("NORMAL", 80000, 0, json.dumps([["NORMAL", 40000, 0], ["AD DECIMO TERCEIRO", 40000, 0]]))
    assert set(T.repartir(80000, teto, decimo, [])) == {"fora_do_limite"}
    cheio = T._composicao_prefeitura("NORMAL", 60000, 0, None)
    assert set(T.repartir(60000, teto, cheio, [])) == {"a_conferir"}


def test_prefeitura_entra_no_retrato(tmp_path, monkeypatch):
    p = sqlite3.connect(tmp_path / "pcrj.db")
    p.executescript(F._SCHEMA)
    p.executemany("INSERT INTO pcrj_folha_pref (nome_norm,nome,matricula,sigla_ua,orgao,tipo_folha,remun_bruta,competencia,desc_teto) VALUES (?,?,?,?,?,?,?,?,?)",
                  [("A", "A", "1", "X", "Órgão X", "NORMAL", "50000,00", "202611", 0.0), ("A", "A", "1", "X", "Órgão X", "NORMAL", "10,00", "202610", 0.0),
                   ("B", "B", "2", "X", "Órgão X", "NORMAL", "10,00", "202611", 0.0), ("C", "C", "3", "X", "Órgão X", "NORMAL", "90000,00", "202609", None)])
    p.commit()
    monkeypatch.setattr(T, "dir_dados", lambda: tmp_path)
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE registros_folha (fonte, competencia, nome, matricula, cargo, vinculo, orgao_nome, cpf, remuneracao_bruta)")
    con.execute("CREATE TABLE folha_verbas (fonte, competencia, nome, matricula, verbas, descontos)")
    d = T.montar(con)
    s = [x for x in d["serie"] if x["orgao"] == "Prefeitura do Rio"]
    assert [(x["mes"], x["pessoas"], x["acima"]) for x in s] == [("2026-10", 1, 0), ("2026-11", 2, 1)]    # 09 foi lido pela metade: fica fora
    (r,) = d["ranking"]
    assert (r["recebido"], r["meses"], r["excedente"]) == (50010.0, 2, 3633.81)


def test_bpc_no_banco_nao_esconde_o_bolsa_familia_que_falta(tmp_path, monkeypatch):
    db = tmp_path / "b.db"
    con = sqlite3.connect(db)
    con.executescript(B._SCHEMA)
    con.execute("INSERT INTO pcrj_beneficio (nome_norm, beneficio, cpf_frag, municipio, competencia) VALUES ('A','BPC','1','RIO','202609')")
    con.execute("INSERT INTO pcrj_beneficio_coleta VALUES ('Gás do Povo','202609',0,'2026-12-28T00:00:00')")
    con.commit()
    monkeypatch.setattr(B, "BENEF_DB", db)
    assert B.pendentes("202609", "202609", "2026-12-29T00:00:00") == {"202609": ["Bolsa Família"]}
    assert B.pendentes("202609", "202609", "2027-01-10T00:00:00") == {"202609": ["Bolsa Família", "Gás do Povo"]}
    monkeypatch.setattr(B, "_TMP", tmp_path / "t")
    monkeypatch.setattr(B, "_alvo_nomeados", lambda: {"A": "A"})
    monkeypatch.setattr(B, "_baixar", lambda url, dest: dest.write_bytes(b"x") > 0 and "novo-bolsa" in url)
    monkeypatch.setattr(B, "_filtrar_zip", lambda p, b, alvo, ym: [("A", "A", b, "RIO", "RJ", "1", "1", ym)])
    B.coletar("202609")
    assert sorted(con.execute("SELECT beneficio FROM pcrj_beneficio")) == [("BPC",), ("Bolsa Família",)]   # o BPC falhou e ficou


def test_reler_o_mes_atualiza_no_lugar(tmp_path, monkeypatch):
    from contextlib import contextmanager

    base, corpo = tmp_path / "p.db", []
    con = sqlite3.connect(base)
    con.executescript(F._SCHEMA)
    con.executemany("INSERT INTO pcrj_folha_pref (nome_norm,nome,matricula,sigla_ua,tipo_folha,remun_bruta,competencia) VALUES (?,?,?,?,?,?,?)",
                    [("A", "A", "1", "X", "NORMAL", "10,00", "202611"), ("SAIU", "SAIU", "9", "X", "NORMAL", "5,00", "202611"),
                     ("A", "A", "1", "X", "NORMAL", "7,00", "202610")])
    con.commit()

    class Resposta:
        def raise_for_status(self):
            pass

        def iter_bytes(self, n):
            yield corpo[-1].encode("latin-1")

    @contextmanager
    def stream(*a, **k):
        yield Resposta()

    monkeypatch.setattr(F.httpx, "stream", stream)
    monkeypatch.setattr(F._db, "inicializar", lambda *a: None)
    monkeypatch.setattr(F._db, "conectar", lambda *a: sqlite3.connect(base))
    corpo.append("NOME;MATRICULA;SIGLA_UA;TIPO_FOLHA;REMUNERACAO;DESC EXCEDENTE TETO\nA;1;X;NORMAL;10,00;2,00\nA;1;X;FERIAS;4,00;0\nB;2;X;NORMAL;1,00;0\n")
    assert F.coletar("202611")["servidores"] == 2
    assert con.execute("SELECT matricula, remun_bruta, desc_teto FROM pcrj_folha_pref WHERE competencia='202611' ORDER BY 1").fetchall() \
        == [("1", "14,00", 2.0), ("2", "1,00", 0.0)]
    assert con.execute("SELECT remun_bruta, desc_teto FROM pcrj_folha_pref WHERE competencia='202610'").fetchall() == [("7,00", None)]
