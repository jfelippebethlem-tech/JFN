# -*- coding: utf-8 -*-
"""postos_pagos_acima_da_medicao — a planilha comparativa da Administração paga mais postos do que a medição da própria empresa soma. Empresa e pessoas fictícias; funções e preços do SEI-080002/025034/2026."""
from compliance_agent.padroes import postos_pagos_acima_da_medicao as P

FUNCOES = [("APOIO NIVEL MEDIO I DIARISTA", 8, 5700.25), ("APOIO NIVEL MEDIO III DIARISTA", 6, 10331.90), ("MAQUEIRO PL SD 12X36H", 8, 4113.25),
           ("MAQUEIRO PL SN 12X36H", 4, 4753.90), ("PORTEIRO PL SN 12X36H", 6, 4539.68), ("APOIO NIVEL MEDIO II DIARISTA", 1, 8591.32)]


def _br(v):
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _comparativa(muda=None, funcoes=FUNCOES):
    """Três preços por função: o da empresa que prestou e os de duas cotações."""
    linhas = [(f, (muda or {}).get(f, q), u) for f, q, u in funcoes]
    return "FUNÇÃO QUANT. EMPRESA ALFA LTDA EMPRESA BETA LTDA MÉDIA\n" + "\n".join(
        f"{f} {q} {_br(u)} R$ R$ {_br(q * u)} {_br(u * 1.3)} R$ {_br(q * u * 1.3)} R$ {_br(u * 1.1)} R$ {_br(q * u * 1.1)}" for f, q, u in linhas)


def _medicao(muda=None, funcoes=FUNCOES):
    """A tabela do fim da planilha da empresa: preço, quantidade, total, com ponto decimal."""
    linhas = [(f, (muda or {}).get(f, q), u) for f, q, u in funcoes]
    return "FUNÇÃO Base salarial Custo do posto QUANT. TOTAL\n" + "\n".join(f"{f} 1932.75 {u} {q} {q * u:.10f}" for f, q, u in linhas) + f"\nTOTAL\nFATURADO {sum(x[1] for x in linhas)} 439198.49"


def _doc(numero, titulo, texto):
    return {"numero": numero, "titulo": titulo, "texto": texto}


MENOS = {"APOIO NIVEL MEDIO III DIARISTA": 4, "MAQUEIRO PL SD 12X36H": 6, "MAQUEIRO PL SN 12X36H": 3}


def test_le_as_duas_ordens_de_coluna():
    esperado = {u: q for _, q, u in FUNCOES}
    assert {u: q for u, (q, _) in P.quadro(_comparativa()).items() if u in esperado} == esperado
    assert {u: q for u, (q, _) in P.quadro(_medicao()).items()} == esperado


def test_le_total_sem_centavos():
    assert P.quadro("QUANT. APOIO NÍVEL MÉDIO I 2674.64 5700.25 8 45602 APOIO")[5700.25][0] == 8


def test_codigo_de_barras_e_celulas_vazias_nao_travam():
    import time
    t0 = time.time()
    assert P.quadro("QUANT. " + "1" * 66 + "x 8 5.700,25 R$ R$ 45.602,00") == {5700.25: (8, "x")}
    assert P.quadro("QUANT. 8 " + "| " * 5000 + "PORTEIRO | 8 | 5.700,25 | 45.602,00 |")[5700.25][0] == 8
    assert time.time() - t0 < 1


def test_positivo_planilha_da_administracao_conta_cinco_postos_a_mais_que_a_medicao():
    r = P.julgar([_doc(140698330, "Planilha", _medicao(MENOS)), _doc(141492472, "Planilha de Custos", _comparativa())])
    assert r["grau"] == "forte" and r["postos_pagos"] == 33 and r["postos_medidos"] == 28 and r["diferenca"] == 5
    assert r["valor"] == round(2 * 10331.90 + 2 * 4113.25 + 4753.90, 2)
    assert [x[1:3] for x in r["funcoes"]] == [(6, 4), (8, 6), (4, 3)]


def test_um_posto_a_mais_e_medio():
    assert P.julgar([_doc(1, "Planilha de Medição", _medicao({"MAQUEIRO PL SN 12X36H": 3})), _doc(2, "Planilha de Custos", _comparativa())])["grau"] == "medio"


def test_negativo_a_administracao_corrige_a_medicao_para_menos():
    """SEI-080002/018287/2026: a empresa mediu 39, a Fundação pagou sobre 38."""
    assert P.julgar([_doc(1, "Planilha de Medição", _medicao({"MAQUEIRO PL SN 12X36H": 5})), _doc(2, "Planilha de Custos", _comparativa())]) is None


def test_negativo_remanejamento_com_a_mesma_soma():
    """SEI-080002/021317/2026: um porteiro a mais e um nível médio a menos, 91 e 91."""
    m = {"APOIO NIVEL MEDIO III DIARISTA": 7, "MAQUEIRO PL SD 12X36H": 7}
    assert P.julgar([_doc(1, "Planilha de Medição", _medicao(m)), _doc(2, "Planilha de Custos", _comparativa())]) is None


def test_negativo_vale_a_ultima_comparativa_e_a_ultima_medicao():
    docs = [_doc(1, "Planilha de Medição", _medicao(MENOS)), _doc(2, "Planilha de Custos", _comparativa()), _doc(3, "Planilha de Custos", _comparativa(MENOS))]
    assert P.julgar(docs) is None
    assert P.julgar([*docs[:2], _doc(4, "Planilha de Medição", _medicao())]) is None


def test_negativo_medicao_com_varias_unidades_na_mesma_folha():
    """SEI-080002/014389/2026: 2 auxiliares em cada uma de três unidades na medição, 6 na comparativa."""
    terco = {"MAQUEIRO PL SD 12X36H": 4, "MAQUEIRO PL SN 12X36H": 2}
    folha = _medicao(terco) + "\n" + _medicao(terco, [x for x in FUNCOES if x[0] in terco])
    assert P.julgar([_doc(1, "Planilha de Medição", folha), _doc(2, "Planilha de Custos", _comparativa())]) is None


def test_negativo_proposta_nao_e_medicao_e_poucos_precos_iguais_nao_bastam():
    assert P.julgar([_doc(1, "Proposta de preços", _medicao(MENOS).replace("FATURADO", "GERAL")), _doc(2, "Planilha de Custos", _comparativa())]) is None
    assert P.julgar([_doc(1, "Planilha de Medição", _medicao(MENOS, FUNCOES[1:3])), _doc(2, "Planilha de Custos", _comparativa())]) is None


def test_negativo_sem_comparativa_da_administracao():
    assert P.julgar([_doc(1, "Planilha de Medição", _medicao(MENOS)), _doc(2, "Planilha", _medicao())]) is None


def test_varrer_cita_os_documentos(tmp_path, monkeypatch):
    import json
    pasta = tmp_path / "080002_000001_2026"
    (pasta / "texto").mkdir(parents=True)
    docs = [("Planilha (140698330)", _medicao(MENOS)), ("Planilha de Custos (141492472)", _comparativa())]
    for i, (_, t) in enumerate(docs):
        (pasta / "texto" / f"{i}.txt").write_text(t, encoding="utf-8")
    (pasta / "manifest.json").write_text(json.dumps({"docs": [{"i": i, "titulo": t, "texto": f"texto/{i}.txt"} for i, (t, _) in enumerate(docs)]}), encoding="utf-8")
    monkeypatch.setattr(P.C, "ACERVO", tmp_path)
    monkeypatch.setattr(P.C, "CACHE", tmp_path)
    monkeypatch.setattr(P.C, "completar_com_ob", lambda achados: None)
    r = P.varrer()
    assert r["universo"] == 1 and len(r["achados"]) == 1
    assert "141492472" in r["achados"][0]["prova"] and "140698330" in r["achados"][0]["prova"] and "33 postos" in r["achados"][0]["prova"]
