"""29/12/2026, dono: aba dos vencimentos acima do teto, por órgão, por classe e por pessoa ao longo do tempo."""
import json
import sqlite3

import pytest

from compliance_agent import teto_orgaos as T
from compliance_agent.collectors import folha_estado_verbas as V

TETO = 46366.19


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JFN_DB", str(tmp_path / "t.db"))
    c = sqlite3.connect(tmp_path / "t.db")
    c.execute("CREATE TABLE registros_folha (cpf TEXT, nome TEXT, orgao_nome TEXT, cargo TEXT, vinculo TEXT, competencia TEXT, "
              "remuneracao_bruta REAL, fonte TEXT, matricula TEXT)")
    c.execute("CREATE TABLE folha_verbas (fonte TEXT, competencia TEXT, matricula TEXT, nome TEXT, tipo TEXT, verbas TEXT, descontos TEXT)")
    yield c
    c.close()


def _p(con, nome, bruto, verbas=None, cargo="DESEMBARGADOR", fonte="tjrj_anexo8", mes="2026-08", desc=None, mat=""):
    con.execute("INSERT INTO registros_folha VALUES ('',?,'O',?,'',?,?,?,?)", (nome, cargo, mes, bruto, fonte, mat))
    if verbas is not None:
        con.execute("INSERT INTO folha_verbas VALUES (?,?,?,?,'',?,?)", (fonte, mes, mat, nome, json.dumps(verbas), json.dumps(desc or {})))
    con.commit()


@pytest.mark.parametrize("cargo,vinculo,esperado", [
    ("DESEMBARGADOR APOSENTADO", "", "Desembargadores"), ("PENSIONISTA DE DESEMBARGADOR", "", "Pensionistas"),
    ("JUIZ DE DIREITO DE 2ª ENTRÂNCIA", "", "Juízes"), ("PROCURADOR DE JUSTIÇA", "Membro ativo", "Procuradores de Justiça"),
    ("PROCURADOR DE ESTADO", "EFETIVO", "Procuradores do Estado"), ("Procurador do Ministério Público Especial", "", "Procuradores do MP de Contas"),
    ("TENENTE CORONEL PM", "", "Demais policiais militares e bombeiros"), ("CORONEL BM", "", "Coronéis da PM e dos Bombeiros"), ("SUBTENENTE PM", "", "Demais policiais militares e bombeiros"),
    ("ASSESSORAMENTO A PROMOTORIA - CCA", "", "Chefia e assessoramento"), ("PROMOTOR DE JUSTICA SUBSTITUTO", "", "Promotores de Justiça"),
    ("Analista Processual da Defensoria Pública", "", "Analistas"), ("", "PENSÃO", "Pensionistas"), ("", "", "Cargo não informado"), ("TÉCNICO DO MINISTÉRIO PÚBLICO", "", "Técnicos")])
def test_classe_em_nome_comum(cargo, vinculo, esperado):
    assert T.classe(cargo, vinculo) == esperado


def test_as_partes_somam_o_excedente():
    casos = [({"Subsídio": 41845.49, "Auxílios e indenizações": 30000.0}, "fora_do_limite"),
             ({"Subsídio": 41845.49, "Vantagens pessoais": 20748.86}, "indicio"),
             ({"Subsídio": 41845.49, "Outras vantagens": 20000.0}, "a_conferir"),
             ({"Subsídio": 41845.49, "Vantagens pessoais": 20000.0, "Outras vantagens": 5000.0, "Férias (1/3)": 3000.0}, "indicio")]
    for verbas, parte in casos:
        b = sum(verbas.values())
        r = T.repartir(b, TETO, [{"folha": "", "vantagens": verbas, "descontos": {}}], [])
        assert parte in r and round(sum(r.values()), 2) == round(b - TETO, 2), verbas
    assert T.repartir(50000.0, TETO, None, []) == {"sem_composicao": 3633.81}


def test_por_orgao_classe_e_pessoa(con):
    for m in ("2026-07", "2026-08"):
        _p(con, "ANA", 62594.35, {"Subsídio": 41845.49, "Vantagens pessoais": 20748.86}, mes=m)
        for i in range(4):
            _p(con, f"JOAO {i}", 40000.0, mes=m)
    d = T.montar(con)
    ult = d["serie"][-1]
    assert (ult["pessoas"], ult["acima"], ult["pct_acima"], ult["com_indicio"]) == (5, 1, 20.0, 1)
    (c,) = d["classes"]
    assert (c["classe"], c["pessoas"], c["acima"], c["pct_do_teto"]) == ("Desembargadores", 5, 1, 35.0) == ("Desembargadores", *(
        d["fontes"][0]["resumo"][k] for k in ("pessoas", "acima", "pct_do_teto")))          # média por mês, valor somado
    p = next(x for x in d["ranking"] if x["nome"] == "ANA")
    assert (p["nome"], p["acima_meses"], p["excedente"]) == ("ANA", 2, round(2 * (62594.35 - TETO), 2))
    assert {f["orgao"]: f["estado"] for f in d["fontes"]}["Ministério Público"] == "INDISPONIVEL"      # sem folha não é zero


def test_homonimo_sem_matricula_nao_leva_a_verba_do_outro(con):
    _p(con, "MARIA", 60000.0, {"Subsídio": 60000.0}, cargo="JUIZ")
    _p(con, "MARIA", 70000.0, {"Auxílios": 70000.0}, cargo="DESEMBARGADOR")
    d = T.montar(con)
    (p,) = d["ranking"]
    assert (p["acima_meses"], p["dois_registros"]) == (1, True)
    assert d["serie"][-1]["sem_composicao"] == d["serie"][-1]["excedente"] and d["fontes"][0]["estado"] == "PARCIAL"


def test_executivo_busca_a_composicao_so_de_quem_passou(con):
    _p(con, "RICO", 30000.0, fonte="gesperj_estado", mat="1")
    _p(con, "RICO", 30000.0, fonte="gesperj_estado", mat="1")           # duas folhas no mês: soma
    _p(con, "COMUM", 5000.0, fonte="gesperj_estado", mat="2")
    pedidos = []
    folhas = [{"folha": "Mensal", "vantagens": {"Vencimento": 60000.0}, "descontos": {}}]
    r = V.coletar(ler=lambda a, m, mat, nome: pedidos.append(mat) or folhas)
    assert pedidos == ["1"] and r["lidos"] == 1 and V.faltam(con, "2026-08") == []
    assert T.montar(con)["serie"][-1]["com_indicio"] == 1
