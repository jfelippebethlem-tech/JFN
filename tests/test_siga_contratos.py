"""Coletor dos contratos do SIGA (dados abertos do RJ): 2011+, mesma origem dos contratos do TCE-RJ (2023+)."""
import sqlite3

from compliance_agent.collectors import siga_contratos as S

CAB = ("Código do Contrato;ID Processo;ID Licitação;Contratação;Status Contratação;Data Contratação;Unidade;IDUG;CodUG;"
       "Processo;Objeto;Tipo de Aquisição;Critério de Julgamento;Data Início Vigência;Data Fim Vigência;ID Forn;"
       "Fornecedor;CPF/CNPJ;Valor Total Contrato/Valor Estimado para Contratação (R$);Valor Total Empenhado (R$);"
       "Valor Total Liquidado (R$); Valor Total Pago (R$);Data Public DEORJ;regimejuridico;URL PNCP;DATA_ASSINATURA;"
       "EMERGENCIAL;data_extracao")
L1 = ("6;5128;;2011000006;Cancelado;12/05/2011;PMERJ - POLÍCIA MILITAR;67;261100;E-09/000120/2508/2011;"
      "AQUISIÇÃO DE VIDEOLAPAROSCÓPIO.;Solicitação de Compra;Menor Preço;02/05/2011;01/05/2012;1864;CONFIANCE S/A;"
      "05.209.279/0001-31;500000;;;;;Lei 8.666/1993;;;N;29/11/2026")
L2 = ("99;1;2;2017000123;Encerrado;03/02/2017;FSERJ - FUNDAÇÃO SAÚDE;5;296100;SEI-080007/011007/2016;LIMPEZA;"
      "Pregão Eletrônico;Menor Preço;;;7;MAIS CLEAN LTDA;12.345.678/0001-90;271244.7792;1.000,50;;;10/02/2017;"
      "Lei 8.666/1993;;03/02/2017;S;29/11/2026")


def _csv(tmp_path, linhas):
    p = tmp_path / "CONTRATOS.CSV"
    p.write_bytes(("\r\n".join([CAB, *linhas]) + "\r\n").encode("latin1"))
    return p


def test_linha_vira_registro_normalizado():
    r = next(S.ler(_csv_texto([L2])))
    assert r["codigo"] == "99" and r["contratacao"] == "2017000123"
    assert r["data_contratacao"] == "2017-02-03" and r["ano_contratacao"] == 2017
    assert r["vig_inicio"] is None and r["vig_fim"] is None          # vazio na fonte = desconhecido, nunca data
    assert r["valor_contrato"] == 271244.7792 and r["valor_empenhado"] == 1000.50
    assert r["valor_liquidado"] is None                              # vazio ≠ zero
    assert r["cnpj"] == "12345678000190" and r["sei_norm"] == "080007011007" + "2016"
    assert r["emergencial"] == 1 and r["regime"] == "Lei 8.666/1993" and r["cod_ug"] == "296100"


def _csv_texto(linhas):
    import io
    return io.StringIO("\r\n".join([CAB, *linhas]) + "\r\n")


def test_ingerir_e_idempotente(tmp_path):
    db = tmp_path / "c.db"
    assert S.ingerir(_csv(tmp_path, [L1, L2]), db=db) == 2
    assert S.ingerir(_csv(tmp_path, [L1, L2]), db=db) == 2           # mesma chave: substitui, não duplica
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM contratos_siga").fetchone()[0] == 2
    assert con.execute("SELECT min(ano_contratacao) FROM contratos_siga").fetchone()[0] == 2011


def test_conferencia_contra_tcerj(tmp_path):
    db = tmp_path / "c.db"
    S.ingerir(_csv(tmp_path, [L1, L2]), db=db)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE contratos_tcerj (num_contratacao TEXT, processo TEXT, valor_contrato REAL)")
    con.executemany("INSERT INTO contratos_tcerj VALUES (?,?,?)",
                    [("2017000123", "SEI-080007/011007/2016", 271244.7792),      # igual
                     ("2011000006", "E-09/000120/2508/2011", 1.0),                # valor diverge
                     ("2099000001", "X", 5.0)])                                    # não está no SIGA
    con.commit()
    r = S.conferir_tcerj(db=db)
    assert r == {"tcerj": 3, "iguais": 1, "diferentes": 1, "ausentes_no_siga": 1}
