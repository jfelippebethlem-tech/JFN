"""29/12/2026, dono: «numa mesma sessao do siafe vc pode abrir varias janelas e operar nelas sem necessidade de varios logins»."""
import asyncio
from contextlib import asynccontextmanager

import pytest
from playwright.async_api import Error as PWError

from compliance_agent import siafe_ob_orcamentaria as S


class Pagina:
    def __init__(self, sis):
        self.sis, self.url, self.fechada = sis, "about:blank", False

    async def goto(self, url, **_):
        self.url = url if self.sis.viva else "https://siafe/login.jsp"

    async def wait_for_timeout(self, _):
        pass

    async def evaluate(self, js, *_):
        if "'Sair'" in js:
            self.sis.viva, self.sis.saidas = False, self.sis.saidas + 1
            return None
        return self.sis.viva and "login" not in self.url

    async def close(self):
        self.fechada = True


class Sistema:
    """Chromium permanente e servidor de mentira: contam logins, saídas e ligações."""

    def __init__(self):
        self.viva, self.saidas, self.logins, self.ligacoes, self.travas = False, 0, [], 0, 0
        self.pg = Pagina(self)


@pytest.fixture
def sis(monkeypatch, tmp_path):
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

    async def janela(_pw):
        x.ligacoes += 1
        return x, x.pg

    async def bruto(pg, ex):
        x.logins.append(ex)
        x.viva, pg.url = True, "https://siafe/faces/workspace.jsp?_adf.ctrl-state=abc"
        return {"ok": True}

    async def recado(_pg):
        return 0
    monkeypatch.setattr(S, "browser_lock_async", trava)
    monkeypatch.setattr("playwright.async_api.async_playwright", pw)
    monkeypatch.setattr(S, "_janela_permanente", janela)
    monkeypatch.setattr(S, "_login_bruto", bruto)
    monkeypatch.setattr(S, "fechar_recado", recado)
    monkeypatch.setattr(S, "_VIVA", tmp_path / "viva.json")
    monkeypatch.setattr(S, "_LOGINS", tmp_path / "logins.json")
    monkeypatch.setattr(S, "_TRAVA_AVISO", tmp_path / "aviso.json")
    monkeypatch.setattr(S, "_ANOS_BLOQUEADOS", tmp_path / "anos.json")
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


def test_rotinas_separadas_usam_o_mesmo_login_e_a_mesma_janela(sis):
    """Doze processos, um depois do outro: um login, nenhuma saída, janela aberta no fim."""
    for _ in range(12):
        assert asyncio.run(_coleta())["ok"]
    assert (sis.logins, sis.saidas, sis.ligacoes, sis.travas, sis.pg.fechada, sis.viva) == ([2026], 0, 12, 0, False, True)
    assert "ctrl-state" not in sis.pg.url


def test_uma_passada_liga_uma_vez_so(sis):
    async def corpo():
        for _ in range(5):
            await _coleta()
    s = _rodar(corpo)
    assert (sis.logins, sis.ligacoes, s.retomadas) == ([2026], 1, 4)


def test_sessao_que_venceu_entra_de_novo_e_segue(sis):
    asyncio.run(_coleta())
    sis.viva = False
    assert asyncio.run(_coleta())["ok"] and asyncio.run(_coleta())["mesma_sessao"]
    assert sis.logins == [2026, 2026]


def test_outro_exercicio_sai_e_entra(sis):
    for ex in (2026, 2026, 2025, 2025):
        asyncio.run(_coleta(ex))
    assert (sis.logins, sis.saidas) == ([2026, 2025], 1)


def test_tela_que_cai_solta_a_trava_e_nao_perde_o_login(sis):
    with pytest.raises(PWError):
        asyncio.run(_coleta(erro=PWError("caiu")))
    assert sis.travas == 0
    assert asyncio.run(_coleta())["mesma_sessao"] and sis.logins == [2026]


def test_teto_de_logins_para_de_mandar_a_senha(sis):
    for i in range(S.TETO_LOGINS + 3):
        sis.viva = False
        r = asyncio.run(_coleta())
    assert len(sis.logins) == S.TETO_LOGINS and r["erro"] == "teto_de_logins" and r["nao_tentei"]
    sis.viva = False
    assert asyncio.run(S._login_e_navegar(sis.pg, 2026, tentativas=3))["erros"] == ["teto_de_logins"]      # nem insiste
    import json
    import time
    S._LOGINS.write_text(json.dumps([time.time() - 90000] * 9))      # os de ontem não contam
    assert asyncio.run(_coleta())["ok"]


def test_com_o_aviso_da_sefaz_nem_a_janela_viva_e_tocada(sis):
    asyncio.run(_coleta())
    S._TRAVA_AVISO.write_text('{"horas": 1}')
    sis.pg.url = "parada"
    assert asyncio.run(_coleta())["erro"] == "aviso_sefaz" and sis.pg.url == "parada"
    assert "não toquei" in asyncio.run(S.manter())["estado"] and sis.pg.url == "parada"


def test_manter_sai_na_hora_se_outra_rotina_usa_a_janela(sis, monkeypatch):
    """31/12/2026, 13h24: esperou a diária até o systemd matar, e a unidade ficou «falhou». Janela que não abre continua sendo erro."""
    asyncio.run(_coleta())

    async def morta(_pw):
        raise TimeoutError("a janela permanente do SIAFE não respondeu em 30 s")
    monkeypatch.setattr(S, "_janela_permanente", morta)
    with pytest.raises(TimeoutError):
        asyncio.run(S.manter())
    pedidos = []

    @asynccontextmanager
    async def ocupada(**k):
        pedidos.append(k["espera_max"])
        raise TimeoutError("browser_lock_async: não adquiriu em 0s (1 vaga(s) ocupada(s))")
        yield
    monkeypatch.setattr(S, "browser_lock_async", ocupada)
    assert asyncio.run(S.manter()) == {"ok": True, "estado": "em uso por outra rotina"} and pedidos == [0]


def test_manter_nunca_faz_login_e_solta_a_ociosa(sis):
    import json
    assert asyncio.run(S.manter())["estado"] == "sem sessão aberta" and sis.ligacoes == 0
    asyncio.run(_coleta())
    antes = S._VIVA.read_text()
    assert asyncio.run(S.manter())["estado"] == "viva" and S._VIVA.read_text() == antes      # manter não conta como uso
    v = json.loads(antes)
    S._VIVA.write_text(json.dumps(v | {"usada_em": v["usada_em"] - (S.OCIOSA_H + 1) * 3600}))
    n = sis.ligacoes
    assert "deixo vencer" in asyncio.run(S.manter())["estado"] and sis.ligacoes == n
    S._VIVA.write_text(antes)
    sis.viva = False
    assert asyncio.run(S.manter())["estado"] == "venceu" and sis.logins == [2026]


def test_ninguem_mais_abre_navegador_proprio_no_siafe():
    import re
    from pathlib import Path
    raiz = Path(S.__file__).resolve().parent.parent
    antigas = {"siafe_login.py", "siafe_session.py"}      # desligadas por porta_antiga()
    achados = [f.name for f in [*raiz.glob("compliance_agent/siafe_*.py"), *raiz.glob("tools/siafe_*.py")]
               if re.search(r"chromium\.launch|launch_persistent", f.read_text(encoding="utf-8")) and f.name not in antigas]
    assert achados == []
    assert S.porta_antiga()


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


def test_vigia_de_orfaos_poupa_a_janela_permanente(monkeypatch):
    import subprocess

    from tools import vm_guard as G
    p = subprocess.Popen(["python3", "-c", "import time; time.sleep(30)", "ms-playwright/chromium-1228/chrome", f"--user-data-dir={S._PROFILE}"])
    q = subprocess.Popen(["python3", "-c", "import time; time.sleep(30)", "ms-playwright/chromium-1228/chrome", "--user-data-dir=/x/avulso"])
    try:
        monkeypatch.setattr(G, "_ppid", lambda _pid: 1)
        pids = G._meus_chromium_pids()
        assert q.pid in pids and p.pid not in pids
    finally:
        p.kill()
        q.kill()


def test_grade_vazia_pelo_filtro_guardado_e_limpa_antes_de_desistir(monkeypatch):
    """30/12/2026: a fatia «2026OB9», vazia, ficava guardada, e a coleta seguinte da mesma sessão falhava três vezes na navegação."""
    import asyncio

    from compliance_agent import siafe_ob_orcamentaria as M
    tela = {"filtrada": True, "limpezas": 0, "carregando": False}

    class Pg:
        async def evaluate(self, *_a):
            return True

        async def wait_for_timeout(self, _ms):
            return None

    async def sim(*_a, **_k):
        return True

    async def pronta(_pg):
        return not tela["filtrada"]

    async def linhas(_pg):
        return 0 if tela["filtrada"] else 50

    async def carregando(_pg):
        return tela["carregando"]

    async def limpar(_pg, *_a):
        tela["limpezas"] += 1
        tela["filtrada"] = False
        return True

    async def nada(*_a, **_k):
        return None
    for nome, f in (("_clicar_ate", sim), ("tabela_pronta", pronta), ("_contar_linhas", linhas), ("_glasspane_ativo", carregando),
                    ("limpar_filtro", limpar), ("_shot", nada)):
        monkeypatch.setattr(M, nome, f)
    monkeypatch.setattr(Pg, "evaluate", lambda self, js, *_a: _lista(js))

    async def _lista(js):
        return [] if "filter(t=>t.length>2" in js else True
    assert asyncio.run(M._navegar(Pg()))["ok"] is True and tela["limpezas"] == 1
    tela.update(filtrada=True, limpezas=0, carregando=True)              # ainda carregando: não se mexe no filtro
    assert asyncio.run(M._navegar(Pg()))["ok"] is False and tela["limpezas"] == 0


def test_a_janela_e_mantida_por_relogio_proprio_e_nao_pela_fila():
    """31/12/2026: na fila, o «manter» passou às 16h57, 20h37, 23h53 e 4h03; a sessão vence com 30 min parada."""
    import re
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    assert "siafe_ob_orcamentaria, --manter" not in (raiz / "config/fluxo.yaml").read_text()
    minutos = int(re.search(r"OnUnitInactiveSec=(\d+)min", (raiz / "deploy/systemd/jfn-siafe-viva.timer").read_text())[1])
    assert minutos <= 15 and "--manter" in (raiz / "deploy/systemd/jfn-siafe-viva.service").read_text()


def test_ano_bloqueado_gasta_um_login_so_e_nao_derruba_a_janela(sis, monkeypatch):
    """02/01/2027: 2027 bloqueado para a conta; cada rotina tentava de novo (até 3 vezes), saía da janela boa de 2026 e as 6 entradas do dia acabaram às 5h22."""
    bruto = S._login_bruto

    async def fechado(pg, ex):
        r = await bruto(pg, ex)
        if ex != 2027:
            return r
        sis.viva = False
        return {"ok": False, "erro": "exercicio_bloqueado", "ano": ex}
    monkeypatch.setattr(S, "_login_bruto", fechado)
    assert asyncio.run(S._login_e_navegar(sis.pg, 2027, tentativas=3))["erros"] == ["exercicio_bloqueado"]      # nem insiste
    assert sis.logins == [2027]
    assert asyncio.run(_coleta(2026))["ok"]
    r = asyncio.run(_coleta(2027))
    assert r["erro"] == "exercicio_bloqueado" and r["nao_tentei"] and sis.viva and sis.saidas == 0
    assert asyncio.run(_coleta(2026))["mesma_sessao"] and sis.logins == [2027, 2026]


def test_ano_bloqueado_e_tentado_de_novo_depois_do_prazo(sis):
    import json
    import time
    S._ANOS_BLOQUEADOS.write_text(json.dumps({"2027": time.time() - 4 * 86400, "2023": time.time() - 4 * 86400}))
    assert S._ano_bloqueado(2027, 2027) == 0 and S._ano_bloqueado(2023, 2027) > 0      # o ano novo abre a qualquer dia; o antigo, só com pedido
    assert asyncio.run(_coleta(2027))["ok"] and "2027" not in json.loads(S._ANOS_BLOQUEADOS.read_text())
