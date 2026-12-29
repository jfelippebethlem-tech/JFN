"""Doações do TSE: toda linha soma, o ano é trocado inteiro e leitura pela metade não apaga o que havia."""
import io
import sqlite3
import zipfile

import pytest

from compliance_agent.collectors import tse

CAB = "SG_UF;DS_CARGO;NM_CANDIDATO;SG_PARTIDO;NR_CPF_CNPJ_DOADOR;NM_DOADOR;NM_DOADOR_RFB;SQ_RECEITA;DT_RECEITA;VR_RECEITA\n"


def _zip(rj: list[str], br: list[str] = ()):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("receitas_candidatos_2026_RJ.csv", (CAB + "".join(x + "\n" for x in rj)).encode("latin-1"))
        z.writestr("receitas_candidatos_2026_BR.csv", (CAB + "".join(x + "\n" for x in br)).encode("latin-1"))
        z.writestr("receitas_candidatos_doador_originario_2026_RJ.csv", b"lixo")
        z.writestr("despesas_pagas_candidatos_2026_RJ.csv", b"lixo")
    return b


@pytest.fixture()
def base(tmp_path):
    p = tmp_path / "c.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE doacoes_eleitorais (id INTEGER PRIMARY KEY, cpf_cnpj_doador, nome_doador, nome_candidato, "
                "cargo_candidato, partido, uf, valor, data_doacao, ano_eleicao INTEGER, created_at)")
    con.commit()
    con.close()
    return p


def _ler(p, q):
    con = sqlite3.connect(p)
    try:
        return con.execute(q).fetchall()
    finally:
        con.close()


A = "RJ;Deputado Estadual;CANDIDATO X;PX;12345678900;DOADOR UM;DOADOR UM;{};01/09/2026;{}"


def test_segunda_doacao_do_mesmo_doador_soma(base):
    r = tse.importar_receitas(2026, db=base, abrir=_zip(
        [A.format(1, "1.000,00"), A.format(2, "500,50"), A.format(2, "0,50"),
         "RJ;Senador;CANDIDATO Y;PY;-1;#NULO;EMPRESA NA RECEITA;3;#NULO;10,00"],
        ["BR;Presidente;CANDIDATO Z;PZ;12345678900;DOADOR UM;DOADOR UM;9;02/09/2026;7,00"]))
    assert r == {"ano": 2026, "antes": 0, "receitas": 5, "valor": 1518.0}
    assert _ler(base, "SELECT sum(valor) FROM doacoes_eleitorais WHERE nome_candidato='CANDIDATO X'") == [(1501.0,)]
    assert _ler(base, "SELECT cpf_cnpj_doador, nome_doador, data_doacao FROM doacoes_eleitorais WHERE nome_candidato='CANDIDATO Y'") \
        == [(None, "EMPRESA NA RECEITA", None)]


def test_repetir_nao_dobra_e_metade_nao_apaga(base):
    cheio = [A.format(i, "10,00") for i in range(10)]
    tse.importar_receitas(2026, db=base, abrir=_zip(cheio))
    tse.importar_receitas(2026, db=base, abrir=_zip(cheio))
    with pytest.raises(ValueError):
        tse.importar_receitas(2026, db=base, abrir=_zip(cheio[:3]))
    assert _ler(base, "SELECT count(*), sum(valor) FROM doacoes_eleitorais") == [(10, 100.0)]
