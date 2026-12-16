"""OB gravada com as colunas deslocadas (16/12/2026: 45 da UG 010100, R$ 6,8 mi com valor 0): realinha só o que passa
em todas as conferências; a linha certa e a parecida-mas-não-igual não mudam; a original vai para a cópia."""
import json
import sqlite3

from tools import realinhar_ob_deslocada as R

COLS = ["numero_ob", "ug_emitente", "ug_pagadora", "data_emissao", "status", "tipo", "finalidade", "tipo_ob", "nl",
        "credor", "nome_credor", "ug_liquidante", "competencia", "status_envio", "gd", "processo", "re", "pd",
        "tipo_regularizacao", "qtd_impressoes", "assinatura_digital", "vinculacao_pagamento", "valor", "exercicio",
        "coletado_em"]


def _banco(linhas):
    con = sqlite3.connect(":memory:")
    con.execute(f"CREATE TABLE ob_orcamentaria_siafe ({', '.join(COLS)})")
    for l in linhas:
        con.execute(f"INSERT INTO ob_orcamentaria_siafe ({', '.join(l)}) VALUES ({', '.join('?' * len(l))})", list(l.values()))
    return con


DESLOCADA = {"numero_ob": "2020OB02993", "ug_emitente": "010100", "status": "Contabilizado", "tipo_ob": "39554605000160",
             "nl": "Prefeitura Municipal De Areal", "credor": "010100", "nome_credor": "5.671,44",
             "ug_liquidante": "Enviado Manualmente", "status_envio": "2020PD03006", "gd": "OB já encaminhada ao banco",
             "processo": "0", "re": "01/11/2020", "pd": "99 - Sem consumo de Limite de Saque", "valor": 0.0}
CERTA = {"numero_ob": "2020OB02983", "ug_emitente": "010100", "status": "Contabilizado", "credor": "61704482000155",
         "nome_credor": "AGÊNCIA", "status_envio": "Enviado Manualmente", "pd": "2020PD03016", "valor": 124838.51}
MESMO_NUMERO_OUTRA_UG = dict(CERTA, ug_emitente="999999", numero_ob="2020OB02993")
QUASE = dict(DESLOCADA, numero_ob="2020OB00001", valor=10.0)          # já tem valor: não é o deslocamento


def test_realinha_so_a_deslocada_e_guarda_a_original(tmp_path):
    con = _banco([DESLOCADA, CERTA, MESMO_NUMERO_OUTRA_UG, QUASE])
    ens = R.rodar(con, aplicar=False, copias=tmp_path)
    assert ens["realinhaveis"] == 1 and ens["recusadas"] == ["2020OB00001"] and ens["valor"] == 5671.44
    assert not list(tmp_path.iterdir())                                                # ensaio não grava
    r = R.rodar(con, aplicar=True, copias=tmp_path)
    assert r["aplicado"] == 1
    con.row_factory = sqlite3.Row
    # ob-qualquer-status: o teste lê a linha reparada, não soma
    n = dict(con.execute("SELECT * FROM ob_orcamentaria_siafe WHERE numero_ob='2020OB02993' AND ug_emitente='010100'").fetchone())
    assert (n["credor"], n["nome_credor"], n["valor"], n["status_envio"], n["pd"], n["competencia"], n["tipo_ob"]) == \
        ("39554605000160", "Prefeitura Municipal De Areal", 5671.44, "Enviado Manualmente", "2020PD03006", "01/11/2020", "")
    # ob-qualquer-status: idem
    outra = dict(con.execute("SELECT * FROM ob_orcamentaria_siafe WHERE ug_emitente='999999'").fetchone())
    assert outra["credor"] == "61704482000155" and outra["valor"] == 124838.51         # mesmo número, outra UG: intacta
    assert json.loads(next(tmp_path.iterdir()).read_text())[0]["status_envio"] == "2020PD03006"
    assert R.rodar(con, aplicar=True, copias=tmp_path)["realinhaveis"] == 0             # idempotente
