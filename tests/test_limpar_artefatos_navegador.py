"""16/12/2026: /tmp (tmpfs 13 GB) do it-campo 100% cheio com 2.894 pastas de artefato órfãs do Playwright."""
import os
import time

from tools import limpar_artefatos_navegador as L


def _pasta(tmp, nome, idade_min, kb=4):
    d = tmp / nome
    d.mkdir()
    (d / "doc.pdf").write_bytes(b"x" * kb * 1024)
    t = time.time() - idade_min * 60
    os.utime(d, (t, t))
    return d


def test_sai_so_a_orfa_velha_fica_a_nova_a_em_uso_e_o_resto(tmp_path):
    velha = _pasta(tmp_path, "playwright-artifacts-AAA", 180)
    nova = _pasta(tmp_path, "playwright-artifacts-BBB", 10)
    usada = _pasta(tmp_path, "playwright-artifacts-CCC", 300)
    outra = _pasta(tmp_path, "pytest-of-x", 999)
    simulado = L.limpar(tmp_path, 60, aplicar=False, vivos={"playwright-artifacts-CCC"})
    assert (simulado["pastas"], simulado["apagadas"], simulado["em_uso"], simulado["novas"]) == (3, 1, 1, 1)
    assert velha.exists()                                  # simulação não apaga
    r = L.limpar(tmp_path, 60, aplicar=True, vivos={"playwright-artifacts-CCC"})
    assert r["apagadas"] == 1 and r["bytes"] == 4096
    assert not velha.exists() and nova.exists() and usada.exists() and outra.exists()


def test_processo_vivo_com_a_pasta_aberta_e_reconhecido(tmp_path):
    proc = tmp_path / "proc" / "123"
    (proc / "fd").mkdir(parents=True)
    os.symlink("/tmp/playwright-artifacts-XYZ/abc.pdf", proc / "fd" / "7")
    os.symlink("/home", proc / "cwd")
    (proc / "cmdline").write_bytes(b"chrome\0--user-data-dir=/tmp/playwright-artifacts-QQQ/perfil\0")
    assert L.em_uso(tmp_path / "proc") == {"playwright-artifacts-XYZ", "playwright-artifacts-QQQ"}
