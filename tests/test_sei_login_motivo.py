"""Login falho sem motivo não se investiga (22/11/2026, it-campo): 42 "LOGIN FALHOU" em 40 min, em todas as sessões,
e nenhuma linha dizia o que o SEI (ou a rede) respondeu — `login()` engolia o erro de cada tentativa. O motivo da
ÚLTIMA tentativa fica em `sei_reader.ULTIMA_FALHA_LOGIN`; o retorno (bool) não muda para os 17 chamadores."""
import asyncio

from playwright.async_api import Error as PWError

from tools import sei_reader as SR

import pytest


@pytest.fixture(autouse=True)
def _sem_pg_real(monkeypatch):
    """O disjuntor da credencial escreve no PG: nos testes de login ele vira um registro em memória."""
    chamadas = []
    monkeypatch.setattr(SR, "suspender_sei_por_credencial", lambda alerta, **k: chamadas.append(alerta) or True)
    return chamadas


class _PgSemRede:
    url = "chrome-error://chromewebdata/"

    async def goto(self, url, **kw):
        raise PWError("net::ERR_NAME_NOT_RESOLVED at https://sei.rj.gov.br/sip/login.php")

    async def wait_for_timeout(self, ms):
        pass


class _PgLoginRecusado:
    url = "https://sei.rj.gov.br/sip/login.php"

    class _R:
        status = 200

    async def goto(self, url, **kw):
        return self._R()

    async def evaluate(self, js, *a):
        if "txtUsuario" in js and "opts" in js:
            return {"user": True, "pwd": True, "opts": [{"v": "31", "t": "ITERJ"}]}
        if "innerText" in js:
            return "Usuário ou senha inválida."
        return None

    async def fill(self, *a, **k):
        pass

    async def select_option(self, *a, **k):
        pass

    async def title(self):
        return "SIP - Login"

    async def wait_for_timeout(self, ms):
        pass


def test_login_sem_rede_guarda_o_erro_de_navegacao():
    assert asyncio.run(SR.login(_PgSemRede(), tentativas=2)) is False
    assert "ERR_NAME_NOT_RESOLVED" in SR.ULTIMA_FALHA_LOGIN


def test_login_que_volta_ao_login_php_guarda_a_pagina():
    assert asyncio.run(SR.login(_PgLoginRecusado(), tentativas=2)) is False
    assert "login.php" in SR.ULTIMA_FALHA_LOGIN and "senha inválida" in SR.ULTIMA_FALHA_LOGIN


class _Dialogo:
    type = "alert"

    def __init__(self, msg):
        self.message = msg
        self.fechado = False

    async def dismiss(self):
        self.fechado = True


class _PgAlertCredencial(_PgLoginRecusado):
    """Medido em 4/12/2026 no it-campo: POST com a credencial do .env → o SIP volta ao login.php e responde por
    alert() 'Usuário ou Senha Inválida.' — o corpo da página só tem a lista de órgãos."""

    def __init__(self, alerta="Usuário ou Senha Inválida."):
        self.alerta, self.ouvintes, self.envios, self.dialogos = alerta, [], 0, []

    def on(self, evento, f):
        assert evento == "dialog"
        self.ouvintes.append(f)

    def remove_listener(self, evento, f):
        self.ouvintes.remove(f)

    async def evaluate(self, js, *a):
        if "b.click()" in js:
            self.envios += 1
            d = _Dialogo(self.alerta)
            self.dialogos.append(d)
            for f in list(self.ouvintes):
                f(d)
            return None
        if "innerText" in js:
            return "GOVERNO DO ESTADO DO RIO DE JANEIRO Sistema Eletrônico de Informações AGENERSA AGERIO"
        return await super().evaluate(js, *a)


def test_alert_de_credencial_recusada_vira_motivo_e_nao_repete(_sem_pg_real):
    pg = _PgAlertCredencial()
    assert asyncio.run(SR.login(pg, tentativas=25)) is False
    assert pg.envios == 1, "senha recusada não se repete (25× por sessão bloqueia a conta)"
    assert SR.CREDENCIAL_RECUSADA is True
    assert "credencial recusada" in SR.ULTIMA_FALHA_LOGIN and "Usuário ou Senha Inválida." in SR.ULTIMA_FALHA_LOGIN
    assert pg.dialogos[0].fechado and pg.ouvintes == []
    assert _sem_pg_real == ["Usuário ou Senha Inválida."], "a 1ª recusa aciona o disjuntor da frota"


def test_alert_que_nao_e_credencial_entra_no_motivo_e_segue_tentando():
    pg = _PgAlertCredencial(alerta="Escolha um Órgão.")
    assert asyncio.run(SR.login(pg, tentativas=2)) is False
    assert pg.envios == 2 and SR.CREDENCIAL_RECUSADA is False
    assert "Escolha um Órgão." in SR.ULTIMA_FALHA_LOGIN and "continuou no login" in SR.ULTIMA_FALHA_LOGIN


def test_credencial_recusada_reconhece_os_textos_do_sip():
    for t in ("Usuário ou Senha Inválida.", "Senha expirada.", "Usuário bloqueado."):
        assert SR.credencial_recusada(t), t
    for t in ("", "Escolha um Órgão.", "Informe a Senha."):
        assert not SR.credencial_recusada(t), t


def test_disjuntor_tira_e2_e3_da_liberacao_e_registra_o_motivo(monkeypatch):
    import importlib
    real = importlib.reload(SR).suspender_sei_por_credencial      # a função de verdade (a fixture trocou a do módulo)
    sqls = []

    class _Con:
        rowcount = 2
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, args=()):
            sqls.append((sql, args)); return self
        def commit(self): sqls.append(("COMMIT", ()))

    assert real("Usuário ou Senha Inválida.", conectar=_Con) is True
    assert "DELETE FROM liberacao" in sqls[0][0] and sqls[0][1] == (["E2", "E3"],)
    assert "sei_credencial_recusada" in sqls[1][1] and sqls[-1][0] == "COMMIT"
