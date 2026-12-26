"""26/12/2026: o ofício de requisição saía de marca de restrito sem leitura nenhuma; 7 de 17 relidas abriram.
No mesmo dia, 21 de 40 marcas com duas ou mais leituras também abriram: só a recusa do SEI ao E2 é prova."""
from datetime import datetime, timezone

from tools import sei_inventario_captura as I


def test_so_vai_a_oficio_o_que_o_sei_recusou():
    reg = {k * 16: {"n_leituras": n, "fonte": "sei_restritos:x"} for k, n in (("1", 0), ("2", 2), ("3", 5), ("4", 0))}
    m = I.marca_de_sigilo(reg, {"3" * 16: "aberto", "4" * 16: "restrito", "5" * 16: "restrito", "6" * 16: "aberto"})
    assert {k[0]: v[0] for k, v in m.items()} == {"1": None, "2": None, "3": None, "4": 1, "5": 1}
    assert "a reconferir" in m["1" * 16][1]


def test_leitura_mais_nova_vence():
    t = lambda d: datetime(2026, 12, d, tzinfo=timezone.utc)  # noqa: E731

    class Pg:
        def execute(self, sql):
            return iter([("080001/000001/2025", t(20), "aberto"), ("080001/000001/2025", t(10), "restrito"),
                         ("080001/000002/2025", t(10), "aberto"), ("080001/000002/2025", t(20), "restrito"), ("lixo", t(1), "aberto")])
    assert I.leitura_nativa(Pg()) == {"0800010000012025": "aberto", "0800010000022025": "restrito"}


def test_cadeado_do_cache_antigo_sai_do_oficio():
    """26/12/2026: 62 processos seguiam nas minutas pelo cadeado do leitor antigo, 17 deles entre os que ninguém provou restritos."""
    import sqlite3
    from compliance_agent.reporting.requisicao import minutas
    con = sqlite3.connect(":memory:")
    I.init_schema(con)
    con.executemany("INSERT INTO sei_sigilo(numero_sei, cadeado, fonte) VALUES (?,?,?)", [
        ("SEI-270006/005928/2024", 1, "cdp_SEI_270006_005928_2024.json.zst"), ("SEI-270006/000001/2024", 1, "E2: SEI respondeu RESTRITO"),
        ("SEI-270006/000002/2024", 0, "cdp_x.json")])
    assert I.so_a_recusa_vai_a_oficio(con) == 1
    assert [p["numero"] for m in minutas(con) for p in m["restritos"]] == ["SEI-270006/000001/2024"]
