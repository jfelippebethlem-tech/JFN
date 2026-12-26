# -*- coding: utf-8 -*-
"""Achado copiado por documento comum não leva os números do processo de origem (080002/023163/2026, juridico/r0)."""
import json
import sqlite3
from types import SimpleNamespace

from compliance_agent import achado_alheio as A
from compliance_agent.aplicacao.estagios import conferir as C
from compliance_agent.aplicacao.estagios import periciar as P

ORIGEM, DESTINO = "080002/020414/2026", "080002/023163/2026"
CITACAO = "1. O pagamento terá caráter indenizatório e será instruído mediante celebração de\ninstrumento Termo de Ajuste de Contas"
DOC = {"doc_id": "sei:137141095", "processo": ORIGEM}


def _fonte():
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_emitente, ug_liquidante, data_emissao, status, status_envio, valor, credor, "
              "nome_credor, nl, pd, processo, exercicio, gd, competencia, re, tipo_ob, finalidade)")
    f.executemany("INSERT INTO ob_orcamentaria_siafe (numero_ob, ug_emitente, ug_liquidante, data_emissao, status, status_envio, valor, credor, "
                  "nl, pd, processo, exercicio) VALUES (?, '294200', '294200', '01/09/2026', 'Contabilizado', 'Processado e Pago', ?, '1', ?, '', ?, 2026)",
                  [("2026OB31544", 1000000.00, "2026NL00001", f"SEI-{ORIGEM}"), ("2026OB31545", 493500.21, "2026NL00002", f"SEI-{ORIGEM}"),
                   ("2026OB40527", 1541588.96, "2026NL00003", f"SEI-{DESTINO}")])
    f.execute("CREATE TABLE doerj_tac (numero_tac, valor, processo)")
    f.executemany("INSERT INTO doerj_tac VALUES (?, ?, ?)", [("3004/2026", 503225.28, f"SEI-{ORIGEM}"), ("3021/2026", 1076636.82, f"SEI-{DESTINO}")])
    return f


def _achado(descricao, **k):
    return {"grau": 2, "ponto": "J1", "doc_id": "sei:139108723", "doc_sha": "s", "citacao": CITACAO, "descricao": descricao, **k}


CASO = _achado("O efeito é despesa paga sem instrumento contratual (R$ 1.493.500,21 em OB neste processo).")


def _copiar(monkeypatch, achados, texto=""):
    monkeypatch.setattr(P, "marcas_derrubadas", lambda con, proc: set())
    monkeypatch.setattr(P, "laudo_vigente", lambda con, proc: {"laudo": {"eixos": {"juridico": {
        "achados": [{**a, "doc_id": DOC["doc_id"]} for a in achados]}}}})
    p = SimpleNamespace(processo=DESTINO, reusos=[{"doc_id": "sei:139108723", "sha": "s", "src": DOC}])
    return [a["descricao"] for a in P.achados_reaproveitados(None, p, A.Conferente(_fonte(), DESTINO, lambda d: texto)).get("juridico", [])]


def test_descricao_com_a_ob_da_origem_nao_e_copiada(monkeypatch):
    outros = [_achado("A OB 2026OB31545 foi emitida antes do atesto."), _achado(f"O processo {ORIGEM} não traz contrato."),
              _achado("O TAC nº 3004/2026 indeniza o mês.")]
    assert _copiar(monkeypatch, [CASO, *outros]) == []


def test_o_que_vale_no_destino_ou_esta_no_documento_comum_continua(monkeypatch):
    bons = [_achado("O ajuste foi usado de antemão, sem número nenhum."), _achado("A OB 2026OB40527, de R$ 1.541.588,96, é deste processo."),
            _achado("A planilha soma 22 × R$ 32,00 = R$ 704,00."), _achado("O TAC nº 3021/2026 é o deste processo.")]
    assert _copiar(monkeypatch, bons) == [a["descricao"] for a in bons]
    assert _copiar(monkeypatch, [CASO], texto="total pago de R$ 1.493.500,21 aos prestadores") == [CASO["descricao"]]


def test_sem_o_texto_so_cai_o_que_e_de_pagamento(monkeypatch):
    do_processo = _achado(f"A cotação veio do processo {ORIGEM}.")
    assert _copiar(monkeypatch, [CASO, do_processo], texto=None) == [do_processo["descricao"]]
    assert _copiar(monkeypatch, [do_processo], texto="outro assunto") == []


def test_copia_que_so_fala_do_tac_da_origem_cai_mesmo_com_o_extrato_no_documento_comum(monkeypatch):
    pagina = "TAC nº 3004/2026 R$ 503.225,28 ... TAC nº 3021/2026 R$ 1.076.636,82"
    alheios = [_achado("O extrato do TAC nº 3004/2026 saiu depois da execução."), _achado("A dívida de R$ 503.225,28 foi reconhecida por ajuste.")]
    assert _copiar(monkeypatch, alheios, texto=pagina) == _copiar(monkeypatch, alheios, texto=None) == []
    bons = [_achado("Os TAC nº 3004/2026 e TAC nº 3021/2026 indenizam o mesmo mês."), _achado("O TAC nº 3004/2026 repete o TAC nº 2900/2026."), _achado("O TAC nº 3021/2026 saiu depois da execução."),
            _achado("A página traz o TAC nº 2900/2026, de terceiro."), _achado("A página publica 19 termos de ajuste no mesmo dia.")]
    assert _copiar(monkeypatch, bons, texto=pagina) == [a["descricao"] for a in bons]


def test_conferente_nao_recebe_a_copia_alheia_e_o_laudo_nao_muda(monkeypatch):
    from compliance_agent.aplicacao.estagios import fatos as E8
    monkeypatch.setattr(E8, "abrir_fonte", lambda *a: _fonte())
    boa = _achado("Serviço pedido sem contrato.", reaproveitado_de=DOC)
    laudo = {"grau_global": 2, "eixos": {"juridico": {"grau": 2, "achados": [_achado("próprio")],
                                                      "achados_reaproveitados": [{**CASO, "reaproveitado_de": DOC}, boa]}}}
    antes = json.dumps(laudo)
    fora = C.copias_alheias(laudo, DESTINO)
    corpo = C.corpo_do_laudo(laudo, DESTINO, fora)
    assert [g["id"] for g in corpo["achados_graves"]] == ["juridico/0", "juridico/r1"]       # o id de quem fica não muda
    assert corpo["nao_mostrados"]["copiados_com_numero_de_outro_processo"] == 1 and json.dumps(laudo) == antes


def test_sem_base_oficial_no_no_nada_sai(monkeypatch):
    from compliance_agent.aplicacao.estagios import fatos as E8

    def falta(*a):
        raise C.ErroPermanente("fonte só-leitura ausente")
    monkeypatch.setattr(E8, "abrir_fonte", falta)
    laudo = {"eixos": {"juridico": {"achados_reaproveitados": [{**CASO, "reaproveitado_de": DOC}]}}}
    assert C.copias_alheias(laudo, DESTINO) == frozenset()


def test_erro_do_pg_na_captura_nao_derruba_a_conferencia(monkeypatch):
    import psycopg

    from compliance_agent.aplicacao.estagios import fatos as E8

    def cai(*a):
        raise psycopg.OperationalError("conexão perdida")
    monkeypatch.setattr(E8, "abrir_fonte", cai)
    laudo = {"eixos": {"juridico": {"achados_reaproveitados": [{**CASO, "reaproveitado_de": DOC}]}}}
    assert C.copias_alheias(laudo, DESTINO) == frozenset()


def test_valor_cortado_no_fim_da_descricao_casa_com_a_ob_da_origem(monkeypatch):
    """«…A ficha registra OB de R$ 671» em 4 processos: a descrição foi cortada no meio do número e o valor é da origem."""
    cortado = _achado("A ordem de serviço substitui a contratação. A ficha registra OB de R$ 493")
    assert _copiar(monkeypatch, [cortado]) == []
    assert _copiar(monkeypatch, [cortado], texto="valor de R$ 493.500,21 no termo") == [cortado["descricao"]]     # está no documento comum
    ficam = [_achado("A ficha registra OB de R$ 541"), _achado("A ficha registra OB de R$ 1.541"), _achado("Multa de R$ 493 por dia."),
             _achado("A ficha registra OB de R$ 49"), _achado("A ficha registra OB de R$ 1")]          # de ninguém · do destino · frase inteira · pedaço curto demais
    assert _copiar(monkeypatch, ficam) == [a["descricao"] for a in ficam]
