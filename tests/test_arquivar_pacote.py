"""E7 em pacotes (26/12/2026): o original só some depois de o tar gravado ser relido membro a membro; queda em qualquer ponto não
perde arquivo nem grava duas vezes; `obter()` traz um membro isolado; a fila antiga fecha com `ja_na_porta`."""
import time
from pathlib import Path

import pytest

from compliance_agent import armazenamento as AR
from compliance_agent.aplicacao.estagios import arquivar as E7
from compliance_agent.aplicacao.estagios import arquivar_pacote as P
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo import corrente as C
from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture
from tests.test_armazenamento_zelador import NuvemFalsa
from tests.test_estagio_texto import PROC, pdf_de, pg, rodar_e4  # noqa: F401 — fixture


class Queda(BaseException):
    """O processo morreu aqui (SIGKILL, energia): nenhuma captura genérica a segura."""


@pytest.fixture()
def porta(tmp_path, monkeypatch):
    """Índice, cache e HD2 de mentira, com o disco «montado» neste nó."""
    monkeypatch.setenv("JFN_MAQUINA", "itcampo")
    monkeypatch.setenv("JFN_NO", "itcampo")
    monkeypatch.setattr(AR, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(AR, "dir_indices_outros", lambda: tmp_path / "outros")
    monkeypatch.setattr(AR, "cache_frio", lambda: tmp_path / "jfn-frio")
    monkeypatch.setattr(AR, "caminho_consumo", lambda: tmp_path / "consumo.json")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(AR, "_tmp_base", lambda: str(tmp_path / "tmp"))
    monkeypatch.setattr(E7, "obter_fila_legada", lambda: set())
    (tmp_path / "hd2" / "porta").mkdir(parents=True)
    remotos = {**AR.NUVENS["remotos"], "hd2": {"tipo": "local", "raiz": "hd2:", "frio": "hd2:frio", "margem_gb": 0, "limites": {}}}
    monkeypatch.setattr(AR, "NUVENS", {**AR.NUVENS, "remotos": remotos, "discos_inteiros": [
        {"nome": "hd2", "raiz_local": str(tmp_path / "hd2"), "so_no": ["itcampo"]}]})
    monkeypatch.setattr(AR, "DESTINOS", {**AR.DESTINOS, "hd2": "hd2:frio"})
    monkeypatch.setattr(AR, "PREFERENCIA_DOWNLOAD", ("hd2",))
    monkeypatch.setattr(AR, "POLITICA", {**AR.POLITICA, "reobtivel": (("hd2",),)})
    return tmp_path


@pytest.fixture()
def lote(pg, esquema_tmp, porta):  # noqa: F811
    """Três originais lidos pelo E4, cada um com o seu `arquivar` na fila."""
    cap, nome = pg
    con = fila.conectar(DSN, esquema_tmp)
    con.execute("DELETE FROM jobs")                                  # o esquema da fila é do módulo; o da captura, de cada teste
    con.execute("INSERT INTO liberacao(estagio) VALUES ('E7') ON CONFLICT DO NOTHING")
    pasta = porta / f"integra_{PROC.replace('/', '_')}"
    pasta.mkdir()
    arqs = []
    for i in range(1, 4):
        p = pdf_de(pasta / f"{i:03d}.pdf", ["nativa"] * i)
        rodar_e4(nome, porta, p, f"sei:{i}")
        arqs.append((p, T.sha256_arquivo(p), f"sei:{i}"))

    def pedir(p, sha, doc, **extra):
        fila.enfileirar(con, "arquivar", f"arquivar:{PROC}|{doc}|{sha[:16]}", {
            "processo": PROC, "doc_id": doc, "sha256": sha, "arquivo": str(p), "dsn": DSN, "esquema": nome,
            "raiz_texto": str(porta / "texto"), "estagio": "E7", **extra}, recursos=["disco"])

    for a in arqs:
        pedir(*a)

    def rodar():
        return C.trabalhar("arquivar", "itcampo", time.time() + 60, dsn=DSN, esquema=esquema_tmp, esperar_s=0.1, pacote=500)

    def reabrir():
        """A posse de quem morreu vence e o job volta à fila."""
        con.execute("UPDATE jobs SET prazo = now() - interval '1 s' WHERE estado = 'reservado'")
        fila.recuperar_vencidos(con)
        con.execute("UPDATE jobs SET disponivel_em = now() WHERE estado = 'fila'")

    def estados():
        return sorted(r[0] for r in con.execute("SELECT estado FROM jobs WHERE tipo = 'arquivar'"))
    yield type("Lote", (), dict(con=con, cap=cap, nome=nome, arqs=arqs, pedir=staticmethod(pedir), rodar=staticmethod(rodar),
                                reabrir=staticmethod(reabrir), estados=staticmethod(estados)))
    con.close()


def _tars(raiz: Path) -> list[Path]:
    return sorted((raiz / "hd2").rglob("*.tar*"))


@precisa_pg
def test_tres_originais_saem_num_tar_so_e_um_volta_sozinho(lote, porta):
    r = lote.rodar()
    assert r["feito"] == 3 and r["pacotes"] == 1, r
    assert len(_tars(porta)) == 1 and _tars(porta)[0].suffix == ".tar"
    assert not any(p.exists() for p, _, _ in lote.arqs)
    linhas = lote.cap.execute("SELECT doc_id, apagado, chave FROM arquivamento ORDER BY doc_id").fetchall()
    assert [x[:2] for x in linhas] == [("sei:1", True), ("sei:2", True), ("sei:3", True)] and len({x[2] for x in linhas}) == 1
    p, sha, _ = lote.arqs[1]
    volta = AR.obter(p)
    assert volta != p and T.sha256_arquivo(volta) == sha


@precisa_pg
def test_fila_antiga_fecha_com_ja_na_porta_sem_trazer_nada_do_pacote(lote, porta, monkeypatch):
    p, sha, _ = lote.arqs[0]
    BO.registrar(lote.cap, sha, "itcampo", p, "teste", p.stat().st_size)
    lote.rodar()
    lote.pedir(p, sha, "sei:outro", arquivo=None)
    monkeypatch.setattr(AR, "obter", lambda *a, **k: pytest.fail("trouxe do pacote o que ia recusar"))
    assert lote.rodar() == {"feito": 1}
    ef = lote.con.execute("SELECT efeito FROM jobs WHERE chave LIKE '%%sei:outro%%'").fetchone()[0]
    assert ef["ja_na_porta"] and P.PASTA in ef["porta"]["chave"]


@precisa_pg
def test_pacote_corrompido_no_disco_nao_apaga_nada(lote, porta, monkeypatch):
    escrever = P.escrever

    def estraga(itens, alvo, pulso):
        membros = escrever(itens, alvo, pulso)
        b = bytearray(alvo.read_bytes())
        i = b.index(b"%PDF-") + 200                                  # um byte trocado no conteúdo do 1º membro
        b[i] ^= 0xFF
        alvo.write_bytes(bytes(b))
        return membros
    monkeypatch.setattr(P, "escrever", estraga)
    r = lote.rodar()
    assert r["pacotes_falhos"] == 1 and "feito" not in r
    assert all(p.is_file() for p, _, _ in lote.arqs) and _tars(porta) == [] and lote.estados() == ["fila"] * 3
    motivo, tent = lote.con.execute("SELECT erro_resumo, tentativas FROM jobs LIMIT 1").fetchone()
    assert "PacoteCorrompido" in motivo and tent == 0
    monkeypatch.setattr(P, "escrever", escrever)
    lote.reabrir()
    assert lote.rodar()["feito"] == 3


@precisa_pg
@pytest.mark.parametrize("onde", ["gravando", "antes_da_copia_ok", "antes_do_pg", "apagando", "antes_de_marcar"])
def test_queda_no_meio_nao_perde_e_nao_grava_de_novo(lote, porta, monkeypatch, onde):
    shas = {p: sha for p, sha, _ in lote.arqs}
    alvo = {"gravando": (P, "reler"), "antes_da_copia_ok": (P, "marcar_ok"), "antes_do_pg": (P, "liberar"),
            "apagando": (E7, "md5_arquivo"), "antes_de_marcar": (E7, "marcar_apagado")}[onde]
    original, n = getattr(*alvo), []

    def cai(*a, **k):
        n.append(1)
        if onde == "apagando" and len(n) == 1:                       # o 1º original já saiu; morre no 2º
            return original(*a, **k)
        raise Queda()
    with monkeypatch.context() as m:
        m.setattr(*alvo, cai)
        with pytest.raises(Queda):
            lote.rodar()
    for p, sha in shas.items():                                      # em nenhum instante o conteúdo deixou de existir
        assert p.is_file() or T.sha256_arquivo(AR.obter(p)) == sha
    if onde in ("gravando", "antes_da_copia_ok", "antes_do_pg"):
        assert all(p.is_file() for p in shas)
    lote.reabrir()
    lote.rodar()
    assert lote.estados() == ["feito"] * 3 and not any(p.exists() for p in shas)
    assert len(_tars(porta)) == 1                                    # o que já estava gravado foi aproveitado
    assert all(T.sha256_arquivo(AR.obter(p)) == sha for p, sha in shas.items())


@precisa_pg
def test_pacote_estragado_depois_nao_vale_para_apagar(lote, porta, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(P, "liberar", lambda *a, **k: (_ for _ in ()).throw(Queda()))
        with pytest.raises(Queda):
            lote.rodar()
    tar = _tars(porta)[0]
    tar.write_bytes(tar.read_bytes()[:2000])                         # o disco perdeu o fim do tar antes da retomada
    lote.reabrir()
    lote.rodar()
    for p, sha, _ in lote.arqs:
        assert p.is_file() or T.sha256_arquivo(AR.obter(p)) == sha


@precisa_pg
def test_versao_trocada_e_ocr_pendente_ficam(lote, porta):
    trocado = lote.arqs[0][0]
    pdf_de(trocado, ["nativa", "nativa", "branca"])                  # outro arquivo no lugar da versão
    esc = pdf_de(porta / "esc.pdf", ["escaneada"])
    rodar_e4(lote.nome, porta, esc, "sei:9")
    lote.pedir(esc, T.sha256_arquivo(esc), "sei:9")
    r = lote.rodar()
    assert r["feito"] == 2 and trocado.is_file() and esc.is_file()
    assert lote.con.execute("SELECT erro_tipo FROM jobs WHERE chave LIKE '%%sei:9%%'").fetchone()[0] == "adiado"


@precisa_pg
def test_sem_o_disco_montado_vai_pela_porta_unica(lote, porta, monkeypatch):
    monkeypatch.setattr(AR, "NUVENS", {**AR.NUVENS, "discos_inteiros": []})
    itens = [P.Item(None, PROC, d, sha, p) for p, sha, d in lote.arqs]
    con = AR.conectar()
    try:
        with pytest.raises(RuntimeError, match="não confirmou"):
            P.guardar(con, itens, "c1", rc=NuvemFalsa(porta / "n1", mentir_envio=["hd2"]))
        assert P.guardar(con, itens, "c2", rc=NuvemFalsa(porta / "n2")) == {"hd2": "ok"}
    finally:
        con.close()
    assert all(i.chave for i in itens) and list((porta / "tmp").iterdir()) == []


@precisa_pg
def test_a_copia_trazida_de_outro_no_serve_e_a_do_cache_da_porta_nao(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    cams = {n: tmp_path / n / "x.pdf" for n in ("jfn-frio", "binario_cache", "integra")}
    for c in cams.values():
        c.parent.mkdir()
        c.write_bytes(b"x")
    esperado = [("jfn-frio", None), ("binario_cache", cams["binario_cache"]), ("integra", cams["integra"])]
    for n, devolve in esperado:
        BO.registrar(con, "a" * 64, "itcampo", cams[n], "teste", 1)
        assert P.original_daqui(con, "a" * 64, {}) == devolve


def test_disco_desmontado_nao_grava_na_pasta_vazia(porta):
    (porta / "hd2" / "porta").rmdir()
    with pytest.raises(RuntimeError, match="não está montado"):
        P.no_disco("itcampo/pacotes_e7/aa/x.tar")


def test_pacotes_respeitam_o_tamanho_e_juntam_o_processo(tmp_path):
    itens = []
    for i, proc in enumerate(("b", "a", "b", "a")):
        p = tmp_path / f"{i}.pdf"
        p.write_bytes(b"x" * 40)
        itens.append(P.Item(None, proc, str(i), "", p))
    assert [[i.processo for i in g] for g in P.lotes(itens, 100)] == [["a", "a"], ["b", "b"]]
