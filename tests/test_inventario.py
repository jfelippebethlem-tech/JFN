# -*- coding: utf-8 -*-
"""Inventário de todo arquivo de cada nó (captura_007; dono 29/11/2026: «faça índices de tudo pra não se perder»).
Medido: três cópias antigas da fila de conferência na VM-1 guardavam 428 entradas dadas por perdidas — e nada dizia."""
from pathlib import Path

from tools import inventario as INV
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura


def _arq(p, corpo=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(corpo)
    return p


@precisa_pg
def test_varre_pula_instalacao_e_so_hasheia_banco(pg, tmp_path):  # noqa: F811
    con, _ = pg
    _arq(tmp_path / "JFN" / "data" / "backups" / "conferencia_opus_20261118.db", b"SQLite format 3")
    _arq(tmp_path / "JFN" / "relatorio.md")
    _arq(tmp_path / "JFN" / ".venv" / "lib" / "x.py")
    _arq(tmp_path / ".cache" / "pip" / "y.whl")
    r = INV.varrer(con, "vm1", [tmp_path], log=lambda *_: None)
    assert (r["arquivos"], r["hash"]) == (2, 1)
    achados = INV.buscar(con, "conferencia_opus")
    assert [x["caminho"].endswith("conferencia_opus_20261118.db") for x in achados] == [True]
    assert achados[0]["sha256"] and achados[0]["no"] == "vm1"
    assert INV.buscar(con, achados[0]["sha256"])[0]["caminho"] == achados[0]["caminho"]
    assert INV.buscar(con, ".venv") == []


@precisa_pg
def test_nao_rehasheia_o_que_nao_mudou_e_marca_o_que_sumiu(pg, tmp_path):  # noqa: F811
    con, _ = pg
    banco = _arq(tmp_path / "a.db", b"v1")
    _arq(tmp_path / "b.gz", b"gz")
    contas = []

    def hash_(p):
        contas.append(p.name)
        return "0" * 64
    INV.varrer(con, "vm2", [tmp_path], log=lambda *_: None, hash_=hash_)
    assert sorted(contas) == ["a.db", "b.gz"]
    contas.clear()
    (tmp_path / "b.gz").unlink()
    r = INV.varrer(con, "vm2", [tmp_path], log=lambda *_: None, hash_=hash_)
    assert contas == [] and r["sumidos"] == 1
    sumido = [x for x in INV.buscar(con, "b.gz")]
    assert sumido and sumido[0]["sumido_em"]
    assert INV.buscar(con, "a.db")[0]["sumido_em"] is None and banco.exists()


@precisa_pg
def test_nota_do_vault_resume_por_no_e_lista_bancos(pg, tmp_path):  # noqa: F811
    con, _ = pg
    _arq(tmp_path / "dados" / "snapshot-20261124" / "conferencia_opus.db", b"SQLite format 3")
    INV.varrer(con, "itcampo-hd", [tmp_path / "dados"], log=lambda *_: None)
    texto = INV.nota(con, tmp_path / "ONDE.md").read_text(encoding="utf-8")
    assert "| itcampo-hd | 1 |" in texto and "conferencia_opus.db" in texto
    assert "python -m tools.inventario buscar" in texto


@precisa_pg
def test_lote_a_lote_e_sumido_so_sob_a_raiz_varrida(pg, tmp_path, monkeypatch):  # noqa: F811
    """9/12/2026: o varrer carregava o inventário inteiro do nó (1,95 mi de linhas na VM-1) e morria por OOM no teto
    de 1 GB. Agora compara lote a lote; o «sumido» vem do visto_em anterior ao início, e só sob a raiz varrida."""
    con, _ = pg
    monkeypatch.setattr(INV, "LOTE", 1)
    a, b = tmp_path / "a", tmp_path / "b"
    _arq(a / "1.db", b"1")
    _arq(a / "2.db", b"2")
    _arq(b / "fora.db", b"3")
    INV.varrer(con, "vm1", [a, b], log=lambda *_: None, hash_=lambda p: "0" * 64)
    (a / "2.db").unlink()
    (b / "fora.db").unlink()                         # sumiu, mas a raiz b não é varrida desta vez
    r = INV.varrer(con, "vm1", [a], log=lambda *_: None, hash_=lambda p: "0" * 64)
    assert (r["arquivos"], r["novos"], r["sumidos"]) == (1, 0, 1)
    assert INV.buscar(con, "2.db")[0]["sumido_em"] and INV.buscar(con, "fora.db")[0]["sumido_em"] is None


@precisa_pg
def test_raiz_que_deixou_de_ser_varrida_sai_do_indice(pg, tmp_path):  # noqa: F811
    """21/12/2026: HD1 aposentado seguia com 413 mil linhas vivas."""
    con, _ = pg
    (tmp_path / "a.txt").write_text("x")
    for cam, dias in (("/mnt/d/velho.db", 18), ("/outra/raiz/recente.db", 3)):
        con.execute("INSERT INTO inventario_arquivo(no, caminho, bytes, mtime, visto_em) VALUES "
                    "('n1', %s, 1, now(), now() - make_interval(days => %s))", (cam, dias))
    INV.varrer(con, "n1", [tmp_path], log=lambda *_: None)
    vivos = {c for (c,) in con.execute("SELECT caminho FROM inventario_arquivo WHERE no = 'n1' AND sumido_em IS NULL")}
    assert vivos == {str(tmp_path / "a.txt"), "/outra/raiz/recente.db"}


@precisa_pg
def test_nao_segura_transacao_enquanto_calcula_o_sha(pg, tmp_path):  # noqa: F811
    """24/12/2026: sha de pacote grande levava horas com a transação parada; a conexão caía e o inventário falhava."""
    from psycopg.pq import TransactionStatus
    con, _ = pg
    _arq(tmp_path / "a.db", b"v1")
    estados = []

    def hash_(_p):
        estados.append(con.info.transaction_status)
        return "0" * 64
    INV.varrer(con, "vm2", [tmp_path], log=lambda *_: None, hash_=hash_)
    assert estados == [TransactionStatus.IDLE]


@precisa_pg
def test_conexao_perdida_durante_o_sha_reabre_e_grava_o_lote(pg, tmp_path):  # noqa: F811
    import psycopg
    import pytest
    con, _ = pg
    esquema = con.execute("SHOW search_path").fetchone()[0]
    con.commit()
    _arq(tmp_path / "a.db", b"v1")

    def nova():
        c = psycopg.connect(con.info.dsn, password=con.info.password)
        c.execute("SELECT set_config('search_path', %s, false)", (esquema,))
        c.commit()
        return c

    def cai(c):
        def hash_(_p):
            con.execute("SELECT pg_terminate_backend(%s)", (c.info.backend_pid,))
            con.commit()
            return "0" * 64
        return hash_
    c = nova()
    r = INV.varrer(c, "vm2", [tmp_path], log=lambda *_: None, hash_=cai(c), reabrir=nova)
    assert r["hash"] == 1 and INV.buscar(con, "a.db")[0]["sha256"] == "0" * 64
    (tmp_path / "b.db").write_bytes(b"v2")
    c = nova()
    with pytest.raises(psycopg.OperationalError):           # sem como reabrir, o erro aparece
        INV.varrer(c, "vm2", [tmp_path], log=lambda *_: None, hash_=cai(c))


@precisa_pg
def test_pasta_sem_mudanca_nao_e_relida_e_o_que_saiu_e_marcado(pg, tmp_path):  # noqa: F811
    """29/12/2026: o inventário do HD2 perguntava por 775 mil arquivos todo dia e morria no limite de 4 h."""
    import shutil
    con, _ = pg
    raiz, est = tmp_path / "hd", tmp_path / "estado.json"
    for n in ("a/x/1.pdf", "a/x/2.pdf", "b/3.pdf", "c/4.pdf"):
        (raiz / n).parent.mkdir(parents=True, exist_ok=True)
        (raiz / n).write_bytes(b"%PDF")

    def varre():
        return INV.varrer(con, "hd", [raiz], log=lambda *_: None, pastas=INV.Pastas(est))
    vivos = lambda: {Path(c).name for c, in con.execute(  # noqa: E731
        "SELECT caminho FROM inventario_arquivo WHERE no='hd' AND sumido_em IS NULL")}
    assert varre()["arquivos"] == 4 and vivos() == {"1.pdf", "2.pdf", "3.pdf", "4.pdf"}
    r = varre()
    assert (r["arquivos"], r["relidas"], r["sumidos"], r["pastas"]) == (0, 0, 0, 5) and len(vivos()) == 4
    (raiz / "a/x/2.pdf").unlink()                       # sai um arquivo de uma pasta funda, entra outro, some uma pasta
    (raiz / "a/x/5.pdf").write_bytes(b"%PDF")
    shutil.rmtree(raiz / "c")
    r = varre()
    assert r["arquivos"] == 2 and r["sumidos"] == 2 and vivos() == {"1.pdf", "5.pdf", "3.pdf"}


def test_pacote_da_porta_nao_e_relido_para_o_sha():
    assert not INV.merece_hash(Path("/mnt/f/JFN-Frio/porta/frio/vm3/lote.tar"))
    assert INV.merece_hash(Path("/mnt/f/backup/base.db"))
