# -*- coding: utf-8 -*-
"""31/12/2026 — o que as regras provam chega à perícia; caso lido sem regra que o acenda vira cobrança; conserto pronto não se perde."""
import json
import sqlite3
import subprocess

from compliance_agent import sinais_regras as SR


def _acervo(tmp_path):
    p = tmp_path / "data" / "padroes"
    p.mkdir(parents=True)
    ach = {"processo": "SEI-080002/021371/2026", "grau": "forte", "prova": "doc 45: igual em 9 de 9 postos (ver 111111/222222/2020)",
           "porque": "não prova sobrepreço. Inocentes não excluídas: referência de contrato anterior"}
    (p / "a.json").write_text(json.dumps({"id": "a", "achados": [ach, ach, {"processo": None}, {**ach, "prova": "outra", "grau": "fraco"}]}))
    (p / "_cache.json").write_text("{}")
    (p / "quebrado.json").write_text("{")
    con = sqlite3.connect(tmp_path / "data" / "achados.db")
    con.execute("CREATE TABLE achado_detector(processo, detector, score, status, motivo, explicacao_inocente, gerado_em)")
    con.executemany("INSERT INTO achado_detector VALUES(?,?,?,?,?,?,?)", [
        ("SEI-080002/021371/2026", "C2", 0.9, "confirmado", "motivo", "inocente", "2026-12-30"),
        ("SEI-080002/021371/2026", "C6", 0.9, "descartado", "não é sinal", "", ""), ("", "P7", 1, "confirmado", "sem processo", "", "")])
    con.commit()
    con.close()
    return tmp_path


def test_le_so_o_processo_do_achado_sem_repetir_e_so_o_confirmado(tmp_path):
    r = _acervo(tmp_path) / "data"
    a, lidas = SR.dos_padroes(r / "padroes")
    assert lidas == {"a"}                                       # o ilegível não conta como lido: fica o que já estava publicado
    b, det = SR.dos_detectores(r / "achados.db")
    assert det == {"C2", "C6", "P7"} and [x[1] for x in b] == ["C2"]
    linhas = SR.numerar(a + b)
    assert {x[0] for x in linhas} == {"0800020213712026"}       # o número citado na prova não vira processo do achado
    assert [(x[1], x[2], x[3]) for x in linhas] == [("C2", 1, 3), ("a", 1, 3), ("a", 2, 1)]
    assert linhas[1][5] == "referência de contrato anterior"


class _Con:
    def __init__(self, existe):
        self.existe = existe

    def execute(self, sql, args=()):
        self.sql = sql
        return self

    def fetchone(self):
        return ("t",) if self.existe else (None,)

    def fetchall(self):
        return [("a", 3, "prova", "inocente"), ("b", 1, "fraca", None)]


def test_formato_dos_sinais_do_e10_e_tabela_ausente():
    s = SR.do_processo("SEI-080002/021371/2026", _Con(True))
    assert s[0] == {"detector": "regra.a", "estado": "INDICIO", "resumo": "prova", "hipoteses_inocentes": ["inocente"]}
    assert s[1]["estado"] == "INCERTO" and s[1]["hipoteses_inocentes"] == []
    assert SR.do_processo("SEI-080002/021371/2026", _Con(False)) == [] and SR.do_processo("", _Con(True)) == []


def test_caso_sem_regra_e_cobrado_e_o_coberto_nao():
    from tools.automelhoria_geral import casos_sem_regra
    fm = {"esfera": "estadual", "grau": "🔴 indício", "data": "2026-12-30"}
    t = "autos 080002/000001/2026 e 080002/000002/2026"
    notas = [("apagado", t, fm), ("aceso", "080002/000002/2026", fm), ("declarado", t, {**fm, "regra": "r1"}),
             ("regra-inexistente", t, {**fm, "regra": "nao_existe"}), ("nao-generaliza", t, {**fm, "sem_regra": "fato único"}),
             ("fserj-tac-x", t, fm), ("municipal", t, {**fm, "esfera": "municipal"}), ("verde", t, {**fm, "grau": "🟢"}),
             ("sem-processo", "nada", fm)]
    r = casos_sem_regra(notas, {"0800020000022026": {"r1"}}, {"r1"})
    assert {c["caso"] for c in r} == {"apagado", "regra-inexistente"}


def test_corrida_refaz_e_push_demorado_nao_vira_nao_aplicado(tmp_path, monkeypatch):
    import tools.automelhoria_executor as E
    from tests.test_automelhoria_executor import _portao, _repo_com_branch
    repo, wt_base, g = _repo_com_branch(tmp_path)
    monkeypatch.setattr(E, "WT_BASE", wt_base)
    monkeypatch.setattr(E, "PY", _portao(tmp_path, 0))
    base, chamadas = g("rev-parse", "main", cwd=repo), []
    monkeypatch.setattr(E, "_base_publicada", lambda _r: chamadas.append(1) or ("0" * 40 if len(chamadas) == 2 else base))
    ok = E._ok

    def lento(*a, **k):
        if a[:2] == ("git", "push"):
            raise subprocess.TimeoutExpired(a, 1)
        return ok(*a, **k)
    monkeypatch.setattr(E, "_ok", lento)
    ledger = {"x": {"branch": "automelhoria/item-1", "criterio": "forte: 1", "aplicacao": {"aplicado": False}},
              "y": {"branch": "automelhoria/sumiu", "criterio": "forte: 1"}, "z": {"branch": "automelhoria/item-1", "criterio": "FRACO"}}
    assert E.reaplicar(ledger, repo) == 1 and len(chamadas) == 4
    assert ledger["x"]["aplicacao"]["aplicado"] and "PUSH falhou" in ledger["x"]["aplicacao"]["motivo"]
    assert (repo / "b.txt").exists() and E.pendentes(ledger, repo) == []
