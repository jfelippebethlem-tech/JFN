"""emergencia_prazo — emergência que esperou, que não acabou e a mesma empresa recontratada (26/12/2026)."""
import sqlite3

from compliance_agent import emergencia_prazo as M

VIII, IV = "Lei nº 14.133/2021, Art. 75º, VIII", "Em conformidade com o Inciso IV, do Art. 24 da lei 8666/93"
CHAGAS = "Contratação de empresa especializada na prestação de serviços técnicos assistenciais no Hospital Estadual Carlos Chagas"
ECO, OUTRA = "14625837000130", "09588780000107"


def _con(contratos, termos=()):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE compras_diretas_tcerj(sei_norm, enquadramento_legal)")
    con.execute("CREATE TABLE contratos_siga(sei_norm, contratacao, unidade, fornecedor, cnpj, objeto, data_contratacao, valor_contrato, status, processo, "
                "regime, tipo_aquisicao, data_assinatura, vig_inicio, vig_fim)")
    con.execute("CREATE TABLE doerj_tac(data_doe, numero_tac, orgao, fornecedor, cnpj, valor, processo, objeto, data_assinatura)")
    for i, (sei, cnpj, obj, dia, ini, fim, enq) in enumerate(contratos):
        con.execute("INSERT INTO compras_diretas_tcerj VALUES (?,?)", (sei, enq))
        con.execute("INSERT INTO contratos_siga VALUES (?,?,'FSERJ','EMPRESA',?,?,?,1000,'Ativo','','Lei 14.133/2021','Dispensa de licitação',?,?,?)",
                    (sei, f"n{i}", cnpj, obj, dia, dia, ini, fim))
    # duas publicações da unidade em processos diferentes: é assim que o nome dela é aprendido
    for i, (cnpj, a, b) in enumerate([*termos, (OUTRA, "01/01/2020", "31/01/2020"), (OUTRA, "01/02/2020", "29/02/2020")]):
        con.execute("INSERT INTO doerj_tac VALUES ('2024-10-01',?,'Fundação Saúde','EMPRESA',?,100.0,?,?,'01/10/2024')",
                    (f"{i}/2024", cnpj, f"SEI-080002/0100{i:02d}/2024",
                     f"Tem por objeto a indenização pela prestação de serviços técnicos assistenciais, para o Hospital Estadual Carlos Chagas, no período de {a} a {b}"))
    return con


def test_controle_positivo_carlos_chagas():
    """080002/010319/2024: pedido de 05/2024, contrato em 13/05/2025, serviço pago por termo no intervalo, mesma empresa do 631/2023."""
    r = M.apurar(_con([("0800070219712023", ECO, CHAGAS, "2023-12-22", None, None, IV),
                       ("0800020103192024", ECO, CHAGAS, "2025-05-13", "2025-06-01", "2026-06-01", VIII)],
                      [(ECO, "01/08/2024", "31/08/2024"), (ECO, "01/07/2024", "31/07/2024")]))
    e, = [x for x in r["esperou"] if x["sei_norm"] == "0800020103192024"]
    assert e["espera_minima_dias"] == 133 and len(e["termos"]) == 2
    p, = r["recontratada"]
    assert (p["nivel"], p["anterior"], p["anterior_lei"], len(p["termos"])) == ("forte", "0800070219712023", "8.666/1993", 2)


def test_controle_negativo_contrato_no_mesmo_ano_outra_empresa_e_outra_unidade():
    r = M.apurar(_con([("0800070219712023", OUTRA, CHAGAS, "2023-12-22", None, None, IV),
                       ("0800020103192024", ECO, CHAGAS, "2024-06-20", "2024-06-20", "2025-06-20", VIII),
                       ("0800020103202024", OUTRA, CHAGAS.replace("Carlos Chagas", "Getúlio Vargas"), "2024-12-20", None, None, VIII)]))
    assert r["esperou"] == [] and r["recontratada"] == [] and r["nao_acabou"] == []


def test_vigencia_reiniciada_por_aditivo_nao_vira_espera():
    """324/2024 do SAMU: assinado em 16/09/2024, o SIGA mostra 15/08/2025 a 15/08/2026 por causa do aditivo."""
    r = M.apurar(_con([("0800020106722024", ECO, CHAGAS, "2024-09-16", "2025-08-15", "2026-08-15", VIII)]))
    assert r["esperou"] == []


def test_termo_da_mesma_empresa_depois_do_fim():
    r = M.apurar(_con([("0800020106722024", ECO, CHAGAS, "2024-06-20", "2024-06-20", "2025-06-20", VIII)],
                      [(ECO, "01/08/2025", "31/08/2025"), (ECO, "01/03/2025", "31/03/2025"), (OUTRA, "01/09/2025", "30/09/2025")]))
    x, = r["nao_acabou"]
    assert [t["de"] for t in x["termos"]] == ["2025-08-01"]


def test_dois_contratos_anteriores_contam_um_so():
    """010319/2024 tinha dois antecessores (06/2023 e 12/2023): somar os pares dobrava o valor."""
    r = M.apurar(_con([("0800070084521202023", ECO, CHAGAS, "2023-03-01", None, None, IV),
                       ("0800070219712023", ECO, CHAGAS, "2023-12-22", None, None, IV),
                       ("0800020103192024", ECO, CHAGAS, "2025-05-13", None, None, VIII)]))
    assert [(x["sei_norm"], x["anterior"]) for x in r["recontratada"] if x["sei_norm"] == "0800020103192024"] == \
        [("0800020103192024", "0800070219712023")]


LIMPEZA = ("Contratação de serviço de limpeza e desinfecção de superfícies, emergencial, incluindo manutenção de jardins e dedetização, em todas as "
           "dependências das unidades de saúde sob a gestão da Fundação Saúde/RJ")


def _termo(con, forn, cnpj, lugar, a, b, n):
    con.execute("INSERT INTO doerj_tac VALUES ('2026-08-01',?,'Fundação Saúde',?,?,100.0,?,?,'01/08/2026')",
                (f"{n}/2026", forn, cnpj, f"SEI-080002/02{n:04d}/2026",
                 f"Tem por objeto a indenização pela prestação de serviços técnicos assistenciais, para {lugar}, no período de {a} a {b}"))


def test_termo_sem_cnpj_vale_pelo_nome_da_empresa():
    """4ID no HTO Baixada: contrato até 03/07/2026 e termos de agosto a outubro, todos publicados sem CNPJ. O sinal dava zero."""
    con = _con([("0800020106722024", ECO, CHAGAS, "2025-06-26", "2025-07-03", "2026-07-03", VIII)])
    _termo(con, "EMPRESA", None, "o Hospital Estadual Carlos Chagas", "01/08/2026", "31/08/2026", 1)
    _termo(con, "OUTRA FIRMA", None, "o Hospital Estadual Carlos Chagas", "01/09/2026", "30/09/2026", 2)
    x, = M.apurar(con)["nao_acabou"]
    assert [t["de"] for t in x["termos"]] == ["2026-08-01"]


def test_outro_contrato_valendo_nao_e_emergencia_que_nao_acabou():
    con = _con([("0800020106722024", ECO, CHAGAS, "2025-06-26", "2025-07-03", "2026-07-03", VIII),
                ("0800020106732026", ECO, CHAGAS, "2026-07-20", "2026-07-20", "2027-07-20", "Pregão")])
    _termo(con, "EMPRESA", None, "o Hospital Estadual Carlos Chagas", "01/08/2026", "31/08/2026", 1)
    assert M.apurar(con)["nao_acabou"] == []


def test_palavra_do_servico_nao_vira_unidade_e_o_anterior_nao_e_afirmado():
    """080002/003452/2024: «manutenção» passava por unidade, e o detector afirmava o contrato anterior errado."""
    cs = [("08000700123122024", ECO, LIMPEZA, "2024-03-14", None, None, VIII), ("0800070151862023", ECO, LIMPEZA, "2023-10-03", None, None, IV),
          ("0800020034522024", ECO, LIMPEZA, "2024-08-22", "2024-09-01", "2025-08-31", VIII)]
    con = _con(cs)
    for n in (1, 2):
        _termo(con, "X", None, "manutenção da UPA", "01/01/2024", "31/01/2024", n)
    x = next(x for x in M.apurar(con, [])["recontratada"] if x["sei_norm"] == "0800020034522024")
    assert (x["nivel"], x["anterior"], x["anteriores_possiveis"]) == ("a_conferir", None, ["08000700123122024", "0800070151862023"])
    x = next(x for x in M.apurar(con)["recontratada"] if x["sei_norm"] == "0800020034522024")          # com a leitura dos autos
    assert (x["nivel"], x["anterior"]) == ("forte", "0800070151862023")


def test_unidade_vem_do_extrato_quando_o_cadastro_nao_diz(monkeypatch):
    monkeypatch.setattr(M, "_extrato", lambda con, c: "LIMPEZA NO HOSPITAL ESTADUAL CARLOS CHAGAS")
    x, = M.apurar(_con([("0800070219712023", ECO, LIMPEZA, "2023-12-22", None, None, IV), ("0800020103192024", ECO, LIMPEZA, "2025-05-13", None, None, VIII)]))["recontratada"]
    assert (x["nivel"], x["anterior"]) == ("forte", "0800070219712023") and "CARLOS CHAGAS" in x["extrato"]


def test_contrato_que_nao_diz_a_unidade_deixa_a_conferir():
    """4ID, HTO Baixada: o contrato 2024000418, sem unidade no objeto e válido até 2027, escondia os termos de agosto a outubro."""
    con = _con([("0800020106722024", ECO, CHAGAS, "2025-06-26", "2025-07-03", "2026-07-03", VIII),
                ("0800020106732024", ECO, "Prestação de serviços técnicos assistenciais", "2024-02-05", "2024-02-05", "2027-02-04", "Pregão")])
    _termo(con, "EMPRESA", None, "o Hospital Estadual Carlos Chagas", "01/08/2026", "31/08/2026", 1)
    x, = M.apurar(con)["nao_acabou"]
    assert (x["nivel"], x["contratos_a_conferir"]) == ("a_conferir", ["n1"])


def test_mesma_unidade_com_servico_diferente_nao_e_recontratacao():
    """LACEN, Masterlab: comodato para meningite em 2023 e para identificação bacteriana em 2025. Mais Clean: assistencial e depois administrativo."""
    a = "Prestação de serviços técnicos assistenciais no Hospital Estadual Carlos Chagas"
    b = "Prestação de serviços de apoio operacional e administrativo no Hospital Estadual Carlos Chagas"
    assert M.apurar(_con([("0800070219712023", ECO, a, "2023-12-22", None, None, IV), ("0800020103192024", ECO, b, "2025-05-13", None, None, VIII)]))["recontratada"] == []


def test_insumo_diferente_para_a_mesma_unidade_nao_e_recontratacao():
    """Objetos reais da Masterlab no LACEN: meningite em 2023, identificação bacteriana em 2025."""
    a = {"objeto": "Aquisição de insumos específicos para o LACEN com fornecimento de 01 equipamento em sistema de COMODATO para diagnóstico de MENINGITE"}
    b = {"objeto": "Aquisição de Equipamento em sistema de comodato e Insumos Para Identificação e Sensibilidade (Fúngica e Bacteriana)."}
    assert M._parecido(a, b) == 0.0


def test_lote_de_objeto_que_lista_varias_unidades_fica_a_conferir():
    """080002/010448/3/2024: seis UPAs no objeto, um contrato por lote; o lote era da Jacarepaguá e o anterior, da Fonseca."""
    varias = "Contratação de empresa especializada na prestação de serviços assistenciais nas UPA Botafogo, UPA Tijuca e UPA Jacarepaguá"
    con = _con([("08000700892542023", ECO, varias, "2023-07-04", None, None, IV), ("08000201044812024", ECO, varias, "2024-11-28", "2024-12-14", "2025-12-13", VIII)])
    for i, upa in enumerate(("Botafogo", "Tijuca", "Jacarepaguá")):
        for j in "ab":
            con.execute("INSERT INTO doerj_tac VALUES ('2024-10-01',?,'Fundação Saúde','EMPRESA',?,100.0,?,?,'01/10/2024')",
                        (f"9{i}{j}/2024", OUTRA, f"SEI-080002/02{i}{ord(j)}/2024", f"Tem por objeto a indenização pela prestação de serviços de limpeza, para a UPA {upa}, no período de 01/01/2020 a 31/01/2020"))
    r, = M.apurar(con, lidos=[])["recontratada"]
    assert (r["nivel"], r["anterior"], r["anteriores_possiveis"]) == ("a_conferir", None, ["08000700892542023"])


def test_lotes_da_seeduc_num_processo_so_ligam_cada_um_ao_seu():
    """Agile × SEEDUC: 030029/005720/2023 traz os contratos dos lotes 2, 3 e 4, e o cadastro não diz o lote (proposta 54956226; despacho 125965841)."""
    escola = "Contratação emergencial de limpeza em ambiente escolar de forma contínua nas unidades escolares com fornecimento de mão de obra"
    novo = "Contratação em caráter emergencial de serviços de limpeza em ambiente escolar, com dedicação exclusiva de mão de obra e aplicativo mobile"
    con = _con([("0300290057202023", ECO, escola, "2023-08-30", None, "2024-05-01", IV), ("0300290057202023", ECO, escola, "2023-08-30", None, "2024-05-01", IV),
                ("03000100837222024", ECO, novo, "2024-06-14", "2024-06-17", "2025-06-16", VIII)])
    con.execute("UPDATE contratos_siga SET valor_contrato = 2000 WHERE contratacao = 'n1'")
    lido = {"sinal": "recontratada", "novo": "03000100837222024", "anterior": "0300290057202023", "lote": "n1", "resultado": "confirmado", "nota": "x"}
    assert [x["nivel"] for x in M.apurar(con, lidos=[])["recontratada"]] in ([], ["a_conferir"])
    r, = M.apurar(con, lidos=[lido])["recontratada"]
    assert (r["nivel"], r["anterior_valor"]) == ("forte", 2000)
    do_arquivo = {x["novo"]: x for x in __import__("yaml").safe_load(M.LIDOS.read_text(encoding="utf-8"))}
    assert do_arquivo["03000100837222024"]["lote"] == "2023006893" and do_arquivo["0300010758412024"]["resultado"] == "explicado"
