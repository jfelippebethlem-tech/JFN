"""9/12/2026: o disjuntor do SEI tirava E2/E3 da liberação, mas ferramentas fora do motor (sei_busca_credor, de hora
em hora na VM-1) chegavam ao login pelo `abrir_sessao` e repetiam a senha recusada. Sessão viva segue sem login."""
import asyncio

from tools import sei_session as S


class _Pg:
    async def add_init_script(self, *_):
        pass


class _Ctx:
    async def new_page(self):
        return _Pg()


def _montar(monkeypatch, viva: bool, aberto: bool):
    logins = []

    async def _browser(pw):
        return object()

    async def _ctx(b, com_state):
        return _Ctx()

    async def _viva(pg):
        return viva

    async def _login(pg, tentativas):
        logins.append(1)
        return True
    monkeypatch.setattr(S, "_novo_browser", _browser)
    monkeypatch.setattr(S, "_novo_ctx", _ctx)
    monkeypatch.setattr(S, "_sessao_viva", _viva)
    monkeypatch.setattr(S.SR, "login", _login)
    monkeypatch.setattr(S, "_disjuntor_aberto", lambda: aberto)
    monkeypatch.setattr(S.STATE.__class__, "exists", lambda self: True)
    return logins


def test_disjuntor_aberto_nao_tenta_a_senha(monkeypatch):
    logins = _montar(monkeypatch, viva=False, aberto=True)
    assert asyncio.run(S.abrir_sessao(None))[3] is False and logins == []


def test_disjuntor_fechado_loga_como_antes(monkeypatch, tmp_path):
    logins = _montar(monkeypatch, viva=False, aberto=False)
    monkeypatch.setattr(S, "STATE", tmp_path / "estado.json")

    async def _salvar(self=None, path=None):
        pass
    _Ctx.storage_state = lambda self, path: _salvar()
    assert asyncio.run(S.abrir_sessao(None))[3] is True and logins == [1]


def test_sessao_viva_dispensa_o_disjuntor(monkeypatch):
    logins = _montar(monkeypatch, viva=True, aberto=True)
    assert asyncio.run(S.abrir_sessao(None))[3] is True and logins == []


def test_decisao_do_disjuntor_usa_a_regra_da_sonda(monkeypatch):
    from tools import sei_disjuntor_sonda as D
    monkeypatch.setattr(D, "_estado", lambda con: ({"E1", "E4"}, 2, 1))

    class _Con:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    import compliance_agent.fluxo.fila as F
    monkeypatch.setattr(F, "conectar", lambda: _Con())
    assert S._disjuntor_aberto() is True
    monkeypatch.setattr(D, "_estado", lambda con: ({"E1", "E2", "E3", "E4"}, 2, 1))
    assert S._disjuntor_aberto() is False
