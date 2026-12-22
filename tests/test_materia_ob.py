"""Cada ponto do painel é uma OB paga de verdade: contagem, soma, ordem, categoria e volta do ponto à OB."""
import sqlite3
from array import array

import pytest

from compliance_agent import materia_ob as M


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, data_emissao TEXT, status TEXT, status_envio TEXT, "
              "credor TEXT, nome_credor TEXT, processo TEXT, nl TEXT, competencia TEXT, valor REAL, exercicio INT, tipo_regularizacao TEXT, data_emissao_iso TEXT)")
    c.execute("CREATE TABLE orgao_esfera (cnpj TEXT, natureza TEXT)")
    c.execute("INSERT INTO orgao_esfera VALUES ('11111111000111', '1244')")
    def ob(n, dia, credor, nome, v, status="Contabilizado", envio="Enviado", ex=2026):
        c.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (n, "180100", "", status, envio, credor, nome, "SEI-1", "NL1", "01/2026", v, ex, "", dia))
    ob("2026OB2", "2026-02-01", "22222222000122", "ALFA SERVICOS LTDA", 100.5)
    ob("2026OB1", "2026-01-01", "12345678900", "FULANO DE TAL", 10)
    ob("2026OB3", "2026-02-01", "11111111000111", "MUNICIPIO DE NITEROI", 7)
    ob("2026OB4", "2026-02-02", "CG0000001", "FOLHA", 5)
    ob("2026OB5", "2026-02-02", "22222222000122", "ALFA SERVICOS LTDA", 9, envio="Erro no Pagamento")
    ob("2025OB9", "2025-02-02", "22222222000122", "ALFA SERVICOS LTDA", 9, ex=2025)
    return c


def test_so_ob_paga_do_ano_em_ordem(con):
    meta, pontos, linhas, _ = M.montar(con, 2026)
    n = meta["n"]
    assert n == 4 and meta["total"] == 122.5
    assert len(pontos) == n * 14 and len(linhas) == n * 4
    dia = array("H"); dia.frombytes(pontos[8 * n:10 * n])
    assert list(dia) == [0, 31, 31, 32]
    cat = [M.CATEGORIAS[k] for k in pontos[12 * n:13 * n]]
    assert cat == ["pessoa_fisica", "fornecedor", "ente_publico", "generico"]
    assert [x["nome"] for x in meta["maiores"]] == ["ALFA SERVICOS LTDA"]
    assert "FULANO" not in str(meta)
    mun = list(pontos[13 * n:])
    assert mun[0] == mun[1] == mun[3] == 255 and meta["municipios"][mun[2]]["nome"] == "Niterói"
    assert meta["municipios"][mun[2]]["total"] == 7


def test_ponto_volta_a_ob_e_mascara_cpf(con, tmp_path):
    m = M.gerar(con, 2026, tmp_path)
    r = M.ponto(con, 2026, m["versao"], 1, tmp_path)
    assert r["ok"] and r["numero_ob"] == "2026OB2" and r["cnpj"] == "22222222000122" and r["valor"] == 100.5
    pf = M.ponto(con, 2026, m["versao"], 0, tmp_path)
    assert pf["cnpj"] is None and "12345678900" not in str(pf)


@pytest.mark.parametrize("versao,i", [("../../x", 0), ("2026-9-9-9", 0)])
def test_versao_invalida_nao_vira_zero(con, tmp_path, versao, i):
    M.gerar(con, 2026, tmp_path)
    assert M.ponto(con, 2026, versao, i, tmp_path)["estado"] == "INDISPONIVEL"


def test_ponto_fora_da_cena(con, tmp_path):
    m = M.gerar(con, 2026, tmp_path)
    assert not M.ponto(con, 2026, m["versao"], 99, tmp_path)["ok"]


def test_busca_por_raiz_e_por_nome(con, tmp_path):
    v = M.gerar(con, 2026, tmp_path)["versao"]
    assert [x["i"] for x in M.credores(2026, v, "22.222.222/0009-99", pasta=tmp_path)["credores"]] == [1]
    pf = M.credores(2026, v, "fulano tal", pasta=tmp_path)["credores"]
    assert pf[0]["total"] == 10 and "12345678900" not in str(pf)
    assert not M.credores(2026, v, "a", pasta=tmp_path)["ok"]


def test_ob_devolvida_depois_da_cena_nao_sai_como_paga(con, tmp_path):
    m = M.gerar(con, 2026, tmp_path)
    con.execute("UPDATE ob_orcamentaria_siafe SET status_envio = 'Erro no Pagamento' WHERE numero_ob = '2026OB2'")
    assert M.ponto(con, 2026, m["versao"], 1, tmp_path)["estado"] == "INDISPONIVEL"


def test_versoes_anteriores_ficam_para_a_tela_aberta(con, tmp_path):
    import os
    d = tmp_path / "2026"
    d.mkdir()
    for k in range(9):
        for nome in (f"pontos-{k}.bin", f"linhas-{k}.bin", f"credores-{k}.json"):
            (d / nome).write_bytes(b"x")
            os.utime(d / nome, (k + 1, k + 1))
    v = M.gerar(con, 2026, tmp_path)["versao"]
    ficam = {p.name for p in d.glob("pontos-*.bin")}
    assert ficam == {f"pontos-{v}.bin", *(f"pontos-{k}.bin" for k in range(4, 9))}
    assert not (d / "linhas-3.bin").exists() and (d / "credores-4.json").exists()
