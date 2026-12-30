"""Coleta do SIAFE por DIA (25/12/2026). Faltavam 18 OBs do ITERJ (R$ 934.168,60) porque a colheita descartava a linha de
número repetido em outra UG, e porque dia cortado ou fatia curta saíam como completos."""
import asyncio
import json
import sqlite3

import pytest

from compliance_agent import siafe_ob_orcamentaria as M

CAB = ["Número", "UG Emitente", "Data Emissão", "Status", "Credor", "Valor"]
DIA = "15/10/2026"


def _ob(n, ug, dia=DIA):
    return [f"2026OB{n:05d}", ug, dia, "Contabilizado", "CG0000001", "10,00"]


class Grade:
    """Tabela virtual do ADF: 50 linhas por janela, teto de 1.000 por consulta, filtro por prefixo do número."""

    def __init__(self, linhas, falha=None, declara=True):
        self.todas, self.prefixo, self.y, self.falha, self.declara, self.voltas = linhas, "", 0, falha or {}, declara, {}

    def _vis(self):
        return [r for r in self.todas if r[0].startswith(self.prefixo)][:1000]

    async def evaluate(self, js, *_):
        v = self._vis()
        if "::ch" in js:
            self.y = 0
            self.voltas[self.prefixo] = self.voltas.get(self.prefixo, 0) + 1
            return CAB
        if "_rowCount" in js:
            return len(v) if self.declara and v else None
        if "s.scrollTop=" in js:
            self.y = int(js.split("s.scrollTop=")[1].split(";")[0])
            return self.y
        if "scrollHeight" in js:
            return {"top": self.y, "sh": len(v) * 20, "ch": 700}
        corte = self.falha.get(self.prefixo, {}).get(self.voltas.get(self.prefixo))
        i = self.y // 20
        return [r for k, r in enumerate(v) if i <= k < i + 50 and (corte is None or k < corte)]

    async def wait_for_timeout(self, _):
        return None


@pytest.fixture
def dia(monkeypatch, tmp_path):
    db = tmp_path / "c.db"
    monkeypatch.setattr(M, "_DB", db)

    def rodar(grade):
        class Loc:
            async def count(self):
                return 1

        class Adf:
            def __init__(self, _):
                pass

            async def boot(self):
                pass
            wait = boot

        class Trava:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

        async def ok(*_a, **_k):
            return {"ok": True}

        async def browser(*_a, **_k):
            return None, grade

        async def valor(_pg, sel, v):
            if sel == M._F_VAL1_SEL:
                grade.prefixo = v

        async def viva(_pg):
            return False
        grade.locator = lambda _s: Loc()
        monkeypatch.setattr("playwright.async_api.async_playwright", Trava)
        monkeypatch.setattr("compliance_agent.siafe_adf.AdfSync", Adf)
        monkeypatch.setattr(M, "browser_lock_async", lambda **_k: Trava())
        monkeypatch.setattr(M, "_janela_permanente", browser)
        monkeypatch.setattr(M, "_set_valor", valor)
        monkeypatch.setattr(M, "_sessao_perdida", viva)
        for f in ("_login_e_navegar", "_typeahead", "_encerrar", "_esperar_linha_filtro"):
            monkeypatch.setattr(M, f, ok)
        monkeypatch.setattr("compliance_agent.siafe_runner.refresh_lock", lambda *a, **k: None)
        r = asyncio.run(M.coletar_por_data(2026, DIA))
        con = sqlite3.connect(db)
        return r, con.execute("SELECT COUNT(*) FROM ob_orcamentaria_siafe").fetchone()[0], con
    return rodar


def test_mesmo_numero_em_duas_ugs_no_mesmo_dia_sao_duas_obs(dia):
    r, n, con = dia(Grade([_ob(k, "590100") for k in range(880, 900)] + [_ob(k, "133100") for k in range(885, 889)]))
    assert (r["ok"], r["colhidas"], r["declaradas"], n) == (True, 24, 24, 24)
    assert con.execute("SELECT COUNT(*) FROM ob_orcamentaria_siafe WHERE ug_emitente='133100'").fetchone()[0] == 4


def test_dia_cortado_com_repetidas_subdivide_e_fecha(dia):
    """16/10/2026: 972 distintas em 1.000 linhas ficavam abaixo do platô, e o dia cortado passava por completo."""
    linhas = [_ob(k, ug) for k in range(100, 800) for ug in ("111111", "222222")]
    r, n, _ = dia(Grade(linhas))
    assert (r["ok"], r["estouro"], n) == (True, True, 1400)


def test_rolagem_que_para_antes_e_refeita_do_topo(dia):
    r, n, _ = dia(Grade([_ob(k, "111111") for k in range(300)], falha={"": {1: 120}}))
    assert (r["ok"], n) == (True, 300)


def test_colheita_menor_que_a_declarada_nao_sai_como_completa(dia):
    """Duas rolagens curtas: as fatias por número leem o resto. Se nem a menor fatia vem inteira, o dia sai reprovado."""
    linhas = [_ob(k, "111111") for k in range(300)]
    r, n, _ = dia(Grade(linhas, falha={"": {1: 120, 2: 150}}))
    assert (r["ok"], r["colhidas"], n) == (True, 300, 300)
    surda = {"2026OB00299"[:k]: {v: 0 for v in range(1, 9)} for k in range(7, 12)}
    r, n, _ = dia(Grade(linhas, falha={"": {1: 120, 2: 150}, **surda}))
    assert (r["ok"], r["erro"]) == (False, "colheita_incompleta") and "2026OB00299: 0 de 1" in r["detail"]


def test_fatia_sem_o_ultimo_bloco_fecha_pela_primeira_colheita_ou_por_fatias_menores(dia):
    """15/10/2026: 147 de 162 e 649 de 664 em quatro rolagens; a união com a 1ª colheita dava as 1.483 declaradas."""
    linhas = [_ob(k, "111111") for k in range(1200)]
    r, n, _ = dia(Grade(linhas, falha={"2026OB0": {1: 985, 2: 985}, "2026OB01": {1: 185, 2: 185}}))
    assert (r["ok"], r["colhidas"], n) == (True, 1200, 1200)


def test_fatia_que_volta_vazia_na_subdivisao_e_acusada(dia):
    """Sem total declarado, a prova é a 1ª colheita: o que ela viu tem de reaparecer na subdivisão."""
    linhas = [_ob(k, "111111") for k in range(1200)]
    r, n, _ = dia(Grade(linhas, falha={"2026OB001": {1: 0, 2: 0}}, declara=False))
    assert (r["ok"], r["erro"]) == (False, "colheita_incompleta") and "100 OB" in r["detail"]


def test_janela_cheia_sem_total_declarado_nao_fecha_o_dia(dia):
    """23/03/2026: a tela não disse o total, a rolagem parou em 50 e o dia saiu completo, com 994 na base."""
    linhas = [_ob(k, "111111") for k in range(900)]
    r, n, _ = dia(Grade(linhas, falha={"": {1: 50}, "2026OB002": {1: 50}}, declara=False))
    assert (r["ok"], r["estouro"], n) == (True, True, 900)
    r, n, _ = dia(Grade(linhas[:30], declara=False))
    assert (r["ok"], r["estouro"], r["colhidas"]) == (True, False, 30)        # janela com folga: não há mais o que rolar


def test_checkpoint_retoma_com_a_mesma_identidade(monkeypatch, tmp_path):
    ck = tmp_path / "ck.json"
    ck.write_text(json.dumps({"exercicio": 2026, "header": CAB, "linhas": [_ob(1, "111111"), _ob(1, "222222")]}))
    monkeypatch.setattr(M, "_CKPT", ck)
    assert M._ckpt_load(2026)[0] == {("2026OB00001", "111111"), ("2026OB00001", "222222")}


def test_dia_quase_vazio_e_suspeito_e_conferencia_antiga_nao_vale(monkeypatch, tmp_path):
    from tools import siafe_recoletar_dias as R
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, data_emissao TEXT, exercicio INT, ug_emitente TEXT)")
    uteis = [f"{d:02d}/10/2026" for d in range(1, 32) if R._data(f"{d:02d}/10/2026").weekday() < 5]
    for d in uteis:
        con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES ('x', ?, 2026, '1')", [(d,)] * (10 if d == "16/10/2026" else 100))
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('x', '17/10/2026', 2026, '1')")       # sábado: vazio é normal
    con.commit()
    v = tmp_path / "v.json"
    v.write_text(json.dumps({"16/10/2026": {"nota": "estável"}, "15/10/2026": {"regra": R.REGRA}}))
    monkeypatch.setattr(R, "VERIFICADOS", v)
    assert R.suspeitos(2026, db) == [("16/10/2026", 10)]
    resto = [d for d, _ in R.nunca_conferidos(2026, db)]
    assert "15/10/2026" not in resto and "16/10/2026" not in resto and len(resto) == len(uteis) - 1


class GradeAtrasada(Grade):
    """O último bloco só vem depois que a rolagem sai do fim e volta, como na tela real de 15/10/2026."""

    descidas = 0

    async def evaluate(self, js, *_):
        antes, fim = self.y, len(self._vis()) * 20 - 700
        r = await super().evaluate(js)
        self.y = min(self.y, fim)                 # o navegador não rola além do fim
        if "::ch" in js:
            self.descidas = 0
        elif "s.scrollTop=" in js and self.y >= fim > antes:
            self.descidas += 1
        elif isinstance(r, list) and self.descidas < 2:
            r = [x for x in r if x not in self._vis()[-15:]]
        return r


def test_ultimo_bloco_atrasado_e_lido(dia):
    r, n, _ = dia(GradeAtrasada([_ob(1000 + i, "133100") for i in range(162)]))
    assert r["ok"] and n == r["colhidas"] == r["declaradas"] == 162


def test_provisoria_e_definitiva_de_mesmo_numero_sao_duas_linhas():
    a, b = _ob(19460, "036100"), _ob(19460, "036100")
    b[0] += "P"
    assert M._chave_linha(a, CAB) != M._chave_linha(b, CAB)


def test_releitura_de_status_vale_como_conferencia_so_com_prova(monkeypatch, tmp_path):
    from tools import siafe_recoletar_dias as R
    monkeypatch.setattr(R, "VERIFICADOS", tmp_path / "v.json")
    assert not R.marcar_se_provado("01/10/2026", {"ok": True, "colhidas": 90, "declaradas": None})
    assert not R.marcar_se_provado("01/10/2026", {"ok": False, "estouro": True})
    assert R.verificados() == {}
    assert R.marcar_se_provado("01/10/2026", {"ok": True, "colhidas": 90, "declaradas": 90, "estouro": False})
    assert R.marcar_se_provado("02/10/2026", {"ok": True, "estouro": True, "colhidas": 1400})
    assert set(R.verificados()) == {"01/10/2026", "02/10/2026"}


def test_dia_em_curso_e_colhido_mas_nao_sai_conferido(monkeypatch, tmp_path):
    """30/12/2026: o próprio dia 30 saiu «conferido» às 18h32, e o que foi pago depois não seria mais buscado."""
    import asyncio
    from datetime import timedelta

    from tools import siafe_recoletar_dias as R
    monkeypatch.setattr(R, "VERIFICADOS", tmp_path / "v.json")
    monkeypatch.setattr(R, "INCONCLUSIVOS", tmp_path / "i.json")
    monkeypatch.setattr(R, "_ULT_INCONCLUSIVO", {})
    monkeypatch.setattr(R, "_contar", lambda d, a: 5)
    agora = R.datetime.now()
    hoje, ontem = (f"{d:%d/%m/%Y}" for d in (agora, agora - timedelta(days=1)))
    r = {"ok": True, "estouro": True, "ingeridas": 5, "colhidas": 5, "declaradas": 5}

    async def coletar(a, d):
        return r
    monkeypatch.setattr(M, "coletar_por_data", coletar)
    assert set(asyncio.run(R.recoletar([hoje, ontem], agora.year))) == {hoje, ontem}
    assert set(R.verificados()) == {ontem}
    assert not R.marcar_se_provado(hoje, r)
    assert R._ULT_INCONCLUSIVO == {}


def test_releitura_segue_para_o_ano_anterior_e_respeita_o_tempo(monkeypatch, tmp_path):
    import asyncio
    from tools import siafe_recoletar_dias as R
    ano = R.datetime.now().year
    fila = {ano: [], ano - 1: [("10/03", 5), ("09/03", 5), ("08/03", 5)]}
    monkeypatch.setattr(R, "suspeitos", lambda a, db=None: [])
    monkeypatch.setattr(R, "nunca_conferidos", lambda a, db=None: fila.get(a, []))
    assert R.proximos(2) == (ano - 1, ["10/03", "09/03"])
    assert R.proximos(2, ano) == (ano, [])
    monkeypatch.setattr(R, "VERIFICADOS", tmp_path / "v.json")
    monkeypatch.setattr(R, "INCONCLUSIVOS", tmp_path / "i.json")
    monkeypatch.setattr(R, "_contar", lambda d, a: 5)
    hora = [0.0]
    monkeypatch.setattr(R, "time", type("T", (), {"monotonic": staticmethod(lambda: hora[0])}))

    async def coletar(a, d):
        hora[0] += 20 * 60
        return {"ok": True, "ingeridas": 5, "colhidas": 5, "declaradas": 5}
    monkeypatch.setattr(M, "coletar_por_data", coletar)
    dias = [f"{d}/03/{ano - 1}" for d in ("10", "09", "08")]
    assert list(asyncio.run(R.recoletar(dias, ano - 1, minutos=35))) == dias[:2]


def test_fatia_que_fecha_com_a_primeira_colheita_nao_reprova_o_dia():
    """13/11/2026: 398 da divisão + 12 da 1ª colheita = 410 declaradas."""
    from compliance_agent.siafe_ob_orcamentaria import _o_que_falta
    div, prim = {("2026OB11", "1"), ("2026OB12", "1")}, {("2026OB12", "1"), ("2026OB13", "1")}
    assert _o_que_falta({"2026OB1": 3}, div, prim) == ([], set())
    curtas, sumidas = _o_que_falta({"2026OB1": 4}, div, prim)                     # falta uma: segue reprovado
    assert curtas == ["2026OB1: 3 de 4"] and sumidas == {("2026OB13", "1")}
    assert _o_que_falta({}, div, prim | {("2026OB21", "1")})[1] == {("2026OB13", "1"), ("2026OB21", "1")}


def test_dia_que_cai_nao_leva_a_passada_e_duas_quedas_param(monkeypatch, tmp_path):
    from playwright.async_api import Error as PWError
    from compliance_agent import siafe_ob_orcamentaria as M
    from tools import siafe_recoletar_dias as R
    monkeypatch.setattr(R, "VERIFICADOS", tmp_path / "v.json")
    monkeypatch.setattr(R, "_salvar_inconclusivos", lambda: None)
    monkeypatch.setattr(R, "_contar", lambda *a, **k: 5)

    chamadas: list = []

    async def esperar(s):
        chamadas.append(s)
    monkeypatch.setattr(R.asyncio, "sleep", esperar)

    async def coletar(_ano, d):
        chamadas.append(d)
        if d in ("10/03/2026", "08/03/2026"):
            raise PWError("Execution context was destroyed")
        return {"ok": True, "colhidas": 5, "declaradas": 5, "ingeridas": 5}
    monkeypatch.setattr(M, "coletar_por_data", coletar)
    r = asyncio.run(R.recoletar(["10/03/2026", "09/03/2026", "08/03/2026", "07/03/2026"], 2026))
    assert [x["ok"] for x in r.values()] == [False, True, False] and list(R.verificados()) == ["09/03/2026"]
    assert chamadas == ["10/03/2026", R.ESPERA_SESSAO_CAIDA_S, "09/03/2026", "08/03/2026"], "não entra de novo logo após a queda"


def test_rotina_so_de_cpu_nao_fica_no_estagio_da_ia():
    """`sei_cpf` passou 21 h parada porque estava em E8, desligado com a cota."""
    import yaml
    from pathlib import Path
    r = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "fluxo.yaml").read_text(encoding="utf-8"))["rotinas"]
    presas = {k for k, v in r.items() if v.get("estagio") in ("E8", "E11", "E12") and v.get("recursos")
              and "llm" not in v["recursos"] and (v.get("agenda") or v.get("evento"))}
    assert presas <= {"vm2_amostra"}          # amostra só para a conferência por IA


def test_releitura_comeca_pelo_dia_com_mais_buracos_na_numeracao(monkeypatch, tmp_path):
    import sqlite3
    from tools import siafe_recoletar_dias as R
    db = tmp_path / "b.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (ug_emitente TEXT, numero_ob TEXT, data_emissao TEXT, exercicio INTEGER)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,2026)", [
        ("1", "2026OB00001", "02/03/2026"), ("1", "2026OB00009", "02/03/2026"),      # faltam 7 no mesmo dia
        ("1", "2026OB00020", "03/03/2026"), ("2", "2026OB00005", "03/03/2026"),      # entre dias ou entre UGs não conta
        ("2", "2026OB00006", "04/03/2026"), ("2", "2026OB00008", "04/03/2026")])     # falta 1
    con.commit()
    con.close()
    monkeypatch.setattr(R, "VERIFICADOS", tmp_path / "v.json")
    assert dict(R.buracos(2026, db)) == {"02/03/2026": 7, "04/03/2026": 1}
    assert [d for d, _ in R.nunca_conferidos(2026, db)] == ["02/03/2026", "04/03/2026", "03/03/2026"]


def test_dia_que_nao_entrou_no_sistema_diz_o_motivo(monkeypatch, tmp_path):
    """13/11/2026, 16h15: o login falhou e o registro saiu todo vazio."""
    import asyncio
    from tools import siafe_recoletar_dias as R
    monkeypatch.setattr(R, "VERIFICADOS", tmp_path / "v.json")
    monkeypatch.setattr(R, "INCONCLUSIVOS", tmp_path / "i.json")
    monkeypatch.setattr(R, "_contar", lambda *a, **k: 988)

    async def coletar(_ano, _d):
        return {"ok": False, "etapa": "login_nav", "tentativas": 3, "ultimo": {"erro": "login_falhou"}, "erros": []}
    monkeypatch.setattr(M, "coletar_por_data", coletar)
    r = asyncio.run(R.recoletar(["13/11/2026"], 2026))["13/11/2026"]
    assert r["etapa"] == "login_nav" and r["ultimo"] == {"erro": "login_falhou"} and "erros" not in r
    assert R.verificados() == {}


def test_aviso_da_sefaz_encerra_a_passada_e_outra_falha_de_login_so_na_segunda(monkeypatch, tmp_path):
    """28/12/2026: a passada seguia para o dia seguinte com o aviso da SEFAZ na tela de entrada."""
    import asyncio
    from tools import siafe_recoletar_dias as R
    monkeypatch.setattr(R, "VERIFICADOS", tmp_path / "v.json")
    monkeypatch.setattr(R, "INCONCLUSIVOS", tmp_path / "i.json")
    monkeypatch.setattr(R, "_contar", lambda *a, **k: 10)
    dias = ["10/03/2026", "09/03/2026", "08/03/2026"]
    for erro, lidos in (("aviso_sefaz", 1), ("login_falhou", 2)):
        async def coletar(_ano, _d, erro=erro):
            return {"ok": False, "etapa": "login_nav", "ultimo": {"erro": erro}}
        monkeypatch.setattr(M, "coletar_por_data", coletar)
        assert len(asyncio.run(R.recoletar(dias, 2026))) == lidos


def test_siafe_ocupado_encerra_a_passada_sem_derrubar_a_rotina(monkeypatch, tmp_path):
    """28/12/2026: com uma vaga só, a espera de 15 min sobe TimeoutError; os dias ficam para a próxima passada."""
    import asyncio
    from tools import siafe_recoletar_dias as R
    for nome, arq in (("VERIFICADOS", "v.json"), ("INCONCLUSIVOS", "i.json"), ("TFE_VERIFICADOS", "t.json")):
        monkeypatch.setattr(R, nome, tmp_path / arq)
    monkeypatch.setattr(R, "_contar", lambda *a, **k: 10)
    monkeypatch.setattr(R, "_faltas_tfe", lambda *a, **k: {})

    async def ocupado(_ano, _d):
        raise TimeoutError("browser_lock_async: 1 vaga ocupada")
    monkeypatch.setattr(M, "coletar_por_data", ocupado)
    assert asyncio.run(R.recoletar(["10/03/2026", "09/03/2026"], 2026)) == {}
    assert asyncio.run(R.recoletar_tfe(["10/03/2026"], 2026)) == {}
    assert R.verificados() == {}
