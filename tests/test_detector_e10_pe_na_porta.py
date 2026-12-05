# -*- coding: utf-8 -*-
"""E10 `e10.r052_pe_na_porta` (OCP R052, lacuna 4.1 das tipologias, 5/12/2026): 1º contrato pequeno → 2º ≥ 3,66× na
mesma unidade; INDICIO só quando o 1º foi contratação direta e o 2º veio em até 365 dias; só item 'E' da E9."""
import sqlite3

from compliance_agent.aplicacao.detectores import pe_na_porta as PP

UNI = "SECRETARIA X"
F = "11111111000111"


def _con(linhas, formas=None):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE contratos_tcerj(processo, num_contratacao, sei_norm, valor_contrato, unidade, "
                "data_contratacao, objeto, status, cnpj, fornecedor)")
    con.executemany("INSERT INTO contratos_tcerj VALUES (?,?,?,?,?,?,?,?,?,?)", linhas)
    if formas is not None:
        con.execute("CREATE TABLE contratos_siga(sei_norm, tipo_aquisicao)")
        con.executemany("INSERT INTO contratos_siga VALUES (?,?)", formas.items())
    return con


def _ct(i, valor, data, cnpj=F, forn="ALFA LTDA", st="Vigente", uni=UNI):
    return (f"P{i}", f"N{i}", f"S{i}", valor, uni, data, "SERVICO", st, cnpj, forn)


def _itens(con, e9="E"):
    carga = PP.carregar(con)
    for c in carga.itens:
        c["e9"] = e9
    return carga.itens


def test_positivo_fornecedor_teste_direto_depois_grande():
    con = _con([_ct(1, 100_000, "2024-01-10"), _ct(2, 5_000_000, "2024-06-10"), _ct(3, 9_000_000, "2025-01-01")],
               {"S1": "Dispensa - Especial", "S2": "Pregão Eletrônico - 14.133/2021"})
    (d,) = PP.detectar(_itens(con))
    assert d.estado == "INDICIO" and d.processo == "P2" and d.valores["multiplo"] == 50.0
    assert d.valores["fornecedor_teste"] and d.valores["dias"] == 152 and d.valores["processo_1"] == "P1"


def test_licitado_ou_sem_forma_ou_depois_de_um_ano_e_so_contexto():
    lin = [_ct(1, 100_000, "2024-01-10"), _ct(2, 5_000_000, "2024-06-10")]
    (d,) = PP.detectar(_itens(_con(lin, {"S1": "Pregão Eletrônico - 14.133/2021"})))
    assert d.estado == "INCERTO" and "não foi contratação direta" in d.motivo_estado
    (d,) = PP.detectar(_itens(_con(lin)))                                    # sem SIGA: forma INDISPONÍVEL
    assert d.estado == "INCERTO" and "INDISPONÍVEL" in d.motivo_estado and "INDISPONÍVEL" in d.observacao
    tarde = [_ct(1, 100_000, "2022-01-10"), _ct(2, 5_000_000, "2024-06-10")]
    (d,) = PP.detectar(_itens(_con(tarde, {"S1": "Inexigibilidade - Lei 8.666"})))
    assert d.estado == "INCERTO"


def test_negativo_abaixo_da_cerca_mesmo_dia_estatal_e_simbolico():
    formas = {"S1": "Dispensa - Especial"}
    assert PP.detectar(_itens(_con([_ct(1, 1_000_000, "2024-01-10"), _ct(2, 3_000_000, "2024-03-01")], formas))) == []
    assert PP.detectar(_itens(_con([_ct(1, 100_000, "2024-01-10"), _ct(2, 5_000_000, "2024-01-12")], formas))) == []
    est = [_ct(1, 100_000, "2024-01-10", forn="COMPANHIA ESTADUAL DE AGUAS E ESGOTOS CEDAE"),
           _ct(2, 5_000_000, "2024-06-10", forn="COMPANHIA ESTADUAL DE AGUAS E ESGOTOS CEDAE")]
    assert PP.detectar(_itens(_con(est, formas))) == []
    assert PP.detectar(_itens(_con([_ct(1, 1, "2024-01-10"), _ct(2, 5_000_000, "2024-06-10")], formas))) == []
    assert PP.detectar(_itens(_con([_ct(1, 100_000, "2024-01-10"), _ct(2, 900_000, "2024-06-10")], formas))) == []


def test_so_item_elegivel_e_par_por_unidade():
    lin = [_ct(1, 100_000, "2024-01-10"), _ct(2, 5_000_000, "2024-06-10")]
    assert PP.detectar(_itens(_con(lin, {"S1": "Dispensa - Especial"}), e9="?:SEM_CNPJ")) == []
    outra = [_ct(1, 100_000, "2024-01-10"), _ct(2, 5_000_000, "2024-06-10", uni="OUTRA")]
    assert PP.detectar(_itens(_con(outra, {"S1": "Dispensa - Especial"}))) == []


def test_conferencia_do_grupo_relida_da_fonte_da_o_mesmo_disparo():
    con = _con([_ct(1, 100_000, "2024-01-10"), _ct(2, 5_000_000, "2024-06-10")], {"S1": "Dispensa - Especial"})
    (d,) = PP.detectar(_itens(con))
    carga = PP.carregar_grupo(con, PP.grupo_de(d))
    for c in carga.itens:
        c["e9"] = "E"
    (d2,) = PP.detectar(carga.itens, carga.contexto)
    assert (d2.chave, d2.estado, d2.entradas) == (d.chave, d.estado, d.entradas)
