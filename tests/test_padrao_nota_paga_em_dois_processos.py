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


def _nl(numero, processo, notas, credor="11210951000101"):
    from compliance_agent.padroes._pagamento_comum import fmt
    soma = sum(v for _, v in notas)
    return (f"Governo do Estado do Rio de Janeiro Nota de Liquidação 180100 - SECRETARIA {numero} 14/07/25 Valor Bruto {fmt(soma)} Credor {credor} - BRASIL COMERCIO "
            "Documentos Comprobatórios Tipo Número Processo Competência Data Valor "
            + " ".join(f"Nota Fiscal {n} SEI-{processo} 06/2025 06/06/2025 {fmt(v)}" for n, v in notas) + f" Total Documentos Comprobatórios {fmt(soma)}")


def _liq(ob_b="2025OB16015", **troca):
    """SEEDUC, contrato 20/2025: a nota 1391 está na 2025NL13182 (069189) e na 2025NL13648 (069278), cada NL com a sua OB paga."""
    nls = {"a": P.da_liquidacao(_nl("2025NL13182", "030001/069189/25", [("1385", 44934.48), ("1391", 61344.0)])),
           "b": P.da_liquidacao(_nl("2025NL13648", "030001/069278/25", [("1391", troca.get("valor", 61344.0)), ("1458", 125778.8)], troca.get("credor", "11210951000101")))}
    obs = {"a": [{"nl": "2025NL13182", "numero_ob": "2025OB14154", "data_emissao": "09/07/2025"}],
           "b": [{"nl": "2025NL13648", "numero_ob": ob_b, "data_emissao": "14/07/2025"}] if ob_b else []}
    return P.liquidadas_duas_vezes({p: [{**n, "doc": "doc"}] for p, n in nls.items()}, obs)


def test_positivo_nota_em_duas_liquidacoes_pagas():
    r, = _liq()
    assert (r["cnpj"], r["grau"], r["valor"], r["notas"]) == ("11210951000101", "forte", 61344.0, [("1391", 61344.0)])
    assert [(x["processo"], x["nl"], x["ob"]) for x in r["pagamentos"]] == [("a", "2025NL13182", "2025OB14154"), ("b", "2025NL13648", "2025OB16015")]


def test_negativo_liquidacao_sem_ob_paga_outro_valor_ou_outro_credor():
    assert _liq(ob_b=None) == []                          # a NL refeita em outro processo não foi paga duas vezes
    assert _liq(valor=30000.0) == []                      # a nota dividida entre duas NL
    assert _liq(credor="99888777000100") == []


def test_liquidacao_anulada_ou_que_nao_fecha_a_conta_nao_vale():
    t = _nl("2025NL1", "030001/069189/25", [("1391", 61344.0)]).replace("2025NL1", "2025NL00001")
    assert P.da_liquidacao(t)["notas"] == [("1391", 61344.0)]
    assert P.da_liquidacao(t + " Anulação") is None and P.da_liquidacao(t.replace("Comprobatórios 61.344,00", "Comprobatórios 61.345,00")) is None


def test_numero_da_nota_com_ponto_de_milhar_ou_partido_em_dois():
    """O número lido só até o ponto ou até o espaço igualava notas diferentes: 9.884 e 9.890 (SEI-420001/003394/2024 × 003431/2024), 202500000000963 e …917."""
    t = _nl("2025NL04593", "420001/005956/25", [("2025000000 00963", 13440.78), ("9.884", 1555344.0), ("77", 2000.0)])
    assert P.da_liquidacao(t)["notas"] == [("202500000000963", 13440.78), ("9884", 1555344.0), ("77", 2000.0)]
