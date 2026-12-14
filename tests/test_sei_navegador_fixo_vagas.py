# -*- coding: utf-8 -*-
"""Navegador fixo do MOTOR por vaga + fila única de login (14/12/2026). Medido 12–14/12: 100% das falhas de conexão do
E2/E3 eram em `sip/login.php` — cada processo lançava um Chromium e logava; com 2+ logins simultâneos o SEI fechava a
conexão e o teto adaptativo descia a 1. Cada job pega uma vaga (trava por arquivo) e reaproveita o navegador logado."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time

import tools.sei_reader as SR


def test_sem_interruptor_nao_ha_vaga(monkeypatch):
    monkeypatch.delenv(SR.ENV_FIXO_VAGAS, raising=False)
    assert SR.vagas_fixo() == 0
    monkeypatch.setenv(SR.ENV_FIXO_VAGAS, "x")
    assert SR.vagas_fixo() == 0


def test_cada_processo_pega_uma_vaga_diferente(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_SEI_FIXO_DIR", str(tmp_path))
    monkeypatch.setattr(SR, "_SLOT_FIXO", None)
    # outro processo segura a vaga 1 enquanto vive
    seg = subprocess.Popen([sys.executable, "-c",
                            "import fcntl,os,sys,time;fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR);"
                            "fcntl.flock(fd,fcntl.LOCK_EX);print('ok',flush=True);time.sleep(30)",
                            str(tmp_path / "vaga1.lock")], stdout=subprocess.PIPE, text=True)
    try:
        assert seg.stdout.readline().strip() == "ok"
        assert SR.reservar_vaga_fixo(2) == 2
        assert SR.reservar_vaga_fixo(2) == 2          # o mesmo processo continua na sua vaga
    finally:
        seg.kill()
        os.close(SR._SLOT_FIXO[1])
        monkeypatch.setattr(SR, "_SLOT_FIXO", None)


def test_todas_ocupadas_devolve_none(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_SEI_FIXO_DIR", str(tmp_path))
    monkeypatch.setattr(SR, "_SLOT_FIXO", None)
    seg = subprocess.Popen([sys.executable, "-c",
                            "import fcntl,os,sys,time;fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR);"
                            "fcntl.flock(fd,fcntl.LOCK_EX);print('ok',flush=True);time.sleep(30)",
                            str(tmp_path / "vaga1.lock")], stdout=subprocess.PIPE, text=True)
    try:
        assert seg.stdout.readline().strip() == "ok"
        assert SR.reservar_vaga_fixo(1) is None
    finally:
        seg.kill()


def test_comando_do_fixo_tem_porta_perfil_e_ua_de_desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_SEI_FIXO_DIR", str(tmp_path))
    monkeypatch.delenv("SEI_HEADED", raising=False)
    cmd = SR.comando_fixo(3, "/x/chrome", ["--headless", "--disable-gpu", "--user-data-dir=/outro"])
    assert f"--remote-debugging-port={SR.PORTA_FIXO_BASE + 3}" in cmd
    assert f"--user-data-dir={tmp_path / 'perfil3'}" in cmd and "--user-data-dir=/outro" not in cmd
    assert "--headless=new" in cmd and "--headless" not in cmd and "--disable-gpu" in cmd
    assert any(a.startswith("--user-agent=") and "HeadlessChrome" not in a for a in cmd)


def test_fila_de_login_um_por_vez_e_com_intervalo(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_SEI_FIXO_DIR", str(tmp_path))
    monkeypatch.setenv("JFN_SEI_LOGIN_INTERVALO_S", "0.3")
    dentro, max_dentro, inicios = [0], [0], []

    async def um():
        async with SR.fila_de_login():
            dentro[0] += 1
            max_dentro[0] = max(max_dentro[0], dentro[0])
            inicios.append(time.monotonic())
            await asyncio.sleep(0.05)
            dentro[0] -= 1

    async def tres():          # o flock é por fd: no mesmo processo cada `fila_de_login` abre o seu e disputa
        await asyncio.gather(um(), um(), um())

    asyncio.run(tres())
    assert max_dentro[0] == 1
    inicios.sort()
    assert all(b - a >= 0.25 for a, b in zip(inicios, inicios[1:]))
