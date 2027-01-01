# -*- coding: utf-8 -*-
"""Original capturado sem lugar em índice nenhum (dono, 01/01/2027)."""
import hashlib

from compliance_agent.aplicacao.estagios import binario_onde as BO
from tests.fluxo_pg import precisa_pg
from tests.test_arquivar_pacote import porta  # noqa: F401 — HD2 de mentira
from tests.test_estagio_arvore import pg  # noqa: F401
from tools import originais_sem_lugar as O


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


def test_achado_na_guarda_e_registrado_e_so_o_que_faltou_e_pedido():
    sha, con, pedidos = "a" * 64, _Con(), []
    arquivados = []
    r = O.procurar(con, [("1/2/2026", "sei:1", sha, None), ("1/2/2026", "sei:2", "f" * 64, None), ("9/9/2026", "sei:3", "e" * 64, 1.0)],
                   guardados=lambda p: iter([(sha, "vm3", "/la/a.pdf", 2)]), pedir=lambda c, p, ds: pedidos.append((p, ds)),
                   arquivar=lambda c, *a: arquivados.append(a))
    assert arquivados == [("1/2/2026", "sei:1", sha)]
    assert (r["achados"], r["pedidos"]) == (1, 1) and pedidos == [("1/2/2026", ["sei:2"])]
    assert "INSERT INTO binario_onde" in con.sql[0][0] and con.sql[0][1][:3] == (sha, "vm3", "/la/a.pdf")


def test_guarda_que_nao_respondeu_inteira_nao_prova_falta():
    def quebra(p):
        raise RuntimeError("HD2 desligado")
        yield
    pedidos = []
    r = O.procurar(_Con(), [("1/2/2026", "sei:1", "f" * 64, None)], guardados=quebra, pedir=lambda *a: pedidos.append(a))
    assert r["incompletos"] == 1 and r["pedidos"] == 0 and pedidos == []


def test_sem_tempo_e_dito_e_nada_e_pedido():
    t = iter([0, 10])
    r = O.procurar(_Con(), [("1/2/2026", "sei:1", "f" * 64, None)], guardados=lambda p: iter(()), pedir=None, segundos=5, relogio=lambda: next(t))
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


def _guardar(AR, raiz, chave, membros, tipo="pacote", url="hd2:frio/{}", status="ok"):
    import io
    import tarfile
    f = raiz / "hd2" / "porta" / "frio" / chave
    f.parent.mkdir(parents=True, exist_ok=True)
    if tipo == "pacote":
        with tarfile.open(f, "w") as t:
            for nome, corpo in membros:
                i = tarfile.TarInfo(nome)
                i.size = len(corpo)
                t.addfile(i, io.BytesIO(corpo))
    else:
        f.write_bytes(membros[0][1])
    c = AR.conectar(AR.caminho_indice())
    c.execute("INSERT INTO unidades(chave, tipo) VALUES (?, ?)", (chave, tipo))
    c.execute("INSERT INTO copias(chave, destino, url, status) VALUES (?, 'hd2', ?, ?)", (chave, url.format(chave), status))
    for nome, corpo in membros:
        c.execute("INSERT INTO membros(maquina, caminho, chave, nome, bytes, md5, processo) VALUES ('vm3', ?, ?, ?, ?, ?, '1/2/2026')",
                  (f"/la/{nome}", chave, nome, len(corpo), hashlib.md5(corpo).hexdigest()))
    c.commit()
    c.close()


def test_le_dentro_do_pacote_sem_extrair_nada(porta):  # noqa: F811
    """01/01/2027: extrair levava 11 min por processo e encheu o C: do it-campo."""
    import pytest

    from compliance_agent import armazenamento as AR
    _guardar(AR, porta, "a.tar", [("001.pdf", b"um"), ("002.pdf", b"dois"), ("manifest.json", b"{}")])
    _guardar(AR, porta, "b.pdf", [("003.pdf", b"tres")], tipo="arquivo")
    sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
    assert sorted(O.na_guarda("1/2/2026")) == sorted([(sha(b"um"), "vm3", "/la/001.pdf", 2), (sha(b"dois"), "vm3", "/la/002.pdf", 4),
                                                      (sha(b"tres"), "vm3", "/la/003.pdf", 4)])
    assert not [p for p in (porta / "jfn-frio").rglob("*") if p.is_file()] if (porta / "jfn-frio").exists() else True
    _guardar(AR, porta, "c.pdf", [("004.pdf", b"quatro")], tipo="arquivo", url="gdrive:frio/{}")
    with pytest.raises(AR.Indisponivel, match="1 conteúdo"):                     # o que só está fora do HD2 não prova falta
        list(O.na_guarda("1/2/2026"))
