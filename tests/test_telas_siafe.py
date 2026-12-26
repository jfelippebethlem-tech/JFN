# -*- coding: utf-8 -*-
"""Telas do SIAFE lidas por código: campo pelo rótulo, citação literal, valor conferido pelo extenso, nada adivinhado."""
import pytest

from compliance_agent import telas_siafe as T

OB = """Governo do Estado do Rio de Janeiro
Ordem Bancária Orçamentária
TIPO 12
Encerrado até Novembro
Identificação
UG Emitente
Documento
Emissão
133100 - ITERJ
2025OB00901
30/12/25
UG Liquidante
UG Pagadora
133100 - ITERJ
133100 - ITERJ
Valor por Extenso
Valor
C e n t o e d o i s m i l e n o v e c e n t o s e d o i s r e a i s e o i t e n t a e n o v e c e n t a v o s
102.902,89
Detalhamento
Nota Liquidação
2025NL00623
Nota de Empenho
2025NE00669
Credor
11222333000181 - EMPRESA FICTICIA LTDA
Competência
12/2025
Processo
SEI-999001/000001/2026
Observação
Serviço de limpeza de novembro.
Registro de Envio
Data de Envio
30/12/25
Status de Envio
Processado e Pago
Data de retorno
06/01/26
Programação de Desembolso
Documento
2025PD01005
Emissão
29/12/25
Emitido/contabilizado por FULANO em 30/12/25 às 09:37.
SIAFE-Rio / SEFAZ-RJ
Página 1/1
"""


def _campos(texto):
    (t,) = T.telas(texto)
    return t.campos, t


def test_ob_inteira_com_citacao_literal():
    c, t = _campos(OB)
    assert t.completa and T.so_telas(OB)
    assert {k: c[k] for k in ("numero", "ug", "emissao", "valor", "nl", "ne", "pd", "status", "envio", "retorno", "competencia")} == {
        "numero": "2025OB00901", "ug": "133100", "emissao": "30/12/2025", "valor": "102.902,89", "nl": "2025NL00623", "ne": "2025NE00669",
        "pd": "2025PD01005", "status": "Processado e Pago", "envio": "30/12/2025", "retorno": "06/01/2026", "competencia": "12/2025"}
    assert c["credor"] == "11.222.333/0001-81"
    for f in T.fatos(OB):
        assert OB[f["inicio"]:f["fim"]] == f["citacao"]


def test_valor_que_nao_bate_com_o_extenso_nao_vira_fato_e_o_documento_volta_a_ia():
    ruim = OB.replace("102.902,89", "102.902,98")
    c, t = _campos(ruim)
    assert "valor" not in c and not t.completa and not T.so_telas(ruim) and T.fatos(ruim) == []


@pytest.mark.parametrize("numero,extenso,ok", [
    ("80.000.000,00", "Oitenta milhões de reais", True), ("6,04", "S e i s r e a i s e q u a t r o c e n t a v o s", True),
    ("1.780.956,00", "Hum milhão e setecentos e oitenta mil e novecentos e cinquenta e seis reais", True),
    ("100,00", "Cem reais", True), ("5.265,01", "Cinco mil e duzentos e sessenta e cinco reais e um centavo", True),
    ("0,50", "Cinquenta centavos", True), ("1.000,00", "Hum mil reais", True), ("1.001,00", "Hum mil reais", False)])
def test_extenso(numero, extenso, ok):
    assert T.extenso_confere(numero, extenso) is ok


def test_mes_na_frente_e_data_duvidosa():
    us = OB.replace("30/12/25", "12/30/25").replace("29/12/25", "12/29/25").replace("06/01/26", "1/6/26")
    c, _ = _campos(us)
    assert c["emissao"] == "30/12/2025" and c["retorno"] == "06/01/2026"
    mista = OB.replace("2025OB00901\n30/12/25", "2025OB00901\n12/30/25")      # as duas ordens na mesma tela: não se decide
    c, t = _campos(mista)
    assert "emissao" not in c and not t.completa


def test_cpf_do_credor_nao_vira_fato():
    fs = T.fatos(OB.replace("11222333000181 - EMPRESA FICTICIA LTDA", "12345678900 - FULANO DE TAL"))
    assert not any("12345678900" in f["citacao"] + f["valor"] for f in fs) and any(f["valor"] == "FULANO DE TAL" for f in fs)


def test_resto_de_texto_ou_despacho_citando_ob_nao_dispensa_a_leitura():
    assert not T.so_telas(OB + "\nDespacho: " + "glosar a parcela por falta de atesto do fiscal do contrato. " * 5)
    assert T.telas("Encaminho a Ordem Bancária 2025OB00901, no valor de R$ 102.902,89.") == []


def test_pagina_escrita_varias_vezes_nao_mistura_duas_obs():
    outra = OB.replace("2025OB00901", "2025OB00902").replace("2025PD01005", "2025PD01006")
    pagina = OB[OB.index("Processo\nSEI"):] + outra
    corte = pagina.index("UG Liquidante")                       # a cópia para no meio da 2ª OB e a página recomeça
    texto = OB[:OB.index("Processo\nSEI")] + "\f" + pagina[:corte] + pagina
    ts = T.telas(texto)
    assert [(t.campos["numero"], t.campos.get("pd")) for t in ts] == [("2025OB00901", "2025PD01005"), ("2025OB00902", "2025PD01006")]


def test_numero_partido_entre_paginas_nao_para_a_leitura_e_volta_a_ia():
    t = OB.replace("133100 - ITERJ\n2025OB00901", "133100 - ITERJ\n\f2025OB00901", 1)
    assert t != OB and [x.completa for x in T.telas(t)] == [False] and not T.fatos(t) and not T.so_telas(t)


def test_tabela_da_tela_entra_inteira_em_bloco_literal():
    texto = OB.replace("Observação\n", "Retenções\nIRRF TERCEIROS\n1.543,54\nISS\n2025NE00669\n5.145,14\n15/12/2025\nObservação\n")
    fs = [f for f in T.fatos(texto) if f["descricao"] == "Retenções da ordem bancária 2025OB00901"]
    assert len(fs) == 1 and all(x in fs[0]["citacao"] for x in ("1.543,54", "5.145,14", "15/12/2025"))
    assert all(texto[f["inicio"]:f["fim"]] == f["citacao"] and len(f["citacao"]) <= 300 for f in T.fatos(texto))


def test_nl_que_reduz_e_ug_com_letras_espacadas():
    nl = """Governo do Estado do Rio de Janeiro
Nota de Liquidação
Identificação
Unidade Gestora
Documento
Emissão
3 2 4 2 0 0 - F . F I C T I C I O
2026NL00157
19/03/26
Valor Bruto
Valor Líquido
0,00
-360,00
Tipo de Alteração
Documento Alterado
Anulação
2026NL00130
Detalhamento
SIAFE-Rio / SEFAZ-RJ
"""
    c, t = _campos(nl)
    assert t.completa and (c["ug"], c["valor"], c["liquido"], c["alterada"]) == ("324200", "0,00", "-360,00", "2026NL00130")
