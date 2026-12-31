# -*- coding: utf-8 -*-
"""Leitor da sessão do pregão no SIGA (24/12/2026): formato real, empresas e CNPJ fictícios."""
from compliance_agent.editais import sessao_siga as S

LOTE = """Acompanhamento de Lances - PE 016/24 - MANUTENÇÃO DE VIATURAS (Julgamento de Lances)
Últimas 20 Mensagens
Mensagem
03/12/2025 15:05:14 - Sistema : Proponente BETA SERVICO E COMERCIO LTDA (22.222.222/0001-
22) Desclassificado para o Lote 1.
03/12/2025 15:04:55 - Pregoeiro : a Empresa BETA SERVIÇO E COMÉRCIO LTDA NÃO apresentou a documentação
exigida, razão pela qual deverá ser INABILITADA.
03/12/2025 14:20:00 - Pregoeiro : Solicito à BETA SERVIÇO E COMÉRCIO o envio da proposta no prazo de 2 horas.
 Enviar
Legenda
Selecione o Item/Lote
Aplicar
Lote 1
Situação - Julgamento de Lances
 Proponente
VL. Prop
VL. Lance
ALFA COMERCIO LTDA (11.111.111/0001-11)
R$ 4.563.622,08
R$ 2.399.800,00
LICITANTES DESCLASSIFICADOS / INABILITADOS
BETA SERVICO E COMERCIO LTDA
(22.222.222/0001-22)
R$ 3.449.160,00
R$ 1.600.000,00
"""
ITEM = """Acompanhamento de Lances - PE 003/25 - CADEIRAS (Julgamento de Lances)
Item 2 - TIPO: SECRETARIA
Proponente
Unit Prop
VL. Prop
Unit Lance
VL. Lance
GAMA COMERCIAL LTDA
(33.333.333/0001-33)
R$ 1.200,0000
R$ 1.036.800,00
R$ 172,4537
R$ 149.000,00
LICITANTES INABILITADOS
DELTA LTDA (44.444.444/0001-44)
R$ 311,1400
R$ 268.824,96
R$ 104,1667
R$ 90.000,00
"""


VENC = """ PE 003/25
 Licitação Lances / Fase Final Definição dos Vencedores
Item 1 - POLTRONA
 Proponentes Habilitados
25 - OUTRA LTDA
R$ 658.990,00
--------
Item 2 - CADEIRA
 Proponentes Habilitados
34 - GAMA COMERCIAL LTDA
R$ 149.000,00
R$ 148.608,00
"""


def _um(texto, vencedor=None):
    qs = S.juntar([("sei:1", S.ler(texto))])
    q = next(iter(qs.values()))
    if vencedor:
        S.por_vencedor(qs, [{"pregao": q["pregao"], "lotes": {q["lote"]: vencedor}}])
    return q


def test_varios_lotes_na_mesma_impressao_e_vencedor_no_chat():
    lote2 = LOTE[LOTE.index("Lote 1\n"):].replace("Lote 1", "Lote 2").replace("2.399.800,00", "97.776,00").replace("1.600.000,00", "79.632,00")
    chat = LOTE.replace("Mensagem\n", "Mensagem\n19/03/2025 16:26:07 - Sistema : Declarado Vencedor para o Lote 2: Proponente ALFA\nCOMERCIO LTDA.\n", 1)
    qs = S.juntar([("sei:1", S.ler(chat + lote2))])
    assert sorted(k[1] for k in qs) == [1, 2]
    s1, s2 = S.sinais(qs[("PE 016/24", 1)]), S.sinais(qs[("PE 016/24", 2)])
    assert s1["vencedor"] is None and s1["diferenca"] is None
    assert s2["vencedor"]["lance"] == 97_776.0 and s2["diferenca"] == 18_144.0


def test_vencedor_declarado_por_item():
    v = S.vencedores(VENC)
    assert v == {"pregao": "PE 003/25", "lotes": {1: ("OUTRA LTDA", 658_990.0), 2: ("GAMA COMERCIAL LTDA", 149_000.0)}}


def test_sem_vencedor_declarado_nao_ha_diferenca():
    s = S.sinais(_um(LOTE))
    assert s["diferenca"] is None and s["mais_baratos_fora"] == [] and s["restou"]["nome"] == "ALFA COMERCIO LTDA"


def test_lote_placar_queda_motivo_e_tempo():
    q = _um(LOTE, ("ALFA COMERCIO LTDA", 2_399_800.0))
    assert (q["pregao"], q["lote"], len(q["placar"])) == ("PE 016/24", 1, 2)
    c, = q["quedas"]
    assert c["motivo"] == "não respondeu ou não enviou" and c["cnpj"] == "22222222000122" and c["min_desde_pedido"] == 45
    s = S.sinais(q)
    assert [p["lance"] for p in s["mais_baratos_fora"]] == [1_600_000.0] and s["diferenca_pct"] == 50.0
    assert s["restou"]["nome"] == "ALFA COMERCIO LTDA" and len(s["queda_em_minutos"]) == 1


def test_item_usa_o_total_e_nao_o_unitario():
    s = S.sinais(_um(ITEM, ("GAMA COMERCIAL LTDA", 149_000.0)))
    assert s["vencedor"]["cnpj"] == "33333333000133" and s["mais_baratos_fora"][0]["lance"] == 90_000.0


def test_lance_em_outra_escala_nao_vira_diferenca():
    s = S.sinais(_um(ITEM.replace("R$ 90.000,00", "R$ 90,00"), ("GAMA COMERCIAL LTDA", 149_000.0)))
    assert s["mais_baratos_fora"] == [] and s["fora_de_escala"] == 1 and s["diferenca"] is None


def test_texto_que_nao_e_tela():
    assert S.ler("Despacho de encaminhamento de processo") is None


def test_motivos():
    assert S.motivo("a empresa STBIO formalmente solicitou desclassificação da sua proposta") == "pediu para sair"
    assert S.motivo("proposta manifestamente inexequível") == "preço dito inexequível"
    assert S.motivo("reprovação das amostras pelo setor técnico") == "amostra ou catálogo reprovado"


def test_silencio_em_minutos():
    linhas = ["29/12/2025 12:02:00 - Sistema : Proponente PRIMEIRA LTDA (55.555.555/0001-55) Desclassificado para o Lote 1.",
              "29/12/2025 12:03:00 - Pregoeiro : Sr. Licitante, questiono se há interesse na contratação.",
              "29/12/2025 12:08:00 - Pregoeiro : Diante da ausência de resposta do licitante, encerro a negociação. Será INABILITADA.",
              "29/12/2025 12:09:00 - Sistema : Proponente SEGUNDA LTDA (66.666.666/0001-66) Desclassificado para o Lote 1."]
    s = S.sinais(_um("Acompanhamento de Lances - PE 001/25 - VENTILADORES (Julgamento)\n" + "\n".join(linhas) + "\nEnviar\nLote 1\nSituação"))
    assert [(c["nome"], c["min_de_chance"]) for c in s["silencio_em_minutos"]] == [("SEGUNDA LTDA", 6)]


def test_lance_isolado_sai_da_conta():
    q = _um(LOTE.replace("R$ 1.600.000,00", "R$ 700.000,00"), ("ALFA COMERCIO LTDA", 2_399_800.0))
    s = S.sinais(q)
    assert s["diferenca"] is None and [p["lance"] for p in s["isolados"]] == [700_000.0]


def test_bloco_da_pericia():
    venc = VENC.replace("Item 2 - CADEIRA", "Item 1 - VIATURA").replace("Item 1 - POLTRONA", "Item 9 - X").replace("PE 003/25", "PE 016/24")
    ata = "A comissão decidiu que a empresa BETA foi inabilitada por não apresentar o balanço exigido no item 9.1 do edital."
    b = "\n".join(S.bloco([("sei:1", "Anexo", LOTE), ("sei:2", "Anexo", venc.replace("149.000,00", "2.399.800,00").replace("GAMA COMERCIAL", "ALFA COMERCIO")),
                           ("sei:3", "Ata de Reunião", ata), ("sei:4", "Edital", ata.replace("balanço", "atestado"))]))
    assert "ALFA COMERCIO LTDA por R$ 2.399.800,00" in b and "50,0% acima" in b and "[sei:3]" in b
    assert "atestado exigido" not in b and "COMO TESTAR" in b
    assert S.bloco([("sei:9", "Nota fiscal", "serviço prestado")]) == []


_CAB = " PE 031/26  PE 007/25\n Licitação \ue5cc Lances / Fase Final \ue5cc Acompanhamento de Lances / Propostas\n"
_COLUNAS = "Participante\nQtd\nLicitada\nVl. Unitário\nLance\nVl. Total\nLance *\nQtd.Licit\nValor Unit\nNegoc/Total\nLicit\nMarca\n"
_ITEM = "Item\nCódigo\nQtd.Licit\nDescrição\nVl. Unit.\nEstimado\nVl. Total\nEstimado\n{n}\n6643.006.0009\n(ID 163494)\n1 UN\n1 - TIPO: X\n76.300,8840\n76.300,88\n"
MAPA = (_CAB + "MAPA COMPARATIVO DE LANCES / PROPOSTAS - PE 031/26  ESPECTROFOTÔMETRO\n" + _ITEM.format(n=1) + _COLUNAS
        + "ALFA DO BRASIL DISTRIBUIDORA DE\nEQUIPAMENTOS LTDA\n1 UN\n76.850,0000\n76.850,00\n76.850,00 /\n76.300,88\n76.300,8800\n/ 76.300,88\nMARCA\nDUPLA\n"
        + "BETA CIENTIFICA LTDA EPP\n1 UN\nMeses : 6\n89.700,0000 89.700,00 89.700,00 / --\n--\n---- / ----\nOUTRA\n"
        + "17/08/2026, 15:44\nSistema Integrado de Gestão de Aquisição\nhttps://www.compras.rj.gov.br/x.asp\n1/2\n" + _ITEM.format(n=2) + _COLUNAS
        + "BETA CIENTIFICA LTDA EPP\n2 UN\n10,0000\n20,00\n20,00 / ----\n---- / ----\nOUTRA\n")
MAPA_LOTE = (_CAB + "MAPA COMPARATIVO DE LANCES / PROPOSTAS - PE 004/25  ALIMENTAÇÃO\nLote\nVl. Total Estimado\n1\n4.213.518,41\nParticipante\n"
             "Detalhamento\nVl. Total Lance\nVl. Total Negociado\nALFA COMERCIO EIRELI (11.111.111/0001-\n00)\nVer Itens\n  R$ 2.411.930,00\n  R$ 0,00\n"
             "GAMA SERVIÇOS LTDA (SMART\nSERVICE) (22.222.222/0001-22)\nVer Itens\n  R$ 2.700.000,00\n  R$ 0,00\n")


def test_mapa_comparativo_por_item_traz_todos_os_participantes():
    x = S.ler(MAPA)
    assert (x["pregao"], x["objeto"]) == ("PE 031/26", "ESPECTROFOTÔMETRO")
    assert [(p["nome"], p["lance"]) for p in x["lotes"][1]] == [("ALFA DO BRASIL DISTRIBUIDORA DE EQUIPAMENTOS LTDA", 76850.0),
                                                                ("BETA CIENTIFICA LTDA EPP", 89700.0)]      # sem a marca grudada
    assert [(p["nome"], p["lance"]) for p in x["lotes"][2]] == [("BETA CIENTIFICA LTDA EPP", 20.0)]


def test_mapa_comparativo_por_lote_traz_o_cnpj():
    assert [(p["nome"], p["cnpj"], p["lance"]) for p in S.ler(MAPA_LOTE)["lotes"][1]] == [
        ("ALFA COMERCIO EIRELI", "11111111000100", 2411930.0), ("GAMA SERVIÇOS LTDA (SMART SERVICE)", "22222222000122", 2700000.0)]


def test_mapa_com_linha_que_nao_se_le_nao_conta_ninguem():
    assert S.ler(MAPA.replace("2 UN\n10,0000", "10,0000"))["lotes"] == {}


def test_nome_do_vencedor_em_duas_linhas_e_menor_lance_sem_explicacao():
    venc = (" PE 031/26\n Licitação \ue5cc Lances / Fase Final \ue5cc Definição dos Vencedores\nItem 1 - ESPECTRO\n Proponentes Habilitados\n"
            "Valor Lance\n2 - BETA CIENTIFICA\nLTDA EPP\nR$ 89.700,00\n--------\n1 UN\n")
    assert S.vencedores(venc) == {"pregao": "PE 031/26", "lotes": {1: ("BETA CIENTIFICA LTDA EPP", 89700.0)}}
    assert S.vencedores(venc.replace(" PE 031/26\n", " PE 031/26  PE 007/25\n"))["pregao"] is None       # duas abas: não diz qual
    linhas = "\n".join(S.bloco([("sei:1", "Mapa", MAPA), ("sei:2", "Vencedor", venc)]))
    assert "abaixo do vencedor e sem queda registrada" in linhas and "ALFA DO BRASIL" in linhas


def test_motivo_dado_na_fala_anterior_nao_se_perde():
    """330001/000414/2024 (teleférico): a fala da queda só cita o item do edital; o fato está na fala de antes."""
    from datetime import datetime as D
    d = lambda h, mi, s, a, t: {"em": D(2025, 7, 16, h, mi, s), "autor": a, "texto": t, "doc": "1"}  # noqa: E731
    cai = d(12, 2, 31, "Sistema", "Proponente DELTA CONCRETOS LTDA (44.444.444/0001-44) Desclassificado para o Lote 1.")
    diz = d(12, 2, 18, "Pregoeiro", "Sendo assim, tendo em vista o descumprimento do item 7.1.4 do Edital, a DELTA CONCRETOS LTDA está desclassificada.")
    fato = d(12, 1, 49, "Pregoeiro", "Informamos que a proponente quinta classificada não encaminhou sua proposta de preços.")
    q, = S._quedas([fato, diz, cai], 1)
    assert q["motivo"] == S.CALOU and "não encaminhou" in q["porque"]
    # sem fato dito, ou dito antes da queda de outra empresa, o motivo segue vazio: não se inventa
    outra = d(12, 2, 0, "Sistema", "Proponente ALFA COMERCIO LTDA (11.111.111/0001-11) Desclassificado para o Lote 1.")
    assert S._quedas([diz, cai], 1)[0]["motivo"] is None
    assert S._quedas([fato, outra, diz, cai], 1)[1]["motivo"] is None


def test_quem_caiu_depois_de_outra_ser_classificada_nao_foi_eliminado():
    """080002/008913/2024: 14 quedas no mesmo segundo, 15 s depois da proposta classificada e antes de «Julgamento dos lances Encerrado»."""
    from datetime import datetime as D
    d = lambda mi, s, t, a="Sistema": {"em": D(2024, 9, 26, 9, mi, s), "autor": a, "texto": t, "doc": "1"}  # noqa: E731
    ok = d(31, 25, "Proponente ALFA COMERCIO LTDA (11.111.111/0001-11) Classificado para o Lote 1.")
    cai = d(31, 40, "Proponente BETA SERVICOS LTDA (22.222.222/0001-22) Desclassificado para o Lote 1.")
    assert S._quedas([ok, cai], 1)[0]["motivo"] == S.PRETERIDA
    # classificada de outro lote, queda sem classificada antes, e motivo escrito: nada muda
    assert S._quedas([{**ok, "texto": ok["texto"].replace("Lote 1", "Lote 2")}, cai], 1)[0]["motivo"] is None
    assert S._quedas([{**cai, "texto": cai["texto"].replace("BETA", "GAMA").replace("22.222", "33.333")}, cai], 1)[1]["motivo"] is None
    dito = d(31, 30, "A BETA SERVICOS LTDA fica desclassificada: não apresentou o atestado.", "Pregoeiro")
    assert S._quedas([ok, dito, cai], 1)[0]["motivo"] not in (None, S.PRETERIDA)


def test_motivo_dito_logo_depois_da_queda():
    """260006/008476/2026: a queda às 11h06 e, em seguida, «Amostras não foram entregues»."""
    from datetime import datetime as D
    d = lambda mi, s, t, a="Pregoeiro": {"em": D(2026, 5, 27, 11, mi, s), "autor": a, "texto": t, "doc": "1"}  # noqa: E731
    cai = d(6, 0, "Proponente ALFA COMERCIO LTDA (11.111.111/0001-11) Desclassificado para o Item 1.", "Sistema")
    outra = d(6, 20, "Proponente BETA SERVICOS LTDA (22.222.222/0001-22) Desclassificado para o Item 1.", "Sistema")
    fala = d(6, 40, "Amostras não foram entregues")
    assert S._quedas([cai, fala], 1)[0]["motivo"] == S.CALOU
    assert [q["motivo"] for q in S._quedas([cai, outra, fala], 1)] == [None, S.CALOU]            # a fala vale para a última queda, não para as duas
    convoca = d(6, 40, "Convoco a GAMA EQUIPAMENTOS LTDA a enviar a documentação não apresentada pela anterior.")
    assert S._quedas([cai, convoca], 1)[0]["motivo"] is None                                      # fala dirigida a outra empresa
    nomeia = d(14, 0, "A ALFA COMERCIO LTDA foi desclassificada por valor superior ao estimado.")
    assert S._quedas([cai, nomeia], 1)[0]["motivo"] == "preço acima do estimado"
    assert S._quedas([cai, {**nomeia, "autor": "GAMA EQUIPAMENTOS LTDA"}], 1)[0]["motivo"] is None    # concorrente falando não é decisão
    aviso = d(6, 40, "Peço especial atenção na planilha de preços: não será aceito valor acima do valor do lance; propostas acima do estimado, não.")
    assert S._quedas([cai, aviso], 1)[0]["motivo"] is None                                        # aviso geral não é motivo da queda
