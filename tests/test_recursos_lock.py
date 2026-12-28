# -*- coding: utf-8 -*-
"""Testes do browser_lock — robustez a reboot (o bug que travou o SEI sweep após restart da VM).

Um lock criado antes do último boot tem de ser considerado obsoleto na hora (PID reusado após reboot
pode parecer vivo). Também: lock de PID morto é obsoleto; lock do próprio processo vivo NÃO é."""
import os
import time

from compliance_agent import recursos


def _escreve_lock(pid, ts):
    recursos._LOCK.parent.mkdir(parents=True, exist_ok=True)
    recursos._LOCK.write_text(f"{pid}:{ts}", encoding="utf-8")


def _limpa():
    try:
        recursos._LOCK.unlink()
    except OSError:
        pass


def test_lock_anterior_ao_boot_e_obsoleto(monkeypatch):
    # boot "agora"; lock criado 1h ANTES do boot, com PID que (fingimos) está vivo → ainda assim obsoleto
    agora = time.time()
    monkeypatch.setattr(recursos, "_boot_time", lambda: agora)
    monkeypatch.setattr(recursos, "_pid_vivo", lambda pid: True)
    _escreve_lock(999999, agora - 3600)
    try:
        assert recursos._lock_obsoleto(idade_max=1800) is True
    finally:
        _limpa()


def test_lock_de_pid_morto_e_obsoleto(monkeypatch):
    monkeypatch.setattr(recursos, "_boot_time", lambda: 0.0)  # ignora boot
    monkeypatch.setattr(recursos, "_pid_vivo", lambda pid: False)
    _escreve_lock(999999, time.time())
    try:
        assert recursos._lock_obsoleto(idade_max=1800) is True
    finally:
        _limpa()


def test_lock_proprio_vivo_e_recente_nao_e_obsoleto(monkeypatch):
    # lock do PRÓPRIO processo (vivo), criado DEPOIS do boot, recente → NÃO obsoleto (não roubar lock válido)
    monkeypatch.setattr(recursos, "_boot_time", lambda: time.time() - 86400)  # boot ontem
    _escreve_lock(os.getpid(), time.time())
    try:
        assert recursos._lock_obsoleto(idade_max=1800) is False
    finally:
        _limpa()


def test_boot_time_real_le_proc_stat():
    # /proc/stat existe no Linux da VM → btime > 0 e no passado
    bt = recursos._boot_time()
    assert bt == 0.0 or (0 < bt <= time.time())


def test_aquisicao_rouba_lock_pre_boot(monkeypatch):
    # integração: com um lock pré-boot, _tentar_adquirir deve ROUBAR e adquirir p/ o processo atual
    agora = time.time()
    monkeypatch.setattr(recursos, "_boot_time", lambda: agora)
    monkeypatch.setattr(recursos, "_pid_vivo", lambda pid: True)
    _escreve_lock(999999, agora - 3600)
    try:
        assert recursos._tentar_adquirir(idade_max=1800) is True
        dono = recursos._LOCK.read_text(encoding="utf-8").split(":")[0]
        assert int(dono) == os.getpid()
    finally:
        _limpa()


def test_lock_com_nome_e_um_arquivo_a_parte_e_nao_bloqueia_o_padrao(tmp_path, monkeypatch):
    """Dois slots (SEI × SIAFE): cada família serializa a sua, e no máximo dois Chromiums na VM (11/09/2026)."""
    import compliance_agent.recursos as R
    monkeypatch.setattr(R, "_LOCK", tmp_path / "browser.lock")
    assert R._arquivo_lock("siafe") == tmp_path / "browser_siafe.lock"
    with R.browser_lock(espera_max=1):
        with R.browser_lock(espera_max=1, nome="siafe"):        # slot diferente: não espera
            assert (tmp_path / "browser.lock").exists() and (tmp_path / "browser_siafe.lock").exists()
        assert not (tmp_path / "browser_siafe.lock").exists()   # soltou só o seu
        assert (tmp_path / "browser.lock").exists()
    assert not (tmp_path / "browser.lock").exists()


def test_vagas_deixam_n_navegadores_e_o_seguinte_espera(monkeypatch, tmp_path):
    """Religação O9.0 (26/11/2026): no it-campo o motor libera 6 árvores (slot `navegador` = 6), mas a trava de UM
    navegador por máquina as enfileirava — as outras esperavam 1.800 s e estouravam (11 árvores em 30 min). Com
    JFN_NAVEGADOR_VAGAS=N a trava aceita N navegadores; sem a variável segue 1 (painel e scripts fora do motor)."""
    import asyncio
    monkeypatch.setattr(recursos, "_LOCK", tmp_path / "browser.lock")

    async def cenario():
        async with recursos.browser_lock_async(espera_max=1, intervalo=0.05, vagas=2):
            async with recursos.browser_lock_async(espera_max=1, intervalo=0.05, vagas=2):
                try:
                    async with recursos.browser_lock_async(espera_max=0.2, intervalo=0.05, vagas=2):
                        return "terceiro entrou"
                except TimeoutError:
                    return "terceiro esperou"
    assert asyncio.run(cenario()) == "terceiro esperou"
    monkeypatch.setenv("JFN_NAVEGADOR_VAGAS", "3")
    assert recursos.vagas_navegador() == 3
    monkeypatch.delenv("JFN_NAVEGADOR_VAGAS")
    assert recursos.vagas_navegador() == 1


def test_siafe_tem_uma_vaga_mesmo_com_o_motor_liberando_varias(monkeypatch, tmp_path):
    """28/12/2026: JFN_NAVEGADOR_VAGAS=8 (feito para o SEI) abria 2 sessões do SIAFE no mesmo IP; veio o aviso da SEFAZ."""
    import asyncio
    monkeypatch.setattr(recursos, "_LOCK", tmp_path / "browser.lock")
    monkeypatch.setenv("JFN_NAVEGADOR_VAGAS", "8")

    async def segundo(nome):
        async with recursos.browser_lock_async(nome=nome):
            try:
                async with recursos.browser_lock_async(nome=nome, espera_max=0, intervalo=0):
                    return "entrou"
            except TimeoutError:
                return "esperou"
    assert asyncio.run(segundo("siafe")) == "esperou"
    assert asyncio.run(segundo(None)) == "entrou"           # o SEI segue com as vagas do motor


def test_trava_do_siafe_nao_vence_com_a_coleta_viva(monkeypatch, tmp_path):
    """28/12/2026: a coleta de dias levou 80 min; aos 30 a trava podia ser tomada e abrir 2ª sessão no mesmo IP."""
    import asyncio
    import time as t
    monkeypatch.setattr(recursos, "_LOCK", tmp_path / "browser.lock")
    monkeypatch.setattr(recursos, "_boot_time", lambda: 0.0)

    async def entra(nome, idade, pid):
        recursos._arquivo_lock(nome).write_text(f"{pid}:{t.time() - idade}")
        try:
            async with recursos.browser_lock_async(nome=nome, espera_max=0, intervalo=0, vagas=1):
                return True
        except TimeoutError:
            return False
    vivo, morto = os.getpid(), 2 ** 22 + 1
    assert asyncio.run(entra("siafe", 80 * 60, vivo)) is False
    assert asyncio.run(entra("siafe", 60, morto)) is True           # dono morto solta na hora
    assert asyncio.run(entra("siafe", 7 * 3600, vivo)) is True      # processo pendurado não prende para sempre
    assert asyncio.run(entra(None, 80 * 60, vivo)) is True          # o SEI segue em 30 min
