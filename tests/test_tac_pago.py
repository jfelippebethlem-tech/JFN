"""23/12/2026 — do TAC publicado à OB: só conta o que bate; republicação conta uma vez; processo misto fica de fora."""
import sqlite3

from compliance_agent import quadro_ilicito as Q
from compliance_agent import tac_pago as T


def _fonte(monkeypatch):
    from compliance_agent.dominio import pagamento
    monkeypatch.setattr(pagamento, "ob_paga_sql", lambda con: "status = 'paga'")
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE ob_orcamentaria_siafe(processo, credor, nome_credor, valor, status, numero_ob, data_emissao, tipo_regularizacao)")
    f.execute("CREATE TABLE doerj_tac(processo, valor, data_doe, fornecedor)")
    p = "SEI-080002/00000{}/2026".format
    f.executemany("INSERT INTO doerj_tac VALUES (?,?,?,'ALFA')", [
        (p(1), 100.0, "2026-01-10"), (p(1), 100.0, "2026-02-10"), (p(2), 100.0, "2026-03-10"), (p(3), 100.0, "2026-04-10"),
        (p(4), 100.0, "2026-05-10"), (p(5), None, "2026-05-10"), (None, 100.0, "2026-05-10")])
    f.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,'OB','10/01/2026','')", [
        (p(1), "11111111000111", "ALFA", 95.0, "paga"), (p(2), "11111111000111", "ALFA", 90.0, "paga"),
        (p(3), "11111111000111", "ALFA", 900.0, "paga"), (p(4), "11111111000111", "ALFA", 95.0, "anulada"), (p(5), "11111111000111", "ALFA", 5.0, "paga")])
    return f


def test_so_conta_o_que_bate_e_republicacao_uma_vez(monkeypatch):
    r = T.por_empresa(_fonte(monkeypatch))
    assert (r["batem"], r["nao_batem"]) == (2, 1)
    assert r["empresas"] == {"11111111": {"nome": "ALFA", "tacs": 2, "pago": 185.0, "meses": 2, "de": "2026-01-10", "ate": "2026-03-10",
                                          "serie": [("2026-01-10", 95.0), ("2026-03-10", 90.0)]}}


def test_historico_de_tac_vira_sinal_so_no_servico_sem_contrato():
    a = {"processo": "P", "pago": 10.0, "grau": 2, "descricao": "Serviço prestado sem contrato.", "forca_prova": "direta", "fundamento": "L",
         "consequencia": "multa", "estado": "VERIFICADO", "doc_id": "sei:1", "pagina": 1}
    cred = {"P": {"cnpj": "11111111000111", "nome": "ALFA", "pago": 10.0}}
    tac = {"11111111": {"tacs": 40, "pago": 5000.0, "meses": 12}}
    (x,) = Q.montar([{**a, "ponto": "O4"}], cred, {}, None, tac)["itens"]
    dolo = next(e for h in x["hipoteses"] for e in h["elementos"] if e["elemento"] == "dolo")
    assert dolo["estado"] == "SINAL" and "40 indenizações" in dolo["texto"] and "5.000,00" in dolo["texto"] and not x["sabia"]
    (y,) = Q.montar([{**a, "ponto": "O5"}], cred, {}, None, tac)["itens"]
    assert y["tac"] is None and all(e["estado"] == "FALTA" for h in y["hipoteses"] for e in h["elementos"] if e["elemento"] == "dolo")


def test_agente_publico_so_com_cpf_conferido_e_nunca_como_prova():
    f = sqlite3.connect(":memory:")
    assert T.sinais(f) == {}
    f.execute("CREATE TABLE doerj_tac_sinal(cnpj, sinal, detalhe)")
    f.executemany("INSERT INTO doerj_tac_sinal VALUES (?,?,?)", [
        ("11111111000111", "agente_publico_no_qsa", "ANA — DIRETOR em FUNDACAO [folha, CPF conferido]; BIA — MÉDICO em SES [folha, só nome]"),
        ("22222222000122", "agente_publico_no_qsa", "CAIO — MÉDICO em SES [folha, só nome]"), ("11111111000111", "sem_sinal", "x"), ("", "socio_comum", "y")])
    f.execute("CREATE TABLE socios_receita(cnpj_basico, nome_norm, data_entrada)")
    f.executemany("INSERT INTO socios_receita VALUES ('11111111', ?, ?)", [("ANA", "20260201"), ("BIA", "20200101"), ("DUDA", "20200101")])
    s = T.sinais(f)
    assert s == {"11111111": {"agente_publico_no_qsa": "ANA — DIRETOR em FUNDACAO, sócio desde 01/02/2026 (1 de 3 sócios)",
                              "agente_desde": "2026-02-01", "socios": 3}}
    a = {"processo": "P", "pago": 10.0, "grau": 2, "descricao": "Serviço prestado sem contrato.", "forca_prova": "direta", "fundamento": "L",
         "consequencia": "multa", "estado": "VERIFICADO", "doc_id": "sei:1", "pagina": 1, "ponto": "O4"}
    (x,) = Q.montar([a], {"P": {"cnpj": "11111111000111", "nome": "ALFA", "pago": 10.0}}, {}, None, None, s)["itens"]
    b = next(e for h in x["hipoteses"] if h["regime"] == "improbidade_principios" for e in h["elementos"] if e["elemento"] == "beneficiario")
    assert b["estado"] == "SINAL" and "ANA" in b["texto"] and "BIA" not in b["texto"]
    emp = {k: {"nome": k, "tacs": 5, "pago": p, "meses": 5, "de": "", "ate": "",
               "serie": [("2026-01-10", 0.4), ("2026-03-10", 0.6)]} for k, p in [("11111111", 1.0)] + [(f"{i:08d}", 100.0 + i) for i in range(40)]}
    t = Q._tacs(emp, s, T.SINAIS)
    assert len(t) == Q.TOP_TAC + 1 and t[-1]["agente"].startswith("ANA") and t[-1]["pago_com_agente"] == 0.6
    assert "serie" not in t[0] and t[0]["pago_com_agente"] is None


def test_ob_antiga_sem_processo_liga_por_empresa_valor_e_data(monkeypatch):
    f = _fonte(monkeypatch)
    f.executemany("INSERT INTO doerj_tac VALUES (?,?,?,?)", [
        ("SEI-260005/001350/2023", 1000.0, "2023-12-20", "Beta Gama Tecnologia Eireli"), (None, 1000.0, "2023-12-28", "BETA GAMA TECNOLOGIA"),
        (None, 500.0, "2023-06-01", "Beta Gama"), (None, 700.0, "2023-06-01", "Beta Gama"), (None, 300.0, "2023-06-01", "Beta Gama"),
        (None, 200.0, "2023-06-01", "Outra Firma")])
    def ob(n, v, dt, reg=""):
        return "", "22222222000122", "BETA GAMA TECNOLOGIA LTDA", v, "paga", n, dt, reg

    f.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?)", [
        ob("OB1", 952.0, "22/12/2023"),                                                   # 4,8% retido; o TAC republicado não soma de novo
        ob("OB2", 500.0, "10/06/2023"), ob("OB3", 500.0, "20/06/2023"),                    # duas possíveis: não liga
        ob("OB4", 700.0, "10/06/2024"), ob("OB5", 300.0, "10/06/2023", "Regularizações contábeis diversas"), ob("OB6", 200.0, "10/06/2023")])
    r = T.por_empresa(f)
    assert r["por_valor"] == 1 and r["batem"] == 2
    assert r["empresas"]["22222222"]["pago"] == 952.0 and r["empresas"]["22222222"]["serie"] == [("2023-12-20", 952.0)]
