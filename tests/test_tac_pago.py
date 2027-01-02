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


def test_cadeia_e_mes_apos_mes_na_mesma_unidade():
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE doerj_tac(processo, valor, objeto)")
    pagos = {}

    def tac(i, mes, unidade, cnpj="11111111000111"):
        p = f"SEI-080002/{i:06d}/2026"
        f.execute("INSERT INTO doerj_tac VALUES (?, 10, ?)", (p, f"indenização de apoio, para {unidade}, no período de 01/{mes}/2026 à 28/{mes}/2026, conforme"))
        pagos[p.removeprefix("SEI-")] = {"cnpj": cnpj, "nome": "ALFA", "pago": 10.0}
    longo, curto = "o Serviço de Atendimento Móvel de Urgência - SAMU", "o SAMU"
    for i, m in enumerate(("01", "02", "03", "04", "05", "06"), 1):
        tac(i, m, longo if i % 2 else curto)
    tac(7, "08", curto)                                               # julho sem TAC pago: não entra no trecho
    for i, m in enumerate(("01", "02", "03", "05", "06", "07"), 20):
        tac(i, m, "a UPA Penha", "22222222000122")                    # quebrada em abril: dois trechos de 3
    (x,) = T.cadeias(f, pagos)
    assert (x["meses"], x["de"], x["ate"], x["tacs"], x["pago"]) == (6, "01/2026", "06/2026", 6, 60.0)
    assert x["unidade"] == "SERVICO DE ATENDIMENTO MOVEL DE URGENCIA" and "080002/000007/2026" not in x["processos"]
    assert T._unidade("UPA 24H - PENHA") == ("UPA 24H - PENHA", None)
    varias = "HOSPITAL ESTADUAL RICARDO CRUZ - HERCRUZ E HOSPITAL ESTADUAL GETULIO VARGAS - HEGV"
    assert T._unidade(varias) == (varias, None)
    assert T._periodo("PERIODO DE 01/13/2026 A 30/13/2026") is None and T._periodo("PERIODO DE 01/01/2026 A 31/01/2025") is None
    a = {"processo": "080002/000003/2026", "pago": 10.0, "grau": 2, "descricao": "Serviço prestado sem contrato.", "forca_prova": "direta",
         "fundamento": "L", "consequencia": "multa", "estado": "VERIFICADO", "doc_id": "sei:1", "pagina": 1, "ponto": "O4"}
    emp = {"11111111": {"tacs": 6, "pago": 60.0, "meses": 6}}
    r = Q.montar([a], {a["processo"]: pagos[a["processo"]]}, {}, None, emp, None, [x])
    dolo = next(e for h in r["itens"][0]["hipoteses"] for e in h["elementos"] if e["elemento"] == "dolo")
    assert "6 meses seguidos (01/2026 a 06/2026)" in dolo["texto"] and r["itens"][0]["cadeia"]["meses"] == 6
    t = Q.filtrar({"itens": r["itens"], "padroes": [], "cadeias": [x]}, processo="080002/000009/2026")
    assert t["cadeias"] == []


def test_retencao_de_quem_cede_mao_de_obra_conta_como_pago(monkeypatch):
    """29/12/2026: INSS 11% + ISS 5% + IR 4,8% deixam 79,2% do termo; o piso de 85% apagava a Agile inteira (R$ 128,9 milhões)."""
    f = _fonte(monkeypatch)
    f.execute("UPDATE ob_orcamentaria_siafe SET valor = 79.2 WHERE valor = 90.0")
    assert T.por_empresa(f)["batem"] == 2
    f.execute("UPDATE ob_orcamentaria_siafe SET valor = 70.0 WHERE valor = 79.2")
    assert T.por_empresa(f)["batem"] == 1


def _m(mes, ano):
    return ano * 12 + mes - 1


def test_periodo_do_termo_que_a_ordem_pagou():
    """02/01/2027, SEI-100005/001761/2026: dois termos no processo; a OB de 07/04/2026, competência 02/2026, é do 002/2026 (janeiro e
    fevereiro), e o leitor dizia maio e junho, do 005/2026."""
    from datetime import date
    t5, t2 = (53027.80, (_m(5, 2026), _m(6, 2026)), "2026-08-14"), (97872.47, (_m(1, 2026), _m(2, 2026)), "2026-04-01")
    ob = (82408.62, _m(2, 2026), date(2026, 4, 7))
    assert T.periodo_pago([t5, t2], [ob]) == (_m(1, 2026), _m(2, 2026))
    assert T.periodo_pago([t5, t2], [(82408.62, None, date(2026, 4, 7))]) == (_m(1, 2026), _m(2, 2026))      # sem competência: valor e data
    assert T.periodo_pago([t5, t2], [(10.0, None, date(2026, 9, 7))]) is None                                # nada diz qual dos dois foi
    assert T.periodo_pago([t5], [(10.0, None, None)]) == t5[1]                                               # termo único não se escolhe
    assert T.periodo_pago([], [ob]) is None


def test_periodo_de_dois_termos_pagos():
    from datetime import date
    a, b, c = ((100.0, (_m(x, 2026), _m(x, 2026)), "2026-05-01") for x in (1, 2, 4))
    def ob(v, mes):
        return (v, _m(mes, 2026), date(2026, 5, 20))
    assert T.periodo_pago([a, b, c], [ob(90.0, 1), ob(90.0, 2)]) == (_m(1, 2026), _m(2, 2026))               # meses seguidos: vale o conjunto
    assert T.periodo_pago([a, b, c], [ob(85.0, 1), ob(95.0, 4)]) == (_m(4, 2026), _m(4, 2026))               # com buraco: o maior pagamento


def test_periodo_posterior_a_publicacao_e_impossivel():
    """SEI-310003/000023/2025: publicado em 12/03/2025 para «01 a 31 de dezembro de 2025»; a OB diz competência 12/2024."""
    from datetime import date
    t = (191681.33, (_m(12, 2025), _m(12, 2025)), "2025-03-12")
    assert T.periodo_pago([t], [(185650.99, _m(12, 2024), date(2025, 4, 3))]) == (_m(12, 2024), _m(12, 2024))
    assert T.periodo_pago([t], [(185650.99, _m(1, 2025), date(2025, 4, 3))]) is None                         # só se troca o ano com a OB confirmando
    longo = (14500.0, (_m(7, 2024), _m(7, 2025)), "2024-09-17")                                              # SEI-080002/017842/2024: só o fim está errado
    assert T.periodo_pago([longo], [(13804.0, _m(7, 2024), date(2024, 9, 27))]) is None
    assert T.periodo_pago([(1.0, (_m(3, 2025), _m(3, 2025)), "2025-03-12")], []) == (_m(3, 2025), _m(3, 2025))   # mês da publicação vale
