import json
import sqlite3

from compliance_agent import universidades_cruzamentos as U

_CPF, _HOMONIMO, _AVULSO = "11122233344", "55566677788", "99988877766"


def _banco():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_emitente, exercicio, credor, nome_credor, status, tipo_regularizacao, "
                "tipo, valor, data_emissao_iso, data_emissao, finalidade, ug_pagadora, tipo_ob, processo)")
    con.execute("CREATE TABLE registros_folha (fonte, competencia, cpf, nome, orgao_nome, cargo, vinculo)")
    for cpf, meses in ((_CPF, (6, 7, 8)), (_HOMONIMO, (6, 7, 8)), (_AVULSO, (6,))):
        for m in meses:
            con.execute("INSERT INTO ob_orcamentaria_siafe (numero_ob, ug_emitente, exercicio, credor, nome_credor, status, valor, data_emissao_iso) "
                        "VALUES (?,?,?,?,?,?,?,?)", (f"{cpf}{m}", "404310", 2026, cpf, "Fulano de Tal", "Contabilizado", 700.0, f"2026-0{m}-05"))
    linha = ("gesperj_estado", "2026-07", f"XX{_CPF[3:9]}XXX", "FULANO DE TAL", U._UNIVERSIDADES[0])
    con.execute("INSERT INTO registros_folha VALUES (?,?,?,?,?,?,?)", (*linha, "ASSESSOR II", "CARGO COMISSAO"))
    return con


def _tse(tmp_path):
    (tmp_path / "consulta_cand_2026_RJ.csv").write_text(
        "ANO_ELEICAO;NR_CPF_CANDIDATO;NM_CANDIDATO;DS_SIT_TOT_TURNO\n"
        f"2026;{_CPF};FULANO DE TAL;SUPLENTE\n", encoding="latin-1")
    return tmp_path


def test_vinculo_so_com_cpf_e_nome_e_nada_de_identidade_na_saida(tmp_path):
    d = U.montar(_banco(), _tse(tmp_path))
    r = d["recebedores"][0]
    # o homônimo (mesmo nome, outro CPF) não herda salário nem candidatura; o pago uma vez só não é recorrente
    assert (r["pessoas"], r["recorrentes"], r["salario_no_mesmo_mes"], r["foram_candidatos"]) == (3, 2, 1, 1)
    assert r["salario_da_propria_universidade_no_mesmo_mes"] == 1 and r["meses_recebendo"] == {"3 a 6": 2}
    c = d["cargos_de_confianca"]
    assert (c["pessoas"], c["foram_candidatos"], c["resultados"]) == (1, 1, {"SUPLENTE": 1})
    saida = json.dumps(d, ensure_ascii=False).upper()
    assert "FULANO" not in saida and not any(x in saida for x in (_CPF, _HOMONIMO, _CPF[3:9]))
