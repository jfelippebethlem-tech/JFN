# -*- coding: utf-8 -*-
"""nota_paga_em_dois_processos — ECOS/Jogos Escolares (SEI-300001/003616 e 003854/2026) e CBG (SEI-300001/001837/2025)."""
import json

from compliance_agent.padroes import nota_paga_em_dois_processos as P

GOLD = "GOLDSTAR COMERCIO E MARKETING ESPORTIVO LTDA 48.396.715/0001-31"
AGOSTO = (f"RELAÇÃO DE PAGAMENTOS SACOCHILA EM TECIDO {GOLD} 21/08/2026 NF 0402 R$ 5.700,50 ECOS_DESPESAS142 000000 CONJUNTO AGASALHO "
          f"{GOLD} 21/08/2026 NF 0402 R$ 122.199,50 ECOS_DESPESAS142 000000 SQUEEZE DE PLÁSTICO {GOLD} 21/08/2026 NF 0402 R$ 11.700,00 X")
OUTUBRO = ("Prestação de Contas LOGISTICAS\\nVERGARA COMUNICACAO\\n30.666.489/0001-04\\n02/10/2026\\nNF 14\\n R$ 22.000,00 ECOS\\n"
           "GOLDSTAR COMERCIO\\n48.396.715/0001-31\\n02/10/2026\\nNF 402\\n R$ 139.600,00 ECOS_DESPESAS05")


def _rep(**textos):
    return P.repetidas({p: {x: "doc" for x in P.linhas(t)} for p, t in textos.items()})


def test_positivo_nota_discriminada_num_processo_e_cheia_no_outro():
    r, = _rep(a=AGOSTO, b=OUTUBRO)
    assert (r["cnpj"], r["nota"], r["valor"], r["grau"]) == ("48396715000131", "402", 139600.0, "forte")
    assert [(p["processo"], p["data"], p["itens"]) for p in r["pagamentos"]] == [("a", "21/08/2026", 3), ("b", "02/10/2026", 1)]


def test_negativo_parcelas_no_mesmo_processo():
    cbg = ("RELAÇÃO DE PAGAMENTOS SPRINT 14.325.952/0001-90 19/08/2025 NF 6966 44.000,00 "
           "SPRINT 14.325.952/0001-90 21/08/2025 NF 6966 44.000,00")
    assert len(P.linhas(cbg)) == 2 and _rep(a=cbg) == []


def test_negativo_mesma_relacao_juntada_nos_dois_autos_e_valor_diferente():
    assert _rep(a=AGOSTO, b=AGOSTO) == []
    assert _rep(a=AGOSTO, b=OUTUBRO.replace("139.600,00", "69.800,00")) == []


def test_uma_linha_de_cada_lado_e_medio_porque_pode_ser_parcela():
    r, = _rep(a=OUTUBRO.replace("02/10", "21/08"), b=OUTUBRO)[1:]
    assert r["grau"] == "medio"


def test_fora_de_prestacao_de_contas_e_valor_pequeno_nao_contam():
    assert P.linhas(AGOSTO.replace("RELAÇÃO DE PAGAMENTOS", "ORÇAMENTO")) == set()
    pequeno = "RELAÇÃO DE PAGAMENTOS X 14.325.952/0001-90 {} NF 7 R$ 999,99"
    assert _rep(a=pequeno.format("19/08/2025"), b=pequeno.format("20/09/2025")) == []


def test_varrer_cruza_as_pastas_e_leva_a_ob(tmp_path, monkeypatch):
    for tag, texto, doc in (("300001_003616_2026", AGOSTO, 143571462), ("300001_003854_2026", OUTUBRO, 147667248)):
        (tmp_path / tag / "texto").mkdir(parents=True)
        (tmp_path / tag / "texto" / "000_x.txt").write_text(texto, encoding="utf-8")
        (tmp_path / tag / "manifest.json").write_text(json.dumps({"processo": "x", "docs": [
            {"i": 0, "titulo": f"Anexo de Prestação de Contas ({doc})", "texto": "texto/000_x.txt"}]}), encoding="utf-8")
    monkeypatch.setattr(P.C, "ACERVO", tmp_path)
    monkeypatch.setattr(P.C, "completar_com_ob", lambda achados: [a.update(valor_pago_ob=2164849.59) for a in achados])
    a, = P.varrer()["achados"]
    assert (a["processo"], a["outro_processo"], a["grau"]) == ("SEI-300001/003854/2026", "SEI-300001/003616/2026", "forte")
    assert "143571462" in a["prova"] and "147667248" in a["prova"] and "R$ 139.600,00" in a["prova"]
