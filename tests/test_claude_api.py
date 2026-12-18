# -*- coding: utf-8 -*-
"""Backend API do motor Claude — cliente DUBLÊ; nenhum teste chama a Anthropic nem lê a chave real."""
import json
from types import SimpleNamespace as NS

import pytest

from compliance_agent.llm import claude_api as A
from compliance_agent.llm import claude_motor as M
from compliance_agent.llm import verificacao as V


@pytest.fixture(autouse=True)
def _isola(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path / "d"))
    monkeypatch.setenv("JFN_ANTHROPIC_ENV", str(tmp_path / "nao_existe.env"))
    for v in ("JFN_API_TETO_USD", "JFN_API_SONNET_TAREFAS", "JFN_API_RESERVA_LIBERADA", "JFN_CLAUDE_API"):
        monkeypatch.delenv(v, raising=False)


class Cliente:
    def __init__(self, texto="ok", stop="end_turn", usage=None, entrada=1000, modelo=None, categoria=None):
        self.criados = []
        cli = self
        usage = usage or {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 0,
                          "cache_creation_input_tokens": 0}

        def criar(**kw):
            cli.criados.append(kw)
            return NS(content=[NS(type="text", text=texto)], stop_reason=stop, usage=usage,
                      model=modelo or kw["model"], stop_details=NS(category=categoria))
        self.messages = NS(count_tokens=lambda **kw: NS(input_tokens=entrada), create=criar)
        self.beta = NS(messages=NS(create=criar))


def test_sem_chave_o_backend_some_em_silencio(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert A.disponivel() is False
    assert A.pensar_api("triagem_alertas", "p") is None and "sem chave" in A.ultimo_motivo


def test_chave_lida_do_arquivo_e_nunca_no_motivo(tmp_path, monkeypatch):
    f = tmp_path / "a.env"
    f.write_text("ANTHROPIC_API_KEY_JFN=sk-ant-SEGREDO\nJFN_API_TETO_USD=100\n")
    monkeypatch.setenv("JFN_ANTHROPIC_ENV", str(f))
    assert A.disponivel() and A.teto_usd() == 100 and A.limite_efetivo() == 95

    class Explode(Cliente):
        def __init__(self):
            super().__init__()
            self.messages = NS(count_tokens=lambda **kw: (_ for _ in ()).throw(RuntimeError("sk-ant-SEGREDO")))
    assert A.pensar_api("triagem_alertas", "p", cliente=Explode()) is None
    assert "SEGREDO" not in A.ultimo_motivo and "SEGREDO" not in json.dumps(A.ler_gasto())


def test_custo_por_usage_com_cache_e_lote():
    u = {"input_tokens": 40_000, "output_tokens": 40_000, "cache_read_input_tokens": 40_000,
         "cache_creation_input_tokens": 0}
    base = (0.10 + 0.50 + 0.01) * 0.04
    assert A.custo("claude-haiku-5-5", u) == pytest.approx(base)
    assert A.custo("claude-haiku-5-5", u, lote=True) == pytest.approx(base / 2)
    longo = {"input_tokens": 200_000}                     # prompt > 100K: preço de cima do Haiku
    assert A.custo("claude-haiku-5-5", longo) == pytest.approx(0.10)
    assert A.custo("claude-sonnet-5-5", {"input_tokens": 1_000_000}) == pytest.approx(2.0)
    assert A.custo("modelo-desconhecido", {"input_tokens": 1_000_000}) == pytest.approx(4.0)


def test_haiku_padrao_sonnet_so_por_lista_opus_nunca(monkeypatch):
    cli = Cliente()
    A.pensar_api("triagem_alertas", "p", cliente=cli)
    A.pensar_api("triagem_alertas", "p2", modelo="claude-opus-5-5", cliente=cli)
    assert [c["model"] for c in cli.criados] == ["claude-haiku-5-5", "claude-haiku-5-5"]
    monkeypatch.setenv("JFN_API_SONNET_TAREFAS", "triagem_alertas")
    A.pensar_api("triagem_alertas", "p3", cliente=cli)
    assert cli.criados[-1]["model"] == "claude-sonnet-5-5" and cli.criados[-1]["fallbacks"] == "default"


def test_parametros_cache_effort_e_formato():
    p = A.parametros("claude-haiku-5-5", "FIXO", "ITEM", 300, "low", {"type": "object"})
    assert p["system"] == [{"type": "text", "text": "FIXO", "cache_control": {"type": "ephemeral"}}]
    assert p["messages"][-1]["content"] == "ITEM"
    assert p["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object"}}}


def test_teto_total_e_do_balde_e_reserva_bloqueada(monkeypatch):
    monkeypatch.setenv("JFN_API_TETO_USD", "5.01")          # limite efetivo 0,01
    assert A.pensar_api("triagem_alertas", "p", cliente=Cliente(entrada=1_000_000)) is None
    assert "teto total" in A.ultimo_motivo
    monkeypatch.setenv("JFN_API_TETO_USD", "100")
    A._mutar(lambda d: A._b(d, "triagem_alertas").__setitem__("usd", 9.9999))
    assert A.pensar_api("triagem_alertas", "p", cliente=Cliente()) is None and "balde" in A.ultimo_motivo
    assert A.pensar_api("tarefa_sem_balde", "p", cliente=Cliente()) is None and "reserva" in A.ultimo_motivo


def test_recusa_e_corte_nao_sao_resposta_mas_sao_cobrados():
    assert A.pensar_api("triagem_alertas", "a", cliente=Cliente(stop="refusal", categoria="cyber")) is None
    assert "recusa" in A.ultimo_motivo
    assert A.pensar_api("triagem_alertas", "b", cliente=Cliente(stop="max_tokens")) is None
    g = A.ler_gasto()
    assert g["total_usd"] > 0 and g["reservado_usd"] == 0 and g["chamadas"] == 0


def test_memoria_mesma_entrada_nao_paga_duas_vezes():
    cli = Cliente("resposta")
    assert A.pensar_api("triagem_alertas", "igual", cliente=cli)[0] == "resposta"
    assert A.pensar_api("triagem_alertas", "igual", cliente=cli) == ("resposta", "claude-haiku-5-5", 0.0)
    assert len(cli.criados) == 1


def test_pausa_bloqueia_ate_despausar():
    A.pausar("triagem_alertas", "qualidade caiu")
    assert A.pensar_api("triagem_alertas", "p", cliente=Cliente()) is None and "PAUSADA" in A.ultimo_motivo
    A.despausar("triagem_alertas")
    assert A.pensar_api("triagem_alertas", "p", cliente=Cliente()) is not None


def test_motor_cai_na_api_quando_assinatura_sem_cota(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_MAX_PERICIA_EXECUCAO", "0")
    cli = Cliente('{"execucao_comprovada":"sim"}')
    duble_cli = lambda *a, **k: pytest.fail("não devia chamar o CLI")
    r = M.pensar("pericia_execucao", "p", executar=duble_cli, espera=0, api_cliente=cli)
    assert r.modelo == "claude-haiku-5-5@api" and r.extras["backend"] == "api"
    assert A.ler_gasto()["por_tarefa"]["pericia_execucao"]["chamadas"] == 1


def test_kill_switch_desliga_a_api_tambem(monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_MOTOR", "0")
    cli = Cliente()
    assert M.pensar("pericia_execucao", "p", executar=lambda *a, **k: None, api_cliente=cli) is None
    assert cli.criados == []


def test_projecao_por_balde_no_painel():
    A._liquidar("triagem_alertas", "claude-haiku-5-5", 0.0, 0.02, {"input_tokens": 1}, itens=200)
    A.registrar_restantes("triagem_alertas", 62000)
    b = A.painel()["baldes"]["triagem_alertas"]
    assert b["usd_por_item"] == pytest.approx(0.0001) and b["projecao_total_usd"] == pytest.approx(6.22)
    assert b["projecao_cabe"] is True


# ── verificação determinística ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("cit,fonte,ok", [
    ("Valor global de R$ 1.234,56", "O contrato tem valor global de R$ 1.234,56 por ano.", True),
    ("valor  global de r$ 1.234,56", "O contrato tem Valor Global de R$ 1.234,56", True),
    ("valor inventado de R$ 9", "O contrato tem valor global de R$ 1.234,56", False),
    ("curto", "curto", False),
])
def test_citacao_existe(cit, fonte, ok):
    assert V.citacao_existe(cit, fonte) is ok


@pytest.mark.parametrize("valor,trecho,ok", [
    (1234.56, "total de R$ 1.234,56", True), ("1234,56", "R$ 1234.56", True), (1200, "R$ 1.200,00", True),
    (1200.0, "R$ 1200", True), (1235, "R$ 1.234,56", False), (None, "R$ 1", False),
])
def test_numero_no_trecho(valor, trecho, ok):
    assert V.numero_no_trecho(valor, trecho) is ok


def test_conferir_extracao_e_dupla_leitura():
    fonte = "Nota fiscal nº 42 no valor de R$ 10.500,00 emitida em 01/02/2026."
    assert V.conferir_extracao({"valor": 10500, "nf": 42}, "NF nº 42 no valor de R$ 10.500,00", fonte)[0] is False
    assert V.conferir_extracao({"valor": 10500.0}, "valor de R$ 10.500,00", fonte, ("valor",)) == (True, "")
    assert V.conferir_extracao({"valor": 9999}, "valor de R$ 10.500,00", fonte, ("valor",))[0] is False
    assert V.conferir_extracao({"valor": None}, "valor de R$ 10.500,00", fonte, ("valor",)) == (True, "")
    assert V.estado_dupla_leitura("a", "a") == "VERIFICADO" and V.estado_dupla_leitura("a", "b") == "PENDENTE"
    assert V.estado_dupla_leitura("a", None) == "PENDENTE" and V.estado_dupla_leitura(None, None) == "INDISPONIVEL"


# ── ritmo do crédito do plano (dono, 20/11/2026: 200 USD/mês, reset dia 19, uso proporcional por dia) ────────────
def _ciclo_env(tmp_path, monkeypatch, dia="19", usd="200"):
    f = tmp_path / "c.env"
    f.write_text(f"ANTHROPIC_API_KEY_JFN=x\nJFN_API_TETO_USD=100\nJFN_API_CICLO_DIA={dia}\nJFN_API_CICLO_USD={usd}\n")
    monkeypatch.setenv("JFN_ANTHROPIC_ENV", str(f))


def test_ciclo_libera_proporcional_ao_dia_e_nunca_adiantado(tmp_path, monkeypatch):
    from datetime import datetime
    _ciclo_env(tmp_path, monkeypatch)
    c = A.ciclo(datetime(2026, 11, 20, 12, 0))
    assert (c["inicio"], c["fim"], c["dias"], c["dia"]) == ("2026-11-19", "2026-12-19", 30, 2)
    assert c["liberado_usd"] == pytest.approx(200 * 2 / 30, abs=0.01)
    assert A.ciclo(datetime(2026, 12, 18, 23, 0))["liberado_usd"] == 200.0          # último dia: tudo
    c2 = A.ciclo(datetime(2026, 12, 19, 0, 1))                                        # virou: novo ciclo, 1/30
    assert c2["inicio"] == "2026-12-19" and c2["dia"] == 1 and c2["liberado_usd"] == pytest.approx(200 / 31, abs=0.01)
    assert A.ciclo(datetime(2026, 11, 5))["inicio"] == "2026-10-19"                   # antes do dia 19: ciclo anterior


def test_ciclo_recusa_reserva_acima_do_liberado_hoje(tmp_path, monkeypatch):
    _ciclo_env(tmp_path, monkeypatch)
    # só a regra do ritmo: no fim do ciclo o liberado chega ao crédito inteiro e a trava global (outro teste) recusaria antes
    monkeypatch.setattr(A, "_recusa_global", lambda d, est: None)
    c = A.ciclo()
    assert A._reservar("extracao_sei", c["liberado_usd"] + 1.0) is not None           # acima do ritmo: recusa
    assert "ritmo do crédito" in A._reservar("extracao_sei", c["liberado_usd"] + 1.0)
    assert A._reservar("extracao_sei", 0.01) is None                                   # dentro: reserva


def test_ciclo_base_e_o_gasto_acumulado_no_inicio(tmp_path, monkeypatch):
    _ciclo_env(tmp_path, monkeypatch)

    def ja_gastou(d):
        d["total_usd"] = 20.0
    A._mutar(ja_gastou)
    c = A.ciclo()
    assert A._reservar("extracao_sei", 0.01) is None
    d = A.ler_gasto()
    assert d["ciclos"][c["inicio"]] == pytest.approx(20.0)
    assert A.limite_efetivo(d) == pytest.approx(20.0 + c["liberado_usd"])


def test_baldes_escalam_com_o_credito_do_ciclo(tmp_path, monkeypatch):
    _ciclo_env(tmp_path, monkeypatch, usd="200")
    d = A.ler_gasto()
    assert A._escala_baldes(d) == pytest.approx(2.0)


def test_sem_ciclo_vale_o_teto_fixo(tmp_path, monkeypatch):
    f = tmp_path / "a.env"
    f.write_text("ANTHROPIC_API_KEY_JFN=x\nJFN_API_TETO_USD=100\n")
    monkeypatch.setenv("JFN_ANTHROPIC_ENV", str(f))
    assert A.ciclo() is None and A.limite_efetivo() == 95


def test_camada_subjetiva_tem_saida_maior(tmp_path, monkeypatch):
    f = tmp_path / "a.env"
    f.write_text("ANTHROPIC_API_KEY_JFN=x\nJFN_API_TETO_USD=100\n")
    monkeypatch.setenv("JFN_ANTHROPIC_ENV", str(f))
    cli = Cliente(texto='{"ok": 1}')
    A.pensar_api("camada_subjetiva", "p1", cliente=cli)
    A.pensar_api("triagem_alertas", "p2", cliente=cli)
    assert [c["max_tokens"] for c in cli.criados] == [16000, 4000]


def test_avulso_soma_ao_limite_e_juizo_vai_ao_sonnet(tmp_path, monkeypatch):
    """Dono 20/11/2026: US$ 50 avulsos do crédito do plano; Opus pedido vira Sonnet (não Haiku); Opus nunca."""
    f = tmp_path / "c.env"
    f.write_text("ANTHROPIC_API_KEY_JFN=x\nJFN_API_CICLO_DIA=19\nJFN_API_CICLO_USD=200\nJFN_API_AVULSO_USD=50\n")
    monkeypatch.setenv("JFN_ANTHROPIC_ENV", str(f))
    c = A.ciclo()
    assert A.limite_efetivo(A.ler_gasto()) == pytest.approx(c["liberado_usd"] + 50)
    assert A._sem_opus("claude-opus-5-5") == A.MODELO_VOLUME and "opus" not in A._sem_opus("claude-opus-5-5")
    f.write_text("ANTHROPIC_API_KEY_JFN=x\nJFN_API_CICLO_DIA=19\nJFN_API_CICLO_USD=200\n")
    assert A._sem_opus("claude-opus-5-5") == A.MODELO_API_PADRAO       # sem avulso: Haiku, como antes


def test_opus_pela_api_so_com_a_liberacao_do_dono(monkeypatch):
    """17/12/2026 (dono: «pode usar opus na api também»): JFN_API_OPUS=1 deixa o Opus passar; sem ela, a regra de 13/11."""
    monkeypatch.setenv("JFN_API_OPUS", "0")
    assert "opus" not in A._sem_opus("claude-opus-5-5")
    monkeypatch.setenv("JFN_API_OPUS", "1")
    assert A._sem_opus("claude-opus-5-5") == "claude-opus-5-5"
    assert A._sem_opus("claude-sonnet-5-5") == "claude-sonnet-5-5"


def test_lote_usa_cache_de_1h_e_o_custo_cobra_a_escrita_1h():
    """17/12/2026 (dono: «use o jeito de colocar batches da maneira mais otimizada possível»): no lote o sistema leva o
    cache de 1 h (pedidos fora de ordem, por horas) e a escrita de 1 h é cobrada a 2× — o livro não subestima."""
    p = A.parametros("claude-opus-5-5", "SISTEMA", "x", 100, "high", ttl=A.TTL_LOTE)
    assert p["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert A.parametros("claude-opus-5-5", "S", "x", 100, "high")["system"][0]["cache_control"] == {"type": "ephemeral"}
    u5 = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 1_000_000}
    u1 = {**u5, "cache_creation": {"ephemeral_1h_input_tokens": 1_000_000, "ephemeral_5m_input_tokens": 0}}
    assert A.custo("claude-opus-5-5", u1) == pytest.approx(A.custo("claude-opus-5-5", u5) / 1.25 * 2.0)


def test_ler_imagem_usa_o_haiku_e_lanca_no_balde_ocr_visao(tmp_path, monkeypatch):
    """17/12/2026: 3ª leitura do recorte (E6) pelo Haiku com visão — imagem em base64, esforço baixo, balde próprio."""
    from types import SimpleNamespace as NS
    from compliance_agent.llm import claude_api as C
    monkeypatch.setattr(C, "_gasto_arq", lambda: tmp_path / "gasto.json")
    pedidos = []

    class Cli:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                pedidos.append(kw)
                return NS(content=[NS(type="text", text="R$ 1.234,56")], stop_reason="end_turn",
                          model="claude-haiku-5-5", usage=NS(input_tokens=300, output_tokens=10,
                                                              cache_read_input_tokens=0, cache_creation_input_tokens=0))
    r = C.ler_imagem("ocr_visao", b"\x89PNG....", "leia o número", cliente=Cli)
    assert r and r[0] == "R$ 1.234,56" and r[1] == "claude-haiku-5-5" and r[2] > 0
    kw = pedidos[0]
    assert kw["model"] == "claude-haiku-5-5" and kw["output_config"] == {"effort": "low"}
    img = kw["messages"][0]["content"][0]
    assert img["type"] == "image" and img["source"]["media_type"] == "image/png"
    assert C.balde("ocr_visao") == "ocr_visao" and "ocr_visao" in C._BALDES_COM_AUTORIZACAO
    assert C.ler_gasto()["por_balde"]["ocr_visao"]["usd"] > 0


def test_so_lote_recusa_toda_chamada_sincrona_e_nasce_ligada(tmp_path, monkeypatch):
    """Dono 18/12/2026: «use somente batch na api» — síncrono recusado mesmo com cliente (o gateway passa o dele),
    nada chega ao cliente, nada é lançado no livro; sem valor nenhum, a regra vale."""
    from compliance_agent.llm import claude_api as C
    monkeypatch.setattr(C, "_gasto_arq", lambda: tmp_path / "gasto.json")
    monkeypatch.setattr(C, "_memo_ler", lambda chave: None)
    chamadas = []

    class Cli:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                chamadas.append(kw)

            @staticmethod
            def count_tokens(**kw):
                chamadas.append(kw)
    monkeypatch.setenv("JFN_API_SO_LOTE", "1")
    assert C.ler_imagem("ocr_visao", b"\x89PNG....", "leia", cliente=Cli) is None
    assert C.ultimo_motivo == C.SO_LOTE_MOTIVO
    assert C.pensar_api("pericia_integral", "x", cliente=Cli) is None and C.ultimo_motivo == C.SO_LOTE_MOTIVO
    assert chamadas == [] and C.ler_gasto()["total_usd"] == 0
    monkeypatch.delenv("JFN_API_SO_LOTE")
    monkeypatch.setattr(C, "_ler_env", lambda: {})
    assert C.so_lote() is True


def test_credito_do_mes_soma_todos_os_nos_e_recusa_acima(tmp_path, monkeypatch):
    """17/12/2026 (dono: «nunca gasta mais que o disponivel mensalmente na assinatura claude»): o teto por nó não via
    os outros — a VM-2 gastou US$ 188 e o ciclo somou ~US$ 213 de US$ 200. A soma de TODOS os nós manda."""
    from compliance_agent.llm import claude_api as C
    monkeypatch.setattr(C, "_gasto_arq", lambda: tmp_path / "gasto.json")
    monkeypatch.setenv("JFN_API_CREDITO_MENSAL_USD", "200")
    monkeypatch.setattr(C, "_soma_global", lambda no, ciclo, meu: meu + 190.0)     # outros nós já gastaram 190
    r = C._reservar("pericia_integral", 6.0)
    assert r and "crédito do mês" in r and "200.00" in r
    monkeypatch.setattr(C, "_soma_global", lambda no, ciclo, meu: None)             # soma ilegível: nada sai
    r = C._reservar("pericia_integral", 0.01)
    assert r and "ilegível" in r
    monkeypatch.setattr(C, "_soma_global", lambda no, ciclo, meu: meu + 10.0)
    assert C._reservar("pericia_integral", 1.0) is None


def test_credito_mensal_padrao_e_o_do_ultra(monkeypatch):
    """Ultra = US$ 200/mês de crédito de API (doc oficial «API credits for subscribers», lida 17/12/2026)."""
    from compliance_agent.llm import claude_api as C
    monkeypatch.delenv("JFN_API_CREDITO_MENSAL_USD", raising=False)
    monkeypatch.setattr(C, "_ler_env", lambda: {})
    assert C.credito_mensal_usd() == 200.0


def test_credito_calibrado_vale_so_no_ciclo_dele(monkeypatch):
    """Dono 18/12: «pode gastar 14,30 apenas» — calibração do ciclo 19/11; na virada volta ao padrão sozinha."""
    from compliance_agent.llm import claude_api as C
    monkeypatch.setattr(C, "_ler_env", lambda: {})
    monkeypatch.setenv("JFN_API_CREDITO_MENSAL_USD", "323.08@2026-11-19")
    monkeypatch.setattr(C, "_chave_ciclo", lambda: "2026-11-19")
    assert C.credito_mensal_usd() == 323.08
    monkeypatch.setattr(C, "_chave_ciclo", lambda: "2026-12-19")
    assert C.credito_mensal_usd() == 200.0


def test_no_sem_jfn_no_usa_o_nome_do_no_nao_o_da_maquina(monkeypatch):
    """18/12/2026: VM-1 contada 2× no razão global (shell = `jfn-core`, supervisor = `vm1`)."""
    import socket
    monkeypatch.delenv("JFN_NO", raising=False)
    monkeypatch.setattr(socket, "gethostname", lambda: "jfn-core")
    assert A._no() == "vm1"
    monkeypatch.setattr(socket, "gethostname", lambda: "outra")
    assert A._no() == "outra"
    monkeypatch.setenv("JFN_NO", "itcampo")
    assert A._no() == "itcampo"
