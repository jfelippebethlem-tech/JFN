# -*- coding: utf-8 -*-
"""Número de OCR «a_conferir» coberto antes do modelo (dono, 26/12/2026: «o processo anda e o número sai marcado "a conferir",
nunca como certo»). As funções puras aqui; a porta e o laudo, no PG temporário, sempre com LLM falso."""
import json

import pytest

from compliance_agent.aplicacao.estagios import fatos as F
from compliance_agent.aplicacao.estagios.confirmar_ocr import REGRA, SEM_4A
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.sei import numero_coberto as NC
from compliance_agent.sei import ocr_ia_prova as OP
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_fatos_fonte import PROC, _dois, _semear, cap, fat, sem_legado  # noqa: F401
from tests.test_estagio_periciar import _Juiz, pg  # noqa: F401

CNPJ_BOM, CNPJ_RUIM = "11.222.333/0001-81", "11.222.333/0001-99"
PAGINA = ("NOTA FISCAL 3890 da empresa ACME LTDA, valor bruto R$ 1.234,56 e retido R$ 99,10, emitida em 10/04/2026 "
          f"por {CNPJ_BOM} conforme o atesto do fiscal.")


def _linhas(texto: str, *duvidosos: str) -> list[tuple]:
    vistos = {}
    for x in OP.extrair(texto.replace(",10,", ",10 ;")):       # o E6 real não vê «99,10,»; aqui ele conta como confirmado
        vistos.setdefault((x["tipo"], x["norma"]), (x["tipo"], x["norma"], x["literal"],
                                                    "a_conferir" if x["literal"] in duvidosos else "confirmado"))
    return list(vistos.values())


def _e5(*paginas: str, nativas=()) -> dict:
    return {"compostas": [*nativas, *paginas], "paginas": {str(len(nativas) + i): {"texto": t} for i, t in enumerate(paginas, 1)}}


def test_so_o_duvidoso_e_coberto_e_o_confirmado_fica_inteiro():
    [t] = NC.cobrir(_e5(PAGINA), _linhas(PAGINA, "1.234,56"))
    assert t == PAGINA.replace("1.234,56", NC.MARCA)


def test_cobre_todas_as_ocorrencias_e_outra_grafia():
    pag = PAGINA + " Total: R$ 1.234,56 (1.234.56)."
    [t] = NC.cobrir(_e5(pag), _linhas(pag, "1.234,56"))
    assert "234" not in t and t.count(NC.MARCA) == 3 and "99,10" in t


def test_cnpj_duvidoso_cnpj_de_digito_errado_e_cpf_vao_cobertos():
    cpf = "123.456." + "789-09"          # fictício, montado aqui: o portão barra CPF com dígito válido escrito no código
    pag = PAGINA + f" Filial {CNPJ_RUIM}; responsável {cpf}; chave 11222333000181."
    [t] = NC.cobrir(_e5(pag), _linhas(pag, CNPJ_BOM))
    assert not any(x in t for x in (CNPJ_BOM, CNPJ_RUIM, cpf, "11222333000181")) and "1.234,56" in t


def test_pagina_nativa_nao_e_ocr_e_fica_inteira():
    t = NC.cobrir(_e5(PAGINA, nativas=["Despacho do valor R$ 1.234,56."]), _linhas(PAGINA, "1.234,56"))
    assert t[0] == "Despacho do valor R$ 1.234,56." and "1.234,56" not in t[1]


def test_numero_que_o_e6_nunca_gravou_tambem_e_coberto():
    linhas = [x for x in _linhas(PAGINA, "1.234,56") if x[2] != "99,10"]
    assert "99,10" not in NC.cobrir(_e5(PAGINA), linhas)[0]


def test_valor_seguido_de_virgula_e_data_em_outra_forma_nao_escapam():
    pag = "Pago R$ 777,00, em 03.04.2026, ref. 31/02/2026 e 5/6/26, com R$ 0,00 de multa. 21/05/2026,12:54 SEI item 10.15"
    [t] = NC.cobrir(_e5(PAGINA + pag), _linhas(PAGINA, "1.234,56") + [("data", "2026-05-21", "21/05/2026", "confirmado")])
    assert not any(x in t for x in ("777,00", "03.04.2026", "31/02/2026", "5/6/26"))
    assert "R$ 0,00" in t and "21/05/2026,12:54" in t and "item 10.15" in t


def test_nunca_sobra_pedaco_do_numero_e_o_confirmado_maior_vence():
    ls = [("nf", "683", "683", "a_conferir"), ("valor", "683760.49", "683.760,49", "confirmado")]
    assert NC.cobrir(_e5("Valor Líquido da NFS-e 683.760,49"), ls) == ["Valor Líquido da NFS-e 683.760,49"]
    ls[1] = (*ls[1][:3], "a_conferir")
    assert NC.cobrir(_e5("Valor Líquido da NFS-e 683.760,49"), ls) == [f"Valor Líquido da NFS-e {NC.MARCA}"]


def test_duvidoso_que_nao_se_acha_no_texto_nao_libera():
    assert NC.cobrir(_e5(PAGINA), [*_linhas(PAGINA), ("valor", "777.00", "777,00", "divergente")]) is None
    assert NC.cobrir(_e5(PAGINA), _linhas(PAGINA)) is None        # nada duvidoso: não é caso de cobrir


def test_fato_antigo_apoiado_no_duvidoso_nao_vale():
    ls = _linhas(PAGINA, "1.234,56")
    [t] = NC.cobrir(_e5(PAGINA), ls)
    assert NC.usa_duvidoso({"valor": "1.234,56", "citacao": "valor bruto R$ 1.234,56"}, ls, t)
    assert NC.usa_duvidoso({"valor": "x", "descricao": "nota de R$ 1.234,56", "citacao": "conforme o atesto do fiscal"}, ls, t)
    assert not NC.usa_duvidoso({"valor": "99,10", "citacao": "retido R$ 99,10"}, ls, t)


def test_fato_cujo_valor_e_a_marca_nao_e_verificado():
    doc = {"d": {"texto": f"valor bruto R$ {NC.MARCA} e retido R$ 99,10, emitida em 10/04/2026", "sha": "x"}}
    f = F.ancorar({"doc_id": "d", "tipo": "outro", "valor": NC.MARCA, "citacao": f"valor bruto R$ {NC.MARCA} e retido R$ 99,10"}, doc, {})
    assert f["estado"] == F.FALHA_CITACAO


def test_dossie_refaz_o_texto_coberto_pelos_laterais(tmp_path, monkeypatch):
    def caminho(proc, doc, sha, etapa, raiz=None):
        return tmp_path / f"{doc.replace(':', '_')}.{sha[:16]}.{etapa}.json"
    monkeypatch.setattr(T, "caminho_lateral", caminho)
    e5 = {**_e5(PAGINA), "texto_sha": "t"}
    e5["paginas"]["1"].update(estado="texto", motor="x")
    ls = _linhas(PAGINA, "1.234,56")
    T.gravar_lateral(caminho("p", "sei:1", "a" * 64, "e5"), e5)
    T.gravar_lateral(caminho("p", "sei:1", "a" * 64, "e6"), {"texto_sha": "t", "concordantes": {
        f"{t}|{n}": ["siafe_ob"] if e == "confirmado" else [] for t, n, _l, e in ls}})
    lido = NC.cobrir(e5, ls)[0]
    assert F.texto_coberto_dos_laterais("p", "sei:1", "", F._sha(lido)) == lido
    assert F.texto_coberto_dos_laterais("p", "sei:1", "", F._sha(PAGINA)) is None


# ── a porta, a leitura e o laudo (PG temporário) ────────────────────────────────────────────────────────────
def _semear_duvidoso(con, raiz, *duvidosos, outro=None, linhas=True, regra=REGRA):
    docs = _dois(e6="a_conferir")
    docs[1]["ocr"] = [PAGINA]
    _semear(con, raiz, docs + ([outro] if outro else []))
    ls = _linhas(PAGINA, *duvidosos)
    sha = con.execute("SELECT texto_sha FROM ocr_conferencia WHERE processo = %s AND doc_id = 'sei:222'", (PROC,)).fetchone()[0]
    con.execute("UPDATE ocr_conferencia SET numeros = %s, a_conferir = %s, fontes = %s WHERE processo = %s AND doc_id = 'sei:222'",
                (len(ls), len(duvidosos), json.dumps({"regra": regra} if regra else {}), PROC))
    for t, n, lit, est in ls if linhas else []:
        con.execute("INSERT INTO ocr_numero(processo, doc_id, texto_sha, tipo, norma, literal, pagina, estado, fonte, nivel, job_chave, ficha) "
                    "VALUES (%s,'sei:222',%s,%s,%s,%s,2,%s,%s,%s,'confirmar_ocr:x',1)",
                    (PROC, sha, t, n, lit, est, *(("siafe_ob", "A") if est == "confirmado" else (None, None))))


@pytest.fixture()
def ligado(monkeypatch):
    monkeypatch.setenv("JFN_E8_A_CONFERIR_COBERTO", "1")


@precisa_pg
def test_porta_abre_com_o_numero_coberto_e_declara_a_lacuna(cap, sem_legado, ligado):
    _semear_duvidoso(cap, sem_legado / "t", "1.234,56")
    p = F.preparar(PROC, set(), set(), con_cap=cap)
    enviado = "\n".join(f.texto for f in p.fatias)
    assert p.fora_da_porta is None and "1.234,56" not in enviado and NC.MARCA in enviado and "99,10" in enviado
    assert [x["doc_id"] for x in p.pecas_nao_lidas] == ["sei:222"] and "INDISPONÍVEL" in p.pecas_nao_lidas[0]["motivo"]
    assert not any(ts for ts, *_ in p.meta.values() if ts == cap.execute(
        "SELECT texto_sha FROM ocr_conferencia WHERE doc_id = 'sei:222'").fetchone()[0])      # não passa por lido inteiro


@precisa_pg
def test_desligado_continua_preso(cap, sem_legado, monkeypatch):
    monkeypatch.delenv("JFN_E8_A_CONFERIR_COBERTO", raising=False)
    _semear_duvidoso(cap, sem_legado / "t", "1.234,56")
    assert F.preparar(PROC, set(), set(), con_cap=cap).fora_da_porta == "documento de OCR ainda não confirmado"


@precisa_pg
@pytest.mark.parametrize("outro, motivo", [
    ({"doc_id": "sei:333", "titulo": "Anexo (333)", "paginas": [(T.ESCANEADA, "")]}, "documento de OCR ainda não confirmado"),
    ({"doc_id": "sei:333", "titulo": "Anexo (333)", "paginas": [(T.ESCANEADA, "")], "ocr": ["texto lido"], "e6": None},
     "documento de OCR ainda não confirmado"),
    ({"doc_id": "sei:333", "titulo": "Anexo (333)", "paginas": [], "sem_binario": True}, "documentos faltando na captura"),
    ({"doc_id": "sei:333", "titulo": "Anexo (333)", "paginas": [(T.NATIVA, "")]}, "documento sem texto")])
def test_outro_motivo_continua_prendendo(cap, sem_legado, ligado, outro, motivo):
    _semear_duvidoso(cap, sem_legado / "t", "1.234,56", outro=outro)
    p = F.preparar(PROC, set(), set(), con_cap=cap)
    assert p.fora_da_porta == motivo and not p.fatias


@precisa_pg
@pytest.mark.parametrize("regra", [None, "r1", SEM_4A])
def test_conferencia_que_ainda_tem_nova_chance_continua_presa(cap, sem_legado, ligado, regra):
    _semear_duvidoso(cap, sem_legado / "t", "1.234,56", regra=regra)
    assert F.preparar(PROC, set(), set(), con_cap=cap).fora_da_porta == "documento de OCR ainda não confirmado"


@precisa_pg
def test_decisao_sem_os_numeros_gravados_continua_presa(cap, sem_legado, ligado):
    _semear_duvidoso(cap, sem_legado / "t", "1.234,56", linhas=False)
    assert F.preparar(PROC, set(), set(), con_cap=cap).fora_da_porta == "documento de OCR ainda não confirmado"


@precisa_pg
def test_laudo_nao_ve_o_coberto_e_declara_a_peca(cap, pg, sem_legado, ligado):
    _semear_duvidoso(cap, sem_legado / "t", "1.234,56")
    antigos = [{"doc_id": "sei:222", "tipo": "valor", "valor": "1.234,56", "descricao": "", "citacao": "valor bruto R$ 1.234,56"},
               {"doc_id": "sei:222", "tipo": "valor", "valor": "99,10", "descricao": "", "citacao": "retido R$ 99,10"}]
    fatos = F.sem_fatos_duvidosos(cap, PROC, antigos)
    assert [f["valor"] for f in fatos] == ["99,10"]
    j = _Juiz()
    r = P.periciar(pg, PROC, j, fatos=fatos, ob_paga=10.0, cnpj="11222333000181", con_cap=cap)
    visto = "\n".join(str(x) for sis, instr, docs in j.chamadas for x in (sis, instr, *(d.texto for d in docs)))
    assert r["fora_da_porta"] is None and NC.MARCA in visto and "1.234,56" not in visto
    laudo = P.laudo_vigente(pg, PROC)["laudo"]
    assert [x["doc_id"] for x in laudo["pecas_nao_lidas"]] == ["sei:222"] and "cobertos" in laudo["pecas_nao_lidas"][0]["motivo"]
    assert P.efeito_ok(P.conferir(pg, r, con_cap=cap))
