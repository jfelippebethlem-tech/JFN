# -*- coding: utf-8 -*-
"""A sessão do SIAFE tem de ser ENCERRADA ao fim de cada coleta, e o re-login após erro interno tem de esperar.

Medido em 28/10/2026: nenhum fluxo fazia logout — só fechava o navegador. A sessão seguia viva no servidor
("Sua sessão expira em: 29:49") e o par seguinte do dreno, ~4 min depois, recebia NullPointerException no
RootMenuParser em exercícios que logam normalmente (217200/2022, 254100/2020). O retry em 4 s só gastava as
três tentativas na mesma sessão presa.
"""
from __future__ import annotations

import asyncio

from playwright.async_api import Error as PWError

from compliance_agent import siafe_ob_orcamentaria as S


class _Pagina:
    def __init__(self, logado=True, logout_explode=False):
        self.logado, self.logout_explode, self.saiu, self.esperas = logado, logout_explode, False, []

    async def evaluate(self, js):
        if "a.xyo" in js:
            return self.logado
        if "'Sair'" in js:
            if self.logout_explode:
                raise PWError("Target page, context or browser has been closed")
            self.saiu = True

    async def wait_for_timeout(self, ms):
        self.esperas.append(ms)

    @property
    def context(self):
        return self

    async def clear_cookies(self, **filtro):
        self.limpezas = getattr(self, "limpezas", []) + [filtro]


class _Browser:
    fechado = False

    async def close(self):
        self.fechado = True


def test_encerrar_faz_logout_e_fecha():
    pg, b = _Pagina(), _Browser()
    asyncio.run(S._encerrar(pg, b))
    assert pg.saiu and b.fechado


def test_encerrar_sem_sessao_so_fecha():
    pg, b = _Pagina(logado=False), _Browser()
    asyncio.run(S._encerrar(pg, b))
    assert not pg.saiu and b.fechado


def test_logout_que_falha_nao_impede_fechar():
    pg, b = _Pagina(logout_explode=True), _Browser()
    asyncio.run(S._encerrar(pg, b))
    assert b.fechado


def test_toda_coleta_encerra_a_sessao():
    import inspect
    fonte = inspect.getsource(S)
    assert "finally:\n            await b.close()" not in fonte
    assert fonte.count("await _encerrar(pg, b)") >= 5


def test_relogin_apos_erro_interno_espera_240s(monkeypatch):
    async def _login(pg, ex):
        return {"ok": False, "erro": "erro_interno_siafe"}
    monkeypatch.setattr(S, "_login", _login)
    pg = _Pagina()
    r = asyncio.run(S._login_e_navegar(pg, 2022, tentativas=3))
    assert r["ultimo"]["erro"] == "erro_interno_siafe"
    assert pg.esperas == [240_000, 240_000]          # entre as tentativas, não depois da última


def test_relogin_outro_erro_segue_rapido(monkeypatch):
    async def _login(pg, ex):
        return {"ok": False, "erro": "login_falhou"}
    monkeypatch.setattr(S, "_login", _login)
    pg = _Pagina()
    asyncio.run(S._login_e_navegar(pg, 2022, tentativas=2))
    assert pg.esperas == [4000]


def test_tela_sem_campo_de_usuario_e_nomeada(monkeypatch):
    """28/10/2026 09:47: 'Page.fill: Timeout 30000ms' sem dizer o que havia na tela. Agora o login nomeia."""
    from playwright.async_api import TimeoutError as PwTimeout

    class _Tela(_Pagina):
        url = "https://www5.fazenda.rj.gov.br/SiafeRio/faces/errorDisplay.jsp"
        async def goto(self, *a, **k): pass
        async def wait_for_selector(self, *a, **k): raise PwTimeout("sem campo")
        async def inner_text(self, _s): return "Ocorreu um   erro\\n sessão"
    monkeypatch.setenv("SIAFE_USER", "u"); monkeypatch.setenv("SIAFE_PASS", "p")
    monkeypatch.setattr("compliance_agent.envfile.carregar_env", lambda: None)
    r = asyncio.run(S._login(_Tela(logado=False), 2022))
    assert r["erro"] == "tela_login_sem_campo" and "errorDisplay" in r["url"] and "Ocorreu" in r["detail"]


def test_tela_de_erro_no_login_tambem_espera_240s(monkeypatch):
    async def _login(pg, ex):
        return {"ok": False, "erro": "tela_login_sem_campo"}
    monkeypatch.setattr(S, "_login", _login)
    pg = _Pagina()
    asyncio.run(S._login_e_navegar(pg, 2020, tentativas=2))
    assert pg.esperas == [240_000]


def test_relogin_apos_erro_interno_usa_sessao_nova(monkeypatch):
    """29/10/2026: as tentativas 2 e 3 reabriam a sessão QUEBRADA (mesmo cookie) e caíam na errorDisplay."""
    async def _login(pg, ex):
        return {"ok": False, "erro": "erro_interno_siafe"}
    monkeypatch.setattr(S, "_login", _login)
    monkeypatch.setattr(S, "LOGIN_URL", "https://www5.fazenda.rj.gov.br/SiafeRio/faces/login.jsp")
    pg = _Pagina()
    r = asyncio.run(S._login_e_navegar(pg, 2022, tentativas=3))
    assert pg.limpezas == [{"domain": "www5.fazenda.rj.gov.br"}] * 2      # só o domínio do SIAFE 1
    assert r["erros"] == ["erro_interno_siafe"] * 3


def test_outro_erro_nao_limpa_cookies(monkeypatch):
    async def _login(pg, ex):
        return {"ok": False, "erro": "login_falhou"}
    monkeypatch.setattr(S, "_login", _login)
    pg = _Pagina()
    asyncio.run(S._login_e_navegar(pg, 2022, tentativas=2))
    assert not getattr(pg, "limpezas", [])


def test_aviso_da_sefaz_nao_e_login_feito(monkeypatch):
    """27/12/2026: a página de aviso não tem campo de senha e virava `ok: True`; a coleta seguia sem sistema na tela."""
    class _Aviso(_Pagina):
        url = "https://siafe2.fazenda.rj.gov.br/Siafe/faces/login.jsp"
        async def goto(self, *a, **k): pass
        async def fill(self, *a, **k): pass
        async def press(self, *a, **k): pass
        async def click(self, *a, **k): pass
        async def select_option(self, *a, **k): pass
        async def wait_for_selector(self, *a, **k): pass
        async def wait_for_load_state(self, *a, **k): pass
        async def screenshot(self, *a, **k): pass
        async def inner_text(self, _s): return "SECRETARIA DE FAZENDA\n nosso serviço de segurança da\n informação bloqueia acessos"
        async def evaluate(self, js):
            if "cbxExercicio" in js: return "2026"
            if "itxSenhaAtual::content').value" in js: return 6
            return False if "a.xyo" in js or "itxSenhaAtual" in js else None
    monkeypatch.setenv("SIAFE_USER", "u"); monkeypatch.setenv("SIAFE_PASS", "p")
    monkeypatch.setattr("compliance_agent.envfile.carregar_env", lambda: None)
    r = asyncio.run(S._login(_Aviso(logado=False), 2026))
    assert r["ok"] is False and r["erro"] == "aviso_sefaz" and "Fazenda".lower() in r["detail"].lower()


def test_aviso_da_sefaz_para_e_trava_as_outras_rotinas_por_uma_hora(monkeypatch, tmp_path):
    monkeypatch.setattr(S, "_TRAVA_AVISO", tmp_path / "aviso.json")
    monkeypatch.setattr("compliance_agent.envfile.carregar_env", lambda: None)
    idas = []

    async def _bruto(pg, ex):
        idas.append(1)
        return {"ok": False, "erro": "aviso_sefaz"}
    monkeypatch.setattr(S, "_login_bruto", _bruto)
    pg = _Pagina()
    asyncio.run(S._login_e_navegar(pg, 2026, tentativas=3))
    assert len(idas) == 1 and pg.esperas == []                                   # não repete
    r = asyncio.run(S._login(_Pagina(), 2026))                                   # outra rotina, minutos depois
    assert r["erro"] == "aviso_sefaz" and r["nao_tentei"] and len(idas) == 1
    desde = S._TRAVA_AVISO.stat().st_mtime
    assert S._espera_do_aviso(desde + 3599) > 0 and S._espera_do_aviso(desde + 3601) == 0


def test_aviso_que_volta_no_mesmo_dia_dobra_a_espera_ate_o_teto(monkeypatch, tmp_path):
    import os
    import time
    f = tmp_path / "aviso.json"
    monkeypatch.setattr(S, "_TRAVA_AVISO", f)
    horas = []
    for _ in range(5):
        S._registrar_aviso()
        horas.append(round(S._espera_do_aviso() / 3600))
    assert horas == [1, 2, 4, 8, 8]
    ontem = time.time() - 13 * 3600
    os.utime(f, (ontem, ontem))
    S._registrar_aviso()
    assert round(S._espera_do_aviso() / 3600) == 1                               # aviso isolado volta a 1 h
    f.write_text("estragado")
    assert round(S._espera_do_aviso() / 3600) == 1


def test_login_que_falhou_segura_o_seguinte_por_4_minutos_e_o_que_entrou_libera(monkeypatch, tmp_path):
    monkeypatch.setattr(S, "_CARIMBO_FALHA", tmp_path / "falhou.json")
    monkeypatch.setattr("compliance_agent.envfile.carregar_env", lambda: None)
    respostas = [PWError("caiu no meio"), {"ok": False, "erro": "login_falhou"}, {"ok": True}, {"ok": True}]

    async def _bruto(pg, ex):
        r = respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(S, "_login_bruto", _bruto)
    esperas = []
    for i in range(4):                                                           # cada volta é outra rotina
        pg = _Pagina()
        try:
            asyncio.run(S._login(pg, 2026))
        except PWError:
            assert i == 0
        esperas.append(sum(pg.esperas))
    assert esperas[0] == 0 and esperas[3] == 0
    assert all(230_000 < e <= 240_000 for e in esperas[1:3])


def test_trava_de_processo_morto_nao_segura_a_fila(monkeypatch, tmp_path):
    import json
    import subprocess
    import sys
    from compliance_agent import siafe_runner as R
    monkeypatch.setattr(R, "_LOCK", tmp_path / "siafe_lock.json")
    assert R._acquire("vivo") and R.lock_status()["locked"] and not R._acquire("outro")
    p = subprocess.Popen([sys.executable, "-c", ""]); p.wait()
    R._LOCK.write_text(json.dumps({**json.loads(R._LOCK.read_text()), "pid": p.pid}))
    assert not R.lock_status()["locked"] and R._acquire("outro")
    R._LOCK.write_text(json.dumps({**json.loads(R._LOCK.read_text()), "pid": 1, "maquina": "outra"}))
    assert R.lock_status()["locked"]                     # de outra máquina não dá para saber: vale o prazo
