# -*- coding: utf-8 -*-
"""Folha do Executivo (GESPERJ). 22/12/2026: coleta por ÓRGÃO, que a API entrega inteira. Travas: a soma dos órgãos é o
total do mês; partição só entra inteira (repetição provada pelo nº do contracheque); CPF por (ID, nome), nunca só ID;
partição sem resposta não é gravada; a base só ganha linhas, no fim e de uma vez."""
from __future__ import annotations

import sqlite3

import pytest

from compliance_agent.collectors import folha_estado as F

CAB = F._CABECALHO


def _linha(ident, nome, cargo="ASSESSOR", vinculo="CARGO COMISSAO", bruta="1.000,50"):
    x = ["01/2026", "Mensal", "SEEDUC", ident, nome, vinculo, cargo, "", "", "", "40h", "", bruta, "100,00",
         "900,50", "GAB"]
    assert len(x) == len(CAB)
    return x


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "_LOCK", tmp_path / "folha_estado.lock")
    monkeypatch.setattr(F, "_VARRIDAS", tmp_path / "varridas.json")
    p = tmp_path / "t.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE registros_folha (id INTEGER PRIMARY KEY, pessoa_id INTEGER, cpf TEXT, nome TEXT, "
                "orgao_codigo TEXT, orgao_nome TEXT, cargo TEXT, vinculo TEXT, competencia TEXT, "
                "remuneracao_bruta REAL, remuneracao_liquida REAL, abonos REAL, descontos REAL, fonte TEXT, "
                "created_at TEXT, matricula VARCHAR(30))")
    con.execute("INSERT INTO registros_folha (cpf,nome,competencia,fonte,matricula) VALUES "
                "('XX111111XXX','ANA','2025-12','gesperj_estado','100-1')")
    con.commit()
    con.close()
    return str(p)


@pytest.fixture()
def api(monkeypatch):
    estado = {"csv": {}, "total": 0, "consultas": [], "cpf_api": {}}

    def ler(_c, ano, mes, filtro, total, mapa):
        v = estado["csv"][filtro["p"]]
        return None if v is None else [list(x) for x in v]

    def _cpf_api(_c, ano, mes, ident, nome):
        estado["consultas"].append((ident, nome))
        return estado["cpf_api"].get((ident, nome), ("", ident))
    monkeypatch.setattr(F, "ler", ler)
    monkeypatch.setattr(F, "_cpf_api", _cpf_api)
    monkeypatch.setattr(F, "particoes", lambda c, a, m: {k: ({"p": k}, len(v or [])) for k, v in estado["csv"].items()})
    monkeypatch.setattr(F, "_total_api", lambda c, a, m: estado["total"])
    monkeypatch.setattr(F, "ultima_competencia", lambda c: (2026, 1))
    monkeypatch.setattr(F, "_alvo", lambda c, con, u: ("2026-01", estado["total"]))
    return estado


def _linhas(db):
    con = sqlite3.connect(db)
    r = con.execute("SELECT nome, cpf, matricula, cargo, remuneracao_bruta FROM registros_folha "
                    "WHERE competencia='2026-01' ORDER BY nome").fetchall()
    con.close()
    return r


class API:
    """A API do GESPERJ em miniatura: {(emp, sub, vinculo): [registro]}; `defeito` = partições cujo CSV troca linha por cópia."""

    def __init__(self, dados, defeito=(), sem_csv=()):
        self.d, self.defeito, self.sem_csv, self.csvs = dados, defeito, sem_csv, []

    def sel(self, p):
        return [r for (e, b, v), rs in self.d.items() for r in rs
                if p.get("empCodigo", e) == e and p.get("subempCodigo", b) == b and p.get("codTipoVinculo", v) == v
                and str(p.get("matricula", r["matriculaServidor"].split("-")[0])) == r["matriculaServidor"].split("-")[0]]

    def get(self, _c, p):
        r = self.sel(p)
        return {"totalElements": len(r), "remuneracoes": r[p["page"] * p["size"]:][:p["size"]]}

    def csv(self, _c, ano, mes, f):
        self.csvs.append(f)
        if (f["empCodigo"], f["subempCodigo"]) in self.sem_csv:
            return None
        ls = [_linha(r["matriculaServidor"].split("-")[0], r["nomeServidor"]) for r in self.sel(f)]
        return [ls[0]] * len(ls) if (f["empCodigo"], f["subempCodigo"]) in self.defeito else ls


def _reg(i, nome=None, ident=None):
    return {"numCcSigrh": i, "matriculaServidor": f"{ident or i}-1", "nomeServidor": nome or f"P{i}", "cpf": "***.889.157-**",
            "orgao": "SEEDUC", "vinculo": "EFETIVO", "funcaoCargo": "PROF", "folhaRef": "Mensal", "totalVantagens": 1000.5,
            "totalDescontos": 100, "valorLiquido": 900.5}


def _ligar(monkeypatch, api, max_csv=70_000):
    monkeypatch.setattr(F, "_get", api.get)
    monkeypatch.setattr(F, "_csv", api.csv)
    monkeypatch.setattr(F, "_CSV_MAX", max_csv)
    monkeypatch.setattr(F, "_json", lambda c, cam: [{"id": {"empCodigo": e, "subempCodigo": b}} for e, b in ((1, 18), (77, 1))]
                        if "empresas" in cam else [{"codigo": 13}, {"codigo": 22}])


def test_particoes_somam_o_mes_e_o_orgao_grande_parte_por_vinculo(monkeypatch):
    api = API({(1, 18, 13): [_reg(1), _reg(2), _reg(3)], (1, 18, 22): [_reg(4)], (77, 1, 22): [_reg(5)]})
    _ligar(monkeypatch, api, max_csv=3)
    assert {k: n for k, (_, n) in F.particoes(None, 2026, 9).items()} == {"e1/18/v13": 3, "e1/18/v22": 1, "e77/1": 1}
    api.d[(99, 0, 13)] = [_reg(6)]                       # órgão que a lista não conhece: não dá para dizer «mês inteiro»
    assert F.particoes(None, 2026, 9) is None


def test_ler_recusa_copias_aceita_repeticao_real_e_usa_o_json_quando_o_csv_falha(monkeypatch):
    f, cheio = {"empCodigo": 1, "subempCodigo": 18}, {(str(i), f"P{i}"): ("X", "Y") for i in range(1, 9)}
    dois = [_reg(1), _reg(2), _reg(8, "P1", 1)]           # P1 tem DOIS contracheques iguais: linha repetida real
    api = API({(1, 18, 13): dois})
    _ligar(monkeypatch, api)
    assert len(F.ler(None, 2026, 9, f, 3, dict(cheio))) == 3
    for ruim in (dict(defeito=[(1, 18)]), dict(sem_csv=[(1, 18)])):      # cópias no CSV ou CSV fora: vale o JSON paginado
        _ligar(monkeypatch, API({(1, 18, 13): dois}, **ruim))
        mapa: dict = {}
        r = F.ler(None, 2026, 9, f, 3, mapa)
        assert sorted(x[4] for x in r) == ["P1", "P1", "P2"] and F._num(r[0][12]) == 1000.5
        assert mapa[("2", "P2")] == ("XX889157XXX", "2-1")
    assert F.ler(None, 2026, 9, f, 4, {}) is None          # nem CSV nem JSON chegam ao total: não está inteira


def test_progresso_do_metodo_antigo_nao_se_mistura(db, api):
    con = sqlite3.connect(db)
    F._preparar(con)
    con.execute(f"INSERT INTO {F._STAGE_PART} VALUES ('2025-10','c418',10,4)")
    con.commit()
    con.close()
    api["csv"] = {"e1/18": [_linha("100", "ANA")]}
    api["total"] = 1
    r = F.coletar(pausa=0, db_path=db)
    assert r["competencia"] == "2026-01" and r["conferida"] is True


def test_tudo_completo_e_somando_o_total_e_conferido(db, api):
    api["csv"] = {"e1/18": [_linha("100", "ANA")], "e1/11": [_linha("200", "BIA")]}
    api["total"] = 2
    assert F.coletar(pausa=0, db_path=db)["conferida"] is True


def test_cpf_por_id_e_nome_da_base_e_o_resto_pela_api(db, api):
    api["csv"] = {"e1/18": [_linha("100", "ANA"), _linha("100", "OUTRA PESSOA")]}
    api["cpf_api"] = {("100", "OUTRA PESSOA"): ("XX222222XXX", "100-2")}
    api["total"] = 2
    r = F.coletar(pausa=0, db_path=db)
    assert api["consultas"] == [("100", "OUTRA PESSOA")] and r["cpf_preenchidos"] == 1   # ANA veio da base
    assert [(x[0], x[1], x[2]) for x in _linhas(db)] == [("ANA", "XX111111XXX", "100-1"),
                                                          ("OUTRA PESSOA", "XX222222XXX", "100-2")]


def test_particao_sem_resposta_para_o_run_e_a_competencia_nao_troca(db, api):
    api["csv"] = {"e1/18": [_linha("100", "ANA")], "e1/11": None}
    api["total"] = 1
    r = F.coletar(pausa=0, db_path=db)
    assert not r["completa"] and r["erros"] == 1 and _linhas(db) == []   # nada em registros_folha ainda
    api["csv"]["e1/11"] = [_linha("200", "BIA")]
    api["total"] = 2
    r = F.coletar(pausa=0, db_path=db)                                    # retoma: só o 2º órgão faltava
    assert r["completa"] and r["particoes"] == 1 and [x[0] for x in _linhas(db)] == ["ANA", "BIA"]


def test_cpf_desconhecido_entra_pendente_e_sem_resposta_fica_para_o_proximo_run(db, api, monkeypatch):
    """9/12/2026: ~100 mil pensionistas por mês sem CPF na base — consultar um a um DENTRO da partição levaria ~14 h
    e travaria a competência. A linha entra com CPF vazio (PENDENTE) e o preenchimento usa a sobra de cada run."""
    api["csv"] = {"e1/18": [_linha("999", "ZE")]}
    api["total"] = 1
    monkeypatch.setattr(F, "_cpf_api", lambda *a: None)
    r = F.coletar(pausa=0, db_path=db)
    assert r["completa"] and r["sem_cpf"] == 1 and r["cpf_preenchidos"] == 0
    assert _linhas(db) == [("ZE", "", "999", "ASSESSOR", 1000.5)]
    monkeypatch.setattr(F, "_cpf_api", lambda c, a, m, i, n: ("XX999999XXX", "999-3"))
    monkeypatch.setattr(F, "_alvo", lambda c, con, u: None)          # nada a coletar: o run só completa CPF
    r = F.coletar(pausa=0, db_path=db)
    assert r["cpf_preenchidos"] == 1 and _linhas(db) == [("ZE", "XX999999XXX", "999-3", "ASSESSOR", 1000.5)]


def test_pessoa_que_a_api_nao_acha_nao_e_consultada_todo_dia(db, api, monkeypatch):
    api["csv"] = {"e1/18": [_linha("998", "NINGUEM")]}
    api["total"] = 1
    F.coletar(pausa=0, db_path=db)                                    # _cpf_api falso devolve ("", ident)
    assert _linhas(db)[0][1:3] == ("", "998-?")
    api["consultas"].clear()
    monkeypatch.setattr(F, "_alvo", lambda c, con, u: None)
    F.coletar(pausa=0, db_path=db)
    assert api["consultas"] == []


def test_acrescenta_sem_apagar_o_que_a_base_ja_tem(db, api):
    """9/12/2026: a coleta antiga tinha 67.670 linhas de 2026-09 que o CSV não trouxe — trocar teria apagado gente."""
    con = sqlite3.connect(db)
    con.execute("INSERT INTO registros_folha (nome,cargo,orgao_nome,remuneracao_bruta,competencia,fonte,matricula) "
                "VALUES ('VELHA','X','Y',5,'2026-01','gesperj_estado','7-1'), "
                "('ANA','ASSESSOR','SEEDUC',1000.5,'2026-01','gesperj_estado','100-1')")
    con.commit()
    con.close()
    api["csv"] = {"e1/18": [_linha("100", "ANA"), _linha("100", "ANA", bruta="200,00")]}   # 2ª folha da ANA
    api["total"] = 2
    r = F.coletar(pausa=0, db_path=db)
    assert r["antes"] == 2 and r["acrescentadas"] == 1 and r["depois"] == 3
    assert sorted((x[0], x[4]) for x in _linhas(db)) == [("ANA", 200.0), ("ANA", 1000.5), ("VELHA", 5.0)]


def test_soma_abaixo_do_total_e_declarada_nao_escondida(db, api):
    api["csv"] = {"e1/18": [_linha("100", "ANA")]}
    api["total"] = 7                       # o total mudou entre a leitura e o fechamento
    r = F.coletar(pausa=0, db_path=db)
    assert r["acrescentadas"] == 1 and r["conferida"] is False and r["diferenca_api"] == 6


def test_csv_que_nao_e_o_esperado_vira_none():
    class R:
        status_code = 200
        content = "<html>erro</html>".encode()

    class C:
        def get(self, *a, **k):
            return R()
    assert F._csv(C(), 2026, 1, {"codCargo": 1}) is None


def test_num_e_id():
    assert F._num("19.681,33") == 19681.33 and F._num("") == 0.0
    assert F._id("050959204-2") == "50959204" == F._id("50959204")
