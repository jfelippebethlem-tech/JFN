"""Certidões lidas por código × data do pagamento (casos com o texto real dos formulários, 23/12/2026)."""
from datetime import date

from compliance_agent.sei import certidoes_autos as K

CNPJ, RAIZ = "19.952.299/0001-02", "19952299"
CNDT = f"""CERTIDÃO NEGATIVA DE DÉBITOS TRABALHISTAS
Nome: FORNECEDOR LTDA (MATRIZ E FILIAIS)
CNPJ: {CNPJ}
Expedição: 01/04/2026, às 10:00:00
Validade: 28/09/2026 - 180 (cento e oitenta) dias, contados da data de sua expedição.
Certifica-se que FORNECEDOR LTDA, inscrito(a) no CNPJ sob o nº {CNPJ}, NÃO
CONSTA como inadimplente no Banco Nacional de Devedores Trabalhistas."""
FGTS = f"""Certificado de Regularidade do FGTS - CRF
Inscrição: {CNPJ}
certifica que, nesta data, a empresa acima identificada encontra-se em situação regular
perante o Fundo de Garantia do Tempo de Serviço - FGTS.
Validade:05/03/2026 a 03/04/2026
CAIXA CNPJ 00.360.305/0001-04"""
FEDERAL = f"""CERTIDÃO POSITIVA COM EFEITOS DE NEGATIVA DE DÉBITOS RELATIVOS AOS TRIBUTOS
FEDERAIS E À DÍVIDA ATIVA DA UNIÃO
Nome: FORNECEDOR LTDA CNPJ: {CNPJ}
Válida até 24/10/2026.
Código de controle da certidão: AAAA.BBBB"""

ARV = [("sei:0", "Certidão CNDT"), ("sei:1", "Nota Fiscal")]


def test_le_as_tres_certidoes_nacionais():
    assert K.ler(CNDT) == {"tipo": "CNDT", "resultado": "negativa", "raiz": RAIZ, "validade": date(2026, 9, 28)}
    assert K.ler(FGTS) == {"tipo": "FGTS", "resultado": "regular", "raiz": RAIZ, "validade": date(2026, 4, 3)}
    assert K.ler(FEDERAL) == {"tipo": "federal", "resultado": "positiva com efeito de negativa", "raiz": RAIZ, "validade": date(2026, 10, 24)}
    assert K.ler(CNDT.replace("NÃO\nCONSTA", "CONSTA"))["resultado"] == "positiva"


def test_quem_so_menciona_a_certidao_nao_e_certidao_e_campo_que_falta_nao_se_adivinha():
    assert K.ler("CHECK LIST\nCertificado de Regularidade do FGTS válido até 03/04/2026\nCNPJ 19.952.299/0001-02") is None
    assert K.ler("Certidão Negativa de Débitos relativos aos Tributos Federais e à Dívida Ativa da União anexada, válida até 24/10/2026") is None
    assert K.ler(CNDT.replace("Validade: 28/09/2026", "")) is None
    assert K.ler(CNDT + "\nCNPJ: 11.222.333/0001-81")["raiz"] == RAIZ      # vale o titular do formulário, não o CNPJ citado depois
    assert K.ler("Certidão de Regularidade Fiscal\nVÁLIDA ATÉ: 09/03/2026 11:21\n" + CNDT)["validade"] == date(2026, 9, 28)
    assert K.ler(CNDT + FGTS) is None                                    # duas no mesmo arquivo: qual validade é de qual?


def test_sinal_so_com_folga_e_com_a_certidao_mais_nova():
    docs = [("sei:1", "CNDT", CNDT), ("sei:2", "FGTS", FGTS)]
    ob = {"19952299000102": [("15/04/2026", 100.0), ("10/12/2026", 2_000_000.0)]}
    v = {x["tipo"]: x for x in K.vencidas(docs, ob, ARV)}
    assert v["CNDT"]["obs"] == 1 and v["CNDT"]["valor"] == 2_000_000.0 and v["CNDT"]["maior_atraso"] == 73
    assert v["FGTS"]["obs"] == 1                                         # 15/04 está a 12 dias do vencimento: rotina
    r, = K.regra(docs, ob, ARV)
    assert r.sinal is True and r.estado == "PENDENTE" and "R$ 2.000.000,00" in r.resumo and "outro processo" in r.resumo
    renovada = FGTS.replace("05/03/2026 a 03/04/2026", "01/12/2026 a 30/12/2026")
    assert [x["tipo"] for x in K.vencidas([*docs, ("sei:3", "FGTS", renovada)], ob, ARV)] == ["CNDT"]


def test_sem_certidao_de_outro_credor_ou_sem_ob_nao_ha_sinal():
    ob = {"11222333000181": [("10/12/2026", 5.0)]}
    assert K.regra([("sei:1", "CNDT", CNDT)], ob, ARV) == [] == K.regra([], ob, ARV) == K.regra([("sei:1", "CNDT", CNDT)], None, ARV)


def test_certidao_do_mesmo_tipo_que_nao_se_leu_cala_a_regra_naquele_tipo():
    ob = {"19952299000102": [("10/12/2026", 2_000_000.0)]}
    docs = [("sei:1", "CNDT", CNDT), ("sei:2", "FGTS", FGTS), ("sei:3", "Certidões", CNDT.replace("Validade: 28/09/2026", "Validade: 2?/03/2027"))]
    assert [x["tipo"] for x in K.vencidas(docs, ob, ARV)] == ["FGTS"]


def test_checklist_que_cita_validade_posterior_cala_a_regra():
    ob = {"19952299000102": [("10/12/2026", 2_000_000.0)]}
    docs = [("sei:1", "CNDT", CNDT), ("sei:2", "FGTS", FGTS)]
    assert [x["tipo"] for x in K.vencidas([*docs, ("sei:9", "Check list", "FGTS - CRF X 145483379 Validade até 17/11/2026")], ob, ARV)] == ["CNDT"]
    guia = ("sei:8", "Guia", "GFD - GUIA DO FGTS DIGITAL pagar até 20/11/2026")       # guia de recolhimento não é certidão
    assert [x["tipo"] for x in K.vencidas([*docs, guia], ob, ARV)] == ["CNDT", "FGTS"]


def test_titulo_de_certidao_mais_nova_na_arvore_cala_a_regra():
    """40 de 99 sinais: a certidão renovada estava na árvore do SEI, ainda sem texto."""
    ob = {"19952299000102": [("10/12/2026", 2_000_000.0)]}
    docs = [("sei:100", "CNDT", CNDT)]
    assert K.vencidas(docs, ob, [("sei:100", "Certidão"), ("sei:180", "Despacho de encaminhamento")])
    assert K.vencidas(docs, ob, [("sei:100", "Certidão"), ("sei:180", "Certidões Neg. de Débitos Trabalhistas")]) == []
    assert K.vencidas(docs, ob, None) == [] == K.vencidas(docs, ob, [])


ESTADUAL = "GOVERNO DO ESTADO DO RIO DE JANEIRO\nCERTIDÃO DE REGULARIDADE FISCAL\nVÁLIDA ATÉ: 09/03/2026 11:21\n"


def test_arquivo_com_varias_certidoes_e_lido_peca_por_peca():
    """6.166 de 6.326 documentos não lidos eram isto: as certidões juntas no mesmo arquivo."""
    esperado = {("CNDT", date(2026, 9, 28)), ("FGTS", date(2026, 4, 3)), ("federal", date(2026, 10, 24))}
    for sep in ("\f", "\n=== KMB/CND UNIÃO.PDF ===\n", "\n"):             # página, arquivo juntado, só o cabeçalho
        lidas, falhas = K.ler_todas(sep.join([ESTADUAL, CNDT, FGTS, FEDERAL]))
        assert {(c["tipo"], c["validade"]) for c in lidas} == esperado and falhas == set(), sep


def test_a_validade_de_uma_nunca_passa_para_a_outra():
    sem = CNDT.replace("Validade: 28/09/2026", "")
    lidas, falhas = K.ler_todas("\f".join([sem, FGTS, ESTADUAL]))
    assert [c["tipo"] for c in lidas] == ["FGTS"] and falhas == {"CNDT"}
    lidas, falhas = K.ler_todas("\f".join([CNDT, sem]))                   # uma legível não esconde a outra, ilegível
    assert len(lidas) == 1 and falhas == {"CNDT"}
    municipal = "PREFEITURA DO RIO\nCertidão de ISS\nValidade: 08/03/2027"      # a CNDT sem data não herda a do ISS
    lidas, falhas = K.ler_todas("\f".join([sem, municipal]))
    assert lidas == [] and falhas == {"CNDT"}


def test_certidao_partida_pela_quebra_de_pagina_e_de_pessoa_fisica():
    a, b = CNDT.split("Certifica-se")
    lidas, falhas = K.ler_todas(FGTS + "\f" + a + "\fCertifica-se" + b)
    assert {c["tipo"] for c in lidas} == {"FGTS", "CNDT"} and falhas == set()
    pf = CNDT.replace(f"CNPJ: {CNPJ}", "CPF: 000.000.000-00").replace(f"CNPJ sob o nº {CNPJ}", "CPF sob o nº 000.000.000-00")
    assert K.ler(pf)["raiz"] is None
    ob = {"19952299000102": [("10/12/2026", 2_000_000.0)]}
    assert K.vencidas([("sei:1", "CNDT", pf)], ob, ARV) == []


def test_algarismo_trocado_pelo_ocr_e_desmentido_pelo_prazo_do_formulario():
    """Real: 260006/046890/2026, expedida em 06/08/2026 e «válida» até 02/02/2021."""
    assert K.ler(CNDT.replace("Validade: 28/09/2026", "Validade: 28/09/2020")) is None
    assert K.ler(FGTS.replace("a 03/04/2026", "a 03/04/2028")) is None


def test_mesma_certidao_repetida_na_peca_e_codigo_de_controle_ilegivel():
    assert K.ler(FGTS + "\n" + FGTS)["validade"] == date(2026, 4, 3)
    assert K.ler(FGTS + "\n" + FGTS.replace("03/04/2026", "02/05/2026")) is None
    f = FEDERAL.replace("Válida até", "Emitida às 10:00:00 do dia 27/04/2026 <hora e data de Brasília>.\nVálida até").replace("Código", "C6digo") + "\nCertidão emitida gratuitamente com base na Portaria Conjunta RFB/PGFN nº 1.751"
    assert K.ler(f)["validade"] == date(2026, 10, 24)


_TARDE = {"19952299000102": [("10/12/2026", 2_000_000.0)]}


def test_dispensa_judicial_de_certidoes_cala_a_regra_e_mencao_a_dispensa_de_licitacao_nao():
    """23/12/2026: 330001/000378/2026, empresa em recuperação judicial com decisão que dispensa certidões negativas."""
    docs = [("sei:1", "CNDT", CNDT), ("sei:2", "FGTS", FGTS)]
    assert K.vencidas(docs, _TARDE, ARV)
    decisao = ("sei:9", "Decisão", "defiro o processamento da recuperação judicial e DETERMINO, nos termos do artigo 52 da Lei 11.101/05: "
               "I - a dispensa da apresentação de certidões negativas para que a requerente exerça suas atividades")
    assert K.vencidas([*docs, decisao], _TARDE, ARV) == []
    outra = ("sei:9", "Parecer", "dispensa de licitação; exigir as certidões negativas; não há recuperação judicial")
    assert K.vencidas([*docs, outra], _TARDE, ARV)


def test_ocr_que_cola_o_a_da_validade_ou_troca_ponto_por_virgula_no_cnpj_e_lido():
    """23/12/2026: 75 CRF da Caixa «não lidos» com a validade perfeitamente legível (260005/000437/2026, 070001/000247/2024)."""
    for v in ("23/03/2026A 21/04/2026", "23/03/2026A21/04/2026", "23/03/2026 A21/04/2026", "23/03/2026 A 21/04/2026"):
        c, falta = K.ler_todas(FGTS.replace("05/03/2026 a 03/04/2026", v))
        assert not falta and c[0]["validade"] == date(2026, 4, 21), v
    c, falta = K.ler_todas(FEDERAL.replace("19.952.299/0001-02", "19.952,299/0001-02"))
    assert not falta and c[0]["raiz"] == RAIZ
    vazio = FGTS.replace("05/03/2026 a 03/04/2026", "").replace(CNPJ, "")
    assert K.ler_todas(vazio) == ([], {"FGTS"})                         # formulário em branco continua não lido
