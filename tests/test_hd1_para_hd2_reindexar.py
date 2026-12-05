"""tools/hd1_para_hd2_reindexar — só acrescenta `hd2` conferida pelo md5 do manifesto (5/12/2026)."""
import json
import sqlite3

from tools import hd1_para_hd2_reindexar as R


def _con():
    con = sqlite3.connect(":memory:")
    con.executescript(
        "CREATE TABLE unidades(chave TEXT PRIMARY KEY, md5 TEXT);"
        "CREATE TABLE copias(chave TEXT, destino TEXT, url TEXT, status TEXT, hash_tipo TEXT, hash TEXT, bytes INTEGER,"
        " enviado_em TEXT, conferido_em TEXT, ciclo_conferido TEXT, detalhe TEXT, PRIMARY KEY(chave, destino));"
        "CREATE TABLE journal(quando, maquina, ciclo, acao, alvo, detalhe);")
    for k, md5 in (("a", "m1"), ("b", "m2"), ("c", "m3"), ("d", "m4")):
        con.execute("INSERT INTO unidades VALUES(?,?)", (k, md5))
        con.execute("INSERT INTO copias(chave, destino, url, status, bytes) VALUES(?,?,?,?,?)",
                    (k, "hd", f"hd:frio/{k}", "ok", 10))
    con.execute("INSERT INTO copias(chave, destino, url, status, hash, bytes) VALUES('d','hd2','hd2:frio/d','ok','x',10)")
    return con


def test_so_conferido_pelo_md5_entra_e_nada_e_sobrescrito(tmp_path):
    man = tmp_path / "m.jsonl"
    man.write_text("\n".join(json.dumps(r) for r in (
        {"de": "D:/JFN-Frio/porta/frio/a", "md5": "m1", "bytes": 10, "estado": "copiado", "em": "t"},
        {"de": "D:/JFN-Frio/porta/frio/b", "md5": "ERRADO", "bytes": 10, "estado": "copiado", "em": "t"},
        {"de": "D:/JFN-Frio/porta/frio/d", "md5": "m4", "bytes": 10, "estado": "ja_igual", "em": "t"})) + "\n{cort")
    con = _con()
    plano = R.planejar(con, R.ler_manifesto(man))
    assert [n[0] for n in plano["novas"]] == ["a"]
    assert [d["chave"] for d in plano["divergentes"]] == ["b"] and plano["sem_manifesto"] == ["c"]
    assert plano["ja_tinha_hd2"] == 1
    assert R.aplicar(con, plano, "agora", "vm2") == 1
    assert con.execute("SELECT url, status, hash FROM copias WHERE chave='a' AND destino='hd2'").fetchone() == \
        ("hd2:frio/a", "ok", "m1")
    assert con.execute("SELECT hash FROM copias WHERE chave='d' AND destino='hd2'").fetchone() == ("x",)
    assert con.execute("SELECT count(*) FROM journal").fetchone() == (1,)


def test_aposentar_hd1_so_onde_ha_hd2(tmp_path):
    con = _con()
    con.execute("INSERT INTO copias(chave, destino, url, status) VALUES('a','hd2','hd2:frio/a','ok')")
    r = R.aposentar_hd1(con, "agora", "vm1")
    assert r["aposentadas"] == 2 and r["sem_hd2"] == 2                     # a e d têm hd2; b e c não
    st = dict(con.execute("SELECT chave, status FROM copias WHERE destino='hd'").fetchall())
    assert st == {"a": "hd1_esvaziado", "b": "ok", "c": "ok", "d": "hd1_esvaziado"}
