# -*- coding: utf-8 -*-
"""E7 `arquivar` (O3.4): NÃO APAGA SEM HASH (cópia sem o md5 local ⇒ o original fica e o efeito falha), nada que o
E5 ainda precisa sai da VM-2 (página escaneada sem OCR terminado; item na fila legada de OCR), o arquivo tem de ser a
versão, apagar só a pedido, idempotência (o já arquivado é `ja_arquivado`) e efeito que confere no índice. Destino
FALSO (a porta única de verdade sobe para a nuvem: nunca em teste)."""
import pytest

from compliance_agent.aplicacao.estagios import ErroPermanente, estagio_de
from compliance_agent.aplicacao.estagios import arquivar as E7
from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.aplicacao.estagios import texto as T
from tests.fluxo_pg import DSN, precisa_pg
from tests.test_estagio_ocr import Falso
from tests.test_estagio_texto import PROC, ctx, pdf_de, pg, rodar_e4  # noqa: F401 — fixture do esquema temporário


class NuvemFalsa:
    nome = "teste"

    def __init__(self, corromper=False, fora=False):
        self.guardado, self.corromper, self.fora, self.apagados = {}, corromper, fora, []

    def guardar(self, arquivo):
        if self.fora:
            raise RuntimeError("nuvem fora do ar — fica quente")
        md5 = E7.md5_arquivo(arquivo)
        chave = f"vm2/{arquivo.name}"
        self.guardado[chave] = "0" * 32 if self.corromper else md5         # cópia que não bate com o local
        return {"chave": chave, "md5": self.guardado[chave], "copias": {"gdrive": "ok"}}

    def conferir(self, chave, md5):
        return self.guardado.get(chave) == md5

    def registrar_apagado(self, chave, arquivo):
        self.apagados.append(chave)


def _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch, ficha=1, legada=(), **extra):
    monkeypatch.setattr(E7, "obter_destino", lambda: nuvem)
    monkeypatch.setattr(E7, "obter_fila_legada", lambda: set(legada))
    c = ctx("arquivar", "sei:111", sha, ficha)
    pl = {"processo": PROC, "doc_id": "sei:111", "sha256": sha, "arquivo": str(pdf), "dsn": DSN, "esquema": nome,
          "raiz_texto": str(tmp_path / "texto"), **extra}
    r = E7._handler(pl, c)
    return r, E7._efeito(pl, c, r)


def test_registro():
    assert estagio_de("arquivar:x") is E7.ESTAGIO and E7.ESTAGIO.recursos == ["disco"]


@precisa_pg
def test_nao_apaga_sem_hash(pg, tmp_path, monkeypatch):  # noqa: F811
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    r, ok = _e7(nome, tmp_path, pdf, sha, NuvemFalsa(corromper=True), monkeypatch)
    assert not ok and pdf.is_file() and not r.efeito["apagado"] and r.eventos == []
    assert con.execute("SELECT count(*) FROM arquivamento").fetchone()[0] == 0
    with pytest.raises(RuntimeError, match="fica quente"):
        _e7(nome, tmp_path, pdf, sha, NuvemFalsa(fora=True), monkeypatch)
    assert pdf.is_file()


@precisa_pg
def test_escaneada_sem_ocr_nao_sai_e_depois_do_ocr_sai(pg, tmp_path, monkeypatch):  # noqa: F811
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa", "escaneada"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    with pytest.raises(E7.OcrPendente):
        _e7(nome, tmp_path, pdf, sha, NuvemFalsa(), monkeypatch)
    assert pdf.is_file()
    monkeypatch.setattr(O, "obter_executores", lambda no: (Falso("rapidocr", {2: "lido"}), None))
    pl = {"processo": PROC, "doc_id": "sei:111", "sha256": sha, "arquivo": str(pdf), "dsn": DSN, "esquema": nome,
          "raiz_texto": str(tmp_path / "texto")}
    assert O._efeito(pl, ctx("ocr", "sei:111", sha), O._handler(pl, ctx("ocr", "sei:111", sha)))
    nuvem = NuvemFalsa()
    r, ok = _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch)
    assert ok and r.efeito["apagado"] and not pdf.exists() and nuvem.apagados == [f"vm2/{pdf.name}"]
    assert r.efeito["liberado_bytes"] > 0 and r.eventos[0]["tipo"] == "arquivado"
    # idempotente: de novo, o original já saiu com cópia conferida
    r2, ok2 = _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch, ficha=2)
    assert ok2 and r2.efeito["ja_arquivado"]
    assert con.execute("SELECT count(*), bool_and(apagado) FROM arquivamento").fetchone() == (1, True)


@precisa_pg
def test_fila_legada_de_ocr_segura_o_original(pg, tmp_path, monkeypatch):  # noqa: F811
    _, nome = pg
    raiz = tmp_path / "frio"
    (raiz / "integra_270006_000236_2026").mkdir(parents=True)
    pdf = pdf_de(raiz / "integra_270006_000236_2026" / "007.pdf", ["escaneada"])
    monkeypatch.setenv(O.ENV_RAIZES, str(raiz))
    rel = "integra_270006_000236_2026/007.pdf"
    with pytest.raises(E7.OcrPendente, match="fila legada"):
        _e7(nome, tmp_path, pdf, "", NuvemFalsa(), monkeypatch, legada={rel}, rel=rel, arquivo=None)
    r, ok = _e7(nome, tmp_path, pdf, "", NuvemFalsa(), monkeypatch, rel=rel, arquivo=None, apagar=False)
    assert ok and pdf.is_file() and not r.efeito["apagado"] and r.efeito["sha256"] == T.sha256_arquivo(pdf)


@precisa_pg
def test_arquivo_que_nao_e_a_versao_e_permanente(pg, tmp_path, monkeypatch):  # noqa: F811
    _, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    pdf.write_bytes(pdf.read_bytes() + b"%outro")
    with pytest.raises(ErroPermanente):
        _e7(nome, tmp_path, pdf, sha, NuvemFalsa(), monkeypatch)
    assert pdf.is_file()


@precisa_pg
def test_insert_que_falha_nao_apaga_o_original(pg, tmp_path, monkeypatch):  # noqa: F811
    """Revisão de falhas caladas 1.4: o registro no PG vem ANTES do unlink — INSERT que falha deixa o original."""
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    con.execute("ALTER TABLE arquivamento ADD CONSTRAINT t_falha CHECK (false) NOT VALID")    # todo INSERT falha
    nuvem = NuvemFalsa()
    with pytest.raises(Exception, match="t_falha"):
        _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch)
    assert pdf.is_file() and nuvem.apagados == []


@precisa_pg
def test_retomada_termina_registro_apagado_false_cujo_arquivo_sumiu(pg, tmp_path, monkeypatch):  # noqa: F811
    """1.4: queda entre o unlink e o UPDATE deixa apagado=false sem arquivo; a retomada confere a cópia e termina."""
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    con.execute("ALTER TABLE arquivamento ADD CONSTRAINT t_falha CHECK (NOT apagado) NOT VALID")  # UPDATE falha
    nuvem = NuvemFalsa()
    with pytest.raises(Exception, match="t_falha"):
        _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch)
    assert not pdf.exists()
    assert con.execute("SELECT count(*), bool_or(apagado) FROM arquivamento").fetchone() == (1, False)
    con.execute("ALTER TABLE arquivamento DROP CONSTRAINT t_falha")
    # cópia que não confere: não marca
    with pytest.raises(RuntimeError, match="não confere"):
        _e7(nome, tmp_path, pdf, sha, NuvemFalsa(), monkeypatch, ficha=2)
    assert con.execute("SELECT bool_or(apagado) FROM arquivamento").fetchone() == (False,)
    r, ok = _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch, ficha=3)
    assert ok and r.efeito["ja_arquivado"] and r.efeito["apagado"]
    assert con.execute("SELECT count(*), bool_and(apagado) FROM arquivamento").fetchone() == (1, True)


def test_copia_basta_reobtivel_guardado_sob_a_politica_de_ontem(monkeypatch):
    # 4/12/2026: o re-obtível passou do Drive ao HD2 e 102 arquivamentos com o Drive conferido reprovavam na conferência
    from compliance_agent import armazenamento as AR
    from compliance_agent.aplicacao.estagios import arquivar as E7
    monkeypatch.setattr(AR, "POLITICA", {"reobtivel": (("hd2",),), "insubstituivel": (("gdrive",), ("b2", "r2"))})
    assert E7.copia_basta("reobtivel", {"gdrive"}) is True           # guardado ontem no Drive: seguro
    assert E7.copia_basta("reobtivel", {"hd2"}) is True
    assert E7.copia_basta("reobtivel", set()) is False                # nenhuma cópia: não
    assert E7.copia_basta("insubstituivel", {"gdrive"}) is False      # insubstituível: todas as vagas de hoje
    assert E7.copia_basta("insubstituivel", {"gdrive", "r2"}) is True


def test_rel_pula_a_copia_de_outra_versao_e_acha_a_certa_na_raiz_seguinte(tmp_path, monkeypatch):
    """4/12/2026: item legado (`rel`) — a 1ª raiz tem a RECAPTURA (outra versão) e a versão do job está no frio. O E7
    pegava a 1ª cópia e ia à quarentena («161.pdf não é a versão …»): 5 de 5 tinham a certa em arquivo_frio/HD.
    Mesma regra do `ocr.localizar_pdf` (3/12): cópia com sha errado é pulada, a busca segue."""
    quente, frio = tmp_path / "quente", tmp_path / "frio"
    rel = "integra_330001_000619_2026/161.pdf"
    for r, corpo in ((quente, b"%PDF recaptura"), (frio, b"%PDF versao do job")):
        (r / rel).parent.mkdir(parents=True)
        (r / rel).write_bytes(corpo)
    monkeypatch.setattr(O, "raizes_legado", lambda: [quente, frio])
    sha = T.sha256_arquivo(frio / rel)
    assert E7.localizar(None, "330001/000619/2026", "sei:134000311", sha, {"rel": rel}) == frio / rel
    # nenhuma cópia com o sha do job ⇒ None (não está no disco), nunca a cópia de outra versão
    assert E7.localizar(None, "330001/000619/2026", "sei:134000311", "0" * 64, {"rel": rel}) is None


def _indice(tmp_path, nome, caminho, status="ok"):
    import sqlite3
    db = tmp_path / nome
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE membros(maquina, caminho, chave, nome, bytes, md5, processo, cnpj, local_apagado_em)")
    c.execute("CREATE TABLE copias(chave, destino, url, status, conferido_em)")
    c.execute("INSERT INTO membros VALUES ('vm2', ?, 'k1', 'x.pdf', 10, 'abc', NULL, NULL, NULL)", (caminho,))
    c.execute("INSERT INTO copias VALUES ('k1', 'hd2', 'u', ?, NULL)", (status,))
    c.commit()
    c.close()
    return db


def test_legado_ja_guardado_por_outro_no_e_achado_no_indice_sincronizado(tmp_path):
    """8/12/2026: 121 jobs do E7 na quarentena «original não está no disco e não há arquivamento» — o PDF legado tinha
    sido guardado pelo zelador da VM-2 (índice vm2.db, cópia hd2 ok) e o OCR leu da porta; o E7 só olhava o disco."""
    rel = "integra_270006_012291_2024/054.pdf"
    vm2 = _indice(tmp_path, "vm2.db", f"/home/ubuntu/arquivo_frio/sei_cache/{rel}")
    achado = E7.na_porta_legado(rel, bancos=[_indice(tmp_path, "local.db", "/outro/caminho.pdf"), vm2])
    assert achado and achado["chave"] == "k1" and achado["indice"] == "vm2.db"
    assert E7.na_porta_legado("integra_270006_012291_2024/05.pdf", bancos=[vm2]) is None      # sufixo exato, com '/'


def test_legado_com_copia_que_nao_confere_nao_conta(tmp_path):
    rel = "integra_270006_012291_2024/054.pdf"
    assert E7.na_porta_legado(rel, bancos=[_indice(tmp_path, "vm2.db", f"/x/{rel}", status="falhou")]) is None


def test_conferir_do_ja_na_porta_nao_exige_registro_no_pg(tmp_path, monkeypatch):
    rel = "integra_270006_012291_2024/054.pdf"
    monkeypatch.setattr(E7, "na_porta_legado", lambda r, bancos=None: {"chave": "k1"} if r == rel else None)
    monkeypatch.setattr(O, "raizes_legado", lambda: [tmp_path / "raiz"])
    c = E7.conferir(None, {"ja_na_porta": True, "rel": rel})
    assert c["ok"] is True
    (tmp_path / "raiz" / rel).parent.mkdir(parents=True)
    (tmp_path / "raiz" / rel).write_bytes(b"%PDF")
    assert E7.conferir(None, {"ja_na_porta": True, "rel": rel})["ok"] is False   # o original reapareceu: o E7 tem trabalho


@precisa_pg
def test_ja_arquivado_por_outro_no_espera_o_dono_da_chave(pg, tmp_path, monkeypatch):  # noqa: F811
    """11/12/2026: a VM-2 arquivou e apagou; o retry caiu no it-campo, cuja cópia do índice da VM-2 estava velha — o
    idempotente devolvia a chave `vm2/…`, a conferência reprovava e 3 `arquivar` foram a falhou_efeito sem perda
    nenhuma. Chave de outro nó que não confere aqui ⇒ Adiado (o dono da chave confere); no próprio nó segue igual."""
    from compliance_agent.fluxo.fila import Adiado
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    nuvem = NuvemFalsa()
    r, ok = _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch)
    assert ok and r.efeito["apagado"]
    velho = NuvemFalsa()                                   # o índice da VM-2 visto do it-campo: sem a chave
    monkeypatch.setattr(E7, "obter_destino", lambda: velho)
    c = ctx("arquivar", "sei:111", sha, 2)
    c = type(c)(**{**c.__dict__, "no": "itcampo"})
    pl = {"processo": PROC, "doc_id": "sei:111", "sha256": sha, "arquivo": str(pdf), "dsn": DSN, "esquema": nome,
          "raiz_texto": str(tmp_path / "texto")}
    with pytest.raises(Adiado, match="vm2"):
        E7._handler(pl, c)
    r2, ok2 = _e7(nome, tmp_path, pdf, sha, nuvem, monkeypatch, ficha=3)   # no dono (vm2) segue idempotente
    assert ok2 and r2.efeito["ja_arquivado"]


def test_original_guardado_em_lote_pelo_zelador_e_reconhecido_pelo_sha(tmp_path, monkeypatch):
    """23/12/2026: 189 de 200 «não está no disco» estavam num tar da porta com cópia conferida (caminho exato)."""
    cam = "/home/ubuntu/JFN-worker/data/sei_cache/integra_080002_014105_2026/050.pdf"
    monkeypatch.setattr(E7.BO, "tamanhos", lambda con, sha: {})
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [("vm3", cam), ("itcampo", "/x/.cache/jfn-frio/050.pdf")])
    ok, ruim = _indice(tmp_path, "ok.db", cam), _indice(tmp_path, "ruim.db", cam, status="falhou")
    assert E7.na_porta_pelo_indice(None, "a" * 64, bancos=[ruim, ok])["chave"] == "k1"
    assert E7.na_porta_pelo_indice(None, "a" * 64, bancos=[ruim]) is None            # sem cópia conferida, não vale
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [("itcampo", "/x/.cache/jfn-frio/050.pdf")])
    assert E7.na_porta_pelo_indice(None, "a" * 64, bancos=[ok]) is None              # só cache não prova nada


def test_copia_registrada_que_nao_confere_vale_a_do_pacote_com_o_mesmo_conteudo(tmp_path, monkeypatch):
    """26/12/2026: 070002/005877/2024 sei:126983066 em quarentena por «original sumiu», com o conteúdo num pacote conferido."""
    cam = "/w/sei_cache/integra_070002_005877_2024/688.pdf"
    db = _indice(tmp_path, "ok.db", cam)
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [("vm3", cam)])
    assert E7.na_porta_pelo_indice(None, "a" * 64, bancos=[db], md5="abc")["chave"] == "k1"
    assert E7.na_porta_pelo_indice(None, "a" * 64, bancos=[db], md5="outro") is None      # mesmo nome, outro documento

    class Destino:
        nome = "porta_unica"

        def conferir(self, *_a):
            return False
    ja = {"md5": "abc", "bytes": 10, "chave": "vm2/x.pdf", "copias": {}, "origem": "/x.pdf", "apagado": False}
    for alvo, valor in {(E7, "obter_destino"): lambda: Destino(), (E7, "localizar"): lambda *a: None,
                        (E7, "registro"): lambda *a: ja, (T, "conectar"): lambda *a: type("C", (), {"close": lambda s: None})()}.items():
        monkeypatch.setattr(*alvo, valor)
    from compliance_agent import armazenamento as AR
    monkeypatch.setattr(AR, "bancos", lambda: [db])
    pl = {"processo": "070002/005877/2024", "doc_id": "sei:1", "sha256": "a" * 64}
    c = ctx("arquivar", "sei:1", "a" * 64)
    assert E7._handler(pl, c).efeito["ja_na_porta"] is True
    ja["md5"] = "outro"
    with pytest.raises(RuntimeError, match="sumiu do disco"):
        E7._handler(pl, c)


def test_so_resta_o_cache_e_o_indice_confirma_pelo_conteudo(tmp_path, monkeypatch):
    """24/12/2026: 106 de 128 presos já estavam guardados, em pacote de outra pasta: o md5 do conteúdo os encontra."""
    ok, ruim = _indice(tmp_path, "ok.db", "/outra/pasta/9.pdf"), _indice(tmp_path, "ruim.db", "/o/9.pdf", status="falhou")
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [("vm1", "/x/.cache/jfn-frio/conteudo/abc.pdf")])
    assert E7.na_porta_pelo_indice(None, "a" * 64, bancos=[ruim, ok])["chave"] == "k1"
    assert E7.na_porta_pelo_indice(None, "a" * 64, bancos=[ruim]) is None
    cam = tmp_path / ".cache/jfn-frio/home/x/9.pdf"
    cam.parent.mkdir(parents=True)
    cam.write_bytes(b"%PDF unico")
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [("vm1", str(cam))])
    sha = T.sha256_arquivo(cam)
    assert E7.copia_no_cache(None, sha) == cam and E7.copia_no_cache(None, "b" * 64) is None   # sha errado não prova
    monkeypatch.setattr(E7, "md5_arquivo", lambda p: "abc")
    assert E7.na_porta_pelo_indice(None, sha, bancos=[ok])["chave"] == "k1"
    assert E7.na_porta_pelo_indice(None, "b" * 64, bancos=[ok]) is None


@precisa_pg
def test_ultima_copia_no_cache_e_arquivada_e_nao_descartada(pg, tmp_path, monkeypatch):  # noqa: F811
    """24/12/2026: 21 presos só existiam no cache da porta, fora de todo índice: guardar, nunca largar no cache."""
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    cache = tmp_path / ".cache/jfn-frio/home/x/9.pdf"
    cache.parent.mkdir(parents=True)
    pdf.rename(cache)
    monkeypatch.setattr(E7, "localizar", lambda *a, **k: None)
    monkeypatch.setattr(E7, "na_porta_pelo_indice", lambda *a, **k: None)
    monkeypatch.setattr(E7.BO, "copias", lambda c, s: [])
    with pytest.raises(RuntimeError, match="não há arquivamento"):              # sem cópia em lugar nenhum: diz que falta
        _e7(nome, tmp_path, pdf, sha, NuvemFalsa(), monkeypatch)
    monkeypatch.setattr(E7.BO, "copias", lambda c, s: [("vm2", str(cache))])
    r, ok = _e7(nome, tmp_path, pdf, sha, NuvemFalsa(), monkeypatch, ficha=2)
    assert ok and r.efeito["conferido"] and r.efeito["origem"] == str(cache)


def test_original_ao_lado_da_copia_do_cache_e_achado(tmp_path, monkeypatch):
    """24/12/2026: 53 reprovados — o índice devolvia a cópia do cache primeiro e o original, no mesmo nó, passava por ausente."""
    from compliance_agent import armazenamento as AR
    frio, orig = tmp_path / ".cache/jfn-frio/9.pdf", tmp_path / "integra_1_2_2026/050.pdf"
    for p in (frio, orig):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"%PDF")
    sha = T.sha256_arquivo(orig)
    monkeypatch.setattr(AR, "cache_frio", lambda: tmp_path / ".cache/jfn-frio")
    monkeypatch.setattr(T, "localizar_binario", lambda *a, **k: frio)
    monkeypatch.setattr(E7.BO, "no_atual", lambda: "itcampo")
    monkeypatch.setattr(E7.BO, "copias", lambda con, s: [("itcampo", str(frio)), ("vm3", str(orig)), ("itcampo", str(orig))])
    assert E7.localizar(None, "1/2/2026", "sei:1", sha, {}) == orig
    orig.write_bytes(b"%PDF outro")                          # nome reaproveitado: não é o original
    assert E7.localizar(None, "1/2/2026", "sei:1", sha, {}) is None


def test_conferencia_do_achado_pelo_sha(tmp_path, monkeypatch):
    """24/12/2026: 60 reprovados sem perda — o mesmo PDF estava na pasta de OUTRO processo, que tem arquivamento próprio."""
    from compliance_agent import armazenamento as AR
    meu, irmao = tmp_path / "integra_1_2_2026/050.pdf", tmp_path / "integra_9_9_2026/050.pdf"
    monkeypatch.setattr(E7.BO, "tamanhos", lambda con, sha: {})
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [("vm3", str(meu)), ("vm3", str(irmao))])
    db = _indice(tmp_path, "i.db", str(meu))
    monkeypatch.setattr(AR, "bancos", lambda: [db])
    for p in (meu, irmao):
        p.parent.mkdir(parents=True)
    irmao.write_bytes(b"%PDF")
    ef = {"ja_na_porta": True, "sha256": T.sha256_arquivo(irmao), "processo": "1/2/2026"}
    assert E7.conferir(None, ef)["ok"] is True                # só o irmão tem o arquivo
    meu.write_bytes(b"%PDF outro conteudo")
    assert E7.conferir(None, ef)["ok"] is True                # nome reaproveitado pela recaptura não é o original
    meu.write_bytes(b"%PDF")
    assert E7.conferir(None, ef)["sem_original_local"] is False      # o original deste processo voltou: há o que liberar


def test_recaptura_no_lugar_do_legado_nao_e_o_original(tmp_path, monkeypatch):
    """26/12/2026: 4 arquivamentos reprovados 5 vezes: no caminho do item legado estava a recaptura, com outro conteúdo."""
    p = tmp_path / "integra_1_2_2026/001.pdf"
    p.parent.mkdir()
    p.write_bytes(b"%PDF recaptura")
    monkeypatch.setattr(E7, "na_porta_legado", lambda rel: {"chave": "x"})
    monkeypatch.setattr(E7.O, "raizes_legado", lambda: [tmp_path])
    ef = {"ja_na_porta": True, "rel": "integra_1_2_2026/001.pdf", "sha256": "0" * 64}
    assert E7.conferir(None, ef)["ok"] is True
    assert E7.conferir(None, ef | {"sha256": T.sha256_arquivo(p)})["sem_original_local"] is False
    assert E7.conferir(None, ef | {"sha256": ""})["sem_original_local"] is False      # sem sha não há como distinguir


def test_indice_ocupado_espera_sem_gastar_tentativa_e_outro_erro_do_indice_aparece(monkeypatch):
    import sqlite3
    from types import SimpleNamespace

    from compliance_agent.fluxo.fila import Adiado
    erro = ["database is locked"]

    def conectar(*a):
        raise sqlite3.OperationalError(erro[0])
    monkeypatch.setattr(E7.T, "conectar", conectar)
    payload = {"processo": PROC, "doc_id": "sei:1", "sha256": "a" * 64}
    with pytest.raises(Adiado):
        E7._handler(payload, SimpleNamespace(no="itcampo", chave=f"arquivar:{PROC}|sei:1|" + "a" * 16))
    erro[0] = "no such table: unidades"
    with pytest.raises(sqlite3.OperationalError):
        E7._handler(payload, SimpleNamespace(no="itcampo", chave=f"arquivar:{PROC}|sei:1|" + "a" * 16))


def test_mesmo_nome_com_outro_documento_nao_prova_que_o_original_esta_guardado():
    """01/01/2027: 13.825 caminhos da captura já tiveram mais de um conteúdo; o job fechava com o primeiro que aparecesse."""
    a, b = {"md5": "a", "chave": "k1"}, {"md5": "b", "chave": "k2"}
    assert E7.o_mesmo_conteudo([(a, 10), (b, 20)], 20) == b
    assert E7.o_mesmo_conteudo([(a, 10), (a | {"chave": "k3"}, 10)], 10) == a          # duas cópias do mesmo
    assert E7.o_mesmo_conteudo([(a, 10)], 20) is None                                    # só o outro documento está lá
    assert E7.o_mesmo_conteudo([(a, 10), (b, 10)], 10) is None                           # o tamanho não separa: não decide
    assert E7.o_mesmo_conteudo([(a, 10), (b, 20)], None) is None
    assert E7.o_mesmo_conteudo([(a, 10)], None) == a and E7.o_mesmo_conteudo([], 10) is None
