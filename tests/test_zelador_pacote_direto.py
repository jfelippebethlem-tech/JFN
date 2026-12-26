"""Zelador do it-campo (26/12/2026): 722 GB lidos e 110 GB gravados no C: para entregar 90 GB ao HD2. O pacote vai direto ao disco."""
import collections

import pytest

from compliance_agent import armazenamento as A
from compliance_agent import pacote_disco as PD
from tests.test_armazenamento_zelador import NuvemFalsa, _arquivos, amb  # noqa: F401 — fixture
from tools.zelador import zelador as Z


@pytest.fixture()
def hd2(amb, monkeypatch):  # noqa: F811
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    (nuvem.base / "hd2").mkdir(parents=True)
    (tmp / "disco").mkdir()
    (tmp / "disco" / "porta").symlink_to(nuvem.base / "hd2")          # o disco montado e o remoto `hd2:` são o mesmo lugar
    monkeypatch.setenv("JFN_PACOTE_DIRETO", "1")
    monkeypatch.setattr(A, "maquina", lambda: "itcampo")
    monkeypatch.setattr(A, "NUVENS", {**A.NUVENS, "remotos": {**A.NUVENS["remotos"], "hd2": {
        "tipo": "local", "raiz": "hd2:", "frio": "hd2:frio", "limites": {}}},
        "discos_inteiros": [{"nome": "hd2", "raiz_local": str(tmp / "disco"), "so_no": ["itcampo"]}]})
    monkeypatch.setattr(A, "DESTINOS", {**A.DESTINOS, "hd2": "hd2:frio"})
    monkeypatch.setattr(A, "PREFERENCIA_DOWNLOAD", ("hd2",))
    monkeypatch.setattr(A, "POLITICA", {**A.POLITICA, "reobtivel": (("hd2",),)})
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, modo="pastas", subpastas="integra_*", padrao="*.pdf",
                                              lote_mb=300, parcial=True)], aviso_disco_pct=101)
    Z.rodar(perfil, aplicar=False, rc=nuvem)                           # a 1ª rodada da máquina é sempre ensaio
    return tmp, raiz, nuvem, perfil


def test_pacote_vai_direto_ao_disco_e_le_cada_original_tres_vezes(hd2, monkeypatch):
    tmp, raiz, nuvem, perfil = hd2
    originais = {p: p.read_bytes() for p in _arquivos(raiz)}
    lidos, hashes = collections.Counter(), A.hashes
    monkeypatch.setattr(A, "hashes", lambda p: (lidos.update([p]), hashes(p))[1])
    monkeypatch.setattr(A, "unidade_pacote", lambda *a, **k: pytest.fail("tar temporário no disco do sistema"))
    Z.rodar(perfil, aplicar=True, rc=nuvem)
    assert _arquivos(raiz) == []
    assert all(lidos[p] == 2 for p in originais)                      # o repetido e o antes de apagar; a 3ª é a do próprio tar
    tars = list((nuvem.base / "hd2" / "frio").rglob("*.tar*"))
    assert len(tars) == 1 and "__lote_" in tars[0].name and tars[0].suffix == ".tar"
    um = sorted(originais)[2]
    assert A.obter(um, rc=nuvem).read_bytes() == originais[um]


def test_pacote_que_nao_confere_nao_apaga(hd2, monkeypatch):
    _, raiz, nuvem, perfil = hd2
    antes, gravar = _arquivos(raiz), PD.gravar

    def estraga(arquivos, alvo, *a, **k):
        r = gravar(arquivos, alvo, *a, **k)
        b = bytearray(alvo.read_bytes())
        b[b.index(arquivos[0][0].read_bytes()[:16]) + 40] ^= 0xFF
        alvo.write_bytes(bytes(b))
        return r
    monkeypatch.setattr(PD, "gravar", estraga)
    Z.rodar(perfil, aplicar=True, rc=nuvem)
    assert _arquivos(raiz) == antes and not list((nuvem.base / "hd2").rglob("*.tar*"))


def test_desligado_ou_sem_espaco_segue_o_caminho_comum(hd2, monkeypatch):
    _, raiz, nuvem, perfil = hd2
    con = A.conectar()
    try:
        pasta = next(p for p in raiz.iterdir())
        monkeypatch.setattr(nuvem, "pode_enviar", lambda *a, **k: "cheio")
        assert PD.guardar_pasta(con, nuvem, pasta, sorted(pasta.iterdir()), "sei_pdf", "c") is None
        assert PD.guardar_pasta(con, nuvem, pasta, sorted(pasta.iterdir()), "trabalho", "c") is None      # insubstituível: 2 cópias
    finally:
        con.close()
