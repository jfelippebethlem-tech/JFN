"""Campo de nome com valor dentro (SIAFE 1 gravado no layout do SIAFE 2: R$ 3,4 bi escondidos em 08/2026)."""
import sqlite3

import pytest

from compliance_agent.reporting import intel_base
from tools import sentinela_integridade as S


@pytest.fixture
def banco(tmp_path, monkeypatch):
    p = tmp_path / "x.db"
    monkeypatch.setattr(intel_base, "_DB", str(p))
    con = sqlite3.connect(p)
    yield con
    con.close()


def _ob(con, linhas):
    con.execute("CREATE TABLE ob (numero_ob TEXT, nome_credor TEXT, razao_social TEXT, valor REAL)")
    con.executemany("INSERT INTO ob VALUES (?,?,?,?)", linhas)
    con.commit()


def test_acusa_o_valor_no_campo_de_nome(banco):
    _ob(banco, [(str(i), "1.234,56" if i < 5 else "EMPRESA LTDA", "EMPRESA LTDA", 0) for i in range(100)])
    r = S.inv_colunas_deslocadas()
    assert r["estado"] == "violado" and r["evidencia"] == ["ob.nome_credor: 5/100"]


def test_nome_normal_vazio_e_nulo_nao_acusam(banco):
    _ob(banco, [("1", "LOJA 10,50 LTDA", "", 0), ("2", None, None, 0), ("3", "ACME", "ACME", 0)])
    banco.execute("CREATE TABLE sem_nome (valor TEXT)")
    banco.execute("CREATE TABLE vazia (socio TEXT)")
    banco.commit()
    assert S.inv_colunas_deslocadas()["estado"] == "ok"


def test_piso_de_um_por_cento_conta_so_os_preenchidos(banco):
    _ob(banco, [(str(i), "9,99" if i == 0 else "ACME", None if i else "7,00", 0) for i in range(100)])
    assert S.inv_colunas_deslocadas()["evidencia"] == ["ob.razao_social: 1/1"]
