"""Vídeo lido em máquina sem transcritor volta uma vez, só para o it-campo."""
import json

from compliance_agent import sinal_de_vida
from compliance_agent.fluxo import fila
from compliance_agent.sei import fala as F
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures


@precisa_pg
def test_reabre_uma_vez_e_so_o_que_ficou_pendente(con):  # noqa: F811
    for k, efeito in (("a", {"fala_pendente": True}), ("b", {"chars": 9})):
        fila.enfileirar(con, "texto", f"texto:{k}", {"processo": "P"})
        con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now(), efeito = %s::jsonb WHERE chave = %s",
                    (json.dumps(efeito), f"texto:{k}"))
    assert F.reabrir(con) == 1
    r = con.execute("SELECT estado, payload->'nos', payload->>'processo', no_preferido FROM jobs WHERE chave = 'texto:a'").fetchone()
    assert r == ("fila", ["itcampo"], "P", "itcampo")
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() WHERE chave = 'texto:a'")     # não deu nem lá: fica dito
    assert F.reabrir(con) == 0


def _transcritor(monkeypatch, tmp_path, corpo):
    """Um transcritor de mentira: o «python» dele é um script que ignora o programa recebido."""
    import contextlib
    py = tmp_path / "bin" / "python"
    py.parent.mkdir()
    py.write_text("#!/bin/sh\n" + corpo)
    py.chmod(0o755)
    monkeypatch.setenv("JFN_FALA_PY", str(py))
    monkeypatch.setattr(F, "ESPERA_S", 0.1)
    monkeypatch.setattr(F.tempfile, "gettempdir", lambda: str(tmp_path))
    vez = []

    @contextlib.contextmanager
    def placa():
        vez.append("entrou")
        yield
        vez.append("saiu")
    monkeypatch.setattr(F, "_placa_livre", placa)
    return vez


def test_transcreve_com_a_vez_da_placa_e_da_sinal_de_vida(monkeypatch, tmp_path):
    vez = _transcritor(monkeypatch, tmp_path, "sleep 0.5; echo 'FALA[[1.0, 0.1, \"bom dia\"], [2.0, 0.9, \"inventado\"]]'\n")
    pulsos = []
    monkeypatch.setattr(sinal_de_vida, "PULSO", lambda: pulsos.append(1))
    assert F.transcrever(tmp_path / "v.mp4", 4) == [(1.0, "bom dia")]
    assert vez == ["entrou", "saiu"] and len(pulsos) >= 3


def test_transcritor_que_falha_devolve_a_vez_e_nao_inventa(monkeypatch, tmp_path):
    vez = _transcritor(monkeypatch, tmp_path, "echo quebrou >&2; exit 3\n")
    assert F.transcrever(tmp_path / "v.mp4", 4) is None and vez == ["entrou", "saiu"]


def test_a_vez_e_a_mesma_dos_leitores_do_ocr(monkeypatch, tmp_path):
    """O caminho do módulo da vez existe, e a memória da conferência é devolvida já dentro dela."""
    import fcntl

    from compliance_agent.aplicacao.estagios import ocr_recorte
    monkeypatch.setattr(F.tempfile, "gettempdir", lambda: str(tmp_path))
    livre = []

    def soltar():
        with (tmp_path / "jfn-placa.trava").open("a") as t:
            try:
                fcntl.flock(t, fcntl.LOCK_SH | fcntl.LOCK_NB)
                livre.append(True)
            except BlockingIOError:
                livre.append(False)
    monkeypatch.setattr(ocr_recorte, "soltar_vlm", soltar)
    with F._placa_livre():
        pass
    assert livre == [False]


def test_copia_longa_do_hd_da_sinal_de_vida(monkeypatch):
    """29/12/2026: buscar os pacotes de um processo com 3.368 arquivos passa de 7 min, e o trabalhador era morto baixando."""
    import sys

    from compliance_agent import armazenamento as ARM
    pulsos = []
    monkeypatch.setattr(sinal_de_vida, "PULSO", lambda: pulsos.append(1))
    monkeypatch.setattr(ARM, "VIGIA_S", 0.1)
    monkeypatch.setattr(ARM, "_dono_fora", lambda casa: False)
    r = ARM.Rclone._copiar_vigiando(None, [sys.executable, "-c", "import time; time.sleep(0.5)"], "hd2", 30)
    assert r.returncode == 0 and len(pulsos) >= 2


def test_transcritor_roda_com_memoria_propria_e_sem_usar_o_disco_como_memoria(monkeypatch):
    """29/12/2026: o teto de 1 GB do trabalho valia para o modelo de 3 GB, e a placa ficava presa a 0% por minutos."""
    from compliance_agent.fluxo import supervisor
    from compliance_agent.sei import fala
    monkeypatch.setattr(supervisor, "systemd_disponivel", lambda: True)
    cmd = fala._com_memoria()
    assert cmd[:3] == ["systemd-run", "--user", "--scope"] and "MemoryMax=4G" in cmd and "MemorySwapMax=0" in cmd
    monkeypatch.setattr(supervisor, "systemd_disponivel", lambda: False)
    assert fala._com_memoria() == []
