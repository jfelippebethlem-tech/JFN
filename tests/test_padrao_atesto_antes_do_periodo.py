"""Padrão atesto_antes_do_periodo — controle positivo (Buzzline/SETUR) e negativos, sem varrer o acervo."""
from datetime import date

from compliance_agent.padroes import atesto_antes_do_periodo as A

ATESTO = ("ATESTADO DE REALIZAÇÃO DOS SERVIÇOS Ref.: NF 77(145642059) Atestamos que os serviços relativos a nota "
          "fiscal nº 77(145642059) foram executados de acordo com as especificações contratuais. "
          "Rio de Janeiro, 04 de novembro de 2026")
NF77 = "montagem de STAND NA FEIRA FESTURIS 2026 . Local: Gramado - Serra Park Gramado; Período 06 a 11 de novembro de 2026"


def test_controle_positivo_periodo_na_nf_citada():
    r = A.avaliar_atesto(ATESTO, {"145642059": NF77})
    assert r and r["fim"] == date(2026, 11, 11) and r["folga"] == 7 and r["antes_do_inicio"]
    g, pagas = A.classificar(r, [{"numero_ob": "2026OB01391", "data_emissao": "09/11/2026", "valor": 1555515.05}])
    assert g == "forte" and pagas


def test_lista_de_dias_e_mes_de_referencia():
    assert A.periodos("PERÍODO: 15, 16, 22, 23 E 28/02 À 09/03 DE 2025.")[0][:2] == (date(2025, 2, 15), date(2025, 3, 9))
    p = A.periodos("Atestamos que o repasse dos meses de Novembro e Dezembro 2025 referentes à prestação")
    assert p and p[0][1] == date(2025, 12, 31)


def test_negativo_vigencia_nao_e_periodo_de_servico():
    assert A.periodos("vigência pelo período de 01/01/2025 a 31/12/2025") == []


def test_negativo_atesto_depois_do_periodo():
    t = ATESTO.replace("04 de novembro de 2026", "12 de novembro de 2026")
    assert A.avaliar_atesto(t, {"145642059": NF77}) is None


def test_negativo_concessionaria():
    assert A.avaliar_atesto("Fatura de energia elétrica Light. " + ATESTO, {"145642059": NF77}) is None


def test_atesto_antecipado_sem_ob_e_medio():
    r = A.avaliar_atesto(ATESTO.replace("04 de novembro", "07 de novembro"), {"145642059": NF77})
    assert A.classificar(r, [])[0] == "medio"


def test_negativo_periodo_contratual_e_vigencia():
    assert A.periodos("Período contratual: 02/06/2025 a 01/06/2026") == []


def test_negativo_cartao_beneficio_credito_no_inicio_do_mes():
    t = "Atestamos os serviços do mês de maio/2026 — fornecimento de vale-refeição. Rio de Janeiro, 06 de maio de 2026"
    assert A.avaliar_atesto(t, {}) is None


def test_nf_emitida_depois_do_atesto_e_erro_de_data_fraco():
    t = ("Atestamos os serviços PERÍODO DE 01 A 28 DE FEVEREIRO DE 2025. Data Emissão: 10/03/2025. "
         "Documento assinado eletronicamente por Fulano, Fiscal, em 10/02/2025")
    r = A.avaliar_atesto(t, {})
    assert r["nf_posterior_ao_atesto"]
    assert A.classificar(r, [{"numero_ob": "X", "data_emissao": "17/02/2025", "valor": 1}])[0] == "fraco"


def test_um_dia_antes_do_fim_do_mes_nao_e_forte():
    t = "Atestamos que os serviços do mês de dezembro/2024 foram executados. Rio de Janeiro, 30 de dezembro de 2024"
    r = A.avaliar_atesto(t, {})
    assert A.classificar(r, [{"numero_ob": "X", "data_emissao": "30/12/2024", "valor": 1}])[0] == "medio"


def test_concessionaria_pelo_nome_do_credor():
    assert A.CREDOR_CONCESSIONARIA.search("OI S.A. - EM RECUPERACAO JUDICIAL")
    assert A.CREDOR_CONCESSIONARIA.search("Cooperativa De Eletr Rural De Resende")
    assert not A.CREDOR_CONCESSIONARIA.search("BUZZLINE SERV, ENTRETENIMENTO")


# ── medição de 24/12/2026: 128 atestos lidos no original (vault refatoracao/atesto-antes-do-periodo-medicao-20261224) ──
def _at(mes, dia, extra=""):
    return (f"ATESTADO DE REALIZAÇÃO DOS SERVIÇOS Atestamos que os serviços do mês de {mes}, conforme nota fiscal abaixo, "
            f"referente ao Contrato nº 027/2021 foram executados. {extra} Rio de Janeiro, {dia}")


def test_ob_de_outra_competencia_nao_faz_forte():
    """SEI-260005/000454 e 000458/2026: em 14 e 15/12 saíram a OB de novembro e, só no primeiro, a de dezembro."""
    nov = {"numero_ob": "2026OB07892", "data_emissao": "14/12/2026", "valor": 1, "competencia": "11/2026"}
    dez = {"numero_ob": "2026OB07915", "data_emissao": "15/12/2026", "valor": 1, "competencia": "12/2026"}
    r = A.avaliar_atesto(_at("DEZEMBRO/2026", "14 de dezembro de 2026"), {})
    g, pagas = A.classificar(r, [nov, dez])
    assert g == "forte" and [o["numero_ob"] for o in pagas] == ["2026OB07915"]
    assert A.classificar(r, [nov]) == ("medio", []) and r["obs_outra_competencia"] == ["2026OB07892"]


def test_atestado_antes_de_o_mes_comecar_com_ob():
    """SEI-350011/004563/2026: dezembro atestado em 18/11 e pago em 26/11."""
    r = A.avaliar_atesto(_at("DEZEMBRO de 2026", "18 de NOVEMBRO de 2026"), {})
    ob = {"numero_ob": "2026OB14415", "data_emissao": "26/11/2026", "valor": 1, "competencia": "12/2026"}
    assert r["antes_do_inicio"] and A.classificar(r, [ob])[0] == "forte"


def test_negativo_mes_digitado_errado():
    """SEI-260005/000440/2026: «julho» assinado em 01/07, nota de 01 a 30/06 e OB de competência junho."""
    t = _at("JULHO/2026", "01 de julho de 2026", "NF 1873 (135503000)")
    assert A.avaliar_atesto(t, {"135503000": "Período: 01/06/2026 a 30/06/2026"}) is None
    r = A.avaliar_atesto(t, {})
    junho = {"numero_ob": "X", "data_emissao": "10/07/2026", "valor": 1, "competencia": "06/2026"}
    assert A.classificar(r, [junho])[0] == "fraco"


def test_negativo_ciclo_ja_fechado_e_primeira_quinzena():
    """SEI-180007/000932/2023 (23/01 a 22/02) e SEI-180007/003588/2023 (primeira quinzena)."""
    assert A.avaliar_atesto(_at("fevereiro/2024 (23/01/2024 a 22/02/2024)", "27 de fevereiro de 2024"), {}) is None
    assert A.avaliar_atesto(_at("novembro/2025 (primeira quinzena)", "18 de novembro de 2025"), {}) is None
    r = A.avaliar_atesto(_at("dezembro/2025 (segunda quinzena)", "18 de dezembro de 2025"), {})
    assert r["fim"] == date(2025, 12, 31)


def test_negativo_valor_fixo_do_mes():
    assert A.avaliar_atesto(_at("novembro/2026", "16 de novembro de 2026", "Pagamento de bolsistas, bolsas da Diretoria"), {}) is None
    assert A.avaliar_atesto(_at("novembro/2026", "16 de novembro de 2026", "aluguel do imóvel"), {}) is None


def test_competencia_escrita_e_antecipacao_declarada():
    t = ("Atesto a despesa. Competência Dezembro/2026, pagamento antecipado pelo encerramento, com posterior glosa. "
         "Rio de Janeiro, 08 de dezembro de 2026")
    r = A.avaliar_atesto(t, {})
    assert r["fim"] == date(2026, 12, 31) and r["declarada"]


def test_formas_de_dizer_o_mes_que_escapavam():
    """SEI-260005/009517/2026, 310002/000202/2024 e 120001/004764/2026, os três reais que o detector calava."""
    fecho = " Rio de Janeiro, 14 de dezembro de 2026"
    for t in ("Atestamos o quarto mês de execução contratual, no Programa PROPAG, referente aos período de dezembro de 2026.",
              "Atesto que o serviço constante na nota fiscal do mês de DEZEMBRO de 2026 foi prestado.",
              "Atestamos a Nota Fiscal nº 976 (148201146), referente a dezembro de 2026, para fins de antecipação do pagamento."):
        r = A.avaliar_atesto(t + fecho, {})
        assert r and r["fim"] == date(2026, 12, 31), t


def test_competencia_do_pagamento_ao_lado_do_mes_do_servico():
    """SEI-150001/012195/2026: serviço de dezembro, pagamento com «competência Janeiro/2027»."""
    r = A.avaliar_atesto(_at("dezembro/2026", "09 de dezembro de 2026", "Despesa na competência Janeiro/2027."), {})
    assert r["fim"] == date(2026, 12, 31)


def test_fora_de_dezembro_a_ob_do_mes_nao_basta():
    r = A.avaliar_atesto(_at("setembro/2026", "18 de setembro de 2026"), {})
    ob = {"numero_ob": "X", "data_emissao": "22/09/2026", "valor": 1, "competencia": "09/2026"}
    assert A.classificar(r, [ob])[0] == "medio"


def test_competencia_solta_da_nota_nao_faz_forte():
    """SEI-100006/001319/2025 (compra) × SEI-040002/004448/2025 (locação mensal que declara estar em execução)."""
    ob = {"numero_ob": "X", "data_emissao": "29/12/2025", "valor": 1, "competencia": "12/2025"}
    fecho = " Rio de Janeiro, 19 de dezembro de 2025"
    r = A.avaliar_atesto("Atestado. Nota Fiscal: 121491588 Competência: Dezembro/2025 Valor: R$ 199.999,00" + fecho, {})
    assert A.classificar(r, [ob])[0] == "medio"
    r = A.avaliar_atesto("Competência: Dezembro/2025. Atestamos que as obrigações referentes à competência relativa ao mês "
                         "de dezembro/2025 vem sendo executados no presente momento." + fecho, {})
    assert A.classificar(r, [ob])[0] == "forte" and r["declarada"]


def test_negativo_compra_com_nota_de_mercadoria():
    """SEI-420001/004411/2024: 282 rádios comprados, nota de «REVENDA DE MERCADORIAS», atesto «serviços do mês de dezembro»."""
    at = _at("dezembro/2024", "23 de dezembro de 2024", "NF 123(90115668)")
    assert A.avaliar_atesto(at, {"90115668": "DANFE. Natureza da operação: REVENDA DE MERCADORIAS. Rádio portátil, 282 un."}) is None
    assert A.avaliar_atesto(at, {"90115668": "NFS-e. Prestação de serviços de vigilância."}) is not None


# ── EVENTO (26/12/2026): Seas × Volume. Textos reduzidos das peças, sem nome de servidor ──
ASS = " Documento assinado eletronicamente por Fiscal Um, Assistente, em {}, às 16:46, conforme horário oficial de Brasília"
CONFERENCIA = ('Referente aos serviços realizados para o evento “6° Conferência Estadual das Cidades" realizado entre os dias 11 e 13 '
               'de agosto de 2025. Rio de Janeiro, 07 agosto de 2025' + ASS)
G20 = ('de acordo com a planilha referente ao Orçamento Definitivo (86996931). Projeto arquitetônico - Previsão (86997589). Referente aos '
       'serviços realizados para o evento “G20 SOCIAL – 01 FASE", em novembro de 2024.' + ASS)
PLANILHA = ("Nome do Evento: Conexão 2030 G20 Social Data: 14,15 e 16/11/2024 Local: Píer Mauá. Planejamento, acompanhamento na execução "
            "diária 140; auditório unidade/diária 8h 60")


def test_evento_positivo_conferencia_das_cidades():
    assert A.periodos(CONFERENCIA.format("08/08/2025")) == []            # a regra antiga não lia esta redação
    r = A.avaliar_evento(CONFERENCIA.format("08/08/2025"), {})
    assert r["inicio"] == date(2025, 8, 11) and r["fim"] == date(2025, 8, 13) and r["antes_do_inicio"]
    ob = {"numero_ob": "2025OB00555", "data_emissao": "13/08/2025", "valor": 3951926.28}
    assert A.classificar_evento(r, [ob])[0] == "forte" and A.classificar_evento(r, [])[0] == "medio"


def test_evento_positivo_data_so_na_planilha_citada():
    r = A.avaliar_evento(G20.format("06/11/2024"), {"86996931": PLANILHA})
    assert r and r["assinado"] == date(2024, 11, 6) and r["fim"] == date(2024, 11, 16)
    assert A.avaliar_evento(G20.format("06/11/2024"), {"999999999": PLANILHA}) is None      # planilha que o atesto não cita


def test_evento_positivo_nota_de_liquidacao_no_primeiro_dia():
    nl = ('serviços realizados no âmbito do evento 6° Conferência", realizado entre os dias 11 e 13 de agosto de 2025. '
          "Emitido/contabilizado por Servidor Dois em 11/08/25 às 14:58.")
    r = A.avaliar_evento(nl, {}, nl=True)
    assert r["assinado"] == date(2025, 8, 11) and not r["antes_do_inicio"]


def test_evento_negativos_de_ordem_correta():
    """Os sete eventos lidos em que o atesto veio depois."""
    for frase, dia in (("“GREEN RIO 2024\", do dia 31 de outubro a 02 de novembro de 2024", "06/11/2024"),
                       ("“G20 SOCIAL – 02 FASE\", do dia 14 15 e 16 de novembro de 2024", "17/12/2024"),
                       ("“Conferência da OCDE\", do dia 25 e 26 de novembro de 2025", "08/12/2025"),
                       ("GREEN RIO 2025 , do dia 27 a 29 de novembro de 2025", "09/12/2025"),
                       ("I FÓRUM GLOBAL DE INOVAÇÃO , do dia 05 e 06 de novembro de 2025", "26/11/2025"),
                       ("CEMA.\", nos dias 12, 13 e 14 de fevereiro de 2025", "03/04/2025"),
                       ("Cupula Mundial de Bacias\", do dia 16, 17 e 18/06/2026", "21/08/2026")):
        t = "serviços realizados para o evento " + frase + "." + ASS
        assert A.eventos(t), frase
        assert A.avaliar_evento(t.format(dia), {}) is None, frase
        assert A.avaliar_evento(t.format("01/01/" + frase[-4:]), {}), frase      # a mesma frase, assinada antes, dispara


def test_evento_negativos_inocentes():
    base = "serviços {} para o evento Feira X, realizado entre os dias 11 e 13 de agosto de 2025. {}" + ASS.format("08/08/2025")
    assert A.avaliar_evento(base.format("prestados", ""), {})
    for o, extra in (("de montagem do estande", ""), ("de pré-produção", ""), ("de cota de patrocínio", ""), ("de inscrição de servidores", ""),
                     ("de emissão de passagens", ""), ("prestados", "O evento foi adiado por força da chuva."),
                     ("prestados", "O contrato prevê pagamento de 50% antes do evento.")):
        assert A.avaliar_evento(base.format(o, extra), {}) is None, (o, extra)
    assert A.avaliar_evento(base.format("de montagem", "O evento foi entregue conforme especificações."), {})   # diz que o evento ocorreu
    assert A.avaliar_evento(base.format("prestados", "É vedado o pagamento antecipado."), {})


def test_ficha_de_avaliacao_de_outro_processo():
    f = "AVALIAÇÃO DA EXECUÇÃO DOS SERVIÇOS Nº CONTRATO 002/2023 PROCESSO DO EVENTO SEI-070001/001015/2025 Reunião de catadores"
    tit = "Anexo Avaliação de Execução dos Serviços (106420969)"
    assert A.ficha_de_outro_processo(tit, f, "SEI-070001/002062/2025") == "070001/001015/2025"
    assert A.ficha_de_outro_processo(tit, f, "SEI-070001/001015/2025") is None
    assert A.ficha_de_outro_processo("Relatório de Fiscalização", f, "SEI-070001/002062/2025") is None


def test_evento_diaria_de_servidor_e_paga_antes_por_natureza():
    nl = ("Observação LIQUIDAÇÃO Diária do servidor X, referente a sua participação na Conferência Municipal de Saúde, no período 25/11 a 27/11/2026, "
          "Emitido/contabilizado por FULANO DE TAL em 12/11/26 às 11:13.")
    assert A.eventos(nl) and A.avaliar_evento(nl, {}, nl=True) is None
    assert A.avaliar_evento(nl.replace("Diária do servidor X", "Serviço de buffet"), {}, nl=True)


def test_evento_dia_da_semana_nao_e_feira_e_data_de_inicio_e_lida():
    assert A.eventos("enviado na quinta-feira, em 20/08/2026; na quinta feira, em 20/08/2026") == []
    assert A.eventos("Evento: Feira dos Produtores O.S. N º 08 Data / Horário de início: 17/04/2026")[0][0] == date(2026, 4, 17)


def test_evento_termo_de_fomento_e_repasse_antecipado():
    nl = ("Observação Liquidação da Despesa referente ao Termo de Fomento nº 04/2025, apoio ao Campeonato Mundial, a ser realizado de 20 a 24/08/2025. "
          "Emitido/contabilizado por FULANO DE TAL em 07/08/25 às 11:13.")
    assert A.eventos(nl) and A.avaliar_evento(nl, {}, nl=True) is None
    assert A.avaliar_evento(nl.replace("Termo de Fomento", "Contrato"), {}, nl=True)


MMAR = ("Atestamos que os serviços da nota fiscal n° 01058-25 referente à participação na 5ª edição do Rio Innovation Week, a ser realizada de 12 a 15 de "
        "agosto de 2025, no Pier Mauá, foram executados de acordo com as especificações contratuais. Documento assinado eletronicamente por FULANO, "
        "Coordenador, em 30/07/2025, às 15:01, conforme horário oficial de Brasília")


def test_evento_positivo_edicao_sem_a_palavra_evento():
    """SEAS × MMAR, SEI-070001/000637/2025, doc 105730399: «foram executados» 13 dias antes."""
    r = A.avaliar_evento(MMAR, {})
    assert r and r["inicio"] == date(2025, 8, 12) and r["antes_do_inicio"] and not r["cota"]


def test_evento_cota_ou_area_so_cala_sem_declarar_executado():
    area = MMAR.replace("participação na", "locação de área na")
    r = A.avaliar_evento(area, {})
    assert r and r["cota"] and A.classificar_evento(r, [])[0] == "medio"
    assert A.avaliar_evento(area.replace("foram executados de acordo", "serão pagos de acordo"), {}) is None


def test_mes_de_referencia_e_lido_como_periodo():
    # FAETEC, SEI-260005/011675/2026, sei:147852204: relatório de 01/12/2026 sobre dezembro inteiro
    p = A.periodos("Objeto: locação de computadores. Mês de referência – Dezembro/2026 Nota Fiscal: 15.574 A Comissão verificou")
    assert [x[1] for x in p] == [date(2026, 12, 31)]
    assert A.periodos("Mês referência: Novembro de 2026 serviços prestados")[0][1] == date(2026, 11, 30)


def test_nota_citada_so_pelo_numero_e_achada_no_processo(monkeypatch):
    # FAETEC × 3Structure, SEI-260005/008712/2026: compra de equipamento atestada na entrega, com o mês escrito no atesto
    from pathlib import Path
    ata = ("Atestamos que os serviços do mês de Dezembro2026, nota fiscal nº 90 do Contrato nº 013/2026, foram entregues. "
           "Documento assinado eletronicamente por Fulano, Técnico, em 17/12/2026, às 13:41, conforme horário oficial de Brasília")
    nota = {"venda": "DANFE NATUREZA DA OPERAÇÃO Venda de Mercadoria N. 90", "servico": "NFS-e número 90 locação mensal"}
    docs = [{"i": 5, "titulo": "Atestado de Realização de Serviços 149250526"}, {"i": 4, "titulo": "Anexo NFe 90 FAETEC (149249949)"}]
    for tipo, achados in (("venda", 0), ("servico", 1)):
        monkeypatch.setattr(A.C, "ler", lambda pasta, man, d, teto=None, t=tipo: ata if d["i"] == 5 else nota[t])
        assert len(A._pasta(Path("260005_008712_2026"), {"docs": docs}, docs)[0]) == achados


def test_credor_e_o_fornecedor_e_nao_quem_recolhe_o_tributo():
    faz, emp = {"credor": "1", "nome_credor": "MINISTÉRIO DA FAZENDA"}, {"credor": "2", "nome_credor": "MGS CLEAN LTDA"}
    assert A.C.credor_nome([faz, emp]) == A.C.credor_nome([emp, faz]) == "MGS CLEAN LTDA"
    assert A.C.credor_nome([faz]) == "MINISTÉRIO DA FAZENDA" and A.C.credor_nome([]) is None


def test_autarquia_de_agua_e_conta_de_consumo_e_engenharia_nao():
    for nome in ("Servico Autonomo De Agua E Esgoto", "Serv. Autonomo De Agua E Esgoto De Tres Rios", "RIO+ SANEAMENTO BL3 S.A",
                 "SERVICO AUTONOMO DE CAPTACAO DE AGUA E TRATAMENTO DE ESGOTO - SAAE", "Autarq.munic.de Agua E Esg.de Cach.macacu"):
        assert A.CREDOR_CONCESSIONARIA.search(nome), nome
    for nome in ("Hydra Engenharia E Saneamento Ltda", "MPE ENGENHARIA E SERVICOS S/A", "Alpha 3 Engenharia E Saneamento Ltda"):
        assert not A.CREDOR_CONCESSIONARIA.search(nome), nome


# ── mês escrito sem ano (30/12/2026) ──────────────────────────────────────────
def _sem_ano(corpo, assinado):
    return (f"ATESTADO DE REALIZAÇÃO DOS SERVIÇOS Atestamos que os serviços {corpo} referente ao Contrato nº 009/2020 firmado entre a "
            f"CEASA-RJ e a empresa AKRON Controle Profissional de Pragas LTDA - ME, foram executados. Documento assinado eletronicamente por "
            f"Fulano de Tal, Chefe de Divisão, em {assinado}, às 10:05, conforme horário oficial de Brasília")


def test_mes_sem_ano_ceasa_dezembro_atestado_no_dia_3():
    """SEI-020004/000083/2026, atesto 148004073; a nota 570 é de 01/12/2026 e a OB, de 11/12."""
    r = A.avaliar_atesto(_sem_ano("dos meses de novembro e dezembro, notas fiscais , nº 570", "03/12/2026"), {})
    assert (r["fim"].isoformat(), r["folga"], r["so_o_mes"]) == ("2026-12-31", 28, True)
    r = A.avaliar_atesto(_sem_ano("do mês de Dezembro/26, nota fiscal nº 072.258", "02/12/2026"), {})
    assert r["folga"] == 29


def test_mes_sem_ano_controles_negativos():
    for corpo, em in (("do mês de julho, nota fiscal nº 350", "26/08/2026"),            # atestado depois do mês
                      ("do mês de dezembro, nota fiscal nº 9", "05/01/2027"),            # dezembro do ano anterior
                      ("do mês de outubro, nota fiscal nº 10", "22/07/2026"),            # mês digitado errado
                      ("nos meses de maio a dezembro/2023, nota fiscal nº 7", "16/12/2024")):   # o ano está escrito
        assert A.avaliar_atesto(_sem_ano(corpo, em), {}) is None, corpo
    # produto entregue é mês cumprido; período por dias já encerrado vale mais que o nome do mês (SEAP, SEI-210108/000097/2023)
    fim = " foram executados. Documento assinado eletronicamente por Fulano, Fiscal, em {}, às 10:05, conforme horário oficial de Brasília"
    assert A.avaliar_atesto("Atestamos o fornecimento de certificado digital, realizado no mês de março," + fim.format("27/03/2024"), {}) is None
    assert A.avaliar_atesto("Atestamos os serviços do mês de DEZEMBRO de 01/12/2023 à 16/12/2023," + fim.format("21/12/2023"), {}) is None


def test_nota_que_ja_fechou_o_periodo_inocenta_o_mes_sem_ano():
    nota = "NFS-e nº 38937 Descrição do Serviço: período de 21/10/2026 a 20/11/2026"
    assert A.avaliar_atesto(_sem_ano("do mês de novembro, nota fiscal nº 38937", "25/11/2026"), {"145731626": nota}) is None


# ── pedido de liquidação que diz o mês em curso (31/12/2026) ──────────────────
_FIM = " Documento assinado eletronicamente por Fulano, Chefe de Divisão, em {}, às 10:05, conforme horário oficial de Brasília"


def test_pedido_de_liquidacao_com_o_mes_em_curso():
    """SEI-030002/000192/2025, 120671146: dezembro inteiro pedido para liquidação no dia 11."""
    t = "Prestação de serviços de manutenção de Circuito Fechado de Televisão, no período de Dezembro de 2025, em nome da empresa" + _FIM
    r = A.avaliar_atesto(t.format("11/12/2025"), {}, liquidacao=True)
    assert (r["fim"].isoformat(), r["onde"]) == ("2025-12-31", "o próprio pedido de liquidação")
    assert A.avaliar_atesto(t.format("05/01/2026"), {}, liquidacao=True) is None
    r = A.avaliar_atesto(t.replace("Dezembro", "Novembro e Dezembro").format("11/12/2025"), {}, liquidacao=True)
    assert (r["inicio"].isoformat(), r["fim"].isoformat()) == ("2025-11-01", "2025-12-31")


def test_negativo_competencia_do_cabecalho_do_pedido_e_a_do_pagamento():
    t = "Competência: Dezembro/2025. Fornecimento de refeições preparadas no período de Novembro de 2025." + _FIM.format("10/12/2025")
    assert A.avaliar_atesto(t, {}, liquidacao=True) is None
    assert A.avaliar_atesto("Competência: Dezembro/2025. Refeições preparadas." + _FIM.format("10/12/2025"), {}, liquidacao=True) is None


def test_nota_citada_pelo_id_sem_parenteses_e_mes_por_extenso(monkeypatch):
    """SEI-260009/000030/2024: atestado 89355620 de 12/12, nota 89355564 «referente ao Mês de Dezembro/2024»."""
    textos = {"Atestado de Realização de Serviços 89355620": "Atestamos a execução dos serviços. Documento SEI 89355564." + _FIM.format("12/12/2024"),
              "Nota Fiscal (89355564)": "Termo de Apostilamento nº 03, referente ao Mês de Dezembro/2024. CONFORME INSTR. NORMATIVA"}
    monkeypatch.setattr(A.C, "ler", lambda pasta, man, d, *a, **k: textos[d["titulo"]])
    ach, _ = A._pasta(A.C.Path("260009_000030_2024"), {}, [{"titulo": t, "i": i} for i, t in enumerate(textos)])
    assert ach[0]["atestos"][0]["fim"].isoformat() == "2024-12-31"


def test_negativo_ano_mal_lido_na_nota():
    t = "Atestamos os serviços da nota fiscal nº 9 (12345678)." + _FIM.format("20/10/2025")
    assert A.avaliar_atesto(t, {"12345678": "Período 01/10/2028 a 15/10/2028"}) is None


def test_negativo_periodo_vigente_e_o_prazo_do_contrato():
    """SEI-330002/008002/2026 e SEI-330002/037390/2026: 52 achados falsos em 51 processos na varredura de 31/12/2026."""
    for t, em in (("Período Vigente: 12/02/2024 a 12/02/2027", "16/03/2026"),
                  ("Período Vigente do Contrato: 06/01/2026 à 06/01/2027", "04/12/2026")):
        assert A.avaliar_atesto("Atestamos a execução dos serviços. " + t + "." + _FIM.format(em), {}) is None, t


def test_vigente_no_filtro_nao_cala_o_mes_do_servico():
    """SEI-150001/012141/2026 continua aceso; e «contrato vigente, no período de …» é serviço."""
    t = "Atestamos os serviços contratados, correspondentes ao mês de dezembro de 2026." + _FIM.format("10/12/2026")
    assert A.avaliar_atesto(t, {})["fim"].isoformat() == "2026-12-31"
    t = "Serviços do contrato vigente, no período de 01/12/2026 a 31/12/2026." + _FIM.format("10/12/2026")
    assert A.avaliar_atesto(t, {})["folga"] == 21


def test_negativo_mes_de_referencia_do_formulario_repasse_e_vaga_mensal():
    """Falsos abertos em 31/12/2026: SEI-420001/003297/2024, SEI-080001/000490/2026 e SEI-240002/000108/2024."""
    t = "CONTRATO Nº 055/2021 MÊS DE REFERÊNCIA Outubro de 2024 NOTA FISCAL Nº 41339 emitida em 23/07/2024" + _FIM.format("17/10/2024")
    assert A.avaliar_atesto(t, {}, liquidacao=True) is None
    t = "em favor de Fundo Municipal De Saude, de competência Janeiro, Fevereiro e Março de 2026" + _FIM.format("25/03/2026")
    assert A.avaliar_atesto(t, {}, liquidacao=True) is None
    nota = "SERVIÇOS 10 VAGAS MENSAIS DE ESTACIONAMENTO MENSALIDADE REFERENTE AO MÊS DE AGOSTO/2024"
    assert A.avaliar_atesto("Atestamos os serviços da nota (80362949)." + _FIM.format("08/08/2024"), {"80362949": nota}) is None


def test_apresentacao_com_o_dia_escrito_no_atesto():
    """31/12/2026, lidos nos autos: SEI-180002/003644/2026, 003728/2026 e 004042/2026 (relatórios de fiscalização do Giro Cultural)."""
    base = "OBJETO: apresentação do artista. OCORRÊNCIAS: Apresentação do artista {} O serviço foi executado. NOTA FISCAL nº 148466165, referente ao mês de dezembro/2026"
    for dia, em in (("Ara Ketu, nos teatros Armando Gonzaga - 04/12 e Mario Lago - 06/12.", "10/12/2026"),
                    ("X no Teatro Imperator, no dia 01/12/2026.", "03/12/2026")):
        assert A.avaliar_atesto(base.format(dia) + _FIM.format(em), {}) is None, dia
    r = A.avaliar_atesto(base.format("X, no município de Nova Iguaçu/RJ, no dia 20/12/2026.") + _FIM.format("10/12/2026"), {})
    assert r and r["fim"].isoformat() == "2026-12-31", "apresentação depois do atesto continua acesa"


def test_negativo_diaria_de_viagem_do_servidor():
    """SEI-270003/005311/2026: paga antes da viagem por natureza."""
    t = ("visando a liquidação da despesa relacionada às cotas de diárias referente a viagem a serviço, com destino a BRASÍLIA - DF, no período de 02/12/2026 a 04/12/2026"
         + _FIM.format("25/11/2026"))
    assert A.avaliar_atesto(t, {}, liquidacao=True) is None
    assert A.avaliar_atesto(t.replace("cotas de diárias referente a viagem a serviço", "nota da empresa"), {}, liquidacao=True), "controle: o mesmo pedido, de fornecedor, acende"


# ── perícia de 01/01/2027: regra calada não informa a perícia ─────────────────────────────────────────────────────────────────
def _em_varredura(monkeypatch, atestos, calados, obs=(), eventos=()):
    monkeypatch.setattr(A.C, "varrer_acervo", lambda *a, **k: ([{"tag": "1_2_2026", "atestos": atestos, "calados": calados, "eventos": list(eventos), "fichas": []}], {}, 1))
    monkeypatch.setattr(A.C, "con_ro", lambda: type("C", (), {"close": lambda s: None})())
    monkeypatch.setattr(A.C, "obs_pagas", lambda con, ps: {A.C.processo("1_2_2026"): list(obs)})
    return A.varrer()["achados"]


def test_natureza_inocente_volta_como_fraco_com_o_motivo(monkeypatch):
    from compliance_agent.sinais_regras import _RX_INOCENTE
    luz = {**A.avaliar_atesto("Fatura de energia elétrica Light. " + ATESTO, {"145642059": NF77}, calado=True), "doc": "doc 1", "titulo": "Atesto"}
    assert "conta de consumo" in luz["inocente"]
    a, = _em_varredura(monkeypatch, [], [luz])
    assert a["grau"] == "fraco" and "conta de consumo" in _RX_INOCENTE.search(a["porque"])[1]
    for texto, motivo in (("vale-refeição. ", "início"), ("pagamento de bolsistas do programa. ", "valor fixo"), ("locação de imóvel. ", "valor fixo")):
        assert motivo in A.avaliar_atesto(texto + ATESTO, {"145642059": NF77}, calado=True)["inocente"], texto


def test_achado_que_ja_existia_nao_muda_nem_ganha_companhia(monkeypatch):
    bom = {**A.avaliar_atesto(ATESTO, {"145642059": NF77}), "doc": "doc 2", "titulo": "Atesto"}
    luz = {**bom, "doc": "doc 1", "inocente": "conta de consumo"}
    so = _em_varredura(monkeypatch, [bom], [])
    assert _em_varredura(monkeypatch, [bom], [luz]) == so and "inocente" not in bom


def test_concessionaria_so_pelo_credor_volta_fraca(monkeypatch):
    bom = {**A.avaliar_atesto(ATESTO, {"145642059": NF77}), "doc": "doc 2", "titulo": "Atesto"}
    a, = _em_varredura(monkeypatch, [bom], [], obs=[{"numero_ob": "1", "data_emissao": "09/11/2026", "valor": 9.0, "credor": "1", "nome_credor": "LIGHT SERVICOS"}])
    assert a["grau"] == "fraco" and "conta de consumo" in a["porque"]


def test_periodo_com_o_ano_escrito_nas_duas_pontas():
    """400001/000429/2026, NF 83909: só o primeiro dia era lido, e o atesto de 16/03 parecia posterior ao serviço."""
    p = A.periodos("cursos realizados no período entre 03 de março de 2026 a 20 de março de 2026, de forma síncrona")
    assert [x[:2] for x in p] == [(date(2026, 3, 3), date(2026, 3, 20))]


CBDA = ("vagas no 40° Congresso Brasileiro de Direito Administrativo (40º CBDA) ser realizado na modalidade presencial nos dias 25, 26 e 27 de novembro de 2026, "
        "na cidade de Curitiba-PR. {} Documento assinado eletronicamente por Z, Membro, em 26/10/2026, às 10:00")


def test_inscricao_declarada_executada_antes_do_congresso():
    """390004/000340/2026: «ATESTAMOS a execução INTEGRAL» em 26/10, congresso de 25 a 27/11, pago em 04/11. Pagar a inscrição antes é natural; atestar, não."""
    r = A.avaliar_evento(CBDA.format("Inscrição de servidores. ATESTAMOS a execução INTEGRAL e SATISFATÓRIA da etapa do contrato, realizada por meio da participação"), {})
    assert r and (r["inicio"], r["fim"]) == (date(2026, 11, 25), date(2026, 11, 27))
    assert A.classificar_evento(r, [{"data_emissao": "04/11/2026", "valor": 1}])[0] == "medio"
    assert A.avaliar_evento(CBDA.format("Inscrição de servidores. Encaminho a nota para pagamento."), {}) is None


def test_mes_parcial_com_os_dias_entre_parenteses():
    """070001/001205/2024: «dezembro parcial (01 a 15/12/2024)», assinado em 18/12. Lia o mês inteiro e acusava 13 dias de antecipação."""
    t = "Atestamos que os serviços do mês de dezembro parcial ({} a 15/12/2024), nota fiscal nº 4468"
    for ini in ("01", "01/12"):
        assert [x[:2] for x in A.mes_sem_ano(t.format(ini), date(2024, 12, 18))] == [(date(2024, 12, 1), date(2024, 12, 15))]
    assert A.mes_sem_ano("Atestamos os serviços do mês de dezembro parcial, nota 4468", date(2024, 12, 18))[0][1] == date(2024, 12, 31)
