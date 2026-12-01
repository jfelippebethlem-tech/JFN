# -*- coding: utf-8 -*-
"""Chave única do freebuff (tools/freebuff_chave.py) — dono 1/12: «usar o freebuff ou não, conforme eu queira»."""
from types import SimpleNamespace

from tools import freebuff_chave as C

CRON = ("0 * * * * outra coisa\n"
        "*/10 * * * * sombra vm3  #FREEBUFF-SEMANA conta principal\n"
        "#PAUSA-BANCADA */10 * * * * sombra vm1  #FREEBUFF-SEMANA 3ª conta\n"
        "#E11E12-FREEBUFF-VM2 */10 * * * * sombra vm2  #FREEBUFF-SEMANA iterjremoto\n"
        "17 5 * * * renovar  #FREEBUFF-MEMORIA\n")


def test_desligar_e_religar_volta_exatamente_ao_crontab_original():
    off = C.cron_com_chave(CRON, ligado=False)
    assert "0 * * * * outra coisa" in off.splitlines()                      # o resto do cron intacto
    assert C.estado_cron(off) == {"linhas": 4, "desligadas_pela_chave": 4, "pausadas_por_bancada": 1, "ativas": 0}
    assert C.cron_com_chave(off, ligado=False) == off                        # idempotente
    assert C.cron_com_chave(off, ligado=True) == CRON                        # pausa de bancada continua por baixo


def test_desligar_fecha_sessoes_para_a_sombra_e_tira_o_juiz_da_vm2():
    feitos = []

    def rodar(cmd, input=None, **k):
        feitos.append((cmd, input))
        if cmd == ["crontab", "-l"]:
            return SimpleNamespace(returncode=0, stdout=CRON)
        if cmd[:2] == ["ps", "-eo"]:
            return SimpleNamespace(returncode=0, stdout=(" 101 .venv/bin/python -m tools.freebuff_p --sombra 500\n"
                                                         " 102 bash -c pgrep freebuff_p --sombra\n"))
        return SimpleNamespace(returncode=0, stdout="")
    r = C.chavear(False, rodar=rodar)
    assert r["cron_ok"] and r["juiz_vm2_ok"] and r["sombra_vm1"] == 1
    assert ["kill", "101"] in [c for c, _ in feitos]                          # só a rodada; nunca quem procura
    assert any("JFN_FREEBUFF_JUIZ=0" in " ".join(c) for c, _ in feitos)
    assert not any("JFN_OPUS_FORA_PERICIA" in " ".join(c) for c, _ in feitos)   # a trava do Opus é outra decisão
    novo = next(i for c, i in feitos if c == ["crontab", "-"])
    assert C.estado_cron(novo)["ativas"] == 0
