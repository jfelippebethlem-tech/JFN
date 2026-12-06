"""fornecedor_segue_servidor — ideia 1 (dono 5/12/2026): o mesmo servidor designado gestor/fiscal de contratos do MESMO
fornecedor em unidades gestoras DIFERENTES, quando esse fornecedor quase não contrata com o resto do Estado."""
import sqlite3

from compliance_agent import fornecedor_segue_servidor as M


def _base(tmp_path, designacoes, contratos):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE doerj_agentes_contrato(id_publicacao, data_publicacao, orgao, processo_sei, papel, nome, "
                "id_funcional, trecho, gerado_em)")
    con.execute("CREATE TABLE contratos_siga(codigo, processo, sei_norm, cod_ug, unidade, cnpj, fornecedor, "
                "valor_contrato REAL, data_assinatura, objeto)")
    for i, (proc, papel, nome, idf) in enumerate(designacoes):
        con.execute("INSERT INTO doerj_agentes_contrato VALUES (?,?,?,?,?,?,?,?,?)",
                    (i, "2026-01-02", "ORG", proc, papel, nome, idf, "trecho", "agora"))
    for i, (proc, ug, cnpj) in enumerate(contratos):
        con.execute("INSERT INTO contratos_siga VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (i, proc, "".join(ch for ch in proc if ch.isdigit()), ug, f"UG {ug}", cnpj, f"Forn {cnpj[:4]}",
                     100000.0, "2026-01-01", "objeto"))
    con.commit()
    return db


def _p(n):
    return f"SEI-{n:06d}/000001/2025"


F = "11111111000191"


def test_controle_positivo_servidor_gere_o_mesmo_fornecedor_em_duas_ugs(tmp_path):
    des = [(_p(1), "gestor", "Fulana de Tal", "1234567-8"), (_p(2), "fiscal", "FULANA DE TAL", "1234567-8")]
    con = [(_p(1), "100100", F), (_p(2), "200200", F)]
    r = M.fornecedor_segue_servidor(_base(tmp_path, des, con))
    assert r["n"] == 1
    g = r["grupos"][0]
    assert g["cnpj"] == F and g["ugs_com_o_servidor"] == 2 and g["ugs_do_fornecedor"] == 2 and len(g["contratos"]) == 2


def test_controle_negativo_fornecedor_presente_em_todo_o_estado(tmp_path):
    """Correios/concessionária: o fornecedor tem contrato em 12 UGs — o servidor cruzar com ele em 2 é o esperado."""
    des = [(_p(1), "gestor", "Fulana de Tal", "1234567-8"), (_p(2), "fiscal", "Fulana de Tal", "1234567-8")]
    con = [(_p(1), "100100", F), (_p(2), "200200", F)] + [(_p(10 + i), f"3{i:02d}300", F) for i in range(10)]
    assert M.fornecedor_segue_servidor(_base(tmp_path, des, con))["n"] == 0


def test_mesma_ug_ou_homonimo_com_outra_id_nao_sinaliza(tmp_path):
    des = [(_p(1), "gestor", "Fulana de Tal", "1234567-8"), (_p(2), "gestor", "Fulana de Tal", "1234567-8"),
           (_p(3), "gestor", "Beltrano Souza", "1111111-1"), (_p(4), "gestor", "Beltrano Souza", "2222222-2")]
    con = [(_p(1), "100100", F), (_p(2), "100100", F), (_p(3), "100100", "22222222000191"),
           (_p(4), "200200", "22222222000191")]
    assert M.fornecedor_segue_servidor(_base(tmp_path, des, con))["n"] == 0


def test_mesmo_processo_em_duas_ugs_e_sucessao_de_orgao_nao_sinaliza(tmp_path):
    """06/12/2026, 1ª rodada: 74 de 97 grupos eram o MESMO contrato (SEI-020007/002245/2022) lançado na SEAPPA e na
    SEDIPAF — sucessão de órgão, não servidor que leva fornecedor. Cada UG tem de vir de um processo diferente."""
    des = [("SEI-020007/002245/2022", "gestor", "Fulana de Tal", "1234567-8"),
           ("SEI-020007/002245./2022", "gestor", "Fulana de Tal", "1234567-8")]
    con = [("SEI-020007/002245/2022", "130100", F), ("SEI-020007/002245./2022", "270100", F)]
    assert M.fornecedor_segue_servidor(_base(tmp_path, des, con))["n"] == 0


def test_ugs_do_mesmo_orgao_central_hospital_fundo_nao_sinalizam(tmp_path):
    """06/12/2026, 2ª rodada: UERJ Administração Central (404310) × Hospital Universitário (404340) e CGE (500100) ×
    FACI (506100, fundo da CGE) — a mesma casa. Os 2 primeiros dígitos da UG no SIAFE-RJ são o órgão."""
    des = [(_p(1), "gestor", "Fulana de Tal", "1234567-8"), (_p(2), "gestor", "Fulana de Tal", "1234567-8")]
    con = [(_p(1), "404310", F), (_p(2), "404340", F)]
    assert M.fornecedor_segue_servidor(_base(tmp_path, des, con))["n"] == 0


def test_processos_autuados_pela_mesma_casa_no_sei_nao_sinalizam(tmp_path):
    """06/12/2026, 3ª rodada: Casa Civil (SEI-150001) conduz a compra corporativa de licenças Oracle da SEPLAG; SEGOV
    (SEI-420001) a locação de veículos da SEPM. O servidor não mudou de casa: a casa dele é que autua para outras UGs."""
    des = [("SEI-150001/020792/2023", "fiscal", "Fulana de Tal", "1234567-8"),
           ("SEI-150001/000317/2026", "fiscal", "Fulana de Tal", "1234567-8")]
    con = [("SEI-150001/020792/2023", "140100", F), ("SEI-150001/000317/2026", "210100", F)]
    assert M.fornecedor_segue_servidor(_base(tmp_path, des, con))["n"] == 0
