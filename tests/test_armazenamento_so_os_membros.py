"""27/12/2026, dono: «Alivia um pouco o wifi»: ler um documento guardado no HD2 trazia o pacote inteiro pela rede da casa."""
import io
import subprocess
import tarfile

import pytest

from compliance_agent import armazenamento as A

URL = "hd2:frio/vm3/JFN-worker/data/sei_cache__lote_a__b.tar"


@pytest.fixture
def ssh(monkeypatch):
    monkeypatch.setattr(A, "maquina", lambda: "vm2")
    pedidos = []

    def run(cmd, stdout=None, **k):
        pedidos.append(cmd)
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w") as t:
            i = tarfile.TarInfo("integra_1/000.pdf")
            i.size = 3
            t.addfile(i, io.BytesIO(b"pdf"))
        stdout.write(b.getvalue())
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(A.subprocess, "run", run)
    return pedidos


def test_pede_so_a_pasta_do_processo(ssh, tmp_path):
    rc = A.Rclone(orcamento=None)
    assert rc.baixar_membros(URL, ["integra_1/000.pdf", "integra_1/001.pdf"], tmp_path / "u")
    assert len(ssh) == 1 and ssh[0][-1].count("--include") == 1 and "'integra_1/*'" in ssh[0][-1]
    assert ssh[0][-1].endswith(r"'@F:\JFN-Frio\porta\frio\vm3\JFN-worker\data\sei_cache__lote_a__b.tar'")


@pytest.mark.parametrize("url,nomes", [
    ("gdrive:frio/x.tar", ["a/1"]), (URL[:-4], ["a/1"]), (URL, []), (URL, ["a'; calc '/1"]), (URL, ["$(x)/1"]), (URL, [f"p{i}/1" for i in range(21)])])
def test_o_que_nao_cabe_segue_o_caminho_antigo(ssh, tmp_path, url, nomes):
    assert A.Rclone(orcamento=None).baixar_membros(url, nomes, tmp_path / "u") is False and not ssh


def test_na_maquina_do_disco_nao_usa_ssh(ssh, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "maquina", lambda: "itcampo")
    assert A.Rclone(orcamento=None).baixar_membros(URL, ["a/1"], tmp_path / "u") is False and not ssh


@pytest.mark.parametrize("no,alvo,limita", [("vm2", URL, True), ("vm2", "gdrive:frio/x.tar", False), ("itcampo", URL, False)])
def test_copia_do_hd_de_casa_tem_teto_de_banda(monkeypatch, no, alvo, limita):
    monkeypatch.setattr(A, "maquina", lambda: no)
    vistos = []
    monkeypatch.setattr(A.subprocess, "run", lambda cmd, **k: vistos.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    A.Rclone(orcamento=None)._executar(["copyto", alvo, "/x"])
    assert ("--bwlimit" in vistos[0]) is limita
