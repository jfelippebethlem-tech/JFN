"""OB devolvida pelo banco ('Erro no Pagamento') não é pagamento em NENHUM detector de cruzamentos_intel.
18/11/2026: 21.044 OB (R$ 5,57 bi, 2021–2026) seguem 'Contabilizado' com status_envio='Erro no Pagamento';
em amostra de 400, 72% têm outra OB Contabilizada do mesmo credor/UG/valor (reemissão) — somar as duas é contar
o pagamento duas vezes; nas demais o dinheiro não chegou ao credor."""
import sqlite3

from compliance_agent import cruzamentos_intel as CI


def test_regra_com_e_sem_coluna_status_envio():
    com = sqlite3.connect(":memory:")
    com.execute("CREATE TABLE ob_orcamentaria_siafe (status TEXT, status_envio TEXT, valor REAL)")
    com.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?)",
                    [("Contabilizado", None, 10.0), ("Contabilizado", "Erro no Pagamento", 99.0),
                     ("Contabilizado", "Enviado", 5.0), ("Cancelado", None, 7.0)])
    assert com.execute(f"SELECT SUM(valor) FROM ob_orcamentaria_siafe WHERE {CI._ob_paga(com)}").fetchone()[0] == 15.0
    sem = sqlite3.connect(":memory:")
    sem.execute("CREATE TABLE ob_orcamentaria_siafe (status TEXT, valor REAL)")
    sem.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?)", [("Contabilizado", 10.0), ("Cancelado", 7.0)])
    assert sem.execute(f"SELECT SUM(valor) FROM ob_orcamentaria_siafe WHERE {CI._ob_paga(sem)}").fetchone()[0] == 10.0


def test_nenhum_detector_usa_a_regra_antiga_direto():
    import inspect
    fonte = inspect.getsource(CI)
    # 2 = a própria _ob_paga + _pagou_apos_baixa, que separa a devolvida por conta própria (conta à parte)
    assert fonte.count("{_OB_PAGA}") == 2, "use _ob_paga(con): a constante não exclui a OB devolvida"


def test_regra_com_alias_de_tabela():
    com = sqlite3.connect(":memory:")
    com.execute("CREATE TABLE ob_orcamentaria_siafe (status TEXT, status_envio TEXT, valor REAL)")
    com.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?)",
                    [("Contabilizado", None, 10.0), ("Contabilizado", "Erro no Pagamento", 99.0)])
    assert CI._ob_paga(com, "o") == ("o.status='Contabilizado' AND COALESCE(o.status_envio,'')<>'Erro no Pagamento'")
    assert com.execute(f"SELECT SUM(o.valor) FROM ob_orcamentaria_siafe o WHERE {CI._ob_paga(com, 'o')}").fetchone()[0] == 10.0


def test_ob_sem_numero_nao_e_paga():
    """18/11/2026: 58 linhas sem numero_ob (uma coleta de 09/08/2026) duplicavam a OB numerada de mesmo PD/valor."""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, status TEXT, status_envio TEXT, valor REAL)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?)",
                    [("2026OB29974", "Contabilizado", "Enviado ao Banco", 10.0), ("", "Contabilizado", "", 10.0),
                     (None, "Contabilizado", None, 10.0)])
    assert con.execute(f"SELECT SUM(valor) FROM ob_orcamentaria_siafe WHERE {CI._ob_paga(con)}").fetchone()[0] == 10.0
    assert con.execute(f"SELECT SUM(o.valor) FROM ob_orcamentaria_siafe o WHERE {CI._ob_paga(con, 'o')}").fetchone()[0] == 10.0


def test_pagamento_complementar_nao_e_paga():
    """19/11/2026: 6.905 OB 'Pagamento Complementar' (R$ 294,32 mi), todas 'Enviado Manualmente' — nunca vão ao
    banco: o dinheiro sai na OB principal, que paga o código de barras inteiro e lista as complementares no espelho.
    Prova: FES × Águas de Juturnaíba, 2026OB08840 = R$ 218.665,32 = NL03911 líquida 181.489,48 + complementar
    37.175,84 (lançada 2× como 08790 e 08834); ISS Itaboraí, espelho da 2025OB01938 lista a complementar 01934."""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, status TEXT, status_envio TEXT, "
                "tipo_regularizacao TEXT, valor REAL)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?)",
                    [("2026OB08840", "Contabilizado", "Processado e Pago", "", 218665.32),
                     ("2026OB08834", "Contabilizado", "Enviado Manualmente", "Pagamento Complementar", 37175.84),
                     ("2026OB08790", "Contabilizado", "Enviado Manualmente", "Pagamento Complementar", 37175.84),
                     ("2026OB03764", "Contabilizado", "Enviado Manualmente", "OB já encaminhada ao banco", 11437.7)])
    for a, pre in (("", ""), ("o", "o.")):
        tot = con.execute(f"SELECT SUM({pre}valor) FROM ob_orcamentaria_siafe {a} WHERE {CI._ob_paga(con, a)}").fetchone()[0]
        assert round(tot, 2) == 230103.02


def test_enviado_ao_banco_reemitida_nao_e_paga():
    """19/11/2026: 'Enviado ao Banco' com reemissão paga (mesmo credor/UG/valor/processo, ≤10 dias) conta 1×; parcela
    mensal igual (outro processo ou >10 dias) e a 'Enviado ao Banco' sem reemissão seguem pagas."""
    from compliance_agent import ob_reemitida as RE
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, credor TEXT, valor REAL, "
                "processo TEXT, data_emissao TEXT, status TEXT, status_envio TEXT, competencia TEXT)")
    linhas = [("2021OB01446", "070100", "X", 100.0, "P1", "29/12/2021", "Contabilizado", "Enviado ao Banco", "12/2021"),
              ("2021OB01486", "070100", "X", 100.0, "P1", "30/12/2021", "Contabilizado", "Processado e Pago", "12/2021"),
              ("2021OB00001", "070100", "X", 50.0, "P2", "01/02/2021", "Contabilizado", "Enviado ao Banco", "02/2021"),
              ("2021OB00002", "070100", "X", 50.0, "P2", "01/03/2021", "Contabilizado", "Processado e Pago", "03/2021"),
              ("2021OB00003", "070100", "Y", 7.0, "P3", "01/03/2021", "Contabilizado", "Enviado ao Banco", "03/2021")]
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?)", linhas)
    soma = lambda: con.execute(f"SELECT SUM(valor) FROM ob_orcamentaria_siafe WHERE {CI._ob_paga(con)}").fetchone()[0]
    assert soma() == 307.0                                               # sem a tabela: regra antiga
    assert RE.calcular(con) == [("2021OB01446", "070100", 100.0)]
    con.execute("CREATE TABLE ob_reemitida (ob TEXT, ug TEXT, valor REAL, PRIMARY KEY (ob, ug)) WITHOUT ROWID")
    con.executemany("INSERT INTO ob_reemitida VALUES (?,?,?)", RE.calcular(con))
    assert soma() == 207.0
    assert con.execute(f"SELECT SUM(o.valor) FROM ob_orcamentaria_siafe o WHERE {CI._ob_paga(con, 'o')}").fetchone()[0] == 207.0


def test_aguardando_envio_de_2026_nao_e_paga_e_a_antiga_continua():
    """Decisão do dono, 25/12/2026: sem o banco receber não é pago. De 2016 a 2025 o status ficou congelado (folha da ALERJ)."""
    com = sqlite3.connect(":memory:")
    com.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, status TEXT, status_envio TEXT, valor REAL)")
    obs = [("2026OB00001", "Aguardando Envio", 100.0), ("2022OB00495", "Aguardando Envio", 10.0),
           ("2026OB00002", "Processado e Pago", 1.0), ("2026OB00003", None, 2.0)]
    com.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,'Contabilizado',?,?)", obs)
    for al in ("", "o"):
        q = f"SELECT SUM(valor) FROM ob_orcamentaria_siafe {al} WHERE {CI._ob_paga(com, al)}"
        assert com.execute(q).fetchone()[0] == 13.0
    assert [n for n, e, _ in obs if CI.ob_nao_saiu(n, e)] == ["2026OB00001"]


def _con_reemissao(linhas):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, credor TEXT, valor REAL, "
                "processo TEXT, data_emissao TEXT, status TEXT, status_envio TEXT, competencia TEXT, gd TEXT, "
                "tipo_regularizacao TEXT, nl TEXT, ug_liquidante TEXT, exercicio INTEGER)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,'Contabilizado',?,?,?,?,?,?,?)",
                    [(*(*x, "")[:11], x[1], int(x[0][:4])) for x in linhas])
    return con


def test_reemissao_sem_processo_na_base_ainda_e_reconhecida():
    """26/12/2026: `processo` está vazio em toda OB de 2016 a 2023; exigir processo igual calou a regra (de 123 para 51
    OB) e a 2021OB01446, R$ 17.461.575,28, voltou a somar com a 01486, paga por ofício no dia seguinte."""
    from compliance_agent import ob_reemitida as RE
    con = _con_reemissao([
        ("2021OB01446", "070100", "X", 100.0, "", "29/12/2021", "Enviado ao Banco", "01/12/2021", "", ""),
        ("2021OB01486", "070100", "X", 100.0, "", "30/12/2021", "Enviado Manualmente", "01/12/2021", "", "Paga por ofício"),
        # mesma data, regularizada: TJ, 2023OB01341 × 01350
        ("2023OB01341", "370200", "TJ", 34.0, None, "06/10/2023", "Enviado ao Banco", "01/10/2023", "", ""),
        ("2023OB01350", "370200", "TJ", 34.0, None, "06/10/2023", "Enviado Manualmente", "01/10/2023", "", "Paga por ofício"),
        # parcela: competência diferente, sem processo → as duas são pagamento
        ("2023OB16694", "261100", "CLARO", 30.0, "", "22/12/2023", "Enviado ao Banco", "01/10/2023", "", ""),
        ("2023OB17419", "261100", "CLARO", 30.0, "", "28/12/2023", "Processado e Pago", "01/11/2023", "", ""),
        # três iguais na mesma competência: não dá para saber de qual despesa é cada uma → todas contam
        ("2021OB00010", "296100", "OS", 9.0, "", "09/02/2021", "Enviado ao Banco", "01/02/2021", "", ""),
        ("2021OB00011", "296100", "OS", 9.0, "", "09/02/2021", "Enviado ao Banco", "01/02/2021", "", ""),
        ("2021OB00020", "296100", "OS", 9.0, "", "11/02/2021", "Processado e Pago", "01/02/2021", "", "")])
    assert {o for o, _, _ in RE.calcular(con)} == {"2021OB01446", "2023OB01341"}


def test_sem_guia_so_derruba_a_mesma_despesa():
    """26/12/2026, casos da base: sem guia de devolução, 25 de 34 OB «reemitidas» eram outra despesa."""
    from compliance_agent import ob_reemitida as RE
    banco, pago = "Enviado ao Banco", "Processado e Pago"
    p13, inss, alag = "SEI-140001/010985/2026", "SEI-490002/000006/2026", "SEI-180005/000013/2026"
    con = _con_reemissao([
        # POSITIVOS: mesmo processo, competência e NL (Maricá e INSS); pessoa física sem processo, dia seguinte
        ("2026OB01983", "090100", "29131075000193", 13794.24, p13, "22/09/2026", banco, "08/2026", "", "", "2026NL01747"),
        ("2026OB02071", "090100", "29131075000193", 13794.24, p13, "01/10/2026", pago, "08/2026", "", "", "2026NL01747"),
        ("2026OB02077", "197100", "29979036021903", 92827.84, inss, "15/12/2026", banco, "12/2026", "", "", "2026NL01272"),
        ("2026OB02180", "197100", "29979036021903", 92827.84, inss, "23/12/2026", pago, "12/2026", "", "", "2026NL01272"),
        ("2023OB00706", "053100", "PF", 1354.05, "", "26/07/2023", banco, "01/04/2023", "", ""),
        ("2023OB00714", "053100", "PF", 1354.05, "", "27/07/2023", pago, "01/04/2023", "", ""),
        ("2023OB00749", "053100", "PF", 1354.05, "", "28/07/2023", pago, "01/05/2023", "", ""),
        # NEGATIVOS: ALAG e Dady Ilha, dois meses do mesmo contrato
        ("2026OB01302", "154300", "41710060000185", 7941.15, alag, "08/12/2026", banco, "11/2026", "", "", "2026NL00637"),
        ("2026OB01380", "154300", "41710060000185", 7941.15, alag, "17/12/2026", pago, "12/2026", "", "", "2026NL00660"),
        ("2026OB01156", "227100", "08540992000151", 3103.58, "P", "08/12/2026", banco, "11/2026", "", "", "2026NL00817"),
        ("2026OB01205", "227100", "08540992000151", 3103.58, "P", "15/12/2026", pago, "12/2026", "", "", "2026NL00871"),
        # mesma competência, liquidações diferentes: duas notas de mesmo valor
        ("2026OB00001", "227100", "08540992000151", 10.0, "P", "08/12/2026", banco, "11/2026", "", "", "2026NL00001"),
        ("2026OB00002", "227100", "08540992000151", 10.0, "P", "09/12/2026", pago, "11/2026", "", "", "2026NL00002"),
        # credor genérico (CG): prêmio cultural e categoria de edital, vários beneficiários
        ("2021OB00584", "090100", "CG0006043", 5000.0, "", "13/05/2021", banco, "01/04/2021", "", ""),
        ("2021OB00596", "090100", "CG0006043", 5000.0, "", "17/05/2021", pago, "01/04/2021", "", ""),
        ("2026OB00788", "156100", "CG3802977", 100000.0, "Q", "29/09/2026", banco, "09/2026", "", "", "2026NL00556"),
        ("2026OB00808", "156100", "CG3802977", 100000.0, "Q", "30/09/2026", pago, "09/2026", "", "", "2026NL00556"),
        # Viva Rio: quatro UPAs, quatro contratos de gestão, o mesmo repasse mensal
        ("2021OB00871", "296100", "00343941000128", 959720.24, "", "08/02/2021", pago, "01/02/2021", "", ""),
        ("2021OB00896", "296100", "00343941000128", 959720.24, "", "09/02/2021", banco, "01/02/2021", "", ""),
        ("2021OB00899", "296100", "00343941000128", 959720.24, "", "09/02/2021", pago, "01/02/2021", "", ""),
        ("2021OB00942", "296100", "00343941000128", 959720.24, "", "11/02/2021", pago, "01/02/2021", "", "")])
    assert {o for o, _, _ in RE.calcular(con)} == {"2026OB01983", "2026OB02077", "2023OB00706"}


def test_enviada_ao_banco_que_voltou_por_inteiro_nao_e_paga(tmp_path):
    """UERJ 2026OB02746: guia do valor cheio e nenhuma 2ª OB. Guia parcial, anulada ou fora da base: conta, declarada."""
    import sqlite3

    from compliance_agent import ob_reemitida as RE
    db = tmp_path / "compliance.db"
    fonte = _con_reemissao([
        ("2026OB02746", "404310", "CG0003352", 936.0, "P", "31/03/2026", "Enviado ao Banco", "03/2026", "2026GD00116", ""),
        ("2026OB00002", "404310", "1", 100.0, "P", "31/03/2026", "Enviado ao Banco", "03/2026", "2026GD00002", ""),
        ("2026OB00003", "404310", "1", 200.0, "P", "31/03/2026", "Enviado ao Banco", "03/2026", "2026GD00003", ""),
        ("2026OB12678", "296100", "1", 300.0, "P", "01/09/2026", "Enviado ao Banco", "09/2026", "2026GD00480", "")])
    fonte.execute("CREATE TABLE gd_siafe (ob TEXT, ug_emitente TEXT, status TEXT, valor REAL)")
    fonte.executemany("INSERT INTO gd_siafe VALUES (?,?,?,?)", [
        ("2026OB02746", "404310", "Contabilizado", 936.0), ("2026OB00002", "404310", "Contabilizado", 40.0),
        ("2026OB00003", "404310", "Anulado", 200.0)])
    fonte.commit()
    with sqlite3.connect(db) as dest:
        fonte.backup(dest)
    r = RE.gravar(db)
    assert (r["n"], r["valor"], r["guia_sem_valor_n"], r["guia_sem_valor"]) == (1, 936.0, 3, 600.0)
    assert sqlite3.connect(db).execute("SELECT ob FROM ob_reemitida").fetchall() == [("2026OB02746",)]


def test_mesma_nl_nao_basta_para_ser_reemissao():
    """26/12/2026: 2024NL01631 (R$ 51.336,00) foi paga em duas OB legítimas de R$ 25.668,00, competências 08 e 12/2023."""
    from compliance_agent import ob_reemitida as RE
    con = _con_reemissao([
        ("2024OB04617", "296100", "1", 25668.0, "P", "25/03/2024", "Enviado ao Banco", "12/2023", "", "", "2024NL01631"),
        ("2024OB04616", "296100", "1", 25668.0, "P", "26/03/2024", "Processado e Pago", "08/2023", "", "", "2024NL01631")])
    assert RE.calcular(con) == []


def test_nl_paga_duas_vezes_lista_sem_tirar_da_conta():
    """MAIS MOBI (2026NL09913, R$ 7.789,30, duas OB em 32 dias) é listada; parcela, NL mensal e guia, não. Nada sai do pago."""
    from compliance_agent import ob_reemitida as RE
    banco, pago = "Enviado ao Banco", "Processado e Pago"
    con = _con_reemissao([
        ("2026OB16428", "296100", "57929012000112", 7789.3, "P", "03/11/2026", banco, "10/2026", "", "", "2026NL09913"),
        ("2026OB18670", "296100", "57929012000112", 7789.3, "P", "04/12/2026", pago, "10/2026", "", "", "2026NL09913"),
        # A CONFERIR: a NL não foi coletada (Prudenciatti e edital da Cultura)
        ("2026OB01628", "297100", "1", 26752.88, "P", "30/09/2026", banco, "08/2026", "", "", "2026NL00973"),
        ("2026OB01846", "297100", "1", 26752.88, "P", "08/10/2026", pago, "09/2026", "", "", "2026NL00973"),
        ("2026OB00788", "156100", "CG3802977", 100000.0, "P", "29/09/2026", banco, "09/2026", "", "", "2026NL00556"),
        ("2026OB00808", "156100", "CG3802977", 100000.0, "P", "30/09/2026", pago, "09/2026", "", "", "2026NL00556"),
        # NEGATIVOS: a NL comporta as duas parcelas; NL mensal, com muitas OB; a 1ª voltou com guia
        ("2025OB06453", "296100", "2", 400000.0, "P", "24/04/2025", pago, "03/2025", "", "", "2025NL02307"),
        ("2025OB06796", "296100", "2", 400000.0, "P", "29/04/2025", pago, "04/2025", "", "", "2025NL02307"),
        ("2025OB01036", "261100", "CG0004700", 4950.0, "P", "14/02/2025", pago, "01/2025", "", "", "2025NL00361"),
        ("2025OB01782", "261100", "CG0004700", 4792.5, "P", "18/03/2025", pago, "02/2025", "", "", "2025NL00361"),
        ("2025OB07776", "261100", "CG0004700", 4792.5, "P", "12/08/2025", pago, "07/2025", "", "", "2025NL00361"),
        ("2026OB00010", "296100", "3", 50.0, "P", "01/03/2026", banco, "02/2026", "2026GD00001", "", "2026NL00010"),
        ("2026OB00020", "296100", "3", 50.0, "P", "05/03/2026", pago, "02/2026", "", "", "2026NL00010")])
    con.execute("CREATE TABLE nl_siafe (numero TEXT, ug_emitente TEXT, status TEXT, valor REAL)")
    con.executemany("INSERT INTO nl_siafe VALUES (?,?,'Contabilizado',?)", [
        ("2026NL09913", "296100", 7789.3), ("2025NL02307", "296100", 800000.0), ("2025NL00361", "261100", 4950.0),
        ("2026NL00010", "296100", 50.0)])
    r = {x["nl"]: x["situacao"] for x in RE.nl_paga_duas_vezes(con)}
    assert r == {"2026NL09913": "nl_paga_duas_vezes", "2026NL00973": "a_conferir", "2026NL00556": "a_conferir"}
    assert not {o for o, _, _ in RE.calcular(con)} & {"2026OB16428", "2026OB01628", "2026OB00788"}


def test_devolvida_e_refeita_no_mesmo_dia_so_com_guia_e_mesma_nl():
    from compliance_agent import ob_reemitida as RE
    banco, pago, dia = "Enviado ao Banco", "Processado e Pago", "25/03/2024"
    con = _con_reemissao([
        # POSITIVOS: Mapfre e Emsimem, guia na 1ª, mesma NL e competência
        ("2024OB13345", "166100", "61074175000138", 11697335.99, "M", "01/11/2024", banco, "10/2024", "2024GD00308", "", "2024NL04405"),
        ("2024OB13362", "166100", "61074175000138", 11697335.99, "M", "01/11/2024", pago, "10/2024", "", "", "2024NL04405"),
        ("2024OB03422", "137200", "05805527000107", 870000.0, "E", "27/12/2024", banco, "12/2024", "2024GD00316", "", "2024NL01059"),
        ("2024OB03447", "137200", "05805527000107", 870000.0, "E", "27/12/2024", pago, "12/2024", "", "", "2024NL01059"),
        # POSITIVO: a 2ª corrigiu a competência
        ("2025OB00329", "210700", "V", 59729.35, "V", "30/01/2025", banco, "01/2025", "2025GD00005", "", "2025NL00170"),
        ("2025OB00361", "210700", "V", 59729.35, "V", "30/01/2025", pago, "02/2024", "", "", "2025NL00170"),
        # NEGATIVOS: três meses do repasse de saúde no mesmo dia, sem guia
        ("2024OB04460", "296100", "S", 400000.0, "S", dia, pago, "09/2023", "", "", "2024NL01530"),
        ("2024OB04463", "296100", "S", 400000.0, "S", dia, banco, "10/2023", "", "", "2024NL01530"),
        ("2024OB04465", "296100", "S", 400000.0, "S", dia, pago, "11/2023", "", "", "2024NL01530"),
        # duas parcelas iguais no mesmo dia, mesma NL e mês, sem guia
        ("2024OB00001", "296100", "T", 50.0, "T", dia, banco, "03/2024", "", "", "2024NL00001"),
        ("2024OB00002", "296100", "T", 50.0, "T", dia, pago, "03/2024", "", "", "2024NL00001"),
        # com guia, mas a outra OB é de outra liquidação
        ("2024OB00003", "296100", "U", 60.0, "U", dia, banco, "03/2024", "2024GD00001", "", "2024NL00002"),
        ("2024OB00004", "296100", "U", 60.0, "U", dia, pago, "03/2024", "", "", "2024NL00003"),
        # guia PARCIAL (só 5 de 70 voltaram): as duas OB foram pagas
        ("2024OB00005", "296100", "W", 70.0, "W", dia, banco, "03/2024", "2024GD00002", "", "2024NL00004"),
        ("2024OB00006", "296100", "W", 70.0, "W", dia, pago, "03/2024", "", "", "2024NL00004"),
        ("2024OB00007", "296100", "Z", 80.0, "Z", dia, banco, "03/2024", "2024GD00003", "", "2024NL00005"),
        ("2024OB00008", "296100", "Z", 80.0, "Z", dia, pago, "03/2024", "", "", "2024NL00005"),       # guia não coletada, só esse par na NL
        # guia não coletada e três OB iguais na mesma NL: podem ser parcelas
        *[(f"2024OB0001{i}", "296100", "Y", 90.0, "Y", dia, pago if i else banco, "03/2024", "" if i else "2024GD00004", "", "2024NL00006") for i in range(3)]])
    con.execute("CREATE TABLE IF NOT EXISTS gd_siafe (ob TEXT, ug_emitente TEXT, status TEXT, valor REAL)")
    con.executemany("INSERT INTO gd_siafe (ob, ug_emitente, status, valor) VALUES (?,?,'Contabilizado',?)", [
        ("2024OB13345", "166100", 11697335.99), ("2024OB03422", "137200", 870000.0), ("2025OB00329", "210700", 59729.35),
        ("2024OB00003", "296100", 60.0), ("2024OB00005", "296100", 5.0)])
    assert {o for o, _, _ in RE.calcular(con)} == {"2024OB13345", "2024OB03422", "2025OB00329", "2024OB00007"}


def test_com_guia_a_competencia_diferente_nao_impede():
    """A guia de devolução prova que o dinheiro voltou: a exigência de competência igual é só para quem não tem guia."""
    from compliance_agent import ob_reemitida as RE
    con = _con_reemissao([
        ("2026OB00010", "100100", "1", 5.0, "P", "01/03/2026", "Enviado ao Banco", "02/2026", "2026GD00001", "", "2026NL00001"),
        ("2026OB00020", "100100", "1", 5.0, "P", "05/03/2026", "Processado e Pago", "03/2026", "", "", "2026NL00002")])
    assert {o for o, _, _ in RE.calcular(con)} == {"2026OB00010"}


def test_ob_com_guia_de_devolucao_e_regularizada_conta_uma_vez():
    """26/12/2026: 222 pares (R$ 429.476.111,27) passavam na regra: a 1ª 'Processado e Pago' com GD e a 2ª, igual, de
    regularização 'OB já encaminhada ao banco'. Ex.: DRV, UG 044100, 2022OB05162 → 05484, R$ 9.453.543,56."""
    from compliance_agent import ob_reemitida as RE
    reg = "OB já encaminhada ao banco"
    con = _con_reemissao([
        ("2022OB05162", "044100", "DRV", 9.4, "", "09/08/2022", "Processado e Pago", "01/07/2022", "2022GD00273", ""),
        ("2022OB05484", "044100", "DRV", 9.4, "", "16/08/2022", "Enviado Manualmente", "01/07/2022", "", reg),
        # meses depois, mesma competência: segue sendo a mesma despesa
        ("2022OB03008", "296100", "FMS", 30.0, "", "22/03/2022", "Processado e Pago", "01/03/2022", "2022GD00443", ""),
        ("2022OB18848", "296100", "FMS", 30.0, "", "27/12/2022", "Enviado Manualmente", "01/03/2022", "", reg),
        # competência corrigida em até 10 dias, valor que só existe no par
        ("2022OB01536", "296100", "FSERJ", 58.7, "", "10/02/2022", "Processado e Pago", "01/02/2022", "2022GD00056", ""),
        ("2022OB01731", "296100", "FSERJ", 58.7, "", "10/02/2022", "Enviado Manualmente", "01/01/2022", "", reg),
        # parcela: outra competência e valor que se repete → as duas contam
        ("2023OB07853", "296100", "FSERJ", 50.0, "", "14/07/2023", "Processado e Pago", "01/04/2023", "2023GD00268", ""),
        ("2023OB07854", "296100", "FSERJ", 50.0, "", "17/07/2023", "Enviado Manualmente", "01/06/2023", "", reg),
        ("2023OB09999", "296100", "FSERJ", 50.0, "", "17/09/2023", "Processado e Pago", "01/08/2023", "", ""),
        # sem GD não há devolução: duas despesas iguais
        ("2022OB00001", "296100", "Z", 5.0, "", "01/02/2022", "Processado e Pago", "01/02/2022", "", ""),
        ("2022OB00002", "296100", "Z", 5.0, "", "02/02/2022", "Enviado Manualmente", "01/02/2022", "", reg)])
    assert {o for o, _, _ in RE.calcular(con)} == {"2022OB05162", "2022OB03008", "2022OB01536"}


def _base_consumidor(caminho=":memory:"):
    """Quatro OB iguais no papel, uma só paga: a devolvida pelo banco, a reemitida e a complementar não contam."""
    con = sqlite3.connect(caminho)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, credor TEXT, nome_credor TEXT, "
                "valor REAL, processo TEXT, data_emissao TEXT, status TEXT, status_envio TEXT, tipo_regularizacao TEXT, "
                "exercicio INT, nl TEXT, gd TEXT, tipo_ob TEXT, coletado_em TEXT)")
    for n, env, reg in (("01", "Erro no Pagamento", ""), ("02", "Enviado ao Banco", ""),
                        ("03", "Enviado Manualmente", "Pagamento Complementar"), ("04", "Processado e Pago", "")):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,'Contabilizado',?,?,2026,'','','Orçamentária','')",
                    (f"2026OB000{n}", "100100", "11222333000181", "ACME COMERCIO LTDA", 50000.0,
                     f"SEI-1/00000{n}/2026", f"{n}/05/2026", env, reg))
    con.execute("CREATE TABLE ob_reemitida (ob TEXT, ug TEXT, valor REAL, PRIMARY KEY (ob, ug)) WITHOUT ROWID")
    con.execute("INSERT INTO ob_reemitida VALUES ('2026OB00002', '100100', 50000)")
    con.commit()
    return con


def test_triagem_de_fracionamento_nao_soma_ob_devolvida():
    from compliance_agent.fracionamento_siafe import triagem
    r = triagem(_base_consumidor(), exercicio=2026)
    assert r["candidatos"] == [] and r["obs_descartadas_status"] == 3


def test_anomalias_do_fornecedor_so_contam_ob_paga(tmp_path, monkeypatch):
    from compliance_agent.reporting import intel_analise as IA
    con = _base_consumidor(tmp_path / "c.db")
    con.execute("CREATE TABLE ob_anomaly_siafe (numero_ob TEXT, ug TEXT, exercicio INT, score REAL, top_features TEXT, modelo_versao TEXT)")
    con.execute("INSERT INTO ob_anomaly_siafe SELECT numero_ob, ug_emitente, exercicio, 0.9, '', 'v' FROM ob_orcamentaria_siafe")
    con.commit()
    monkeypatch.setattr(IA, "_DB", tmp_path / "c.db")
    r = IA._anomalias_fornecedor("11222333000181")
    assert r["ok"] and (r["n_obs"], [i["ob"] for i in r["itens"]]) == (1, ["2026OB00004"])


def test_pago_do_orgao_e_da_gestao_seguem_a_regua_unica():
    from compliance_agent import governo_couto as GC, orcamento_orgao as OO
    con = _base_consumidor()
    assert sum(x[4] or 0 for x in OO._iter_ob(con, 2026)) == 50000.0
    r = GC._execucao(con, None)
    assert sum(o["pago"] for o in r["por_orgao"]) == 50000.0


def test_filas_e_cobertura_usam_a_regua_unica():
    import inspect

    from compliance_agent import anomalias, pericia_sweep
    from compliance_agent.nucleo import ciclo
    from compliance_agent.reporting import cobertura_captura
    for f in (anomalias.top_anomalias, pericia_sweep.sweep, ciclo._paginar):
        assert "ob_paga" in inspect.getsource(f), f.__name__
    assert "status='Contabilizado'" not in inspect.getsource(cobertura_captura)
