"""A tabela que rede, grafo e conflito leem segue a foto mensal da Receita (29/12/2026: 98% dela era de junho)."""
import sqlite3
import subprocess

import pytest

from compliance_agent.rede_societaria import acompanhar_receita
from tools import socios_dump_sweep as sds

ALFA, BETA, FORA = "11111111000101", "33333333000100", "44444444000100"


@pytest.fixture()
def base(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute(sds._DDL)
    con.execute("CREATE TABLE favorecido_resumo (favorecido_cpf TEXT, favorecido_nome TEXT)")
    con.executemany("INSERT INTO favorecido_resumo VALUES (?,?)", [(ALFA, "ALFA LTDA"), (BETA, "BETA SA"), ("***123**", "PESSOA")])
    con.execute("CREATE TABLE socios_fornecedor (cnpj TEXT, razao TEXT, socio_nome TEXT, socio_nome_norm TEXT, socio_doc TEXT, "
                "qualificacao TEXT, ingerido_em TEXT, cpf_resolvido TEXT, PRIMARY KEY (cnpj, socio_nome_norm))")
    con.executemany("INSERT INTO socios_fornecedor VALUES (?,?,?,?,?,?,?,?)", [
        (ALFA, "ALFA LTDA", "Fica Silva", "FICA SILVA", "***111111**", "Sócio", "2026-06-01", "resolvido"),
        (ALFA, "ALFA LTDA", "Sai Souza", "SAI SOUZA", "***222222**", "Administrador", "2026-06-01", None),
        (ALFA, "ALFA LTDA", "Casou Lima", "CASOU LIMA", "***333333**", "Sócio", "2026-06-01", None),
        (BETA, "BETA SA", "", "", "", "(sem QSA público)", "2026-06-01", None),
        (FORA, "FORA DA FOTO", "Alguem", "ALGUEM", "", "Sócio", "2026-06-01", None)])
    linha = "INSERT INTO socios_receita VALUES (?,'2',?,?,?,'49','Sócio-Administrador','20200101','5','2026-11')"
    con.executemany(linha, [("11111111", n, n, d) for n, d in (
        ("FICA SILVA", "***111111**"), ("ENTRA COSTA", "***444444**"), ("CASOU LIMA REIS", "***333333**"))])
    con.execute(linha, ("33333333", "DONO BETA", "DONO BETA", "***555555**"))
    con.commit()
    con.close()
    (tmp_path / "_nossas_raizes.txt").write_text("11111111\n")
    monkeypatch.setattr(sds, "_DB", db)
    monkeypatch.setattr(sds, "_DUMP", tmp_path)
    monkeypatch.setattr(sds, "_RAIZES", tmp_path / "_nossas_raizes.txt")
    return db


def _ler(db, q):
    con = sqlite3.connect(db)
    try:
        return con.execute(q).fetchall()
    finally:
        con.close()


def test_entra_quem_entrou_e_quem_saiu_fica_marcado(base):
    r = acompanhar_receita(base)
    assert (r["mes"], r["empresas"], r["sairam"]) == ("2026-11", 2, 1)
    q = dict(_ler(base, f"SELECT socio_nome_norm, qualificacao FROM socios_fornecedor WHERE cnpj='{ALFA}'"))
    assert q["ENTRA COSTA"] == q["FICA SILVA"] == "Sócio-Administrador"
    assert q["SAI SOUZA"] == "Saiu do quadro (Receita 2026-11); era Administrador"
    assert q["CASOU LIMA"] == "Sócio"                     # mudou de nome, mesmo documento: não saiu
    assert _ler(base, "SELECT cpf_resolvido FROM socios_fornecedor WHERE socio_nome_norm='FICA SILVA'") == [("resolvido",)]
    assert _ler(base, f"SELECT socio_nome_norm FROM socios_fornecedor WHERE cnpj='{BETA}'") == [("DONO BETA",)]
    assert _ler(base, f"SELECT qualificacao FROM socios_fornecedor WHERE cnpj='{FORA}'") == [("Sócio",)]
    antes = _ler(base, "SELECT cnpj, socio_nome_norm, qualificacao FROM socios_fornecedor ORDER BY 1, 2")
    assert acompanhar_receita(base)["sairam"] == 0
    assert _ler(base, "SELECT cnpj, socio_nome_norm, qualificacao FROM socios_fornecedor ORDER BY 1, 2") == antes


def test_empresa_nova_entra_na_lista_e_no_quadro(base, tmp_path):
    con = sqlite3.connect(base)
    con.execute("INSERT INTO favorecido_resumo VALUES ('55555555000100', 'NOVA LTDA')")
    con.commit()
    con.close()
    csv = '"55555555";"2";"SÓCIA NOVA";"***666666**";"22"\n"99999999";"2";"DE FORA";"***777777**";"22"\n'
    subprocess.run(["zstd", "-q", "-o", str(tmp_path / "socios_full.csv.zst")], input=csv.encode("latin1"), check=True)
    assert sds.completar("2026-11") == 1
    assert "55555555" in (tmp_path / "_nossas_raizes.txt").read_text().split()
    assert _ler(base, "SELECT nome_norm, qualificacao_txt FROM socios_receita WHERE cnpj_basico='55555555'") == [("SOCIA NOVA", "Sócio")]
    with pytest.raises(SystemExit):
        sds.completar("2026-12")
