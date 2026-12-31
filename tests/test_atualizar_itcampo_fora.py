"""it-campo desligado (dono, 25/12/2026): «não verificado», sem erro, sem nova tentativa na esteira, e o atraso pago na volta."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from compliance_agent.fluxo import grafo

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture
def maquina(tmp_path):
    """O roteiro de verdade com um `ssh` e um atualizador falsos, que anotam o que foi pedido."""
    (tmp_path / "tools").mkdir()
    for f in ("atualizar_itcampo.sh", "atualizar_no.sh"):
        shutil.copy(RAIZ / "tools" / f, tmp_path / "tools" / f)
    ligada, pedidos = tmp_path / "ligada", tmp_path / "pedidos"
    corpo = {"bin/ssh": f'cat >/dev/null; [ -e {ligada} ] || exit 255; echo "ssh $*" >> {pedidos}; '
                        f'case "$*" in *"claude.cmd update"*) [ ! -e {tmp_path}/cai ] || {{ rm {ligada}; exit 255; }};; esac; '
                        f'case "$*" in *atualizar_programas*) [ ! -e {tmp_path}/quebra ] || exit 1;; esac; echo 2.1.0',
             ".venv/bin/python": f'echo "py $*" >> {pedidos}; [ -e {ligada} ]'}
    for nome, c in corpo.items():
        p = tmp_path / nome
        p.parent.mkdir(parents=True)
        p.write_text(f"#!/bin/bash\n{c}\n")
        p.chmod(0o755)

    def rodar(*args):
        pedidos.write_text("")
        r = subprocess.run(["bash", str(tmp_path / "tools/atualizar_itcampo.sh"), *args], capture_output=True, text=True,
                           env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"})
        return r.returncode, r.stdout, pedidos.read_text()
    return tmp_path, ligada, rodar


def test_fora_do_ar_nao_e_erro_e_nada_e_tentado(maquina):
    raiz, _, rodar = maquina
    for modo in ((), ("--diario",), ("--diario",)):
        rc, saida, pedidos = rodar(*modo)
        assert rc == 0 and '"nao_verificado"' in saida and not pedidos
    assert (raiz / "data/itcampo_atualizacao_pendente").is_file()


def test_na_volta_a_diaria_paga_a_semanal_uma_vez_so(maquina):
    raiz, ligada, rodar = maquina
    rodar()
    ligada.touch()
    rc, _, pedidos = rodar("--diario")
    assert rc == 0 and "claude.cmd update" in pedidos and "--no itcampo-win --aplicar\n" in pedidos
    assert not (raiz / "data/itcampo_atualizacao_pendente").exists()
    rc, _, pedidos = rodar("--diario")
    assert rc == 0 and "claude.cmd update" not in pedidos and "--aplicar --seguranca" in pedidos


def test_diaria_perdida_sozinha_nao_cria_pendencia(maquina):
    raiz, _, rodar = maquina
    rodar("--diario")
    assert not (raiz / "data/itcampo_atualizacao_pendente").exists()


def test_queda_no_meio_vira_pendencia_e_nao_erro(maquina):
    raiz, ligada, rodar = maquina
    ligada.touch()
    (raiz / "cai").touch()
    rc, saida, _ = rodar()
    assert rc == 0 and "saiu do ar no meio" in saida and (raiz / "data/itcampo_atualizacao_pendente").is_file()


def test_falha_com_a_maquina_no_ar_continua_erro(maquina):
    raiz, ligada, rodar = maquina
    ligada.touch()
    (raiz / "quebra").touch()
    rc, saida, _ = rodar()
    assert rc == 1 and "programas-wsl" in saida and "nao_verificado" not in saida


def test_rotinas_do_itcampo_rodam_na_vm1_para_nao_ficar_presas_na_fila():
    rot = grafo.carregar().rotinas
    for nome in ("atualizar_itcampo", "programas_seguranca_itcampo"):
        assert rot[nome].nos == ["vm1"] and "tools/atualizar_itcampo.sh" in rot[nome].comando


def test_semanal_que_nunca_rodou_e_paga_pela_diaria(maquina):
    """27/12/2026: a ficha da semanal de domingo não chegou a existir; sem ela rodar, ninguém criava a pendência."""
    raiz, ligada, rodar = maquina
    ligada.touch()
    feita = raiz / "data/itcampo_atualizacao_semanal_em"
    rc, _, pedidos = rodar("--diario")                                     # sem registro da última semanal
    assert rc == 0 and "claude.cmd update" in pedidos and feita.is_file()
    assert "claude.cmd update" not in rodar("--diario")[2]                 # paga uma vez só
    velho = feita.stat().st_mtime - 8 * 86400
    os.utime(feita, (velho, velho))
    assert "claude.cmd update" in rodar("--diario")[2]
    os.utime(feita, (velho, velho))
    assert "--aplicar --seguranca" not in rodar("--simular")[2] and feita.stat().st_mtime == velho   # ensaio não conta como feita
