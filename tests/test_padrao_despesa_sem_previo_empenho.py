# -*- coding: utf-8 -*-
"""despesa_sem_previo_empenho — Cobrape (SEI-070002/004385/2024) × pareceres que citam a norma."""
from compliance_agent.padroes import despesa_sem_previo_empenho as D
from compliance_agent.padroes.despesa_sem_previo_empenho import achado_do_periodo, confissoes, fim_do_periodo, ne_posterior, periodo_ja_encerrado


def test_positivo_confissao_cobrape():
    t = ("JUSTIFICATIVA DE DESPESAS SEM PREVIO EMPENHO\nO pagamento da 33ª medição à COMPANHIA BRASILEIRA DE PROJETOS "
         "E EMPREENDIMENTOS, está sendo efetuado sem seu prévio empenho devido à natureza crítica")
    assert confissoes(t)
    assert confissoes("referente ao período de 01/01/2026 até 16/01/2026, pois no período não existia o prévio empenho")


def test_negativo_texto_normativo():
    assert confissoes("Quanto à reserva orçamentária é vedada a realização de despesa sem prévio empenho ou acima do "
                      "limite dos créditos orçamentários concedidos, nos termos dos arts. 59 e 60") == []
    assert confissoes("o Art. 60 veda qualquer realização de despesas sem prévio empenho, qual já atendido") == []


def test_positivo_ne_original_posterior_a_nf():
    nes = {"2026NE08145": {"data": "2026-05-14", "reforco": False, "reforco_de": None, "doc": 46, "titulo": "NE"}}
    nfs = [{"data": "2026-05-04", "doc": 54, "titulo": "NF", "trecho": ""}]
    assert ne_posterior(nes, nfs)["ne"]["numero"] == "2026NE08145"


def test_negativo_ne_original_anterior_e_reforco_sozinho():
    nes = {"2026NE03993": {"data": "2026-03-30", "reforco": False, "reforco_de": None, "doc": 45, "titulo": "NE"},
           "2026NE08145": {"data": "2026-05-14", "reforco": False, "reforco_de": None, "doc": 46, "titulo": "NE"}}
    nfs = [{"data": "2026-05-04", "doc": 54, "titulo": "NF", "trecho": ""}]
    assert ne_posterior(nes, nfs) is None
    so_reforco = {"2025NE14975": {"data": "2025-07-21", "reforco": True, "reforco_de": None, "doc": 24, "titulo": "NE"}}
    assert ne_posterior(so_reforco, [{"data": "2025-06-10", "doc": 18, "titulo": "NF", "trecho": ""}]) is None


def _ne(obs, emissao="10/02/26", numero="2026NE00051", natureza="339039"):
    return (f"Nota de Empenho Identificação Unidade Gestora Documento Emissão 324200 - FUNDACAO\n{numero}\n{emissao} Credor 1 - X Valor 43.042,43 (Quarenta) "
            f"Classificação Natureza {natureza} - Outros Município Rio de Janeiro Observação {obs} Produtos Produto Descrição x Tipificação A despesa é "
            "pré-existente? Não Emitido/contabilizado por Y em 10/02/26")


def test_positivo_ne_declara_periodo_encerrado():
    p = periodo_ja_encerrado(_ne("Abastecimento de água, COMPETÊNCIA JANEIRO DE 2026."))
    assert (p["numero"], p["fim"].isoformat(), p["valor"]) == ("2026NE00051", "2026-01-31", "43.042,43")
    for obs, fim in (("Competência Agosto e Setembro de 2026", "2026-09-30"), ("MESES DE MAIO À AGOSTO DE 2026", "2026-08-31"), ("competência Jul/2024", "2024-07-31"),
                     ("no período de 01/01 a 31/03/2026", "2026-03-31"), ("referência 04/2026", "2026-04-30"), ("Competência 12 a 31 de Maio de 2024", "2024-05-31"),
                     ("referente ao mês de março", "2026-03-31"), ("COMPETÊNCIA: 1 A 15 DE DEZEMBRO DE 2024", "2024-12-15"), ("PERÍODO: 01 A 15/12/2024", "2024-12-15"), ("REFEIÇÕES - OUTUBRO/2025 ( 01 A 09/10/2025 )", "2025-10-09"),
                     ("Vigência 01/01/2026 a 31/12/2026, competência março/2026", "2026-03-31")):
        assert fim_do_periodo(obs, 2026)[0].isoformat() == fim, obs
    nes = {"2026NE00051": {"data": "2026-02-10", "reforco": False, "doc": 40, "titulo": "NE", "periodo": p}}
    a = achado_do_periodo("SEI-310003/000068/2026", nes, "autos")
    assert a["grau"] == "medio" and "10 dias antes" in a["prova"] and "doc 40" in a["prova"]
    nes["2026NE00010"] = {"data": "2026-01-20", "reforco": False, "doc": 5, "titulo": "NE", "periodo": None}
    assert achado_do_periodo("SEI-310003/000068/2026", nes, "autos")["grau"] == "fraco"


def test_negativo_periodo_corrente_decreto_repasse_e_tac():
    for obs in ("Competência fevereiro de 2026", "MESES DE JANEIRO A DEZEMBRO DE 2026", "Obra no Estado do Rio de Janeiro, DECRETO Nº 49.509 DE 14 DE JANEIRO DE 2026",
                "Conforme Resolução de 16 de janeiro de 2026", "CTT 187/2023 VIG 15/01/25 A 14/01/26", "CTT Nº 213/2022 DE 29/01/2025 A 28/01/2026", "Competência dezembro de 2025", "Termo de Ajuste de Contas, competência janeiro de 2026", ""):
        assert periodo_ja_encerrado(_ne(obs)) is None, obs
    assert periodo_ja_encerrado(_ne("Competência janeiro de 2026", natureza="334041")) is None
    assert periodo_ja_encerrado(_ne("Competência janeiro de 2026", emissao="10/22/26")) is None
    assert achado_do_periodo("x", {"2026NE1": {"data": "2026-02-10", "reforco": True, "doc": 1, "titulo": "NE", "periodo": None}}, "autos") is None


def test_processo_que_nao_mudou_nao_e_relido(tmp_path, monkeypatch):
    """1º/01/2027: 55 min por rodada relendo 2 milhões de textos iguais."""
    from pathlib import Path

    from compliance_agent.padroes import despesa_sem_previo_empenho as D
    monkeypatch.setattr(D.C, "ARQUIVO", tmp_path / "arq")
    monkeypatch.setattr(D.C, "CACHE", tmp_path / "cache")
    pasta = tmp_path / "arq" / "T" / "texto"
    pasta.mkdir(parents=True)
    (pasta / "1.txt").write_text("despesa sem prévio empenho", encoding="utf-8")
    (pasta / "2.txt").write_text("nada aqui", encoding="utf-8")
    lidos, ler = [], Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: lidos.append(p.name) or ler(p))
    vistos = {}

    def roda():
        lidos.clear()
        return [a.name for a, _ in D.com_a_frase("T", vistos)], sorted(lidos)
    assert roda() == (["1.txt"], ["1.txt", "2.txt"])
    assert roda() == (["1.txt"], ["1.txt"])                                  # só o que tem a frase, para achar o trecho
    (pasta / "2.txt").write_text("executada sem prévio empenho", encoding="utf-8")
    assert roda() == (["1.txt", "2.txt"], ["1.txt", "2.txt"])                # mudou: relê
    assert D.com_a_frase("SEM_PASTA", vistos) == []


def test_arquivo_ilegivel_nao_vira_sem_a_frase(tmp_path, monkeypatch):
    from pathlib import Path

    from compliance_agent.padroes import despesa_sem_previo_empenho as D
    monkeypatch.setattr(D.C, "ARQUIVO", tmp_path / "arq")
    monkeypatch.setattr(D.C, "CACHE", tmp_path / "cache")
    (tmp_path / "cache" / "integra_T").mkdir(parents=True)
    (tmp_path / "cache" / "integra_T" / "1.txt").write_text("sem prévio empenho", encoding="utf-8")
    vistos = {}
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", lambda p: (_ for _ in ()).throw(OSError("disco")))
        assert D.com_a_frase("T", vistos) == [] and not vistos
    assert len(D.com_a_frase("T", vistos)) == 1


# ── perícia de 01/01/2027: anulação, nota cancelada e viagem ──────────────────────────────────────────────────────────────────
def _docs(monkeypatch, *pares):
    monkeypatch.setattr(D.C, "ler", lambda d, teto=None: d["t"])
    return [{"i": i, "titulo": tit, "t": t} for i, (tit, t) in enumerate(pares, 1)]


def _nota(num, dia, natureza="339039 - Outros Serviços", valor="1.000,00 (mil reais)", obs="Despesa com diária"):
    return (f"Nota de Empenho Encerrado até Outubro Identificação Documento Emissão 404500 - UENF {num} {dia} Credor 1 - X Valor {valor} "
            f"Classificação Nota de Reserva 2026NR00070 Natureza {natureza} Observação {obs} Emitido/contabilizado por Y")


NF_15_11 = "Número da Nota 2026/134386 Data e Hora de Emissão: 15/11/2026"


def test_negativo_ne_de_anulacao_nao_e_original(monkeypatch):
    """260002/000960/2026: «Nota de Empenho de Anulação - NE 2026NE01168» de 01/12/2026 passou por NE original. 080002/031970/2026: só o teor diz."""
    for titulo, valor in (("Nota de Empenho de Anulação - NE 2026NE01168 (147783106)", "94.815,00 (Noventa e quatro mil reais)"),
                          ("Nota de empenho (144998443)", "94.815,00 (Noventa e quatro mil reais) Anulação 2026NE00409")):
        docs = _docs(monkeypatch, ("Nota Fiscal - NF (146821012)", NF_15_11), (titulo, _nota("2026NE01168", "01/12/26", valor=valor)))
        assert D.nes_dos_autos(docs) == {}, titulo
    docs = _docs(monkeypatch, ("Nota Fiscal - NF (1)", NF_15_11), ("Nota de Empenho Original - NE (2)", _nota("2026NE01168", "01/12/26")))
    assert D.ne_posterior(D.nes_dos_autos(docs), D.nfs_dos_autos(docs))["ne"]["numero"] == "2026NE01168"


def test_negativo_nota_fiscal_cancelada_nao_e_marco(monkeypatch):
    """070002/005231/2026, doc 29."""
    for titulo in ("Nota Fiscal - NF Cancelada - 24ª Medição (127408206)", "Nota Fiscal - NF SEM EFEITO (1)", "Nota Fiscal - NF 6656 - SUBSTITUIDA PELA 6662 (1)",
                   "Nota Fiscal - NF 7210 CANCELADA (1)", "Nota Fiscal - NF Cancelamento (1)"):
        assert D.nfs_dos_autos(_docs(monkeypatch, (titulo, NF_15_11))) == [], titulo
    assert D.nfs_dos_autos(_docs(monkeypatch, ("Anexo NF 9 SUBSTITUI A NF 8 (1)", NF_15_11)))[0]["data"] == "2026-11-15"


FORM = ("FORMULÁRIO DE SOLICITAÇÃO DE DIÁRIA DADOS DO EVENTO PERÍODO DE AFASTAMENTO DE 02/11/2026 HORA 22:00 A 16/11/2026 RETORNO "
        "MEIO DE TRANSPORTE aéreo assinado eletronicamente por Z, em 23/12/2026")


def test_viagem_lida_nos_modelos_dos_autos():
    le = lambda t: tuple(d.isoformat() for d in D.viagem(t)) if D.viagem(t) else None
    assert le(FORM) == ("2026-11-02", "2026-11-16")
    assert le("SOLICITAÇÃO DE DIÁRIAS IDA Data e horário de embarque DATA: 29/10/2026 HORÁRIO: 06 VOLTA Data e horário de desembarque DATA: 02/11/2026 HORÁRIO 8") == (
        "2026-10-29", "2026-11-02")
    # 050001/001583/2026: «meio de transporte» está na própria frase do embarque e não fecha o campo
    assert le("DIÁRIAS IDA Data e horário de embarque no meio de transporte que conduzirá o Servidor ao município de destino DATA: 29/10/2026 HORÁRIO: 06 HORAS VOLTA Data e "
              "horário de desembarque no meio de transporte que conduzirá o Servidor ao município de origem DATA: 02/11/2026 HORÁRIO: 8") == ("2026-10-29", "2026-11-02")
    trecho = "HORÁRIO: 10H SETUR X LOCAL DO EVENTO X ALMOÇO X LOCAL DO EVENTO X HOTEL DESLOCAMENTO NO LOCAL - "                # 050001/001808/2026: a volta é o último dia
    assert le(f"DIÁRIAS IDA DATA: 11/12/2026 {trecho} 12/12/2026 {trecho} 13/12/2026 {trecho} 14/12/2026 {trecho} 15/12/2026 {trecho} 16/12/2026 {trecho} Rio de Janeiro, 10 dezembro") == (
        "2026-12-11", "2026-12-16")
    assert le("Relatório de Viagem PERÍODO DA VIAGEM 05/11/26 A 06/11/26 MEIO DE TRANSPORTE") == ("2026-11-05", "2026-11-06")
    assert le("Relatório de Viagem PERÍODO DA VIAGEM 27 A 28/04/2026 MEIO DE TRANSPORTE") == ("2026-04-28", "2026-04-28")
    assert le("Relatório de Viagem PERÍODO DA VIAGEM 25-11 À 27-11 MEIO DE TRANSPORTE assinado em 02/12/2026") is None, "sem ano não se adivinha"
    assert le("Contrato com vigência PERÍODO DA VIAGEM 05/11/26 a 06/11/27 MEIO diária") is None, "mais de 62 dias não é viagem"


def test_positivo_diaria_empenhada_depois_da_viagem(monkeypatch):
    """050001/001570/2026: NE de 17/11/2026, viagem de 02 a 16/11/2026. A prova não traz nome do servidor."""
    obs = "concessão de diária sem suporte orçamentário"
    docs = _docs(monkeypatch, ("Formulário FULANO DE TAL (1)", FORM), ("Nota de Empenho Original - NE FULANO DE TAL (2)", _nota("2026NE01302", "17-11-2026", "339014 - Diárias - Civil", obs=obs)))
    a = D.achado_da_viagem("SEI-050001/001570/2026", D.nes_dos_autos(docs), docs, "autos")
    assert (a["sinal"], a["grau"]) == ("diaria_empenhada_depois_da_viagem", "medio") and "16/11/2026" in a["prova"] and "17/11/2026" in a["prova"] and "FULANO" not in a["prova"]
    assert "Inocentes não excluídas:" in a["porque"]


def test_negativo_diaria_empenhada_a_tempo_ou_coberta(monkeypatch):
    diaria = "339014 - Diárias - Civil"
    a_tempo = _nota("2026NE01302", "16-11-2026", diaria)
    tarde = _nota("2026NE01400", "20-11-2026", diaria)
    for nes in ([("Nota de Empenho Original - NE (2)", a_tempo)],
                [("Nota de Empenho Original - NE (2)", tarde), ("Nota de Empenho Original - NE (3)", a_tempo)],       # a estimativa do ano cobre
                [("Nota de Empenho de Reforço - NE (2)", tarde)],
                [("Nota de Empenho Original - NE (2)", _nota("2026NE01400", "20-11-2026"))]):                           # passagem, não diária
        docs = _docs(monkeypatch, ("Formulário (1)", FORM), *nes)
        assert D.achado_da_viagem("P", D.nes_dos_autos(docs), docs, "autos") is None, nes


def test_original_com_os_reforcos_no_mesmo_pdf_continua_original(monkeypatch):
    """420001/001817/2025, doc 13: a NE 2025NE00354 e, na página seguinte, o reforço dela («Reforço 2025NE00354»). 1.702 originais do acervo sumiam assim."""
    original = _nota("2025NE00354", "11/02/25", obs="Operação Lei Seca, para o Mês de janeiro de 2025")
    reforco = _nota("2025NE01122", "16/04/25", valor="1,00 (um real) Reforço 2025NE00354")
    nes = D.nes_dos_autos(_docs(monkeypatch, ("Nota de Empenho Original - NE - OLS (1)", original + " " + reforco)))
    assert not nes["2025NE00354"]["reforco"] and nes["2025NE00354"]["periodo"]["fim"].isoformat() == "2025-01-31"
    nes = D.nes_dos_autos(_docs(monkeypatch, ("Nota de Empenho (1)", reforco)))
    assert nes["2025NE01122"]["reforco"] and nes["2025NE01122"]["reforco_de"] == "2025NE00354"


def test_positivo_parte_do_periodo_ja_encerrada():
    """420001/002097/2026: NE de 19/02 para janeiro e fevereiro; janeiro já tinha acabado."""
    p = periodo_ja_encerrado(_nota("2026NE00501", "19/02/26", obs="impressão corporativa, COMP. JANEIRO E FEVEREIRO/2026. AUTORIZO"))
    assert p and p["parcial"] and p["fim"].isoformat() == "2026-01-31"
    nes = lambda p: {p["numero"]: {"doc": 1, "titulo": "NE", "reforco": False, "data": p["emissao"].isoformat(), "periodo": p}}
    a = achado_do_periodo("P", nes(p), "autos")
    assert a["grau"] == "medio" and "parte do período" in a["prova"] and "encerrado em 31/01/2026" not in a["prova"]
    for obs in ("limpeza, competência fevereiro de 2026", "limpeza, período de 25/01 a 10/03/2026", "contrato, vigência até dezembro/2026", "limpeza, meses de março e abril/2026",
                "limpeza, período de janeiro a dezembro de 2026"):
        assert periodo_ja_encerrado(_nota("2026NE00501", "19/02/26", obs=obs)) is None, obs


def test_data_impossivel_do_ocr_na_ne_de_diaria_cala(monkeypatch):
    docs = _docs(monkeypatch, ("Formulário (1)", FORM), ("Nota de Empenho Original - NE (2)", _nota("2026NE01302", "17-21-2026", "339014 - Diárias - Civil")))
    assert D.achado_da_viagem("P", D.nes_dos_autos(docs), docs, "autos") is None


def test_varredura_le_o_formulario_que_o_indice_nao_guarda(monkeypatch, tmp_path):
    """O índice da família só traz nota, empenho, medição e aditivo: o formulário de 050001/001570/2026 ficava de fora."""
    docs = _docs(monkeypatch, ("Formulário (1)", FORM), ("Nota de Empenho Original - NE (2)", _nota("2026NE01302", "17-11-2026", "339014 - Diárias - Civil")))
    monkeypatch.setattr(D.C, "indice", lambda limite=None: {"processos": {"050001_001570_2026": {"fonte": "autos", "docs": docs[1:]}}})
    monkeypatch.setattr(D.C, "documentos", lambda tag: (docs, "autos"))
    monkeypatch.setattr(D, "com_a_frase", lambda tag, vistos: [])
    monkeypatch.setattr(D, "VISTOS", tmp_path / "v.json")
    monkeypatch.setattr(D.C, "resultado", lambda id_, n, cob, achados, funil=None: achados)
    assert [a["sinal"] for a in D.varrer()] == ["diaria_empenhada_depois_da_viagem"]


def test_parte_encerrada_ha_menos_de_dez_dias_nao_acende():
    """070002/006215/2024: NE de 01/02 para janeiro e fevereiro, um dia depois de janeiro acabar. É a abertura do orçamento, não despesa atrasada."""
    assert periodo_ja_encerrado(_nota("2024NE00280", "01/02/24", obs="obras, COMPETÊNCIA: JANEIRO E FEVEREIRO DE 2024")) is None
    assert periodo_ja_encerrado(_nota("2024NE00280", "10/02/24", obs="obras, COMPETÊNCIA: JANEIRO E FEVEREIRO DE 2024"))["parcial"]


def test_ne_refeita_no_dia_da_anulacao_e_fraco(monkeypatch):
    """080002/023033/2026: «Anulação - NE 12692 anulação da 07082» e a original 12693 no mesmo dia. O empenho anterior existia e foi trocado."""
    nf, orig = ("Nota Fiscal - NF (1)", NF_15_11), ("Nota de Empenho Original - NE 12693 (3)", _nota("2026NE12693", "04/12/26"))
    anula = ("Nota de Empenho de Anulação - NE 12692 anulação da 07082 (2)", _nota("2026NE12692", "04/12/26"))
    for docs, refeita in ((_docs(monkeypatch, nf, anula, orig), True), (_docs(monkeypatch, nf, orig), False),
                          (_docs(monkeypatch, nf, (anula[0], _nota("2026NE12699", "20/12/26")), orig), False)):       # a sobra anulada depois não inocenta
        r = D.ne_posterior(D.nes_dos_autos(docs), D.nfs_dos_autos(docs), D.dias_de_anulacao(docs))
        assert r["ne"]["numero"] == "2026NE12693" and r["refeita"] is refeita


def test_titulo_da_ne_de_diaria_traz_nome_de_servidor_e_fica_fora_da_prova(monkeypatch):
    docs = _docs(monkeypatch, ("Nota de Empenho Original - NE - FULANO DE TAL (2)", _nota("2026NE01302", "17-11-2026", "339014 - Diárias - Civil", obs="diária, período de 02/11/2026 a 06/11/2026")))
    a = achado_do_periodo("P", D.nes_dos_autos(docs), "autos")
    assert a and "FULANO" not in a["prova"] and "2026NE01302" in a["prova"]


def test_exercicio_anterior_desce_a_fraco_e_indenizacao_nao(monkeypatch, tmp_path):
    """Dos 535 achados de NE posterior à nota fiscal, 227 eram do elemento 92 ou 93 (01/01/2027). O 92 tem rito próprio; o 93 é serviço sem contrato."""
    for natureza, grau, trecho in (("339092 - Despesas de Exercícios Anteriores", "fraco", "art. 37"), ("339093 - Indenizações", "medio", "elemento 93"),
                                   ("339039 - Serviços de Terceiros", "medio", "Explicação inocente a afastar")):
        docs = _docs(monkeypatch, ("Nota Fiscal - NF (1)", NF_15_11), ("Nota de Empenho Original (3)", _nota("2026NE12693", "04/12/26", natureza, obs="pagamento")))
        monkeypatch.setattr(D.C, "indice", lambda limite=None, docs=docs: {"processos": {"080002_000001_2026": {"docs": docs, "fonte": "autos"}}})
        monkeypatch.setattr(D, "com_a_frase", lambda *a: [])
        monkeypatch.setattr(D, "VISTOS", tmp_path / "vistos.json")
        a, = (x for x in D.varrer()["achados"] if x["sinal"] == "ne_posterior_a_nf")
        assert a["grau"] == grau and trecho in a["porque"]


# ── (e) empenho emitido depois do serviço que a nota de liquidação paga (02/01/2027) ──
def _nl(ne="2025NE08424", obs="energia das escolas, competência Março/2025.", docs=("Duplicata/Fatura 1063 SEI-030001/018588/25 03/2025 09/04/2025 2.627.213,86",),
        natureza="339039 - Outros Serviços de Terceiros", alteracao="", emissao="02/06/25", num="2025NL09284"):
    return (f"Nota de Liquidação Unidade Gestora Documento Emissão 180100 - SECRETARIA DE ESTADO (CNPJ: 42.498.659/0001-60) {num} {emissao} Valor Bruto Valor Líquido 2.627.213,86 2.581.423,56 "
            f"Tipo de Alteração {alteracao} Documento Alterado Nota de Empenho {ne} Credor 60444437000146 - Empresa de Energia Natureza {natureza} Itens "
            f"Documentos Comprobatórios Tipo Número Processo Competência Data Valor {' '.join(docs)} Total Documentos Comprobatórios 2.627.213,86 Observação {obs} Emitido/contabilizado por X em 02/06/25")


def _siafe(data="2025-05-06", tipo="", do_credor=()):
    return {("2025NE08424", "180100"): {"data": data, "tipo": tipo, "do_credor": [data, *do_credor]}}


def _julga(texto, siafe=None, nes=None, pago=False):
    return D.achado_da_liquidacao("030001/018588/2025", [{**x, "doc": 44} for x in [D.liquidacao(texto)] if x], nes or {}, _siafe() if siafe is None else siafe, "autos", pago_antes=lambda n: pago)


def test_positivo_servico_de_marco_empenhado_em_maio():
    """SEI-030001/018588/2025, NL 2025NL09284 (101488742): energia de março, fatura de 09/04, empenho de 06/05/2025, nenhum outro do credor na unidade."""
    l = D.liquidacao(_nl())
    assert (l["nl"], l["ug"], l["ne"], l["fim"].isoformat()) == ("2025NL09284", "180100", "2025NE08424", "2025-03-31")
    a = _julga(_nl())
    assert a["grau"] == "medio" and a["sinal"] == "empenho_depois_do_servico_liquidado" and "36 dias" in a["prova"] and "doc 44" in a["prova"]


def test_periodo_sai_do_quadro_de_documentos_quando_a_observacao_nao_diz():
    assert D.liquidacao(_nl(obs="energia das escolas"))["fim"].isoformat() == "2025-03-31"
    mesma = _nl(obs="manutenção", docs=("Nota Fiscal 1883 06/2025 18/06/2025 480.954,84",), emissao="22/07/25")
    assert D.liquidacao(mesma)["fim"].isoformat() == "2025-06-18", "competência do mês da nota: vale a data dela"
    duas = _nl(obs="manutenção", docs=("Nota Fiscal 1 03/2025 09/04/2025 1,00", "Nota Fiscal 2 05/2025 09/06/2025 1,00"), emissao="22/07/25")
    assert D.liquidacao(duas)["fim"].isoformat() == "2025-05-31", "a mais recente"


def test_negativo_empenho_antes_ou_ate_nove_dias_depois():
    assert _julga(_nl(), _siafe("2025-01-20")) is None
    assert _julga(_nl(), _siafe("2025-04-09")) is None


def test_negativo_reforco_anulacao_tac_exercicio_anterior_e_folha():
    assert _julga(_nl(), _siafe(tipo="Reforço")) is None
    for t in (_nl(alteracao="Anulação"), _nl(obs="Termo de Ajuste de Contas, competência março/2025"), _nl(obs="competência dezembro/2024", docs=()),
              _nl(natureza="339092 - Despesas de Exercícios Anteriores"), _nl(natureza="319011 - Vencimentos"), _nl(obs="sem mês", docs=())):
        assert _julga(t) is None, t


def test_outro_empenho_anterior_do_credor_ou_janeiro_baixa_a_fraco():
    a = _julga(_nl(), _siafe(do_credor=("2025-01-20",)))
    assert a["grau"] == "fraco" and "outro empenho" in a["porque"]
    assert _julga(_nl(), _siafe(do_credor=("2025-04-15",)))["grau"] == "medio", "o outro também é posterior ao serviço"
    jan = _nl(obs="competência janeiro/2025", docs=())
    assert _julga(jan, _siafe("2025-02-20"))["grau"] == "fraco", "abertura do orçamento"
    assert _julga(jan, _siafe("2025-05-06"))["grau"] == "medio"


def test_sem_a_base_vale_a_nota_de_empenho_dos_autos():
    ne = {"data": "2025-05-06", "reforco": False, "doc": 11, "titulo": "NE", "periodo": None}
    a = _julga(_nl(), {}, {"2025NE08424": ne})
    assert a["grau"] == "medio" and "nenhuma OB" in a["porque"]
    assert _julga(_nl(), {}, {"2025NE08424": ne}, pago=True)["grau"] == "fraco", "credor já pago no exercício: havia empenho"
    a = _julga(_nl(), {}, {"2025NE08424": ne}, pago=None)
    assert a["grau"] == "fraco" and "não há como conferir" in a["porque"]
    assert _julga(_nl(), pago=True)["grau"] == "medio", "com a base, quem diz é o empenho"
    assert _julga(_nl(), {}, {"2025NE08424": ne, "2025NE00100": {**ne, "data": "2025-01-20"}})["grau"] == "fraco"
    assert _julga(_nl(), {}, {"2025NE08424": {**ne, "reforco": True}}) is None
    assert _julga(_nl(), {}, {}) is None, "empenho sem data: INDISPONÍVEL"


def _varre(monkeypatch, tmp_path, *pares, siafe=None):
    docs = _docs(monkeypatch, *pares)
    monkeypatch.setattr(D.C, "indice", lambda limite=None: {"processos": {"030001_018588_2025": {"docs": docs, "fonte": "autos"}}})
    monkeypatch.setattr(D, "com_a_frase", lambda *a: [])
    monkeypatch.setattr(D, "VISTOS", tmp_path / "vistos.json")
    monkeypatch.setattr(D, "empenhos_do_siafe", lambda: _siafe() if siafe is None else siafe)
    return D.varrer()


def test_varredura_usa_a_liquidacao_so_onde_o_processo_nao_tem_outro_sinal(monkeypatch, tmp_path):
    nl = ("Nota de Liquidação - NL 2025NL09284 (101488742)", _nl())
    r = _varre(monkeypatch, tmp_path, nl)
    assert [a["sinal"] for a in r["achados"]] == ["empenho_depois_do_servico_liquidado"] and r["funil"]["empenho_depois_do_servico_liquidado"] == 1
    ne = ("Nota de Empenho Original (3)", _nota("2025NE08424", "06/05/25", obs="energia, competência março de 2025"))
    assert [a["sinal"] for a in _varre(monkeypatch, tmp_path, nl, ne)["achados"]] == ["ne_posterior_ao_periodo_declarado"]
    nf, ne = ("Nota Fiscal - NF (1)", "Data de Emissão: 09/04/2025"), ("Nota de Empenho Original (3)", _nota("2025NE08424", "06/05/25", obs="energia"))
    assert [a["sinal"] for a in _varre(monkeypatch, tmp_path, nl, nf, ne)["achados"]] == ["ne_posterior_a_nf"]


def test_empenho_anterior_citado_em_qualquer_peca_baixa_a_fraco(monkeypatch):
    """SEI-150001/003311/2026: a NL paga com a NE 00691, de 31/03, mas a ficha do contrato cita a original 2026NE00114, de outro processo."""
    def julga(peca, siafe=None):
        docs = _docs(monkeypatch, ("Ficha do contrato (1)", peca))
        return D.achado_da_liquidacao("x", [{**D.liquidacao(_nl()), "doc": 44}], {}, _siafe() if siafe is None else siafe, "autos", docs)["grau"]
    assert julga("NOTA DE EMPENHO ORIGINAL: | 2025NE00114") == "fraco"
    assert julga("2025NE08001 10/03/25 Credor 60444437000146") == "fraco"
    for t in ("2025NE08001 02/05/25 Credor 60444437000146", "2024NE00114", "2025NE09999", "insuficiência de saldo no empenho 2025NE008424", "2025NE08424"):
        assert julga(t) == "medio", t
    outro = {**_siafe(), ("2025NE08001", "180100"): {"data": "2025-02-10", "tipo": "", "do_credor": []}}
    assert julga("2025NE08001", outro) == "medio", "a base diz que é de outro credor: do_credor já teria o dele"


def test_reforco_anterior_ao_servico_prova_que_havia_empenho():
    """SEI-330001/000497/2026: reforço de 26/05 para serviço de agosto."""
    ne = {"data": "2025-05-06", "reforco": False, "doc": 11, "titulo": "NE", "periodo": None}
    assert _julga(_nl(), {}, {"2025NE08424": ne, "2025NE00200": {**ne, "data": "2025-02-20", "reforco": True}})["grau"] == "fraco"


def test_unidade_que_ainda_nao_empenhava_obra_e_abertura_do_orcamento():
    """UG 530100: a primeira NE original de obra de 2025 é de 07/03; janeiro e fevereiro inteiros foram medidos sem empenho. É uma causa só, não dezenove achados."""
    obra = _nl(obs="medição de 01/02/25 à 28/02/25", natureza="449051 - Obras e Instalações")
    s = _siafe("2025-04-02")
    s[("2025NE00050", "180100")] = {"data": "2025-03-07", "tipo": "", "do_credor": [], "grupo": "4490"}
    s[("2025NE00001", "180100")] = {"data": "2025-01-02", "tipo": "", "do_credor": [], "grupo": "3390"}
    a = _julga(obra, s)
    assert a["grau"] == "fraco" and "abertura" in a["porque"]
    s[("2025NE00002", "180100")] = {"data": "2025-02-03", "tipo": "", "do_credor": [], "grupo": "4490"}
    assert _julga(obra, s)["grau"] == "medio", "a unidade já empenhava obra antes do fim do serviço"


def test_sem_a_base_janeiro_e_fevereiro_empenhados_ate_marco_sao_abertura():
    ne = lambda d: {"2025NE08424": {"data": d, "reforco": False, "doc": 11, "titulo": "NE", "periodo": None}}  # noqa: E731
    fev = _nl(obs="competência fevereiro/2025", docs=())
    assert _julga(fev, {}, ne("2025-03-20"))["grau"] == "fraco"
    assert _julga(fev, {}, ne("2025-04-20"))["grau"] == "medio"


def test_material_vale_a_data_da_nota_e_diferenca_ou_reajuste_nao_conta():
    """SEI-080002/014784/2026: equipamento com «NO MES 04/2026» na observação e nota de 22/05. SEI-030001/008749/2024: diferença de fevereiro cobrada em outubro."""
    mat = _nl(obs="aquisição de material permanente, no mes 03/2025", natureza="449052 - Equipamentos", docs=("Nota Fiscal 245002 04/2025 22/04/2025 38.000,00",))
    assert D.liquidacao(mat)["fim"].isoformat() == "2025-04-22"
    for obs in ("consumo de energia (Diferença do mês de março de 2025)", "referente aos Reajustes das 22ª e 23ª medições, março/2025", "fatura complementar de março/2025"):
        assert D.liquidacao(_nl(obs=obs)) is None, obs


def test_pagamento_anterior_ao_mesmo_credor_na_unidade(monkeypatch, tmp_path):
    """SEI-490002/003235/2024: sem a base do empenho, a OB de 28/05/2024 à mesma empresa prova que havia empenho antes do serviço de julho."""
    import sqlite3
    b = tmp_path / "c.db"
    con = sqlite3.connect(b)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (nl, ug_emitente, credor, valor, data_emissao)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?)", [
        ("2024NL01409", "197100", "30017321000160", 5458999.84, "20/09/2024"), ("2024NL01409", "197100", "42498733000148", 218587.10, "20/09/2024"),
        ("2024NL00617", "197100", "30017321000160", 10.0, "28/05/2024"), ("2023NL09999", "197100", "30017321000160", 10.0, "10/01/2024")])
    con.commit()
    con.close()
    monkeypatch.setattr(D.C, "con_ro", lambda: sqlite3.connect(b))
    n = {"nl": "2024NL01409", "ug": "197100", "fim": D.dt.date(2024, 7, 16)}
    assert D.pago_no_exercicio_antes(n) is True
    assert D.pago_no_exercicio_antes({**n, "fim": D.dt.date(2024, 5, 1)}) is False, "restos a pagar de 2023 não contam"
    assert D.pago_no_exercicio_antes({**n, "nl": "2024NL07777"}) is None, "sem OB da NL: INDISPONÍVEL"


TESE = ("É ponto pacífico que toda e qualquer despesa só poderá ser efetuada mediante o prévio\nempenho. 2 - Todavia, no caso em que a despesa foi regularmente "
        "contratada, a falha da administração\nou a ausência de emissão do prévio empenho não afasta o dever de quitar o débito junto ao fornecedor.")


def test_tese_do_despacho_modelo_nao_e_confissao_nem_cala_as_datas(monkeypatch, tmp_path):
    """O mesmo despacho da Saúde está em 33 processos; no SEI-080001/030098/2024 (conta de setembro) a NE é de fevereiro."""
    from compliance_agent.padroes import despesa_sem_previo_empenho as S
    assert S.confissoes(TESE) == []
    monkeypatch.setattr(S.C, "indice", lambda limite=None: {"processos": {"080001_030098_2024": {"fonte": "autos", "docs": []}}})
    monkeypatch.setattr(S, "com_a_frase", lambda tag, vistos: [(tmp_path / "008_despacho.txt", TESE.encode())])
    monkeypatch.setattr(S, "VISTOS", tmp_path / "v.json")
    monkeypatch.setattr(S.C, "resultado", lambda id_, n, cob, achados, funil=None: achados)
    assert [(a["grau"], a["sinal"]) for a in S.varrer()] == [("fraco", "tese_do_pagamento_sem_empenho")]
    monkeypatch.setattr(S, "achado_da_nota_fiscal", lambda *a: {"grau": "medio", "sinal": "ne_posterior_a_nf"})
    assert [a["sinal"] for a in S.varrer()] == ["ne_posterior_a_nf"]


def test_nota_do_distrito_federal_tem_a_data_depois_dos_rotulos(monkeypatch):
    from compliance_agent.padroes import despesa_sem_previo_empenho as S
    t = "Número da Nota Fiscal 349 Data de Geração da NFS-e Data de Competência Código de Autenticidade 14/07/2026 23:51:06 14/07/2026 530010"
    monkeypatch.setattr(S.C, "ler", lambda d, teto=None: t)
    assert S.nfs_dos_autos([{"i": 28, "titulo": "Anexo NF SES RJ Renovação das Licenças 07 2026 (139198042)"}])[0]["data"] == "2026-07-14"


CONTA = ("Detalhamento da Conta Contábil Encerrado até Fevereiro Unidade Gestora 240200 - SEA - PSAM Conta Contábil 622920101 - EMPENHOS  EMITIDOS Mês {} Conta Corrente "
         "02354917000110.240200.2024NE00005. Conta Corrente Saldo Anterior Débito Crédito Saldo Atual 02354917000110.240200.2024NE00005.    3362.24.010. 1.17.512 "
         "00000000000.000000.03.4.4.90.51.03.04.000000.000000.  23002427 {} 0,00 {} 5.000.000,00 TOTAL 5.000.000,00 Impresso em 18/04/24")
RELATORIO = ("MEDIÇÃO 10 Parcial Periodo de 01/04/2024 a 10/04/2024 No período de janeiro foram medidos os serviços de assentamento de tubulação nas frentes: "
             "No período de março foram medidos os serviços de")


def test_positivo_empenho_nascido_depois_do_mes_medido():
    """SEAS × União Norte, SEI-070001/000748/2024: a conta dos empenhos mostra a 2024NE00005 com saldo zero antes de abril; a 10ª medição,
    de 1º a 10 de abril, mede serviço de janeiro a março."""
    from compliance_agent.padroes import despesa_sem_previo_empenho as S
    assert S.empenho_nascido_no_mes(CONTA.format("Abril", "0,00", "5.000.000,00")) == ("2024NE00005", 2024, 4)
    assert S.empenho_nascido_no_mes(CONTA.format("Maio", "5.000.000,00", "0,00")) is None              # já existia
    assert S.meses_medidos_fora_do_periodo(RELATORIO) == (2024, 4, [1, 3])
    assert S.meses_medidos_fora_do_periodo(RELATORIO.replace("janeiro", "abril").replace("março", "abril")) is None


def test_varredura_casa_a_conta_dos_empenhos_com_o_relatorio(monkeypatch, tmp_path):
    from compliance_agent.padroes import despesa_sem_previo_empenho as S
    docs = [{"i": 12, "titulo": "Relatório Med 10P - 1 a 10-04-24 (72421851)"}, {"i": 22, "titulo": "Anexo DETALHAMENTO CONTA CONTABIL (72605149)"}]
    (tmp_path / "022_anexo_detalhamento_conta_contabil_726051.txt").write_text("x")
    monkeypatch.setattr(S, "_pastas_de", lambda tag: (tmp_path, tmp_path / "nao_ha"))
    def rodar(mes):
        monkeypatch.setattr(S, "VISTOS", tmp_path / "v.json")
        monkeypatch.setattr(S, "com_a_frase", lambda tag, vistos: [])
        monkeypatch.setattr(S.C, "indice", lambda limite=None: {"processos": {"070001_000748_2024": {"fonte": "arquivo", "docs": []}}})
        monkeypatch.setattr(S.C, "documentos", lambda tag: (docs, "arquivo"))
        monkeypatch.setattr(S.C, "ler", lambda d, teto=None: {12: RELATORIO, 22: CONTA.format(mes, "0,00", "5.000.000,00")}[d["i"]])
        return S.varrer()["achados"]
    a, = rodar("Abril")
    assert a["sinal"] == "medido_antes_de_haver_empenho" and a["grau"] == "medio" and "2024NE00005" in a["prova"] and "doc 12" in a["prova"]
    assert rodar("Janeiro") == []                          # o empenho nasceu no primeiro mês medido
