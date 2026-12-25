"""25/12/2026: 3,1 GB inteiros no HD2 foram dados como «sumida» — o prazo era fixo (10 min, duas leituras) e a segunda
tentativa calculava o hash da pasta inteira. Com isso o backup diário recomeçava do zero."""
import json
import subprocess

import pytest

from compliance_agent import armazenamento as A


@pytest.fixture(autouse=True)
def _com_hd2(monkeypatch):
    """O arquivo vizinho reconfigura as nuvens para uma máquina sem HD2; a ordem dos testes não pode decidir o resultado."""
    monkeypatch.setenv("JFN_MAQUINA", "vm1")
    A.configurar()


class _Rc(A.Rclone):
    def __init__(self, stat_ok):
        super().__init__(binario="rclone-de-mentira")
        self.stat_ok, self.chamadas = stat_ok, []

    def _gate(self, op, remoto, *a, **k):
        return remoto.split(":")[0], None

    def _registrar(self, *a, **k):
        pass

    def _run(self, args, timeout=None):
        self.chamadas.append((list(args), timeout))
        if "--stat" in args:
            return subprocess.CompletedProcess(args, 0 if self.stat_ok else 124, json.dumps({"Name": "b[1].age", "Size": 3}), "")
        return subprocess.CompletedProcess(args, 0, json.dumps([{"Name": "b[1].age", "Size": 3}]), "")


def test_hd_le_uma_vez_e_com_prazo_de_arquivo_grande():
    rc = _Rc(True)
    assert rc.stat("hd2:frio/b[1].age")["Size"] == 3
    args, prazo = rc.chamadas[0]
    assert args.count("--hash-type") == 1 and "md5" in args and prazo >= 3600


def test_segunda_tentativa_so_olha_o_arquivo_pedido():
    rc = _Rc(False)
    assert rc.stat("hd2:frio/b[1].age")["Size"] == 3
    args, _ = rc.chamadas[1]
    assert args[args.index("--include") + 1] == r"/b\[1\].age" and args[-1] == "hd2:frio"


def test_nuvem_segue_com_o_prazo_curto():
    rc = _Rc(True)
    rc.stat("gdrive:frio/b[1].age")
    args, prazo = rc.chamadas[0]
    assert "--hash-type" not in args and prazo == 600


class _Muda(_Rc):
    """Provedor que não responde (rc 1), ou que responde que não existe (rc 3) com a raiz viva ou fora do ar."""
    def __init__(self, rc, raiz_viva=True):
        super().__init__(False)
        self.rc, self.raiz_viva = rc, raiz_viva

    def _run(self, args, timeout=None):
        if args[0] == "lsf" and self.raiz_viva:
            return subprocess.CompletedProcess(args, 0, "frio/\n", "")
        return subprocess.CompletedProcess(args, self.rc, "", "timeout" if self.rc == 1 else "directory not found")


def test_provedor_que_nao_responde_nao_prova_que_a_copia_sumiu():
    assert A.conferir_copia(_Muda(1), "hd2", "b", 3, "m", "s")[0] == "nao_conferida"
    assert A.conferir_copia(_Muda(3), "hd2", "b", 3, "m", "s")[0] == "sumida"
    assert A.conferir_copia(_Muda(3, raiz_viva=False), "hd2", "b", 3, "m", "s")[0] == "nao_conferida"    # HD2 desmontado
    rc = _Muda(1)
    A.conferir_copia(rc, "hd2", "b", 3, "m", "s")
    rc.rc = 3                                             # a resposta seguinte não herda o motivo da anterior
    assert A.conferir_copia(rc, "hd2", "b", 3, "m", "s")[0] == "sumida"
