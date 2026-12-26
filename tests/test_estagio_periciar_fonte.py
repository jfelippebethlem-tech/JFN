# -*- coding: utf-8 -*-
"""E11 `periciar` — a MESMA fonte e porta do E8 (O8.5, frente B1): o texto que o E4/E5 gravou (PG da captura), OCR só
com `confirmado` do E6, legado só como volta declarada, e leitura única por texto (o mesmo texto em 2 processos é
julgado 1×; os achados ancorados vêm da perícia de origem com a citação no documento de CADA processo).
Reproduz o achado da frente B2 (25/11/2026): sem a ponte do ensaio, o E11 lia `data/sei_arquivo` e os laudos saíam
INCERTO com 0 peça lida. LLM sempre FALSO. Só com JFN_EVIDENCIAS_DSN (VM-2), em esquemas temporários."""
import json
from types import SimpleNamespace

import pytest

from compliance_agent.aplicacao.estagios import fatos as F
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.aplicacao.estagios import texto as T
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_fatos_fonte import (NATIVO, PROC, _Contador, _decreto, _dois, _semear, cap,  # noqa: F401
                                            sem_legado)
from tests.test_estagio_periciar import _Juiz, pg  # noqa: F401 — fixture do esquema temporário do E11


@precisa_pg
def test_e11_le_as_pecas_pela_saida_do_estagio_e_nao_pelo_legado(cap, pg, sem_legado):
    _semear(cap, sem_legado / "t", _dois())
    antes = P.preparar(PROC, [])                          # sem o PG da captura = o que o E11 fazia: legado vazio
    assert antes.fora_da_porta == "sem acervo capturado" and not antes.originais
    p = P.preparar(PROC, [], con_cap=cap)
    assert p.fora_da_porta is None and p.fonte_texto == F.FONTE_ESTAGIO
    assert set(p.originais) == {"sei:111", "sei:222"} and p.fatias
    j = _Juiz()
    r = P.periciar(pg, PROC, j, fatos=[], ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
    assert r["fonte_texto"] == F.FONTE_ESTAGIO and len(j.chamadas) == 1
    laudo = P.laudo_vigente(pg, PROC)
    assert laudo["laudo"]["cobertura"]["docs_julgados"] == 2
    c = P.conferir(pg, r, con_cap=cap)
    assert P.efeito_ok(c) and c["amostra"] >= 1


@precisa_pg
def test_e11_porta_barra_ocr_nao_confirmado_pelo_e6(cap, pg, sem_legado):
    _semear(cap, sem_legado / "t", _dois(e6="a_conferir"))
    p = P.preparar(PROC, [], con_cap=cap)
    assert p.fora_da_porta == "documento de OCR ainda não confirmado" and not p.fatias
    assert p.pecas_nao_lidas[0]["doc_id"] == "sei:222"


@precisa_pg
def test_e11_mesmo_texto_julgado_1x_e_achados_reaproveitados(cap, pg, sem_legado):
    p1, p2 = "999002/000031/2026", "999002/000032/2026"
    _semear(cap, sem_legado / "t", [_decreto("sei:701", "Decreto 48.692 (701)")], proc=p1)
    _semear(cap, sem_legado / "t", [_decreto("sei:801", "Anexo Decreto 48.692 (801)"),
                                   {"doc_id": "sei:802", "titulo": "Despacho (802)",
                                    "paginas": [(T.NATIVA, NATIVO)]}], proc=p2)
    j = _Juiz()
    with _Contador() as c:
        r1 = P.periciar(pg, p1, j, fatos=[], ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
        assert len(c.lidos) == 1
        r2 = P.periciar(pg, p2, j, fatos=[], ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
        assert len(c.lidos) == 2                          # em p2 só o despacho é aberto: o decreto já foi julgado
    assert r2["docs_reaproveitados"] == 1
    enviados = [d.documento_id for _, _, docs in j.chamadas[1:] for d in docs]
    assert "sei:801" not in enviados and "sei:802" in enviados
    a1 = P.laudo_vigente(pg, p1)["laudo"]["eixos"]["execucao"]["achados"][0]
    a2 = P.laudo_vigente(pg, p2)["laudo"]["eixos"]["execucao"]["achados_reaproveitados"][0]
    assert a2["doc_id"] == "sei:801" and a2["reaproveitado_de"] == {"processo": p1, "doc_id": "sei:701"}
    assert (a2["doc_sha"], a2["inicio"], a2["fim"], a2["citacao"]) == (a1["doc_sha"], a1["inicio"], a1["fim"],
                                                                      a1["citacao"])
    for r in (r1, r2):
        conf = P.conferir(pg, r, con_cap=cap)             # relê o texto do documento de cada processo
        assert P.efeito_ok(conf) and not conf["divergentes"]


@precisa_pg
def test_e11_versao_nova_herda_o_que_o_proprio_processo_ja_julgou(cap, pg, sem_legado):
    """22/12/2026: 080001/020313/2026 tinha 23 documentos julgados; ao mudar um fato, a versão nova «reaproveitou» todos
    de si mesma e saiu vazia (INCERTO, 0 documento). 35 laudos perdidos assim."""
    proc = "999002/000033/2026"
    docs = [_decreto("sei:901", "Decreto 48.692 (901)")]
    _semear(cap, sem_legado / "t", docs, proc=proc)
    j = _Juiz()
    ver = dict(ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
    P.periciar(pg, proc, j, fatos=[], **ver)
    v1 = P.laudo_vigente(pg, proc)["laudo"]
    fato = [{"tipo": "cnpj", "valor": "11222333000181", "doc_id": "sei:901", "citacao": "x", "estado": "ok"}]
    r2 = P.periciar(pg, proc, j, fatos=fato, **ver)                       # só o fato mudou: nada novo a julgar
    v2 = P.laudo_vigente(pg, proc)["laudo"]
    assert len(j.chamadas) == 1 and r2["versao"] == 2                     # não gastou cota
    assert (v2["grau_global"], v2["estado_global"]) == (v1["grau_global"], v1["estado_global"])
    assert v2["cobertura"]["docs_julgados"] == 1 and v2["cobertura"]["fatias_herdadas"] == 1
    assert v2["eixos"]["execucao"]["achados"] == v1["eixos"]["execucao"]["achados"] != []
    assert not v2["eixos"]["execucao"].get("achados_reaproveitados")      # nem perde nem conta em dobro
    assert P.efeito_ok(P.conferir(pg, r2, con_cap=cap))
    assert P.periciar(pg, proc, j, fatos=fato, **ver)["ja_periciado"]     # estável: repetir não cria versão


@precisa_pg
def test_e11_laudo_que_saiu_vazio_por_reuso_proprio_se_refaz(cap, pg, sem_legado, monkeypatch):
    proc = "999002/000034/2026"
    _semear(cap, sem_legado / "t", [_decreto("sei:911", "Decreto 48.692 (911)")], proc=proc)
    j = _Juiz()
    ver = dict(ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
    P.periciar(pg, proc, j, fatos=[], **ver)
    fato = [{"tipo": "cnpj", "valor": "11222333000181", "doc_id": "sei:911", "citacao": "x", "estado": "ok"}]
    with monkeypatch.context() as m:                                      # como era antes do conserto
        m.setattr(P, "julgamentos_proprios", lambda con, p: ([], set(), None))
        P.periciar(pg, proc, j, fatos=fato, **ver)
    assert P.laudo_vigente(pg, proc)["laudo"]["cobertura"]["docs_julgados"] == 0
    r = P.periciar(pg, proc, j, fatos=fato, **ver)
    assert r["versao"] == 3 and len(j.chamadas) == 1
    assert P.laudo_vigente(pg, proc)["laudo"]["cobertura"]["docs_julgados"] == 1


@precisa_pg
def test_e11_fora_da_porta_espera_e_nao_cobre_laudo_com_grau(cap, pg, sem_legado):
    """23/12/2026: perícia sem nada lido saía «feita» (12 processos) e um laudo com grau foi coberto por um vazio."""
    _semear(cap, sem_legado / "t", _dois(e6="a_conferir"))
    j = _Juiz()
    for _ in range(2):                                    # a 2ª volta (mesma chave) também é espera, não «já periciado»
        r = P.periciar(pg, PROC, j, fatos=[], ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
        c = P.conferir(pg, r, con_cap=cap)
        assert c["esperando_texto"] and not P.efeito_ok(c)
    assert not j.chamadas
    pg.execute("UPDATE laudos_v2 SET laudo = jsonb_set(laudo, '{grau_global}', '1'), chave = 'com-grau' WHERE processo = %s",
               (PROC,))
    r = P.periciar(pg, PROC, j, fatos=[], ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
    v = P.laudo_vigente(pg, PROC)
    assert (v["chave"], r["chave"], r["nova_versao"]) == ("com-grau", "com-grau", False)
    assert P.conferir(pg, r, con_cap=cap)["esperando_texto"]


def _derrubar(pg, proc, id_, doc):
    """A conferência confirma o laudo vigente e derruba um achado."""
    from compliance_agent.aplicacao.estagios import conferir as C
    esq = pg.execute("SELECT current_schema()").fetchone()[0]
    for x in C.DDL.format(e=esq).split(";"):
        pg.execute(x)
    resp = {"veredito": "confirma", "achados_derrubados": [{"id": id_, "doc_id": doc, "falha": "citacao", "porque": "é de outra nota"}]}
    pg.execute("INSERT INTO conferencia_e12(chave, entrada_sha, alvo, ref, motivos, decisao, estado, motivo, versao, veredito, resposta) "
               "VALUES (%s, %s, 'laudo', %s, '[]', 'fila', 'CONFERIDO', 'm', 'e12-5', 'confirma', %s)", (proc, id_, proc, json.dumps(resp)))


@precisa_pg
def test_e11_achado_derrubado_na_origem_nao_vira_heranca(cap, pg, sem_legado):
    """26/12/2026: a conferência derruba o achado no processo de origem e a perícia de outro processo o copiava como prova.
    Vale também quando a cópia vem por um terceiro processo, periciado antes da conferência."""
    ps = ["999002/000041/2026", "999002/000042/2026", "999002/000043/2026"]
    for i, proc in enumerate(ps):
        _semear(cap, sem_legado / "t", [_decreto(f"sei:7{i}1", f"Decreto 48.692 (7{i}1)"),
                                       {"doc_id": f"sei:7{i}2", "titulo": f"Despacho (7{i}2)", "paginas": [(T.NATIVA, NATIVO + f" Folha {i}.")]}][:1 + (i > 0)], proc=proc)
    j, ver = _Juiz(), dict(fatos=[], ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
    P.periciar(pg, ps[0], j, **ver)
    P.periciar(pg, ps[1], j, **ver)
    copia = P.laudo_vigente(pg, ps[1])["laudo"]["eixos"]["execucao"]["achados_reaproveitados"]
    assert [a["doc_id"] for a in copia] == ["sei:711"]                    # antes da conferência a herança funciona
    _derrubar(pg, ps[0], "execucao/0", "sei:701")
    P.periciar(pg, ps[2], j, **ver)
    def herdados(proc):
        return [a["doc_id"] for a in P.laudo_vigente(pg, proc)["laudo"]["eixos"]["execucao"].get("achados_reaproveitados") or []]
    assert "sei:721" not in herdados(ps[2])
    por_terceiro = SimpleNamespace(processo=ps[2], reusos=[{"doc_id": "sei:721", "sha": copia[0]["doc_sha"], "src": {"processo": ps[1], "doc_id": "sei:711"}}])
    assert P.achados_reaproveitados(pg, por_terceiro) == {}


@precisa_pg
def test_e11_versao_nova_nao_ressuscita_o_achado_derrubado(cap, pg, sem_legado):
    """A versão nova relê as fatias salvas: sem isto, o achado derrubado voltava vivo e com a nota até a próxima conferência."""
    proc = "999002/000044/2026"
    _semear(cap, sem_legado / "t", [_decreto("sei:941", "Decreto 48.692 (941)")], proc=proc)
    j, ver = _Juiz(), dict(ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
    P.periciar(pg, proc, j, fatos=[], **ver)
    assert P.laudo_vigente(pg, proc)["laudo"]["grau_global"] == 1
    _derrubar(pg, proc, "execucao/0", "sei:941")
    for n in (2, 3):                                                      # a 3ª também: a 2ª já não tem o achado para lembrar
        fato = [{"tipo": "cnpj", "valor": f"1122233300018{n}", "doc_id": "sei:941", "citacao": "x", "estado": "ok"}]
        assert P.periciar(pg, proc, j, fatos=fato, **ver)["versao"] == n
        laudo = P.laudo_vigente(pg, proc)["laudo"]
        assert laudo["eixos"]["execucao"]["achados"] == [] and laudo["grau_global"] == 0
    assert len(j.chamadas) == 1


def test_eixo_de_pe_perde_so_o_que_o_achado_sustentava():
    a = {"ponto": "X1", "grau": 2}
    e = {"grau": 2, "estado": "PROPOSTA", "pontos": {"X1": "desconforme", "X2": "desconforme", "X3": "conforme"},
         "achados": [a, {"ponto": "X2", "grau": 1}, {**a, "grau": 1}]}
    assert P.eixo_de_pe(e, set()) is e
    assert (P.eixo_de_pe(e, {0})["grau"], P.eixo_de_pe(e, {0})["pontos"]) == (1, e["pontos"])       # X1 ainda tem outro achado
    assert P.eixo_de_pe(e, {0, 2})["pontos"] == {"X1": "indeterminado", "X2": "desconforme", "X3": "conforme"}
    assert P.eixo_de_pe(e, {0, 1, 2})["grau"] == 0 and P.eixo_de_pe({**e, "grau": 1}, {1})["grau"] == 1      # nunca acima da original
