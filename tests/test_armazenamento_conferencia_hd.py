"""25/12/2026: 3,1 GB inteiros no HD2 foram dados como «sumida» — o prazo era fixo (10 min, duas leituras) e a segunda
tentativa calculava o hash da pasta inteira. Com isso o backup diário recomeçava do zero."""
import json
import subprocess

from compliance_agent import armazenamento as A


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
