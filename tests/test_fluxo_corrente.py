"""Corrente (23/12/2026): um processo atende muitos textos com a MESMA reserva, conferência e conclusão da fila."""
import time

from compliance_agent.fluxo import corrente as C
from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture
from tests.test_estagio_texto import PROC, T, pdf_de, pg  # noqa: F401 — fixture


@precisa_pg
def test_corrente_conclui_confere_e_separa_o_que_falha(pg, esquema_tmp, tmp_path):  # noqa: F811
    _, cap = pg
    con = fila.conectar(DSN, esquema_tmp)
    con.execute("INSERT INTO liberacao(estagio) VALUES ('E4') ON CONFLICT DO NOTHING")

    def pede(n, arq, **extra):
        sha = T.sha256_arquivo(arq)
        fila.enfileirar(con, "texto", T.chave_job("texto", PROC, f"sei:{n}", sha),
                        {"processo": PROC, "doc_id": f"sei:{n}", "sha256": sha, "arquivo": str(arq), "dsn": DSN, "esquema": cap,
                         "raiz_texto": str(tmp_path / "texto"), "estagio": "E4", **extra}, recursos=["cpu_leve"])
    for n in range(14):                                                        # mais que um lote (12)
        pede(n, pdf_de(tmp_path / f"{n}.pdf", ["nativa"] * (n + 1)))
    ruim = tmp_path / "ruim.pdf"
    ruim.write_bytes(b"%PDF-1.7 quebrado\n%%EOF")      # com o fim: quebrado, e não cortado (o cortado pede a peça de novo)
    pede(90, ruim)
    pede(91, pdf_de(tmp_path / "outro.pdf", ["nativa"]), nos=["vm1"])          # de outro nó: não é meu
    r = C.trabalhar("texto", "itcampo", time.time() + 60, dsn=DSN, esquema=esquema_tmp, esperar_s=0.1)
    assert r["feito"] == 14 and sum(r.values()) == 15, r
    est = dict(con.execute("SELECT estado, count(*) FROM jobs GROUP BY 1").fetchall())
    assert est == {"feito": 14, "quarentena": 1, "fila": 1}
    assert con.execute("SELECT count(*) FROM eventos WHERE fonte = 'texto'").fetchone()[0] == 28          # texto_novo + sem_ocr de cada um
    assert con.execute("SELECT bool_and((efeito->'conferencia'->>'ok')::bool) FROM jobs WHERE estado = 'feito'").fetchone()[0]


@precisa_pg
def test_codigo_novo_encerra_antes_do_proximo_documento(esquema_tmp, monkeypatch):  # noqa: F811
    con = fila.conectar(DSN, esquema_tmp)
    con.execute("INSERT INTO liberacao(estagio) VALUES ('E4') ON CONFLICT DO NOTHING")
    fila.enfileirar(con, "texto", "texto:novo|y|z", {"estagio": "E4"}, recursos=["cpu_leve"])
    monkeypatch.setattr(C.Codigo, "mudou", lambda self: True)
    assert C.trabalhar("texto", "vm9", time.time() + 5, dsn=DSN, esquema=esquema_tmp) == {"codigo_novo": 1}
    assert fila.estado_de(con, "texto:novo|y|z") == "fila"
    con.execute("DELETE FROM jobs WHERE chave = 'texto:novo|y|z'")


def test_codigo_so_conta_como_mudado_com_outra_versao_conhecida(monkeypatch):
    versoes = iter(["a", "a", None, "b"])
    monkeypatch.setattr(C.Codigo, "atual", staticmethod(lambda: next(versoes)))
    c = C.Codigo(cada_s=0)
    assert [c.mudou(), c.mudou(), c.mudou()] == [False, False, True]


@precisa_pg
def test_no_contido_espera_sem_reservar(esquema_tmp):  # noqa: F811
    con = fila.conectar(DSN, esquema_tmp)
    con.execute("INSERT INTO nos(no, psi, heartbeat_em) VALUES ('itcampo', '{\"estado\": \"contido\"}', now())")
    fila.enfileirar(con, "texto", "texto:x|y|z", {}, recursos=["cpu_leve"])
    r = C.trabalhar("texto", "itcampo", time.time() + 0.5, dsn=DSN, esquema=esquema_tmp, esperar_s=0.1)
    assert set(r) == {"espera"} and fila.estado_de(con, "texto:x|y|z") == "fila"


@precisa_pg
def test_conexao_que_cai_no_documento_nao_derruba_o_trabalhador(esquema_tmp, monkeypatch):  # noqa: F811
    """29/12/2026: a conexão muda caía no documento longo; o desfecho ia para ela e a rodada inteira contava como falha."""
    from types import SimpleNamespace
    con = fila.conectar(DSN, esquema_tmp)
    con.execute("INSERT INTO liberacao(estagio) VALUES ('E4') ON CONFLICT DO NOTHING")
    con.execute("DELETE FROM jobs"); con.execute("DELETE FROM nos")         # o esquema é do módulo
    for n in range(3):
        fila.enfileirar(con, "texto", f"texto:q{n}|y|z", {"estagio": "E4"}, recursos=["cpu_leve"])
    idas = []

    def handler(payload, ctx):
        idas.append(ctx.chave)
        if len(idas) == 1:                      # derruba a sessão do laço enquanto o documento «roda»
            con.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE "
                        "pid = ANY(%s)", (pids,))
        return fila.Resultado(efeito={}, efeito_conferido=True, eventos=[])
    pids, abre = [], fila.conectar

    def conectar(*a, **k):
        c = abre(*a, **k)
        pids.append(c.info.backend_pid)
        return c
    monkeypatch.setattr(C.fila, "conectar", conectar)
    real = C.estagio_de("texto")
    monkeypatch.setattr(C, "estagio_de", lambda t: SimpleNamespace(handler=handler, efeito=lambda p, c, r: True, recursos=real.recursos))
    r = C.trabalhar("texto", "itcampo", time.time() + 60, dsn=DSN, esquema=esquema_tmp, esperar_s=0.1)
    assert r == {"feito": 3} and len(idas) == 3 and len(pids) >= 2


def test_pulso_da_sinal_e_renova_o_lease(monkeypatch):
    from types import SimpleNamespace
    renovou, sinal = [], SimpleNamespace(value=0.0)
    monkeypatch.setattr(C, "RENOVAR_S", -1.0)
    monkeypatch.setattr(C.fila, "heartbeats", lambda con, fichas, prazo: renovou.append((fichas, prazo)))
    C._pulso(None, sinal, [7, 8])()
    assert sinal.value > 0 and renovou == [([7, 8], C.PRAZO_S)]


def test_quem_sai_por_codigo_novo_e_reposto_enquanto_o_colega_termina(monkeypatch):
    """30/12/2026: três publicações na mesma noite; a cada uma, a placa ficava parada até o documento longo do colega acabar."""
    import multiprocessing
    fork = multiprocessing.get_context("fork")
    vidas = fork.Value("i", 0)

    def trabalhar(tipo, no, ate, sinal=None, turma=None, eu=0, **_):
        with vidas.get_lock():
            vidas.value += 1
            vez = vidas.value
        if eu == 0 and vez <= 2:
            return {"feito": 1, "codigo_novo": 1}
        time.sleep(0.3)
        return {"feito": 1}
    monkeypatch.setattr(C, "trabalhar", trabalhar)
    monkeypatch.setattr(C.multiprocessing, "get_context", lambda *_: fork)
    t = C.correr("ocr", "vm9", 1, 2)
    assert t["feito"] == 3 and t["codigo_novo"] == t["repostos"] == 1 and t["quebrados"] == 0
    vidas.value = 0
    assert "repostos" not in C.correr("ocr", "vm9", -1, 2)               # fim da rodada, ninguém no longo: não estica
