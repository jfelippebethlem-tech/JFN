# -*- coding: utf-8 -*-
"""9/12/2026: `resolver_assinantes` varria a folha municipal inteira (12,6 mi linhas, GROUP BY) e, como a matrícula do
SEI que nunca casa (16 %) fica «nova» para sempre, varria TODO dia — estourou o teto de 7.500 s em 6, 7 e 8/12. Agora
cada matrícula nova é buscada pelo índice da chave (matrícula com os zeros à esquerda de cada largura da folha)."""
import sqlite3

from tools import pcrj_sei_ingest as I


def _db(tmp_path):
    p = tmp_path / "pcrj.db"
    con = sqlite3.connect(p)
    con.executescript("""
        CREATE TABLE pcrj_folha_pref (nome_norm TEXT NOT NULL, nome TEXT, matricula TEXT, sigla_ua TEXT, orgao TEXT,
            tipo_folha TEXT, remun_bruta TEXT, competencia TEXT NOT NULL, coletado_em TEXT,
            PRIMARY KEY (matricula, sigla_ua, competencia));
        CREATE TABLE pcrj_sei_assinatura (matricula TEXT);
        INSERT INTO pcrj_folha_pref VALUES ('ANA','ANA','0122887','UA1','SMS','N','1','202601',''),
            ('ANA','ANA','0122887','UA1','SMS','N','1','202602',''), ('BIA','BIA','12345','UA2','SME','N','1','202601',''),
            ('CAU','CAU','0999999','UA3','SMF','N','1','202601','');
        INSERT INTO pcrj_sei_assinatura VALUES ('00122887'), ('00012345'), ('00777777'), ('x');""")
    con.commit()
    con.close()
    return p


def test_casa_pela_matricula_com_zeros_de_qualquer_largura(tmp_path):
    p = _db(tmp_path)
    r = I.resolver_assinantes(db_path=p)
    assert r["assinantes"] == 2 and r["matriculas"] == 3
    con = sqlite3.connect(p)
    assert con.execute("SELECT matricula, matricula_int, nome, orgao, competencia FROM pcrj_sei_assinante "
                       "ORDER BY 1").fetchall() == [("00012345", 12345, "BIA", "SME", "202601"),
                                                   ("00122887", 122887, "ANA", "SMS", "202602")]


def test_matricula_que_nao_casa_nao_dispara_varredura_da_folha(tmp_path, monkeypatch):
    p = _db(tmp_path)
    I.resolver_assinantes(db_path=p)
    consultas = []
    real = sqlite3.Connection.execute

    class Con(sqlite3.Connection):
        def execute(self, sql, *a):
            consultas.append(sql)
            return real(self, sql, *a)
    monkeypatch.setattr(I.pcrj_db, "conectar", lambda db_path=None: sqlite3.connect(str(db_path), factory=Con))
    r = I.resolver_assinantes(db_path=p)                  # 00777777 continua sem casar
    assert r["assinantes"] == 0
    assert not any("GROUP BY" in s.upper() for s in consultas)
