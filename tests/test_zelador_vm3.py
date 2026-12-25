# -*- coding: utf-8 -*-
import subprocess

from tools import zelador_vm3 as Z


def falso(discos, chamadas):
    """ssh de mentira: cada medição consome o próximo (pct, livre); o resto é a limpeza."""
    fila = list(discos)

    def ssh(comando, timeout=300):
        chamadas.append(comando)
        if comando == Z.MEDIR:
            if not fila:
                return subprocess.CompletedProcess([], 255, "", "sem rota")
            pct, livre = fila.pop(0)
            return subprocess.CompletedProcess([], 0, f" {pct}% {livre}\n", "")
        return subprocess.CompletedProcess([], 0, "", "")
    return ssh


def test_abaixo_do_limiar_so_mede():
    ch = []
    rc, rel = Z.rodar(True, 80, falso([(14, 160_000_000_000)], ch))
    assert rc == 0 and rel["agiu"] is False and ch == [Z.MEDIR]


def test_no_limiar_limpa_e_mede_de_novo():
    ch = []
    rc, rel = Z.rodar(True, 80, falso([(86, 20_000_000_000), (71, 50_000_000_000)], ch), lambda: 0)
    assert rc == 0 and rel["agiu"] and rel["liberado_gb"] == 30.0 and ch == [Z.MEDIR, Z.LIMPEZA, Z.MEDIR]


def test_limpeza_que_nao_resolve_e_falha_e_nao_concluido():
    rc, rel = Z.rodar(True, 80, falso([(93, 9_000_000_000), (92, 10_000_000_000)], []), lambda: 0)
    assert rc == 2 and rel["disco_pct_depois"] == 92


def test_acima_da_meta_sem_pressao_espera_a_proxima_hora():
    """25/12/2026: 61% → 61% repetido 5 vezes em uma hora (cada volta apagando o cache do npm) até a quarentena; quem envia é o
    zelador que roda nela, e naquela manhã levou o disco de 62,9% a 49,7%. Falha é ficar sob pressão (80%)."""
    rc, rel = Z.rodar(True, 60, falso([(63, 76_000_000_000), (64, 76_000_000_000)], []), lambda: 9)
    assert rc == 75 and rel["agiu"] and "próxima" in rel["motivo"]
    assert Z.rodar(True, 60, falso([(80, 40_000_000_000), (80, 40_000_000_000)], []), lambda: 9)[0] == 2


def test_inacessivel_e_adiado_e_ensaio_nao_limpa():
    assert Z.rodar(True, 80, falso([], []))[0] == 75
    ch = []
    rc, rel = Z.rodar(False, None, falso([(95, 1)], ch))
    assert rc == 0 and ch == [Z.MEDIR] and rel["motivo"] == "ensaio"


def test_no_limiar_passa_os_maiores_a_frente_do_arquivamento():
    """21/12/2026: disco a 88% com 129 GB de PDF; a limpeza de cache não liberava nada e a rotina só falhava."""
    rc, rel = Z.rodar(True, 60, falso([(88, 25_000_000_000), (88, 25_000_000_000)], []), lambda: 3000)
    assert rc == 2 and rel["arquivo_adiantado"] == 3000


def test_abaixo_do_limiar_ou_ensaio_nao_mexe_na_fila():
    def nao():
        raise AssertionError("não era para mexer na fila")
    assert Z.rodar(True, 60, falso([(50, 90_000_000_000)], []), nao)[0] == 0
    assert Z.rodar(False, 60, falso([(88, 25_000_000_000)], []), nao)[0] == 0


def test_banco_fora_do_ar_aparece_e_nao_esconde_o_disco():
    def cai():
        raise OSError("sem rota")
    rc, rel = Z.rodar(True, 60, falso([(88, 25_000_000_000), (87, 26_000_000_000)], []), cai)
    assert rc == 2 and "sem rota" in rel["erro_adiantar"] and rel["disco_pct_depois"] == 87


def test_a_frente_e_menor_que_a_prioridade_do_arquivar_no_yaml():
    from pathlib import Path

    import yaml
    cfg = yaml.safe_load((Path(Z.__file__).parents[1] / "config" / "fluxo.yaml").read_text(encoding="utf-8"))
    e7 = next(e for e in cfg["estagios"].values() if e.get("tipo") == "arquivar")
    assert e7["prioridade"] == Z.PRIORIDADE_NORMAL > Z.PRIORIDADE_FRENTE
