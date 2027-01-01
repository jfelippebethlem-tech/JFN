"""29/12/2026: o C: do it-campo encheu com espaço vazio preso no arquivo do Linux (dono: «tem que ser automatizado tambem»)."""
import fcntl
from pathlib import Path

import yaml

from tools import compactar_itcampo as C

CHEIO = {"c_pct": 92.9, "c_livre_gb": 67.7, "arquivo_gb": 659.0, "folga_gb": 255.0}
RAIZ = Path(__file__).resolve().parents[1]


def test_so_compacta_cheio_com_folga_e_uma_vez_por_dia():
    agora = 1_000_000.0
    assert C.decidir(CHEIO, 0, agora) is None
    assert "79.0%" in C.decidir({**CHEIO, "c_pct": 79.0}, 0, agora)
    assert "a devolver" in C.decidir({**CHEIO, "folga_gb": 20.0}, 0, agora)
    assert "há menos de" in C.decidir(CHEIO, agora - 3600, agora)
    assert "novos a devolver" in C.decidir({**CHEIO, "folga_gb": 200.0}, 0, agora, sobra_gb=187.0)
    assert C.decidir({**CHEIO, "c_pct": 97.2, "folga_gb": 241.0}, 0, agora, sobra_gb=208.0) is None          # quase cheio: 33 GB já pagam a parada
    assert "mínimo 20" in C.decidir({**CHEIO, "c_pct": 97.2, "folga_gb": 220.0}, 0, agora, sobra_gb=208.0)


def test_rotina_em_curso_adia_e_livre_segura_as_tres(tmp_path):
    with (tmp_path / "padroes.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with C.segurar_rotinas(tmp_path) as livre:
            assert livre is False
    with C.segurar_rotinas(tmp_path) as livre:
        assert livre is True
        with C.segurar_rotinas(tmp_path) as outra:
            assert outra is False


def test_travas_sao_as_que_o_motor_usa():
    rotinas = yaml.safe_load((RAIZ / "config/fluxo.yaml").read_text(encoding="utf-8"))["rotinas"]
    for r in C.TRAVAS:
        assert rotinas[r].get("trava") in (None, f"data/locks/{r}.lock")


def test_fim_de_rodada_antiga_nao_vale():
    log = "[2026-12-28 03:16:44] FIM\n[2026-12-29 22:30:00] INICIO vhdx=613.8 GB"
    assert not C.rodada_fechou(log, "2026-12-29 22:29:58")
    assert C.rodada_fechou(log + "\n[2026-12-29 22:50:00] FIM", "2026-12-29 22:29:58")


def test_medida_que_falta_e_indisponivel(monkeypatch):
    class R:
        stdout, returncode = "", 255
    monkeypatch.setattr(C.I, "_ps", lambda *a, **k: R)
    monkeypatch.setattr(C.I, "_ssh", lambda *a, **k: R)
    assert C.medir() is None
    monkeypatch.setattr("sys.argv", ["compactar_itcampo", "--aplicar"])
    assert C.main() == 0                       # máquina fora conclui sem acumular; quem avisa é o itcampo_saude


def test_conexao_que_estoura_no_meio_nao_encerra_a_espera(monkeypatch):
    respostas = iter(["2026-12-29 22:30:00", "disparou", None, "[2026-12-29 22:50:00] FIM"])

    def ps(_script, prazo):
        r = next(respostas)
        if r is None:
            raise C.subprocess.TimeoutExpired("ssh", prazo)
        return type("R", (), {"stdout": r, "returncode": 0})
    monkeypatch.setattr(C.I, "_ps", ps)
    assert C.compactar(dormir=lambda _: None) is True


def test_cheio_sem_nada_a_devolver_conclui_porque_quem_avisa_e_o_itcampo_saude(monkeypatch, capsys):
    """01/01/2027: repetir 5 vezes não cria espaço; quatro trabalhos na quarentena pelo mesmo C: cheio que o sensor já conta."""
    monkeypatch.setattr(C, "medir", lambda: {"c_pct": 97.5, "c_livre_gb": 25.2, "arquivo_gb": 693.8, "folga_gb": 5.0})
    monkeypatch.setattr("sys.argv", ["compactar_itcampo", "--aplicar"])
    assert C.main() == 0 and "cheio_sem_folga" in capsys.readouterr().out
    avisos = C.I.avaliar({"t": "2027-01-01 12:00:00", "ok": True, "volumes": [{"letra": "C", "saude": "Healthy", "livre_gb": 25.2}]},
                           C.I.datetime(2027, 1, 1, 12, 1).timestamp())
    assert "disco_c_cheio" in {a["chave"] for a in avisos}
