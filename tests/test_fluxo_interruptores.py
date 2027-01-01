# -*- coding: utf-8 -*-
"""Interruptores do fluxo (dono 4/12/2026: «crie interruptores pros nossos setups» / «assim não precisa ficar colocando
e tirando coisa dos nós. muito mais simples embutir seletores»): `fluxo.interruptores` no PG, lido pelo supervisor de
cada nó; precedência interruptor do nó > interruptor global > ambiente do nó > padrão do código. PG ilegível ⇒ cai no
ambiente/padrão e DIZ que não leu. Banco SEMPRE em esquema temporário (tests/fluxo_pg.py)."""
import json
import logging

import pytest

from compliance_agent.fluxo import interruptores as I
from compliance_agent.fluxo import supervisor as S
from tests.fluxo_pg import DSN, chave_lock, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures


# ── validação ────────────────────────────────────────────────────────────────────────────────────────
def test_chaves_cobrem_os_setups_do_dono_e_cada_uma_tem_a_sua_variavel():
    assert {c: I.CHAVES[c].env for c in I.CHAVES} == {
        "sem_assinatura": "JFN_SEM_ASSINATURA", "opus_fora_pericia": "JFN_OPUS_FORA_PERICIA",
        "destino_reobtivel": "JFN_DESTINO_REOBTIVEL",
        "faixa_assinatura_pct": "JFN_ASSINATURA_FAIXA_PCT", "vagas_claude": "JFN_CLAUDE_VAGAS", "vagas_pct": "JFN_VAGAS_PCT",
        "orcamento_diario_livre": "JFN_CLAUDE_ORCAMENTO_LIVRE",
        "freio_pausado_ate": "JFN_ASSINATURA_FREIO_PAUSADO_ATE",
        "pericia_indice_processo": "JFN_PERICIA_INDICE",
        "pericia_marca_curta": "JFN_PERICIA_MARCA_CURTA", "pericia_linha_cache": "JFN_PERICIA_LINHA_CACHE",
        "pericia_fatos_reserva": "JFN_PERICIA_FATOS_RESERVA",
        "pericia_sem_letra_espacada": "JFN_PERICIA_SEM_LETRA_ESPACADA",
        "pericia_linha_repetida": "JFN_PERICIA_LINHA_REPETIDA",
        "pericia_planilha_inicio": "JFN_PERICIA_PLANILHA_INICIO", "pericia_tac_regra": "JFN_PERICIA_TAC_REGRA",
        "pericia_tac_roteiro": "JFN_PERICIA_TAC_ROTEIRO",
        "pericia_planilha_remontada": "JFN_PERICIA_PLANILHA_REMONTADA",
        "pericia_enxugar": "JFN_PERICIA_ENXUGAR",
        "pericia_dupla": "JFN_PERICIA_DUPLA",
        "pericia_repetidos_curtos": "JFN_PERICIA_REPETIDOS_CURTOS",
        "pericia_so_api": "JFN_PERICIA_SO_API", "pericia_por_dia": "JFN_PERICIA_POR_DIA",
        "api_so_lote": "JFN_API_SO_LOTE",
        "autorizacao_paga": "JFN_LLM_AUTORIZACAO_PAGA",
        "pericia_api_lote": "JFN_PERICIA_API_LOTE",
        "pericia_lacunas_enxutas": "JFN_PERICIA_LACUNAS_ENXUTAS", "pericia_lacunas_esgotadas": "JFN_PERICIA_LACUNAS_ESGOTADAS", "pericia_pontos_curtos": "JFN_PERICIA_PONTOS_CURTOS",
        "e3_espelhar": "JFN_E3_ESPELHAR", "e8_formato_compacto": "JFN_E8_FORMATO_COMPACTO",
        "e8_telas_codigo": "JFN_E8_TELAS_CODIGO", "e8_a_conferir_coberto": "JFN_E8_A_CONFERIR_COBERTO",
        "e8_planilha_inicio": "JFN_E8_PLANILHA_INICIO", "e8_planilha_remontada": "JFN_E8_PLANILHA_REMONTADA",
        "sei_arvore_http": "JFN_SEI_ARVORE_HTTP",
        "sei_navegador_fixo": "JFN_SEI_NAVEGADOR_FIXO", "ocr_visao_assinatura": "JFN_OCR_VISAO_ASSINATURA",
            "assinatura_so_para": "JFN_ASSINATURA_SO_PARA"}


@pytest.mark.parametrize("chave,valor,esperado", [
    ("sem_assinatura", "1", "1"), ("sem_assinatura", " 0 ", "0"), ("opus_fora_pericia", "1", "1"),
    ("faixa_assinatura_pct", "85", "85"), ("faixa_assinatura_pct", "92.5", "92.5"),
    ("vagas_claude", "6", "6"), ("destino_reobtivel", "hd2", "hd2"), ("destino_reobtivel", "gdrive", "gdrive")])
def test_normalizar_aceita(chave, valor, esperado):
    assert I.normalizar(chave, valor) == esperado


@pytest.mark.parametrize("chave,valor", [
    ("sem_assinatura", "2"), ("sem_assinatura", "sim"), ("opus_fora_pericia", ""),
    ("faixa_assinatura_pct", "0"), ("faixa_assinatura_pct", "101"), ("faixa_assinatura_pct", "x"),
    ("vagas_claude", "0"), ("vagas_claude", "2.5"), ("vagas_claude", "99"),
    ("destino_reobtivel", "nuvem_que_nao_existe"), ("chave_inventada", "1")])
def test_normalizar_recusa(chave, valor):
    with pytest.raises(ValueError):
        I.normalizar(chave, valor)


# ── precedência (função pura) ────────────────────────────────────────────────────────────────────────
def _linha(chave, valor, no=None):
    return {"chave": chave, "no": no, "valor": valor, "por": "teste", "motivo": "m", "em": "2026-12-04"}


def test_precedencia_no_vence_global_vence_ambiente_vence_padrao():
    amb = {"JFN_CLAUDE_VAGAS": "2"}
    linhas = [_linha("vagas_claude", "4"), _linha("vagas_claude", "6", "itcampo")]
    assert I.resolver("vagas_claude", "itcampo", linhas, amb) == ("6", "interruptor do nó itcampo")
    assert I.resolver("vagas_claude", "vm2", linhas, amb) == ("4", "interruptor global")
    assert I.resolver("vagas_claude", "vm2", [], amb) == ("2", "ambiente (JFN_CLAUDE_VAGAS)")
    assert I.resolver("sem_assinatura", "vm2", [], {}) == ("0", "padrão do código")
    assert I.resolver("vagas_claude", "vm2", [], {}) == (None, "padrão do código")   # o padrão é do supervisor


def test_valor_invalido_no_pg_nao_vale_e_cai_no_proximo_degrau():
    linhas = [_linha("sem_assinatura", "talvez", "vm1"), _linha("sem_assinatura", "1")]
    v, origem = I.resolver("sem_assinatura", "vm1", linhas, {})
    assert v == "1" and origem == "interruptor global"


# ── PG fora do ar: cai no ambiente e REGISTRA que não leu ────────────────────────────────────────────
def test_pg_ilegivel_cai_no_ambiente_e_diz_que_nao_leu(monkeypatch, caplog):
    I.limpar_cache()
    monkeypatch.setenv("JFN_OPUS_FORA_PERICIA", "1")
    with caplog.at_level(logging.WARNING, logger="fluxo.interruptores"):
        v, origem = I.ler("opus_fora_pericia", "vm1", dsn="postgresql://ninguem@127.0.0.1:1/nada")
    assert v == "1" and origem.startswith("ambiente (JFN_OPUS_FORA_PERICIA)") and "PG ilegível" in origem
    assert I.ULTIMO_ERRO and "PG ilegível" in caplog.text


def test_sem_dsn_tambem_nao_finge_que_leu(monkeypatch):
    I.limpar_cache()
    monkeypatch.delenv("JFN_SEM_ASSINATURA", raising=False)
    v, origem = I.ler("sem_assinatura", "vm1", dsn="")
    assert v == "0" and "padrão do código" in origem and "PG ilegível" in origem


# ── supervisor → ambiente dos filhos ─────────────────────────────────────────────────────────────────
def test_aplicar_exporta_o_interruptor_e_limpar_devolve_o_ambiente_do_boot(monkeypatch):
    monkeypatch.setenv("JFN_DESTINO_REOBTIVEL", "hd")
    monkeypatch.delenv("JFN_SEM_ASSINATURA", raising=False)
    monkeypatch.delenv(I.ENV_VINDOS_DO_PG, raising=False)
    boot = I.capturar_ambiente()
    r = I.aplicar("vm1", boot, linhas=[_linha("destino_reobtivel", "hd2"), _linha("sem_assinatura", "1", "vm1")])
    import os
    assert os.environ["JFN_DESTINO_REOBTIVEL"] == "hd2" and os.environ["JFN_SEM_ASSINATURA"] == "1"
    assert r["destino_reobtivel"] == {"valor": "hd2", "origem": "interruptor global"}
    assert json.loads(os.environ[I.ENV_VINDOS_DO_PG]) == {"JFN_DESTINO_REOBTIVEL": "hd2", "JFN_SEM_ASSINATURA": "1"}
    I.aplicar("vm1", boot, linhas=[])                            # interruptores limpos: volta o ambiente do boot
    assert os.environ["JFN_DESTINO_REOBTIVEL"] == "hd" and "JFN_SEM_ASSINATURA" not in os.environ
    assert json.loads(os.environ[I.ENV_VINDOS_DO_PG]) == {}


def test_pg_ilegivel_no_aplicar_mantem_o_ambiente_do_boot_e_registra(monkeypatch):
    monkeypatch.setenv("JFN_OPUS_FORA_PERICIA", "1")
    boot = I.capturar_ambiente()
    r = I.aplicar("vm2", boot, linhas=None, erro="OperationalError")
    import os
    assert os.environ["JFN_OPUS_FORA_PERICIA"] == "1"
    assert "PG ilegível" in r["opus_fora_pericia"]["origem"]


def test_interruptor_vence_o_env_fixo_da_rotina_do_yaml(monkeypatch):
    """O zelador tem `JFN_DESTINO_REOBTIVEL: hd2` no env da rotina (config/fluxo.yaml): o interruptor tem de vencer."""
    from compliance_agent.aplicacao.estagios import legado
    from compliance_agent.fluxo import grafo as G
    r = G.carregar().rotinas["zelador_vm1_se_precisar"]
    assert r.env.get("JFN_DESTINO_REOBTIVEL") == "hd,hd2,gdrive"      # 31/12: HD1 grava o novo, HD2 serve o acervo
    monkeypatch.setenv(I.ENV_VINDOS_DO_PG, json.dumps({"JFN_DESTINO_REOBTIVEL": "gdrive"}))
    assert legado.montar_env(r)["JFN_DESTINO_REOBTIVEL"] == "gdrive"
    monkeypatch.delenv(I.ENV_VINDOS_DO_PG)
    assert legado.montar_env(r)["JFN_DESTINO_REOBTIVEL"] == "hd,hd2,gdrive"


def test_destino_do_reobtivel_aceita_lista_em_ordem_de_preferencia():
    """12/12/2026 (dono: «se um drive estiver cheio usa outro»): o interruptor aceita `gdrive,hd2`; nome que não é
    remoto da config é recusado inteiro."""
    assert I.normalizar("destino_reobtivel", "gdrive, hd2") == "gdrive,hd2"
    with pytest.raises(ValueError):
        I.normalizar("destino_reobtivel", "gdrive,nao_existe")


def test_faixa_do_interruptor_vence_a_faixa_da_medicao(monkeypatch):
    import time
    from datetime import datetime
    from compliance_agent.llm import ritmo_assinatura as RA
    agora = time.time()
    m = {"medido_ts": agora, "semana_pct": 80.0, "teto_dono": {"teto_pct": 85, "por": "arquivo"},
         "semana_volta": datetime.fromtimestamp(agora + 5 * 86400).strftime("%Y-%m-%dT%H:%M:%S")}
    monkeypatch.delenv("JFN_ASSINATURA_FAIXA_PCT", raising=False)
    monkeypatch.setattr(RA, "liberacao_local", lambda: None)   # a liberação real da semana (data/) não entra no teste
    # 11/12/2026: a faixa é o ALVO da linha semanal (sobe em reta até ela na virada), não teto plano
    def linha(alvo):
        return round(RA.PISO + (alvo - RA.PISO) * 2 / 7, 1)
    assert RA.classificar(m, agora)["linha_pct"] == linha(85)
    monkeypatch.setenv("JFN_ASSINATURA_FAIXA_PCT", "75")
    c = RA.classificar(m, agora)
    assert c["linha_pct"] == linha(75) and c["nivel"] == "contido"
    assert RA.teto_dono_local()["teto_pct"] == 75.0


# ── PG (esquema temporário) ──────────────────────────────────────────────────────────────────────────
@precisa_pg
def test_definir_ler_limpar_no_pg(con):
    con.execute("TRUNCATE interruptores")
    I.limpar_cache()
    I.definir(con, "vagas_claude", "6", no="itcampo", por="teste", motivo="força máxima")
    I.definir(con, "vagas_claude", "3", por="teste")
    I.definir(con, "vagas_claude", "4", por="teste")                     # mesmo (chave, nó): atualiza, não duplica
    assert con.execute("SELECT count(*) FROM interruptores").fetchone()[0] == 2
    assert I.ler("vagas_claude", "itcampo", con=con) == ("6", "interruptor do nó itcampo")
    assert I.ler("vagas_claude", "vm2", con=con) == ("4", "interruptor global")
    with pytest.raises(ValueError):
        I.definir(con, "vagas_claude", "zero", por="teste")
    assert I.limpar(con, "vagas_claude", no="itcampo") == 1
    assert I.ler("vagas_claude", "itcampo", con=con) == ("4", "interruptor global")
    st = I.status(con, ("vm1", "vm2", "itcampo"))
    assert st["nos"]["itcampo"]["vagas_claude"]["origem"] == "interruptor global"
    assert st["definidos"][0]["chave"] == "vagas_claude"


@precisa_pg
def test_supervisor_le_os_interruptores_e_publica_o_que_aplicou(esquema_tmp, monkeypatch):
    import os
    monkeypatch.setattr(S, "motivo_ritmo", lambda t: None)
    monkeypatch.delenv("JFN_CLAUDE_VAGAS", raising=False)
    monkeypatch.delenv("JFN_SEM_ASSINATURA", raising=False)
    from compliance_agent.fluxo import fila
    c = fila.conectar(DSN, esquema_tmp)
    c.execute("TRUNCATE interruptores, metricas")
    I.definir(c, "vagas_claude", "5", no="vm1", por="teste")
    I.definir(c, "sem_assinatura", "1", por="teste")
    monkeypatch.setattr(S.time, "monotonic", lambda: 5.0)                 # máquina que acabou de ligar (it-campo, 22/12)
    sup = S.Supervisor(no="vm1", dsn=DSN, esquema=esquema_tmp, isolamento="subprocesso",
                       chave_lideranca=chave_lock(), medir=lambda: S.governador.Medida())
    try:
        assert sup.vagas_claude == 5 and os.environ["JFN_CLAUDE_VAGAS"] == "5"
        assert os.environ["JFN_SEM_ASSINATURA"] == "1" and sup._env_filho()["JFN_SEM_ASSINATURA"] == "1"
        rot = c.execute("SELECT rotulos FROM metricas WHERE nome = %s AND no = 'vm1'", (I.METRICA,)).fetchone()[0]
        assert rot["vagas_claude"] == {"valor": "5", "origem": "interruptor do nó vm1"}
        I.limpar(c, "vagas_claude", no="vm1")
        sup._interruptores_lidos_em = float("-inf")
        sup.aplicar_interruptores()
        assert sup.vagas_claude == S.VAGAS_CLAUDE["vm1"]                  # sem interruptor: o padrão do nó
        st = I.status(c, ("vm1",))
        assert st["aplicado"]["vm1"]["vagas_claude"]["valor"] == str(S.VAGAS_CLAUDE["vm1"])
    finally:
        sup.fechar()
        c.close()
        for k in ("JFN_CLAUDE_VAGAS", "JFN_SEM_ASSINATURA", I.ENV_VINDOS_DO_PG):
            os.environ.pop(k, None)


@precisa_pg
def test_cli_interruptor_definir_status_limpar(esquema_tmp, monkeypatch, capsys):
    from compliance_agent.fluxo import __main__ as M
    from compliance_agent.fluxo import fila
    monkeypatch.setenv("JFN_EVIDENCIAS_DSN", DSN)
    monkeypatch.setenv(fila.ENV_ESQUEMA, esquema_tmp)
    c = fila.conectar(DSN, esquema_tmp)
    c.execute("TRUNCATE interruptores")
    c.close()
    assert M.main(["interruptor", "definir", "opus_fora_pericia", "1", "--no", "vm2", "--motivo", "teste do nó"]) == 0
    capsys.readouterr()
    assert M.main(["interruptor", "status"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["nos"]["vm2"]["opus_fora_pericia"] == {"valor": "1", "origem": "interruptor do nó vm2"}
    assert st["definidos"][0]["motivo"] == "teste do nó"
    assert M.main(["interruptor", "definir", "opus_fora_pericia", "7"]) == 2                 # valor inválido: recusa
    assert M.main(["interruptor", "limpar", "opus_fora_pericia", "--no", "vm2"]) == 0
    capsys.readouterr()
    M.main(["interruptor", "status"])
    assert json.loads(capsys.readouterr().out)["definidos"] == []


def test_orcamento_diario_livre_solta_os_tetos_do_dia_e_desligado_e_como_sempre(monkeypatch):
    # 4/12/2026: o orçamento diário por nó travava o it-campo em ~30 min; o dono quer a faixa SEMANAL como único teto
    from compliance_agent.fluxo import interruptores as I
    from compliance_agent.llm import orcamento as O
    assert I.normalizar("orcamento_diario_livre", "1") == "1" and I.CHAVES["orcamento_diario_livre"].padrao == "0"
    monkeypatch.delenv(O.ENV_LIVRE, raising=False)
    monkeypatch.setattr(I, "ler", lambda chave, no: ("0", "padrao"))          # sem o ambiente, `livre` lê o interruptor real da casa
    monkeypatch.delenv("JFN_CLAUDE_MAX_CONFERENCIA_E12", raising=False)
    monkeypatch.delenv("JFN_CLAUDE_MAX_CHAMADAS_DIA", raising=False)
    assert O.teto_tarefa("conferencia_e12") == O.TETOS_TAREFA["conferencia_e12"]
    assert O.teto_total() == O.TETO_CHAMADAS_DIA
    monkeypatch.setenv(O.ENV_LIVRE, "1")
    assert O.teto_total() == O.teto_segundos() == O.teto_tarefa("conferencia_e12") == O.TETO_LIVRE
    monkeypatch.setenv(O.ENV_LIVRE, "0")
    assert O.teto_tarefa("conferencia_e12") == O.TETOS_TAREFA["conferencia_e12"]


def test_assinatura_so_para_aceita_so_nomes_de_tarefa():
    from compliance_agent.fluxo import interruptores as I
    assert I.normalizar("assinatura_so_para", "leitura_integral") == "leitura_integral"
    for ruim in ("", "a b", "leitura_integral,", "*"):
        with pytest.raises(ValueError):
            I.normalizar("assinatura_so_para", ruim)
