"""29/12/2026, dono: «numa mesma sessao do siafe vc pode abrir varias janelas e operar nelas sem necessidade de varios logins»."""
import asyncio
from contextlib import asynccontextmanager

import pytest
from playwright.async_api import Error as PWError

from compliance_agent import siafe_ob_orcamentaria as S


class Pagina:
    def __init__(self, sis):
        self.sis, self.url, self.fechada, self.logada = sis, "about:blank", False, False

    async def goto(self, url, **_):
        self.url, self.logada = url, self.sis.viva

    async def wait_for_timeout(self, _):
        if not self.logada:
            self.url = "https://siafe/login.jsp"

    async def evaluate(self, js, *_):
        if "'Sair'" in js:
            self.sis.viva, self.sis.saidas = False, self.sis.saidas + 1
            return None
        return self.logada and self.sis.viva

    async def close(self):
        self.fechada = True


class Sistema:
    """Navegador e servidor de mentira: contam logins, saídas, janelas e navegadores."""

    def __init__(self):
        self.viva, self.saidas, self.logins, self.navegadores, self.paginas, self.travas = False, 0, [], 0, [], 0

    async def new_page(self):
        self.paginas.append(Pagina(self))
        return self.paginas[-1]

    async def close(self):
        self.viva = False


@pytest.fixture
def sis(monkeypatch):
    x = Sistema()

    @asynccontextmanager
    async def trava(**_):
        x.travas += 1
        assert x.travas == 1
        yield
        x.travas -= 1

    @asynccontextmanager
    async def pw():
        yield None

    async def novo(_pw, _headless=True):
        x.navegadores += 1
        return x, await x.new_page()

    async def bruto(pg, ex):
        x.logins.append(ex)
        x.viva = pg.logada = True
        pg.url = "https://siafe/faces/workspace.jsp?_adf.ctrl-state=abc"
        return {"ok": True}
    monkeypatch.setattr(S, "browser_lock_async", trava)
    monkeypatch.setattr("playwright.async_api.async_playwright", pw)
    monkeypatch.setattr(S, "_novo_browser", novo)
    monkeypatch.setattr(S, "_login_bruto", bruto)
    return x


async def _coleta(ex=2026, erro=None):
    async with S.navegador() as (b, pg):
        try:
            r = await S._login(pg, ex)
            if erro:
                raise erro
            return r
        finally:
            await S._encerrar(pg, b)


def _rodar(corpo):
    async def tudo():
        async with S.sessao_unica() as s:
            await corpo()
            return s
    return asyncio.run(tudo())


def test_doze_dias_com_um_login_e_uma_janela_para_cada(sis):
    async def corpo():
        for _ in range(12):
            assert (await _coleta())["ok"]
        assert [p.fechada for p in sis.paginas] == [False] + [True] * 11      # a que fez o login segura a sessão
        assert "ctrl-state" not in sis.paginas[-1].url
    s = _rodar(corpo)
    assert (sis.logins, sis.navegadores, sis.saidas, sis.travas, s.janelas) == ([2026], 1, 1, 0, 11)


def test_sem_sessao_unica_nada_muda(sis):
    async def duas():
        await _coleta()
        await _coleta()
    asyncio.run(duas())
    assert (sis.logins, sis.navegadores, sis.saidas, sis.travas) == ([2026, 2026], 2, 2, 0)


def test_sessao_que_venceu_entra_de_novo_e_segue(sis):
    async def corpo():
        await _coleta()
        sis.viva = False
        assert (await _coleta())["ok"] and (await _coleta())["mesma_sessao"]
    _rodar(corpo)
    assert (sis.logins, sis.navegadores) == ([2026, 2026], 1)


def test_outro_exercicio_sai_e_entra(sis):
    async def corpo():
        for ex in (2026, 2026, 2025, 2025):
            await _coleta(ex)
    _rodar(corpo)
    assert (sis.logins, sis.saidas) == ([2026, 2025], 2)


def test_tela_que_cai_fecha_tudo_e_solta_a_trava(sis):
    async def corpo():
        with pytest.raises(PWError):
            await _coleta(erro=PWError("caiu"))
        assert sis.travas == 0
        await _coleta()
    _rodar(corpo)
    assert (sis.navegadores, sis.travas) == (2, 0)


def test_aninhar_usa_a_sessao_de_fora(sis):
    async def corpo():
        await _coleta()
        async with S.sessao_unica():
            await _coleta()
        await _coleta()
    _rodar(corpo)
    assert sis.logins == [2026]


class TelaComFiltro:
    """A tela reaberta na sessão única: `linhas` de filtro; «Limpar» só funciona se `limpa`."""

    def __init__(self, linhas, limpa=True):
        self.linhas, self.limpa, self.cliques = linhas, limpa, []

    def locator(self, sel):
        n = int(sel.split("table_rtfFilter:")[1].split(":")[0])

        class L:
            async def count(_):
                return int(n < self.linhas)
        return L()

    async def wait_for_timeout(self, _):
        pass


@pytest.mark.parametrize("linhas,limpa,ok,cliques", [(1, True, True, 0), (2, True, True, 1), (2, False, False, 3)])
def test_segunda_linha_do_filtro_da_consulta_anterior_e_limpa(monkeypatch, linhas, limpa, ok, cliques):
    """29/12/2026: a 180100 saiu por fatias e as 6 UGs seguintes voltaram vazias, dadas como completas."""
    pg = TelaComFiltro(linhas, limpa)

    async def clicar(_, alvo):
        pg.cliques.append(alvo)
        if pg.limpa:
            pg.linhas = 1
        return True

    class Adf:
        def __init__(self, _):
            pass

        async def wait(self):
            pass
    monkeypatch.setattr(S, "_click_real", clicar)
    monkeypatch.setattr("compliance_agent.siafe_adf.AdfSync", Adf)
    assert asyncio.run(S.limpar_filtro(pg, "pt1:tblContrato")) is ok
    assert pg.cliques == ["pt1:tblContrato:btnClearFilter"] * cliques


def test_tela_vazia_com_documento_na_base_nao_vale(monkeypatch, tmp_path):
    import sqlite3

    from compliance_agent import siafe_documento as D
    db = tmp_path / "b.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE contrato_siafe (numero, ug_emitente, exercicio)")
    con.execute("INSERT INTO contrato_siafe VALUES ('26000001', '266500', 2026)")
    con.commit()
    con.close()
    monkeypatch.setattr(D, "_DB", db)

    @asynccontextmanager
    async def nav(*_):
        yield None, None

    async def sim(*_, **__):
        return {"ok": True}

    async def vazia(*_, **__):
        return ["Número"], []
    for alvo, nome, f in ((S, "navegador", nav), (S, "_login", sim), (S, "limpar_filtro", sim), (S, "_encerrar", sim), (D, "_ir_para", sim),
                          (D, "_remover_limite", sim), (D, "_filtrar_ug", sim), (D, "_colher", vazia)):
        monkeypatch.setattr(alvo, nome, f)
    r = asyncio.run(D.coletar_ug("266500", 2026, "CT"))
    assert r["ok"] is False and r["etapa"] == "vazia_com_base"
    assert D.ja_na_base("CT", "999999", 2026) == 0 and D.ja_na_base("NE", "266500", 2026) == 0      # sem registro, ou sem a tabela
