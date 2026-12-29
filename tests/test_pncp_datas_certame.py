"""tools/pncp_datas_certame — datas do certame do Estado no PNCP (lacuna 4.2, 5/12/2026)."""
import sqlite3

from tools import pncp_datas_certame as P


class _R:
    def __init__(self, code, corpo=None, texto=False):
        self.status_code, self._c, self._t = code, corpo, texto

    def json(self):
        if self._t:
            raise ValueError("html")
        return self._c


class _S:
    def __init__(self, resp):
        self.resp, self.urls = resp, []

    def get(self, url, **kw):
        self.urls.append(url)
        return self.resp


def test_id_e_url():
    assert P.partes("42498600000171-1-000081/2024") == ("42498600000171", 2024, 81)
    assert P.partes("lixo") is None
    s = _S(_R(200, {"processo": "SEI-1", "dataPublicacaoPncp": "2024-01-02T10:00:00"}))
    http, d = P.buscar("42498600000171-1-000081/2024", s)
    assert http == 200 and d["processo"] == "SEI-1" and s.urls[0].endswith("/42498600000171/compras/2024/81")


def test_estados_ok_ausente_erro_e_200_sem_json():
    assert P.linha("x", 200, {"processo": "p"})[1] == "ok"
    assert P.linha("x", 204, None)[1] == "ausente" and P.linha("x", 404, None)[1] == "ausente"
    assert P.linha("x", 503, None)[1] == "erro" and P.linha("x", 0, None)[1] == "erro"
    assert P.buscar("42498600000171-1-000081/2024", _S(_R(200, texto=True))) == (200, None)


def test_pendentes_retenta_erro_e_pula_feito():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE pncp_resultado(certame, orgao_cnpj, orgao_nome, unidade_nome, municipio)")
    con.execute("CREATE TABLE pncp_ente(cnpj, esfera_id)")
    estado, prefeitura, tribunal = "42498600000171", "42498733000148", "28538734000148"
    con.executemany("INSERT INTO pncp_ente VALUES (?,?)", [(estado, "E"), (prefeitura, "M"), (tribunal, "E"), ("00000000000191", "F")])
    con.executemany("INSERT INTO pncp_resultado VALUES (?,?,?,?,?)", [
        (f"{c}-1-{n:06d}/2024", c, nome, "", "Rio de Janeiro") for c, n, nome in (
            (prefeitura, 5, "MUNICIPIO DE RIO DE JANEIRO"), (estado, 1, "ESTADO DO RIO DE JANEIRO"), (estado, 2, "ESTADO DO RIO DE JANEIRO"),
            (tribunal, 3, "TRIBUNAL DE JUSTICA DO ESTADO DO RIO DE JANEIRO"), ("00000000000191", 9, "BANCO DO BRASIL SA"))])
    con.execute(P.DDL)
    con.execute("INSERT INTO pncp_certame_datas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                P.linha("42498600000171-1-000001/2024", 200, {"processo": "p"}))
    con.execute("INSERT INTO pncp_certame_datas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                P.linha("42498600000171-1-000002/2024", 503, None))
    assert P.pendentes(con) == ["28538734000148-1-000003/2024", "42498600000171-1-000002/2024", "42498733000148-1-000005/2024"]
    con.execute("CREATE TABLE certame_indice (certame, faixa)")
    con.executemany("INSERT INTO certame_indice VALUES (?, 'INDETERMINADO')", [(f"{prefeitura}-1-000008/2024",), (f"{estado}-1-000009/2024",)])
    assert P.pendentes(con, so_estado=True) == ["42498600000171-1-000009/2024", "28538734000148-1-000003/2024", "42498600000171-1-000002/2024"]


def test_prazo_gasto_para_e_deixa_o_resto(monkeypatch, tmp_path, capsys):
    """29/12/2026: com o PNCP lento a coleta gastava as 2 h da rotina e o passo seguinte nunca rodava."""
    monkeypatch.setattr(P, "DB", tmp_path / "b.db")
    monkeypatch.setattr(P, "pendentes", lambda con, so: [f"42498600000171-1-{n:06d}/2024" for n in range(1, 6)])
    relogio = [0.0]
    monkeypatch.setattr(P.time, "monotonic", lambda: relogio[0])
    monkeypatch.setattr(P.time, "sleep", lambda s: None)

    def lento(c):
        relogio[0] += 40
        return 200, {"processo": "p"}
    monkeypatch.setattr(P, "buscar", lento)
    assert P.main(["--minutos", "1"]) == 0
    assert '"ok": 2' in capsys.readouterr().out


def test_gravar_espera_trava_do_banco_e_nao_derruba_a_coleta():
    class _Con:
        def __init__(self, falhas):
            self.falhas, self.gravou = falhas, []

        def execute(self, sql, ln):
            if self.falhas:
                self.falhas -= 1
                raise sqlite3.OperationalError("database is locked")
            self.gravou.append(ln)

        def commit(self):
            pass

    con, esperas = _Con(2), []
    assert P.gravar(con, ("x",), espera=esperas.append) is True
    assert con.gravou == [("x",)] and len(esperas) == 2
    assert P.gravar(_Con(99), ("y",), tentativas=3, espera=esperas.append) is False   # trava persistente: pula, não cai


def test_410_publicacao_excluida_e_ausente_nao_erro():
    """06/12/2026: os 51 certames que sobravam respondiam 410 (excluídos no PNCP) e travavam a rodada em «indisponível»."""
    assert P.linha("x", 410, None)[1] == "ausente"


def test_429_espera_e_pede_de_novo():
    fila, esperas = [_R(429), _R(429), _R(200, {"processo": "SEI-1"})], []

    class _Fila:
        def get(self, *_a, **_k):
            return fila.pop(0)
    assert P.buscar("42498600000171-1-000081/2024", _Fila(), esperas.append) == (200, {"processo": "SEI-1"})
    assert esperas == [15.0, 30.0]


def test_certame_sem_resultado_publicado_tambem_e_pedido_e_vai_na_frente():
    """29/12/2026: 860 certames do Estado e da Prefeitura sem resultado no PNCP nunca eram pedidos."""
    con = sqlite3.connect(":memory:")
    con.execute(P.DDL)
    con.execute("CREATE TABLE pncp_resultado (certame, orgao_cnpj, orgao_nome, unidade_nome, municipio)")
    con.execute("INSERT INTO pncp_resultado VALUES ('42498600000171-1-000002/2024','42498600000171','ESTADO DO RIO DE JANEIRO','','')")
    con.execute("CREATE TABLE certame_indice (certame, faixa)")
    con.executemany("INSERT INTO certame_indice VALUES (?,?)", [("42498600000171-1-000900/2025", "INDETERMINADO"), ("00394502000144-1-000001/2025", "BAIXO")])
    lista = P.pendentes(con)
    assert lista[0] == "42498600000171-1-000900/2025" and "00394502000144-1-000001/2025" not in lista
