"""A leitura dos pacotes no HD de agulha: na ordem do disco e com vagas contadas (29/12/2026)."""
import fcntl
import tarfile

import pytest

from compliance_agent import armazenamento as A


def test_le_na_ordem_do_disco(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "HOME", tmp_path)
    tar, membros = tmp_path / "p.tar", []
    with tarfile.open(tar, "w") as tf:
        for n in ("c", "a", "b"):
            (tmp_path / n).write_text(n * 9)
            tf.add(tmp_path / n, arcname=n)
            membros.append({"nome": n, "md5": A.hashes(tmp_path / n)[0]})
    lidos, extrair = [], A._PorPosicao.extractfile
    monkeypatch.setattr(A._PorPosicao, "extractfile", lambda self, n: lidos.append(n) or extrair(self, n))
    d = [tmp_path / "cache" / m["nome"] for m in membros]
    assert A._tirar_do_pacote(tar, membros[1], [(membros[2], d[2]), (membros[0], d[0])], d[1], tmp_path, True) == d[1]
    assert lidos == ["c", "a", "b"] and [x.read_text()[0] for x in d] == ["c", "a", "b"]


def test_vagas_contadas_e_devolvidas(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "HOME", tmp_path)
    monkeypatch.setattr(A, "LEITORES_DO_HD", 1)
    with A._vez_no_hd(None):                          # sem HD nesta máquina: não conta vaga
        assert not (tmp_path / ".zelador/vez-no-hd").exists()
    with A._vez_no_hd(tmp_path), open(tmp_path / ".zelador/vez-no-hd/0.lock", "w") as f, pytest.raises(BlockingIOError):
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with A._vez_no_hd(tmp_path):
        pass
