"""23/12/2026 — reincidência por fornecedor: o padrão aparece, a coincidência e o ponto comum a todos não."""
import sqlite3

from compliance_agent import reincidencia as R


def _mundo(n_outros=200, comum=0.05):
    cred = {f"A{i}": {"cnpj": "1" * 14, "nome": "ALFA", "pago": 100.0} for i in range(4)}
    cred |= {f"O{i}": {"cnpj": f"{i:014d}", "nome": f"F{i}", "pago": 10.0} for i in range(2, n_outros + 2)}
    return cred, [(f"O{i}", "P5", 1, 1) for i in range(2, 2 + int(n_outros * comum))]


def test_ponto_raro_repetido_no_mesmo_fornecedor_aparece():
    cred, outros = _mundo()
    (x,) = R.cruzar(outros + [(f"A{i}", "P5", 2 if i == 3 else 1, 5) for i in range(4)], cred)
    assert (x["fornecedor"], x["ponto"], x["processos"], x["periciados"], x["graves"], x["pago"]) == ("ALFA", "P5", 4, 4, 1, 400.0)
    assert x["lista"][0]["processo"] == "A3" and x["acaso"] < R.MAX_ACASO and x["taxa_geral"] < 0.07


def test_laudo_rebaixado_nao_conta_como_grave_e_diz_o_veredito():
    cred, outros = _mundo()
    (x,) = R.cruzar(outros + [(f"A{i}", "P5", 2, 5) for i in range(4)], cred, {"A0": ("rebaixa", "só formal"), "A1": ("confirma", "ok")})
    assert (x["graves"], x["rebaixados"], x["processos"]) == (3, 1, 4)
    assert {y["processo"]: y["veredito"] for y in x["lista"]} == {"A0": "rebaixa", "A1": "confirma", "A2": None, "A3": None}


def test_ponto_que_todo_mundo_tem_e_coincidencia_de_dois_nao_aparecem():
    cred, _ = _mundo()
    comum = [(p, "X5", 1, 1) for p in list(cred)[::2]] + [(f"A{i}", "X5", 1, 1) for i in range(4)]
    assert R.cruzar(comum, cred) == []                                         # metade de todos tem: 4 de 4 é acaso
    assert R.cruzar([("A0", "P5", 2, 9), ("A1", "P5", 2, 9)], cred) == []       # 2 processos, muitos achados: não basta
    assert R.cruzar([("ZZ", "P5", 1, 1)] * 5, cred) == [] and R.cruzar([], {}) == []


def test_credor_e_a_pessoa_juridica_com_mais_ob_paga_e_ente_publico_fica_fora(monkeypatch):
    from compliance_agent.dominio import pagamento
    monkeypatch.setattr(pagamento, "ob_paga_sql", lambda con: "status = 'paga'")
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE ob_orcamentaria_siafe(processo, credor, nome_credor, valor, status)")
    p = "SEI-080002/000001/2026"
    f.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?)", [
        (p, "11.111.111/0001-11", "ALFA LTDA", 50, "paga"), (p, "22.222.222/0001-22", "BETA LTDA", 70, "paga"),
        (p, "11.111.111/0001-11", "ALFA LTDA", 30, "paga"), (p, "22.222.222/0001-22", "BETA LTDA", 900, "anulada"),
        (p, "123.456.789-01", "PESSOA", 999, "paga")])
    assert R.credores(f, {"080002/000001/2026"}) == {"080002/000001/2026": {"cnpj": "11111111000111", "nome": "ALFA LTDA", "pago": 80.0}}


def test_chance_do_acaso():
    assert abs(R.chance_do_acaso(0, 5, 0.3) - 1) < 1e-9 and abs(R.chance_do_acaso(2, 2, 0.5) - 0.25) < 1e-12


def _resultado():
    cred, outros = _mundo()
    itens = [{**x, "ponto_texto": "Preço sem prova", "eixo": "E"} for x in
             R.cruzar(outros + [(f"A{i}", "P5", 2, 5) for i in range(4)], cred)]
    return {"itens": itens, "total": 1, "fornecedores": 1, "processos_com_fornecedor": 204, "ressalva": R.RESSALVA}


def test_filtro_por_empresa_pega_a_filial_e_empresa_sem_padrao_nao_e_inocentada():
    r = _resultado()
    assert R.do_fornecedor("11.111.111/0009-99", r)["total"] == 1                    # mesma raiz de CNPJ
    vazio = R.do_fornecedor("22.222.222/0001-22", r)
    assert vazio["total"] == 0 and "não quer dizer que não haja" in R.em_texto(vazio)
    assert R.do_fornecedor("111", r)["total"] == 0                                   # CNPJ incompleto não casa com ninguém
    t = R.em_texto(r)
    assert "regra não atendida «Preço sem prova»" in t and "4 de 4 processos" in t and "R$ 400,00" in t and R.RESSALVA in t


def test_secao_do_dossie_lista_cada_processo_com_o_pago_e_some_sem_padrao():
    from compliance_agent.reporting.capitulos_dossie import secao_reincidencia
    from compliance_agent.reporting.neutralidade import termos_proibidos
    h = secao_reincidencia(_resultado())["html"]
    assert all(f"<td>A{i}</td>" in h for i in range(4)) and "R$ 400,00" in h and "Indício de padrão" in h
    assert not termos_proibidos(h) and secao_reincidencia({"itens": []}) is None
