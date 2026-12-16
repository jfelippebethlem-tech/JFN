"""B2 guarda a versão anterior de todo arquivo regravado, e ela conta no teto (16/12/2026: 26 versões do índice,
2,45 GB, levaram a conta de 7,43 GB visíveis a 10,04 GB cobrados — storage_cap_exceeded). A medida tem de contar as
versões e a exportação do índice tem de limpar as antigas; quem não versiona fica como estava."""
import json
import sqlite3
import subprocess

from compliance_agent import armazenamento as A


class _Rc(A.Rclone):
    def __init__(self):
        super().__init__(binario="rclone-de-mentira")
        self.chamadas = []

    def _run(self, args, timeout=None):
        self.chamadas.append(list(args))
        return subprocess.CompletedProcess(args, 0, json.dumps({"count": 1, "bytes": 5}), "")


def test_medida_do_b2_conta_as_versoes_e_a_dos_outros_nao_muda(tmp_path):
    rc = _Rc()
    rc.orcamento = A.Orcamento(caminho=tmp_path / "consumo.json", maq="vm1")     # nunca o consumo real
    rc.medir_uso("b2")
    rc.medir_uso("r2")
    assert rc.chamadas[0] == ["size", "--json", "--b2-versions", A.NUVENS["remotos"]["b2"]["raiz"]]
    assert rc.chamadas[1] == ["size", "--json", A.NUVENS["remotos"]["r2"]["raiz"]]


class _RcExporta:
    """Envia e confere de mentira; registra quem pediu limpeza de versões."""

    def __init__(self, limpar_ok=True):
        self.limpas, self.hashes, self.limpar_ok = [], {}, limpar_ok

    def pode_enviar(self, *a, **k):
        return None

    def enviar(self, local, remoto):
        self.hashes[remoto] = (A.hashes(local), local.stat().st_size)
        return True, ""

    def stat(self, remoto):
        (md5, sha1), n = self.hashes[remoto]
        return {"Size": n, "Hashes": {"md5": md5, "sha1": sha1}}

    def limpar_versoes(self, base):
        self.limpas.append(base)
        return (True, "") if self.limpar_ok else (False, "403 de mentira")


def _exportar(monkeypatch, tmp_path, destino, rc):
    monkeypatch.setitem(A.POLITICA, "insubstituivel", [[destino]])
    monkeypatch.setattr(A, "_tmp_base", lambda: str(tmp_path))
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE t (x)")
    return A.exportar_indice(con, rc, maq="vm1")


def test_exportar_ao_b2_limpa_as_versoes_antigas_do_indice(monkeypatch, tmp_path):
    rc = _RcExporta()
    out = _exportar(monkeypatch, tmp_path, "b2", rc)
    assert out["b2"] == "ok" and rc.limpas == [A.INDICE_REMOTO["b2"]]


def test_falha_na_limpeza_nao_derruba_a_exportacao_mas_fica_registrada(monkeypatch, tmp_path):
    rc = _RcExporta(limpar_ok=False)
    out = _exportar(monkeypatch, tmp_path, "b2", rc)
    assert out["b2"] == "ok" and "403" in out["b2 versões antigas"]
    assert A.indice_exportado({"b2": "ok", A.NUVENS["principal"]: "ok", "b2 versões antigas": "não limpas"}) == \
        A.indice_exportado({"b2": "ok", A.NUVENS["principal"]: "ok"})


def test_remoto_sem_versao_nao_chama_limpeza(monkeypatch, tmp_path):
    rc = _RcExporta()
    assert _exportar(monkeypatch, tmp_path, "r2", rc)["r2"] == "ok" and rc.limpas == []
