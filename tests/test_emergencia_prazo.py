"""emergencia_prazo — emergência que esperou, que não acabou e a mesma empresa recontratada (26/12/2026)."""
import sqlite3

from compliance_agent import emergencia_prazo as M

VIII, IV = "Lei nº 14.133/2021, Art. 75º, VIII", "Em conformidade com o Inciso IV, do Art. 24 da lei 8666/93"
CHAGAS = "Contratação de empresa especializada na prestação de serviços técnicos assistenciais no Hospital Estadual Carlos Chagas"
ECO, OUTRA = "14625837000130", "09588780000107"


def _con(contratos, termos=()):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE compras_diretas_tcerj(sei_norm, enquadramento_legal)")
    con.execute("CREATE TABLE contratos_siga(sei_norm, contratacao, unidade, fornecedor, cnpj, objeto, data_contratacao, valor_contrato, status, "
                "regime, tipo_aquisicao, data_assinatura, vig_inicio, vig_fim)")
    con.execute("CREATE TABLE doerj_tac(data_doe, numero_tac, orgao, fornecedor, cnpj, valor, processo, objeto, data_assinatura)")
    for i, (sei, cnpj, obj, dia, ini, fim, enq) in enumerate(contratos):
        con.execute("INSERT INTO compras_diretas_tcerj VALUES (?,?)", (sei, enq))
        con.execute("INSERT INTO contratos_siga VALUES (?,?,'FSERJ','EMPRESA',?,?,?,1000,'Ativo','Lei 14.133/2021','Dispensa de licitação',?,?,?)",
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
    assert (p["nivel"], p["anterior"], len(p["termos"])) == ("forte", "0800070219712023", 2)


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
