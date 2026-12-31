# -*- coding: utf-8 -*-
"""Vencedora que cotou: Jucerja PE 012/24 (acima da própria cotação) e reagentes da FSERJ PE 19/24 (abaixo). Quebras de linha do PDF."""
from compliance_agent.editais import cotacao_vencedora as CV
from compliance_agent.editais import julgamento_sei as J

TOPO = "\uf0da Requisição \uf0da Definição de Processos \uf0da Mapa de Preços do Processo\n\xa0PROCESSO DE COMPRA\xa0-\xa0SEI-220005/000692/2024\n"


def _item(qtd, ref, *cot, rotulo="MEDIA"):
    return (f"\xa0ITEM\xa0:\xa0\xa0(ESPECIFICAÇÃO)\xa0\nSOFTWARE\n\xa0QUANTIDADE:\xa0\n\xa0\xa0{qtd}\n\xa0UNIDADE DE MEDIDA:\xa0\n\xa0\xa0UNIDADE\n"
            "\xa0FORNECEDOR\xa0\n\xa0UF\xa0\n\xa0PREÇO UNITÁRIO\xa0\n\xa0MARCA\xa0\n"
            + "".join(f"\xa0{n}\xa0\n\xa0{uf}\xa0\n\xa0{p}\xa0 \xa0Não se aplica\xa0\n" for n, uf, p in cot)
            + f"\xa0{rotulo} \xa0\n\xa0{ref}\xa0\n")


ADD, NIVA, R2 = "ADD VALUE PARTICIPAÇÕES, COMÉRCIO E SERVIÇOS DE INFORMÁTICA LTDA", "NIVA TECNOLOGIA DA INFORMAÇÃO LTDA-ME", "2R DATATEL TELEINFORMÁTICA LTDA"
OUTRO = _item("2", "110.199,6400", (ADD, "SP", "129595,7100"), (NIVA, "DF", "99573,6100"), (R2, "RJ", "101429,6000"))
JUCERJA = (TOPO + _item("2", "89.531,5767", (ADD, "SP", "86397,1400"), (NIVA, "DF", "89988,7500"), (R2, "RJ", "92208,8400")) + OUTRO + OUTRO
           + _item("1", "323.614,2000", (ADD, "SP", "297642,6000"), (NIVA, "DF", "378000,0000"), (R2, "RJ", "295200,0000")))
REAGENTE = TOPO + _item("2880", "58,0000", ("IMPORT-MED COMERCIAL LTDA - ME", "RJ", "58,0000"),
                        ("NºPREGÃO:312023- UASG:250059- MINISTÉRIO DA SAÚDE - IMPORT-MED\nCOMERCIAL LTDA -17.047.691/0001-81 - 07/2023", "---", "38,9900"),
                        ("PMH - PRODUTOS MEDICOS HOSPITALARES LTDA", "DF", "75,0000"), rotulo="MEDIANA")


def _quadro(nome, lance, lote=1):
    return {("PE 012/24", lote): {"placar": {"a": {}, "b": {}}, "vencedor": {"nome": nome, "cnpj": None, "lance": lance}}}


def test_mapa_le_quantidade_cotantes_e_referencia():
    i = CV.mapa(JUCERJA)
    assert [x["qtd"] for x in i] == [2, 2, 2, 1] and i[0]["cotantes"][2] == (R2, 92208.84)
    assert round(sum(x["qtd"] * x["referencia"] for x in i), 2) == 943475.91      # o «Valor Total» impresso na tela
    assert CV.mapa("Mapa comparativo de lances") is None


def test_positivo_lance_acima_da_propria_cotacao():
    r = CV.comparar(_quadro(R2, 942500.0), [("78534938", "Mapa", JUCERJA)])
    assert (r["cotou"], r["situacao"], r["razao"], r["cotantes"], r["doc"]) == (885336.08, "acima", 1.0646, 3, "78534938")


def test_lance_igual_a_cotacao():
    assert CV.comparar(_quadro(R2, 885336.0), [("1", "Mapa", JUCERJA)])["situacao"] == "igual"


def test_negativo_disputa_baixou_o_preco():
    r = CV.comparar(_quadro("IMPORT-MED COMERCIAL LTDA - ME", 146880.0), [("72164869", "Mapa", REAGENTE)])
    assert (r["cotou"], r["situacao"]) == (167040.0, "abaixo")


def test_mensagem_solta_sem_numero_do_pregao_nao_e_outro_lote():
    solto = {(None, 1): {"placar": {}}}
    assert CV.comparar({**solto, **_quadro(R2, 942500.0)}, [("1", "Mapa", JUCERJA)])["situacao"] == "acima"
    assert CV.comparar({(None, 2): {"placar": {}}, **_quadro(R2, 942500.0)}, [("1", "Mapa", JUCERJA)]) is None


def test_preco_de_outro_pregao_sem_uf_nao_e_cotacao():
    assert [n for n, _ in CV.mapa(REAGENTE)[0]["cotantes"]] == ["IMPORT-MED COMERCIAL LTDA - ME", "PMH - PRODUTOS MEDICOS HOSPITALARES LTDA"]


def test_sem_base_para_comparar_devolve_none():
    m = [("1", "Mapa", JUCERJA)]
    assert CV.comparar(_quadro("STOBTECH SOLUÇÕES LTDA", 1760000.0), m) is None                     # não cotou
    assert CV.comparar({**_quadro(R2, 1.0), **_quadro(R2, 2.0, lote=2)}, m) is None                 # item de qual lote?
    assert CV.comparar(_quadro(R2, 942500.0), []) is None
    falta = JUCERJA + _item("1", "10,0000", (ADD, "SP", "10,0000"))
    assert CV.comparar(_quadro(R2, 942500.0), [("1", "Mapa", falta)]) is None                       # não cotou um dos itens


def test_o_julgamento_grava_a_comparacao():
    from tests.test_sessao_siga import LOTE, VENC
    v = VENC.replace("PE 003/25", "PE 016/24").replace("25 - OUTRA LTDA", "1 - ALFA COMERCIO LTDA")
    mapa = TOPO + _item("1", "9.000.000,0000", ("ALFA COMERCIO LTDA", "RJ", "9000000,0000"))
    _, r = J.julgar([("1", "tela", LOTE), ("2", "vencedores", v), ("3", "mapa", mapa)])
    assert r["cotacao_vencedora"]["situacao"] == "abaixo" and r["cotacao_vencedora"]["cotou"] == 9000000.0
    _, r = J.julgar([("1", "tela", LOTE), ("2", "vencedores", v)])
    assert r["cotacao_vencedora"] is None
