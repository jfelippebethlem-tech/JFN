"""29/12/2026: a base de endereços da Receita estava em maio e ninguém a renovava; 604 fornecedores pagos ficavam «fora da base»."""
import sqlite3
import zipfile

from compliance_agent.receita import ingest_estabelecimentos as I
from tools import estabelecimentos_refresh as E


def _linha(basico, uf, ordem="0001", dv="00"):
    c = dict.fromkeys(I.LAYOUT, "")
    c.update(cnpj_basico=basico, cnpj_ordem=ordem, cnpj_dv=dv, uf=uf, situacao_cadastral="02", logradouro="RUA A", numero="1")
    return ";".join(f'"{c[k]}"' for k in I.LAYOUT)


def _monta(tmp_path):
    pasta = tmp_path / "mes"
    pasta.mkdir()
    linhas = [_linha("11111111", "RJ"), _linha("22222222", "SP"), _linha("33333333", "SP"), _linha("12ABC34D", "RJ", "01DE", "35")]
    for i, nome in enumerate(E.ARQUIVOS):
        with zipfile.ZipFile(pasta / nome, "w") as z:
            z.writestr("x.ESTABELE", (linhas[i] + "\n") if i < len(linhas) else "")
    atual = tmp_path / "atual.db"
    con = sqlite3.connect(atual)
    I._criar_schema(con)
    con.execute("INSERT INTO estabelecimentos(cnpj) VALUES ('11111111000100')")
    con.execute("CREATE TABLE empresas(cnpj_basico TEXT PRIMARY KEY, razao_social TEXT)")
    con.execute("CREATE INDEX ix_emp_razao ON empresas(razao_social)")
    con.execute("INSERT INTO empresas VALUES ('11111111', 'EMPRESA A')")
    con.commit()
    con.close()
    lista = pasta / "raizes.txt"
    lista.write_text("22222222\n")
    return E.montar(pasta, atual, pasta / "novo.db", lista, "2026-12"), pasta / "novo.db"


def test_base_nova_tem_rj_os_nossos_de_fora_o_cnpj_com_letras_e_os_nomes_da_antiga(tmp_path):
    r, novo = _monta(tmp_path)
    con = sqlite3.connect(novo)
    assert {x[0] for x in con.execute("SELECT cnpj FROM estabelecimentos")} == {"11111111000100", "22222222000100", "12ABC34D01DE35"}
    assert con.execute("SELECT razao_social FROM empresas").fetchall() == [("EMPRESA A",)]
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE name = 'ix_emp_razao'").fetchone()[0] == 1
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert con.execute("SELECT mes FROM carga").fetchall() == [("2026-12",)]
    assert r["antes"] == 1 and r["agora"] == 3 and r["arquivos"] == 10 and E.reprovar(r) is None


def test_carga_incompleta_nao_e_entregue():
    bom = {"arquivos": 10, "integra": "ok", "agora": 100, "antes": 100, "empresas": 5}
    assert E.reprovar(bom) is None
    for defeito in ({"arquivos": 9}, {"integra": "malformed"}, {"agora": 90}, {"empresas": 0}):
        assert E.reprovar({**bom, **defeito})


def test_mes_ja_carregado_nao_baixa_e_receita_muda_adia(monkeypatch):
    monkeypatch.setattr("sys.argv", ["estabelecimentos_refresh"])
    monkeypatch.setattr(E, "_vm1", lambda *a, **k: type("R", (), {"stdout": "2026-12\n"}))
    monkeypatch.setattr(E.M, "listar_receita", lambda: "2026-12")
    assert E.main() == 0
    monkeypatch.setattr(E.M, "listar_receita", lambda: None)
    assert E.main() == 75
