"""cronologia_do_ato — a data escrita DENTRO da peça (casos reais lidos em 25/09/2026, reduzidos)."""
from compliance_agent.cronologia_do_ato import analisar

# os textos trazem o rodapé do SIAFE: a 1ª versão destes casos o cortava, e era ele que desmentia o alerta (26/12/2026)
_ENC = "\nEmitido/contabilizado por FULANO DE TAL em 09/01/25 às 14:23.\nImpresso por FULANO DE TAL em 09/01/25 às 14:23."
NL_31_12 = {"titulo": "Nota de Liquidação - NL 2024NL26909 (91016913)", "tipo": "nota_liquidacao",
            "texto": "Nota de Liquidação\nDocumento\nEmissão\n180100 - SEEDUC\n2024NL26909\n31/12/24\nValor Bruto" + _ENC}
NP_31_12 = {"titulo": "Nota Patrimonial - NP 2024NP006998 Registro Garantia (91016939)", "tipo": "outro",
            "texto": "Nota Patrimonial\n2024NP006998\n31/12/24\nProcesso\nSEI-030001/000071/2025\n" + _ENC}
OF_08_01 = {"titulo": "Anexo Ordem de Fornecimento (90902958)", "tipo": "ordem_inicio",
            "texto": "Ordem de fornecimento\nDe\nFulano\nData Qua, 08/01/2025 12:57\nPara Comercial"}
NF_08_01 = {"titulo": "Nota Fiscal - NF 1.780 (90442592)", "tipo": "nota_fiscal",
            "texto": "DATA DA EMISSÃO\n08/01/2025\nVALOR TOTAL"}
REC_08_01 = {"titulo": "Relatório de Fiscalização 90902746", "tipo": "fiscalizacao",
             "texto": "Data de Conferência: 08/01/2025 Data aceite: 08/01/2025"}
EUREKA_39 = [NL_31_12, NP_31_12, OF_08_01, NF_08_01, REC_08_01]


def _nl(rodape):
    return {**NL_31_12, "texto": NL_31_12["texto"].replace(_ENC, rodape)}


def test_eureka_data_contabil_de_31_12_nao_e_liquidacao_antes_da_ordem():
    """A NL declara que foi lançada em 09/01/2025, depois da ordem: o que sobra é o exercício errado."""
    r = analisar(EUREKA_39, numero_processo="SEI-030001/000071/2025")
    assert {a["tipo"] for a in r["achados"]} == {"liquidada_no_exercicio_anterior", "entrega_no_dia_da_ordem"}
    assert r["grau"] == "amarelo"
    assert "09/01/2025" in next(a["diz"] for a in r["achados"] if a["tipo"] == "liquidada_no_exercicio_anterior")


def test_lancada_de_fato_antes_da_ordem_e_vermelho():
    for rodape in ("\nEmitido/contabilizado por FULANO em 31/12/24 às 10:00.",
                   "\nE m i t i d o / c o n t a b i l i z a d o p o r F u l a n o e m 3 1 / 1 2 / 2 4 à s 1 0 : 1 4 ."):
        r = analisar([_nl(rodape), OF_08_01], numero_processo="SEI-030001/000071/2024")
        assert r["grau"] == "vermelho", rodape
        assert "8 dia(s) ANTES da ordem" in r["achados"][0]["diz"]


def test_31_12_sem_a_data_do_lancamento_nao_acusa():
    r = analisar([_nl(""), OF_08_01])
    assert [(a["tipo"], a["grau"]) for a in r["achados"]] == [("liquidacao_antes_da_ordem", "amarelo")]


def test_ordem_com_data_de_planilha_americana():
    """SEI-030001/025906/2025: OF nº 02 «3/6/2025» é 6 de março; na dúvida vale a leitura mais antiga."""
    rec = {"titulo": "Relatório de Fiscalização 94573672", "tipo": "x", "texto": "Data de Conferência: 03/02/2025 Data aceite: 07/03/2025"}
    for data, tem in (("3/6/2025", True), ("1/28/2025", False), ("06/03/2025", True), ("01/02/2025", False)):
        of = {"titulo": "Ordem _de_Fornecimento (94574483)", "tipo": "x", "texto": f"Materiais nº 02 Data da Emissão {data} Contrato"}
        assert ("conferencia_antes_da_ordem" in {a["tipo"] for a in analisar([of, rec])["achados"]}) is tem, data


def test_servico_continuo_faturado_em_janeiro_sem_rodape_e_conferir_nao_acusar():
    """SEGOV × PRIME (420001/000112/2025): consumo de dezembro, NF em janeiro, NL de 31/12 no encerramento."""
    nl = {"titulo": "Nota de Liquidação - NL 2024NL02875 (91008772)", "tipo": "liquidacao",
          "texto": "2024NL02875\n31/12/24\nProcesso SEI-420001/000112/2025"}
    nf = {"titulo": "Nota Fiscal - NF ADM (90913028)", "tipo": "outros", "texto": "Data de Emissão\n08/01/2025 10:00"}
    r = analisar([nl, nf], numero_processo="SEI-420001/000112/2025")
    assert r["grau"] == "amarelo"
    assert {a["tipo"] for a in r["achados"]} == {"liquidacao_antes_da_nf", "ato_anterior_ao_processo"}
    assert all(a["grau"] == "amarelo" for a in r["achados"])


def test_servico_continuo_faturado_em_janeiro_e_regular():
    """Consumo de dezembro, nota e lançamento em janeiro: a competência é do exercício certo."""
    nl = {"titulo": "Nota de Liquidação - NL 2024NL02875 (91008772)", "tipo": "liquidacao",
          "texto": "2024NL02875\n31/12/24\nProcesso SEI-420001/000112/2025\nEmitido/contabilizado por X em 09/01/25 às 09:00."}
    nf = {"titulo": "Nota Fiscal - NF ADM (90913028)", "tipo": "outros", "texto": "Data de Emissão\n08/01/2025 10:00"}
    assert analisar([nl, nf], numero_processo="SEI-420001/000112/2025")["grau"] == "verde"


def test_varias_nls_mensais_nao_viram_inversao():
    """030002/000307/2025: a NF do 1º mês sem data lida; a 1ª NL não pode ser comparada à NF do 2º mês."""
    docs = [{"titulo": "Nota de Liquidação - NL (92640758)", "tipo": "liquidacao", "texto": "2025NL00100\n04/02/25"},
            {"titulo": "Nota de Liquidação - NL (94631865)", "tipo": "liquidacao", "texto": "2025NL00300\n20/03/25"},
            {"titulo": "Nota Fiscal - NF e Acompanhamentos (94574396)", "tipo": "outros",
             "texto": "Data de Emissão\n06/03/2025"}]
    assert analisar(docs)["grau"] == "verde"


def test_conferencia_antes_da_ordem_e_amarelo():
    of2 = {"titulo": "Ordem _de_Fornecimento Cont nº 02-2025 - OF nº 02 (94574483)", "tipo": "tr",
           "texto": "Ordem de Fornecimento de Materiais nº 02 | Data da Emissão | 2025-03-06 00:00:00 | Contrato"}
    rec = {"titulo": "Relatório de Fiscalização 94573672", "tipo": "tramitacao",
           "texto": "Data de Conferência: 03/02/2025\tData aceite: 07/03/2025"}
    r = analisar([of2, rec])
    assert [a["tipo"] for a in r["achados"]] == ["conferencia_antes_da_ordem"] and r["grau"] == "amarelo"


def test_ano_impossivel_do_ocr_nao_vira_cronologia():
    nl = {"titulo": "Nota de Liquidação - NL 13148 (84377547)", "tipo": "liquidacao", "texto": "2024NL13148\n01/10/24"}
    of = {"titulo": "Ordem de Fornecimento (1)", "tipo": "ordem_inicio", "texto": "Data Qua, 27/08/7024 10:00"}
    assert analisar([nl, of])["grau"] == "verde"


def test_sem_datas_e_nao_aplicavel():
    assert analisar([{"titulo": "Despacho", "tipo": "despacho", "texto": "encaminho"}])["grau"] == "nao_aplicavel"


def test_carimbo_do_sei_nao_e_o_empenho_citando_o_processo():
    """270006/000268/2024: empenho de 2023 juntado em 2024; o número só aparece no carimbo de página."""
    ne = {"titulo": "Nota de Empenho Original - NE 2023NE02060 (67982413)", "tipo": "x",
          "texto": "Página 1/2\n(67982413)         SEI SEI-270006/000268/2024 / pg.\n2023NE02060\n09/10/23\nValor"}
    assert analisar([ne], numero_processo="SEI-270006/000268/2024")["achados"] == []
    ne["texto"] += "\nProcesso\nSEI-270006/000268/2024\n"
    assert [a["tipo"] for a in analisar([ne], numero_processo="SEI-270006/000268/2024")["achados"]] == ["ato_anterior_ao_processo"]


def _compra(texto_nf):
    return [{"titulo": "Nota de Liquidação - NL 4724 (1)", "tipo": "x", "texto": "2026NL04724\n16/03/26\n"},
            {"titulo": "Nota Fiscal - NF 17817 (2)", "tipo": "x", "texto": texto_nf}]


def test_data_da_nota_mal_lida_pela_ocr_nao_acusa():
    chave = "\n3326 0304 3582 6531 0001 5500 1000 0000 9411 0000 1234\n"
    for nf, tem in (("EMISSÃO: 10/08/2099 VALOR", False), ("EMISSÃO: 28/05/2026" + chave, False),
                    ("EMISSÃO: 28/03/2026" + chave, True), ("EMISSÃO: 28/05/2026 VALOR", True)):
        r = analisar(_compra(nf))
        assert ("liquidacao_antes_da_nf" in {a["tipo"] for a in r["achados"]}) is tem, nf
        assert ("Sem data legível" in r["ressalva"]) is not tem


def test_uma_ordem_com_data_entre_muitas_nao_e_a_primeira():
    """150016/040531/2026: oitenta ordens mensais, uma com data; a liquidação de março não é anterior à «primeira»."""
    muda = {"titulo": "Ordem de Serviço de Manutenção - Lote 01 - Jan", "tipo": "x", "texto": "sem data"}
    r = analisar([_nl("\nEmitido/contabilizado por F em 31/12/24"), OF_08_01, muda])
    assert r["achados"] == [] and "1 ordem(ns)" in r["ressalva"]
