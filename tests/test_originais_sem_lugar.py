# -*- coding: utf-8 -*-
"""Original capturado sem lugar em índice nenhum (dono, 01/01/2027)."""
import hashlib

from compliance_agent.aplicacao.estagios import binario_onde as BO
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_arvore import pg  # noqa: F401
from tools import originais_sem_lugar as O


def _arq(p, corpo):
    p.write_bytes(corpo)
    return hashlib.sha256(corpo).hexdigest()


def _versao(con, doc, sha, quando="now()"):
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, hash_de, vista_em) VALUES ('1/2/2026', %s, %s, 0, 'sei:e3', 'binario', "
                + quando + ")", (doc, sha))


@precisa_pg
def test_lista_so_o_documento_sem_nenhuma_versao_guardada(pg):  # noqa: F811
    con, _ = pg
    con.execute("CREATE TABLE IF NOT EXISTS arquivamento (processo text, doc_id text, sha256 text)")
    con.execute("INSERT INTO documentos(processo, doc_id, visto_em) SELECT '1/2/2026', x, now() FROM unnest(ARRAY['sei:1','sei:2','sei:3']) x")
    _versao(con, "sei:1", "a" * 64)                                     # sem lugar
    _versao(con, "sei:2", "b" * 64, "now() - interval '1 day'")         # antiga sem lugar, mas a nova está guardada
    _versao(con, "sei:2", "c" * 64)
    _versao(con, "sei:3", "d" * 64)                                     # guardada
    for s in ("c" * 64, "d" * 64):
        BO.registrar(con, s, "vm2", f"/x/{s[:3]}.pdf", "e3")
    assert [x[:3] for x in O.listar(con)] == [("1/2/2026", "sei:1", "a" * 64)]


class _Con:
    def __init__(self):
        self.sql = []

    def execute(self, sql, par=()):
        self.sql.append((sql, par))


def test_achado_na_guarda_e_registrado_e_so_o_que_faltou_e_pedido(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_NO", "itcampo")
    sha, con, pedidos = _arq(tmp_path / "a.pdf", b"um"), _Con(), []
    arquivados = []
    r = O.procurar(con, [("1/2/2026", "sei:1", sha, None), ("1/2/2026", "sei:2", "f" * 64, None), ("9/9/2026", "sei:3", "e" * 64, 1.0)],
                   guardados=lambda p: iter([tmp_path / "a.pdf"]), pedir=lambda c, p, ds: pedidos.append((p, ds)),
                   arquivar=lambda c, *a: arquivados.append(a), livre=lambda: 99)
    assert arquivados == [("1/2/2026", "sei:1", sha)]
    assert (r["achados"], r["pedidos"]) == (1, 1) and pedidos == [("1/2/2026", ["sei:2"])]
    assert "INSERT INTO binario_onde" in con.sql[0][0] and con.sql[0][1][0] == sha


def test_guarda_que_nao_respondeu_inteira_nao_prova_falta():
    def quebra(p):
        raise RuntimeError("HD2 desligado")
        yield
    pedidos = []
    r = O.procurar(_Con(), [("1/2/2026", "sei:1", "f" * 64, None)], guardados=quebra, pedir=lambda *a: pedidos.append(a), livre=lambda: 99)
    assert r["incompletos"] == 1 and r["pedidos"] == 0 and pedidos == []


def test_sem_tempo_e_dito_e_nada_e_pedido():
    t = iter([0, 10])
    r = O.procurar(_Con(), [("1/2/2026", "sei:1", "f" * 64, None)], guardados=lambda p: iter(()), pedir=None, segundos=5, relogio=lambda: next(t), livre=lambda: 99)
    assert r["sem_tempo"] == 1 and r["pedidos"] == 0


def test_sensor_abre_item_enquanto_houver_documento_sem_pedido():
    from tools.automelhoria_geral import avaliar_originais
    assert avaliar_originais({"documentos": 5, "processos": 2, "recaptura_pedida": 5, "pedida_sem_resposta": 0}) == []
    item, = avaliar_originais({"documentos": 5, "processos": 2, "recaptura_pedida": 1, "pedida_sem_resposta": 0, "exemplos": [["1/2/2026", "sei:1"]]})
    assert "4 documento" in item["titulo"]
    item, = avaliar_originais({"documentos": 5, "processos": 2, "recaptura_pedida": 5, "pedida_sem_resposta": 3})
    assert "3 pedido" in item["titulo"]


def test_resumo_conta_pedido_sem_resposta():
    assert O.resumo([("1/2/2026", "a", "x", None), ("1/2/2026", "b", "y", 1.0), ("3/4/2026", "c", "z", 9.0)]) == {
        "documentos": 3, "processos": 2, "recaptura_pedida": 2, "pedida_sem_resposta": 1}


def test_disco_cheio_para_a_procura_e_nao_vira_pedido(tmp_path):
    """01/01/2027: a procura trouxe pacotes do HD2 até encher o C: do it-campo."""
    abertos = []
    def guardados(p):
        abertos.append(p)
        yield tmp_path / "a.pdf"
    _arq(tmp_path / "a.pdf", b"um")
    linhas = [("1/2/2026", "sei:1", "f" * 64, None)]
    assert O.procurar(_Con(), linhas, guardados=guardados, pedir=None, livre=lambda: 10)["sem_espaco"] == 1 and abertos == []
    espaco = iter([99, 10])
    r = O.procurar(_Con(), linhas, guardados=guardados, pedir=None, livre=lambda: next(espaco))
    assert r["sem_espaco"] == 1 and r["pedidos"] == 0


def test_tira_do_cache_so_o_que_ela_mesma_trouxe(tmp_path):
    base = tmp_path / "jfn-frio" / "conteudo"
    base.mkdir(parents=True)
    _arq(base / "antigo.pdf", b"antigo")
    def guardados(p):
        yield base / "antigo.pdf"
        _arq(base / "novo.pdf", b"novo")
        yield base / "novo.pdf"
    import time
    time.sleep(.05)
    O.procurar(_Con(), [("1/2/2026", "sei:1", "f" * 64, None)], guardados=guardados, pedir=lambda *a: None, livre=lambda: 99)
    assert [x.name for x in base.iterdir()] == ["antigo.pdf"]


def test_hd2_desligado_e_espaco_zero(monkeypatch):
    monkeypatch.setenv("JFN_CACHE_FRIO", "/mnt/f/JFN-Frio/_procura/jfn-frio")
    monkeypatch.setattr(O.os.path, "ismount", lambda p: False)
    assert O.livre_gb() == 0.0
