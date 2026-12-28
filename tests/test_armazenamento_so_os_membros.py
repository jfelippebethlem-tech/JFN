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


def test_pede_so_os_documentos(ssh, tmp_path):
    rc = A.Rclone(orcamento=None)
    assert rc.baixar_membros(URL, ["integra_1/000.pdf", "integra_1/001.pdf"], tmp_path / "u")
    assert len(ssh) == 1 and ssh[0][-1].count("--include") == 2 and "'integra_1/001.pdf'" in ssh[0][-1] and "/*'" not in ssh[0][-1]
    assert ssh[0][-1].endswith(r"'@F:\JFN-Frio\porta\frio\vm3\JFN-worker\data\sei_cache__lote_a__b.tar'")


@pytest.mark.parametrize("url,nomes", [
    ("gdrive:frio/x.tar", ["a/1"]), (URL[:-4], ["a/1"]), (URL, []), (URL, ["a'; calc '/1"]), (URL, ["$(x)/1"]), (URL, [f"p{i}/1" for i in range(21)])])
def test_o_que_nao_cabe_segue_o_caminho_antigo(ssh, tmp_path, url, nomes):
    assert A.Rclone(orcamento=None).baixar_membros(url, nomes, tmp_path / "u") is False and not ssh


def test_na_maquina_do_disco_nao_usa_ssh(ssh, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "maquina", lambda: "itcampo")
    assert A.Rclone(orcamento=None).baixar_membros(URL, ["a/1"], tmp_path / "u") is False and not ssh


@pytest.mark.parametrize("no,alvo,vigia", [("vm2", URL, True), ("vm2", "gdrive:frio/x.tar", False), ("itcampo", URL, False)])
def test_copia_com_o_hd_de_casa_e_vigiada_e_o_teto_nao_e_dela(monkeypatch, no, alvo, vigia):
    """28/12/2026: 2M fixos por cópia seguravam a rede também na casa em que o dono liberou 100%; o teto é de `rede_por_casa`."""
    monkeypatch.setattr(A, "maquina", lambda: no)
    comuns, vigiados = [], []
    monkeypatch.setattr(A.subprocess, "run", lambda cmd, **k: comuns.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(A.Rclone, "_copiar_vigiando", lambda self, cmd, *a: vigiados.append(cmd))
    A.Rclone(orcamento=None)._executar(["copyto", alvo, "/x"])
    assert (len(vigiados), len(comuns)) == ((1, 0) if vigia else (0, 1))
    assert "--bwlimit" not in (vigiados + comuns)[0]


PACOTE = "gdrive:frio/vm2/JFN-worker/data/sei_cache__lote_a__b.tar"


def test_no_itcampo_o_pacote_do_drive_passa_pela_vm(ssh, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "maquina", lambda: "itcampo")
    assert A.Rclone(orcamento=None).baixar_membros(PACOTE, ["integra_1/000.pdf"], tmp_path / "u")
    assert len(ssh) == 1 and ssh[0][-2] == "vm3-ts" and "pipefail" in ssh[0][-1] and ssh[0][-1].endswith(" integra_1/000.pdf")


def test_vm_que_falha_passa_a_vez(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "maquina", lambda: "itcampo")
    vistos = []
    monkeypatch.setattr(A.subprocess, "run", lambda cmd, **k: vistos.append(cmd[-2]) or subprocess.CompletedProcess(cmd, 1))
    assert A.Rclone(orcamento=None).baixar_membros(PACOTE, ["a/1"], tmp_path / "u") is False and vistos == ["vm3-ts", "vm2-ts"]


def test_o_filtro_da_vm_devolve_so_a_pasta_pedida(tmp_path):
    import sys
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        for n in ("integra_1/000.pdf", "integra_2/000.pdf", "integra_1/001.pdf"):
            i = tarfile.TarInfo(n)
            i.size = 3
            t.addfile(i, io.BytesIO(b"pdf"))
    r = subprocess.run([sys.executable, "-I", "-c", A._SO_OS_MEMBROS, "integra_1/*"], input=b.getvalue(), capture_output=True)
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
        assert t.getnames() == ["integra_1/000.pdf", "integra_1/001.pdf"] and t.extractfile("integra_1/001.pdf").read() == b"pdf"
    assert subprocess.run([sys.executable, "-I", "-c", A._SO_OS_MEMBROS, "x/*"], input=b.getvalue()[:700], capture_output=True).returncode


def test_lista_que_nao_cabe_no_comando_pede_a_pasta(ssh, tmp_path):
    assert A.Rclone(orcamento=None).baixar_membros(URL, [f"integra_1/{i:030d}.pdf" for i in range(400)], tmp_path / "u")
    assert ssh[0][-1].count("--include") == 1 and "'integra_1/*'" in ssh[0][-1]


def test_vizinho_pesado_so_vem_quando_pedido():
    def v(nome, mb):
        return ({"nome": nome, "bytes": int(mb * 1e6)}, nome)
    leve = [v("a", 10), v("b", 13)]
    assert A._vizinhos_leves(leve) == leve
    assert [d for _, d in A._vizinhos_leves([v("gigante", 340), v("b", 13), v("a", 2)])] == ["a", "b"]
    assert A._vizinhos_leves([v("gigante", 340)]) == []
    assert len(A._vizinhos_leves([v(f"{i}", 0.3) for i in range(200)])) == A.VIZINHOS_N


@pytest.mark.parametrize("fora,rc_esperado", [(True, 124), (False, 0)])
def test_copia_larga_quando_a_maquina_do_disco_some(monkeypatch, tmp_path, fora, rc_esperado):
    """28/12/2026: it-campo desligado no meio; o rclone ficou 86 min pendurado e a VM-3 chegou a 91% de disco."""
    monkeypatch.setattr(A, "maquina", lambda: "vm3")
    monkeypatch.setattr(A, "VIGIA_S", 0.05)
    monkeypatch.setattr(A, "_dono_fora", lambda d: fora)
    falso = tmp_path / "rclone"
    falso.write_text("#!/bin/sh\nexec sleep 1\n")
    falso.chmod(0o755)
    rc = A.Rclone(binario=str(falso), orcamento=None)
    r = rc._run(["copyto", "/x.tar", URL])
    assert r.returncode == rc_esperado and ("hd2" in rc.quedas) is fora
    assert not fora or "saiu da rede" in r.stderr


@pytest.mark.parametrize("fora,destino", [(True, "gdrive"), (False, "hd2")])
def test_maquina_do_disco_desligada_vai_direto_ao_drive(monkeypatch, tmp_path, fora, destino):
    """O desvio não gasta envio no disco desligado; ligado, o disco continua sendo o primeiro."""
    monkeypatch.setattr(A, "maquina", lambda: "vm3")
    monkeypatch.setattr(A, "POLITICA", {**A.POLITICA, "reobtivel": (("hd2", "gdrive"),)})
    monkeypatch.setattr(A, "_dono_fora", lambda d: fora and d == "hd2")
    monkeypatch.setattr(A, "registrar_unidade", lambda *a: None)
    tentados = []
    monkeypatch.setattr(A, "_enviar_a", lambda con, rc, u, d, ciclo: tentados.append(d) or "ok")
    rc = A.Rclone(orcamento=None)
    monkeypatch.setattr(rc, "pode_enviar", lambda *a, **k: None)
    u = A.Unidade("vm3/x.tar", "/x", "pacote", "sei_cache", tmp_path / "x", [], 1, "m", "s")
    assert u.natureza == "reobtivel"
    assert A.enviar_unidade(None, rc, u, "c") == {destino: "ok"} and tentados == [destino]
