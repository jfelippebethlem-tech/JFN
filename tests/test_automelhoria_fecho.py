# -*- coding: utf-8 -*-
"""Fecho dos itens da automelhoria e aviso imediato das falhas no pulso (29/12/2026)."""
import json
import subprocess
from datetime import datetime

from tools import automelhoria_geral as A
from tools import itcampo_saude as I
from tools import pulso


def test_reconferencia_tira_o_banco_apagado_e_mantem_o_estragado(tmp_path):
    ruim = tmp_path / "ruim.db"
    ruim.write_bytes(b"isto nao e um banco" * 100)
    sumido = tmp_path / "tmp123.db"
    falhas = [f"db {ruim}: antigo", f"db {sumido}: unable to open database file", "git /x: error: ref"]
    saida = subprocess.run(["bash", "-s"], input=I.script_reconferir([str(ruim), str(sumido)]), capture_output=True,
                           text=True, timeout=60).stdout
    seguem = I.falhas_que_seguem(falhas, saida)
    assert seguem[0] == "git /x: error: ref"                          # o que não é banco não se mexe
    assert len(seguem) == 2 and str(ruim) in seguem[1]                # controle positivo
    assert not any(str(sumido) in f for f in seguem)                  # controle negativo


def test_reconferencia_sem_o_fim_nao_apaga_falha():
    assert I.falhas_que_seguem(["db /a.db: x"], "") is None


def test_passada_completa_segue_usando_a_mesma_conferencia():
    assert "| confere" in I._INTEGRIDADE_WSL and "git -C" in I._INTEGRIDADE_WSL


def test_rotina_fora_do_yaml_nao_e_falha_do_motor():
    d = {"sweep_dados"}
    assert A.aposentada("legado:texto_corrente_vm2", d)
    assert not A.aposentada("legado:sweep_dados", d) and not A.aposentada("ocr", d)


def test_dispensado_volta_quando_a_dispensa_acaba(tmp_path):
    fila, p = tmp_path / "f.json", A._p("slo", "pericia-sweep", "rotina parada")
    A.conciliar([p], fila_path=fila)
    A.conciliar([p], fila_path=fila, dispensados={p["assinatura"]})
    assert json.loads(fila.read_text())[p["assinatura"]]["status"] == "dispensado"
    A.conciliar([p], fila_path=fila)
    assert json.loads(fila.read_text())[p["assinatura"]]["status"] == "aberto"


def test_slo_retido_por_cota_usa_o_nome_da_rotina():
    cfg = [{"nome": "lex-execucao", "rotina": "lex_execucao_fila"}, {"nome": "pericia-sweep"}, {"nome": "emendas-pix"}]
    assert A.slos_retidos({"lex_execucao_fila", "pericia_sweep"}, cfg) == {"slo:lex-execucao", "slo:pericia-sweep"}


def test_pulso_avisa_falha_por_causa_e_ignora_aposentada():
    linhas = [("ocr", "rsync: write error: Broken pipe (32)", "quarentena"),
              ("ocr", "rsync: write error: Broken pipe (11)", "quarentena"),
              ("legado:morta", "rc=1", "quarentena")]
    out = pulso.avaliar_falhas(linhas, {"sweep_dados"})
    (chave, texto), = out.items()
    assert chave.startswith("falha:ocr:") and "2×" in texto
    assert chave.startswith(pulso.DE_OUTRO_SENSOR)
    assert pulso.avaliar_falhas([], set()) == {}


def test_pulso_avisa_queda_recente_e_esquece_a_velha():
    linhas = [json.dumps({"t": "2026-12-29 10:00:00", "unidade": "jfn.service"}),
              json.dumps({"t": "2026-12-28 10:00:00", "unidade": "velha.service"}), "lixo"]
    assert list(pulso.avaliar_quedas(linhas, datetime(2026, 12, 29, 10, 30))) == ["queda:jfn.service"]


def test_consulta_das_rotinas_retidas_casa_com_o_indice():
    """1º/01/2027: «legado:%%» sem parâmetros chegava dobrado ao banco, e o índice parcial (LIKE 'legado:%') não servia."""
    from tools.automelhoria_geral import _SQL_RETIDAS
    assert "LIKE 'legado:%' " in _SQL_RETIDAS and "%%" not in _SQL_RETIDAS
