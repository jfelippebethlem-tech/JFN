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
    rc, rel = Z.rodar(True, 80, falso([(86, 20_000_000_000), (71, 50_000_000_000)], ch))
    assert rc == 0 and rel["agiu"] and rel["liberado_gb"] == 30.0 and ch == [Z.MEDIR, Z.LIMPEZA, Z.MEDIR]


def test_limpeza_que_nao_resolve_e_falha_e_nao_concluido():
    rc, rel = Z.rodar(True, 80, falso([(93, 9_000_000_000), (92, 10_000_000_000)], []))
    assert rc == 2 and rel["disco_pct_depois"] == 92


def test_inacessivel_e_adiado_e_ensaio_nao_limpa():
    assert Z.rodar(True, 80, falso([], []))[0] == 75
    ch = []
    rc, rel = Z.rodar(False, None, falso([(95, 1)], ch))
    assert rc == 0 and ch == [Z.MEDIR] and rel["motivo"] == "ensaio"
