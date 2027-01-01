"""Virada do ano (31/12/2026): a entrada do painel procuraria 2027, sem nenhuma OB, e daria erro; a coleta das notas só conhecia 2026, 2025 e 2024."""
import asyncio
from datetime import date, datetime

from compliance_agent import materia_ob as M
from compliance_agent import siafe_agenda as A
from compliance_agent import siafe_runner as R
from tests.test_materia_ob import con  # noqa: F401 — a base de mentira da galáxia


def test_anos_do_siafe_acompanham_o_calendario():
    assert A.exercicios_siafe2(date(2026, 12, 31)) == "2026,2025,2024"
    assert A.exercicios_siafe2(date(2027, 1, 1)) == "2027,2026,2025,2024"


def test_galaxia_do_ano_novo_so_entra_na_primeira_ob(con):  # noqa: F811
    assert M.anos_com_ob(con, date(2027, 1, 1)) == [2026, 2025]
    col = [c[1] for c in con.execute("PRAGMA table_info(ob_orcamentaria_siafe)")]
    linha = dict(zip(col, con.execute("SELECT * FROM ob_orcamentaria_siafe WHERE valor > 0 AND status = 'Contabilizado'").fetchone()))
    linha.update(exercicio=2027, data_emissao_iso="2027-01-08", numero_ob="2027OB00001")
    con.execute(f"INSERT INTO ob_orcamentaria_siafe ({','.join(col)}) VALUES ({','.join('?' * len(col))})", [linha[c] for c in col])
    assert M.anos_com_ob(con, date(2027, 1, 8)) == [2027, 2026, 2025]


def _diario(monkeypatch, respostas, mes=1, dia=({"ok": True},), log=lambda m: None):
    from compliance_agent import siafe_ob_orcamentaria as O
    pedidos, dias = [], []

    class Relogio(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, mes, 1, 5, 0, tzinfo=tz)

    async def coletar(ano, maxn=0):
        pedidos.append(ano)
        return dict(respostas[ano])

    async def por_data(ano, d):
        dias.append((ano, d))
        return dict(dia[min(len(dias), len(dia)) - 1])

    async def pos(ano, minutos):
        return {"ok": True}
    from compliance_agent import correlacao_sei
    from compliance_agent.reporting import inteligencia
    monkeypatch.setattr(correlacao_sei, "correlacionar", lambda: {})
    monkeypatch.setattr(inteligencia, "atualizar_favorecido_resumo", lambda: {})
    for alvo, nome, v in ((O, "coletar", coletar), (O, "coletar_por_data", por_data), (O, "ingerir", lambda a, h, l: {"ingeridas": a}), (R, "datetime", Relogio),
                          (R, "_acquire", lambda q: True), (R, "_release", lambda: None), (R, "gravar_ultimo", lambda r: None),
                          (R, "ultimo_ok_iso", lambda: None), (R, "dias_a_verificar", lambda u: [1]), (R, "pos_coleta", pos), (R, "_log", log)):
        monkeypatch.setattr(alvo, nome, v)
    return asyncio.run(R.atualizar_diario()), pedidos, dias


def test_em_janeiro_sem_exercicio_novo_colhe_o_que_acabou_sem_alarme(monkeypatch):
    bom = {"ok": True, "n": 5}
    for fechado in ({"ok": False, "erro": "exercicio_bloqueado"}, {"ok": False, "erro": "exercicio_indisponivel"}, {"ok": True, "n": 0}):
        r, pedidos, dias = _diario(monkeypatch, {2027: fechado, 2026: bom})
        assert r["ok"] and r["exercicio"] == 2026 and pedidos == [2027, 2026] and dias == [(2026, "31/12/2026")]


def test_conferencia_do_dia_que_falha_fala_e_tenta_de_novo(monkeypatch):
    """1º/01/2027: 31/12 ficou com 0 OB, e a falha da conferência saía igual a «dia sem ordem»."""
    log, resp = [], {2027: {"ok": False, "erro": "exercicio_bloqueado"}, 2026: {"ok": True, "n": 5}}
    falhou, bom = {"ok": False, "etapa": "filtro_linha1", "erro": "x"}, {"ok": True, "estouro": False, "colhidas": 110}
    r, _, dias = _diario(monkeypatch, resp, dia=(falhou, bom), log=log.append)
    assert len(dias) == 2 and r["verificador_dias"]["31/12/2026"]["colhidas"] == 110
    assert any("filtro_linha1" in m for m in log) and any("'colhidas': 110" in m for m in log)


def test_exercicio_novo_aberto_colhe_os_dois(monkeypatch):
    r, pedidos, _ = _diario(monkeypatch, {2027: {"ok": True, "n": 3}, 2026: {"ok": True, "n": 9}})
    assert r["exercicio"] == 2027 and pedidos == [2027, 2026] and r["fechamento_ano_anterior"] == {"ingeridas": 2026}
    r, pedidos, _ = _diario(monkeypatch, {2027: {"ok": True, "n": 3}}, mes=2)
    assert pedidos == [2027] and "fechamento_ano_anterior" not in r


def test_rota_da_galaxia_por_ano(monkeypatch, tmp_path):
    import json

    from rotas import materia as W
    for a in (2026, 2025):
        (tmp_path / str(a)).mkdir()
        (tmp_path / str(a) / "meta.json").write_text(json.dumps({"ano": a, "versao": str(a)}))
    monkeypatch.setattr(M, "PASTA", tmp_path)
    monkeypatch.setattr(W, "_anos", lambda: [2026, 2025])
    le = lambda r: json.loads(r.body)                                                        # noqa: E731
    d = le(W.api_materia_meta())
    assert d["ano"] == 2026 and d["anos"] == [2026, 2025] and d["corrente"] == date.today().year
    assert le(W.api_materia_meta(2025))["ano"] == 2025
    assert W.api_materia_meta(2019).status_code == 404


def test_o_diario_continua_numa_sessao_so():
    """A sessão única do SIAFE vem do decorador: função nova no meio dos dois tirava a proteção do diário."""
    import inspect
    fonte = inspect.getsource(R)
    assert "@numa_sessao\nasync def atualizar_diario(" in fonte


def test_repasse_as_cidades_usa_o_ultimo_ano_com_dado(monkeypatch):
    import sqlite3

    from compliance_agent.territorio import agrega, base
    monkeypatch.setattr(base, "agora", lambda: "2027-01-01T08:00:00")
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE territorio_repasse(ano_mes TEXT, valor REAL)")
    soma = lambda: c.execute(f"SELECT SUM(valor) FROM territorio_repasse WHERE {agrega.filtro_repasse('vigentes')}").fetchone()[0]  # noqa: E731
    c.executemany("INSERT INTO territorio_repasse VALUES(?,?)", [("2025-12", 1.0), ("2026-01", 2.0), ("2026-12", 4.0)])
    assert soma() == 6.0
    c.execute("INSERT INTO territorio_repasse VALUES('2027-01', 8.0)")
    assert soma() == 8.0
