"""Repetidos viram hardlink só com conteúdo igual; banco e conteúdo diferente ficam como estão."""
from tools import hd2_repetidos as H


def _arq(p, conteudo):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(conteudo)
    return p


def test_iguais_viram_um_conteudo_e_os_dois_caminhos_seguem_valendo(tmp_path):
    x = b"x" * H.MINIMO
    a, b = _arq(tmp_path / "a/1.pdf", x), _arq(tmp_path / "b/1.pdf", x)
    assert H.rodar(tmp_path)["juntados"] == 0 and a.stat().st_ino != b.stat().st_ino        # simulação não mexe
    r = H.rodar(tmp_path, aplicar=True)
    assert r["juntados"] == 1 and a.stat().st_ino == b.stat().st_ino and b.read_bytes() == x
    assert H.rodar(tmp_path, aplicar=True)["grupos"] == 0                                    # de novo: nada a fazer


def test_nome_e_tamanho_iguais_com_conteudo_diferente_nao_juntam(tmp_path):
    a, b = _arq(tmp_path / "a/1.pdf", b"x" * H.MINIMO), _arq(tmp_path / "b/1.pdf", b"y" * H.MINIMO)
    r = H.rodar(tmp_path, aplicar=True)
    assert r["juntados"] == 0 and r["conteudo_diferente"] == 1 and a.read_bytes() != b.read_bytes()


def test_banco_nunca_entra(tmp_path):
    x = b"x" * H.MINIMO
    _arq(tmp_path / "a/c.db", x), _arq(tmp_path / "b/c.db", x)
    assert H.rodar(tmp_path, aplicar=True)["grupos"] == 0
