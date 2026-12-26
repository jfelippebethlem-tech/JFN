"""26/12/2026: 19.908 processos pagos só existem no SIAFE com o número fora do padrão; a consulta por igualdade os dava sem OB."""
import sqlite3

from compliance_agent import ob_processo, orgao_fonte


def _base(caminho=":memory:"):
    con = sqlite3.connect(caminho)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, processo TEXT, ug_emitente TEXT, valor REAL, status TEXT, status_envio TEXT)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,'Contabilizado','Processado e Pago')", [
        ("2024OB00001", "SEI-040014/001296/2024", "040100", 1.0), ("2024OB00002", "SEI-040014/1296/2024", "040100", 2.0),
        ("2024OB00003", "SEI040161/639/2024", "296100", 3.0), ("2024OB00004", "S07-030029/000546/2024", "180100", 4.0),
        ("2024OB00005", "SEI-040014/001297/2024", "999999", 5.0), ("2024OB00006", "", "999999", 6.0)])
    con.commit()
    return con


def test_acha_todas_as_grafias_gravadas_e_so_do_processo_pedido():
    g = ob_processo.grafias_gravadas(_base(), ["SEI-040014/001296/2024", "040161/000639/2024", "sem numero"])
    assert g["SEI-040014/1296/2024"] == g["SEI-040014/001296/2024"] == "SEI-040014/001296/2024"
    assert g["SEI040161/639/2024"] == "040161/000639/2024"
    # a chave de ob_processo vem sem zeros à esquerda: o número canônico tem de sair inteiro dela também
    assert "SEI-040014/001296/2024" in ob_processo.grafias_gravadas(_base(), ["040014/1296/2024"])
    assert "SEI-040014/001297/2024" not in g and "" not in g


def test_grafia_nova_aparece_sem_reiniciar_o_servico(tmp_path):
    con = _base(tmp_path / "c.db")
    assert "080001/7/24" not in ob_processo.grafias_gravadas(con, ["SEI-080001/000007/2024"])
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('2024OB00009','080001/7/24','080100',1,'Contabilizado','Processado e Pago')")
    assert "080001/7/24" in ob_processo.grafias_gravadas(con, ["SEI-080001/000007/2024"])


def test_unidade_do_processo_soma_as_grafias_na_chave_pedida():
    r = orgao_fonte.ugs_dos_processos(_base(), ["SEI-040014/001296/2024", "SEI-030029/000546/2024", "SEI-090001/000001/2024"])
    assert {k: dict(v) for k, v in r.items()} == {"SEI-040014/001296/2024": {"040100": 2}, "SEI-030029/000546/2024": {"180100": 1}}


def test_pagamento_dos_padroes_junta_as_grafias(tmp_path):
    from compliance_agent.padroes import _pagamento_comum as C
    con = _base(tmp_path / "p.db")
    for col in ("data_emissao", "nl", "credor", "nome_credor", "competencia"):
        con.execute(f"ALTER TABLE ob_orcamentaria_siafe ADD COLUMN {col} TEXT")
    r = C.obs_pagas(con, ["SEI-040014/001296/2024"])
    assert sorted(o["numero_ob"] for o in r["SEI-040014/001296/2024"]) == ["2024OB00001", "2024OB00002"]
