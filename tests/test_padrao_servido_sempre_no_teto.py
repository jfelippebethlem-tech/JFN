# -*- coding: utf-8 -*-
"""servido_sempre_no_teto — a quantidade diária de refeições sai igual todo dia, no teto do contrato, e o contrato manda pagar só o que foi servido."""
from compliance_agent.padroes import servido_sempre_no_teto as P


def _form(*qs, campo="ofertada"):
    return "\n".join(f"RELATÓRIO DIÁRIO\nCafé da Manhã\nHorário de início: 06:00\nHorário de Término: 09:00\nQuantidade {campo}: {q}\nValor Total: 2.200,00" for q in qs)


def _mes(f, dias=31, fim=(6, 0), primeiro=4):
    """Quadro do mês, um número por linha, como sai do PDF: `f(d)` dá as colunas do dia; fim de semana vem com a palavra."""
    out = ["DIA", "CAFÉ DA MANHÃ", "VALOR VENDA DIÁRIA"]
    for d in range(1, dias + 1):
        out.append(str(d))
        if (d + primeiro - 1) % 7 in fim:
            out += ["SABADO", "-", "R$"]
        else:
            out += [*(str(x) for x in f(d)), "2.200,00", "R$"]
    return "\n".join([*out, "QUANTIDADE TOTAL", "5.250", "VALOR TOTAL R$", "46.200,00"])


def test_le_o_formulario_e_ignora_campo_em_branco_e_data():
    t = _form(250, 250) + "\nQuantidade ofertada:  \nValor Total:\nQuantidade ofertada:\n01/12/2025\nQuantidade ofertada: 1.000"
    assert P.formularios(t) == [(250,), (250,), (1000,)]


def test_le_o_quadro_do_mes():
    r = P.quadro_diario(_mes(lambda d: (250,)))
    assert len(r) == 23 and set(r[:-1]) == {(250,)}          # o último dia leva o total do rodapé; `julgar` o tira


def test_le_o_quadro_com_data_e_varias_colunas():
    t = "DESJEJUM\nALMOÇO\nJANTAR\nTOTAL\n" + "\n".join(f"segunda-feira\n{d}/1/2026\n1000\n1000\n1000\n3000" for d in range(1, 32)) + "\n0\n21000\n21000"
    assert P.quadro_diario(t) == [(1000, 1000, 1000, 3000)] * 31
    t = "| DATA | A | B |\n" + "\n".join(f"| {d:02d}/fev | quinta-feira | 500 | 250 |" for d in range(1, 29))
    assert P.quadro_diario(t) == [(500, 250)] * 28


def test_numero_do_dia_repetido_entre_colunas_sai():
    t = "\n".join(f"{d}\n500\n0\n{d}\n500\n{d}\n500" for d in range(1, 31))
    assert P.quadro_diario(t) == [(500, 0, 500, 500)] * 30


def test_positivo_todo_dia_igual():
    j = P.julgar(P.quadro_diario(_mes(lambda d: (250,))))
    assert j == {"dias": 22, "quantidades": [250], "total": 5500}


def test_positivo_formularios_de_duas_unidades():
    j = P.julgar(P.formularios(_form(*[250] * 20, *[500] * 20)), por_coluna=False)
    assert j == {"dias": 40, "quantidades": [250, 500], "total": 15000}


def test_positivo_com_unidade_fechada_num_dia_coluna_miuda_e_total_no_rodape():
    dias = [(500, 250, d % 4) for d in range(20)] + [(0, 250, 1), (10000, 5000, 30)]
    assert P.julgar(dias) == {"dias": 21, "quantidades": [500, 250], "total": 15250}


def test_negativo_contagem_que_varia():
    assert P.julgar(P.quadro_diario(_mes(lambda d: (250 - d % 7 * 3,)))) is None
    assert P.julgar(P.quadro_diario(_mes(lambda d: (1000, 900 + d, 300)))) is None


def test_negativo_poucos_dias_ou_quantidade_pequena():
    assert P.julgar([(250,)] * 9) is None
    assert P.julgar([(20,)] * 30) is None          # lanche de plantão de efetivo fixo


def test_sequencia_de_numeros_que_nao_e_mes():
    assert P.quadro_diario("1\n250\n2\n250\n3\n250") == []
    assert P.quadro_diario("sem nada") == []


def test_diario_de_obra_que_cita_refeicao_nao_e_controle_de_refeitorio():
    assert P.fala_de_refeitorio("CONTROLE DIÁRIO\nALMOÇO\nJANTAR\n1\n500") and P.fala_de_refeitorio("Quantidade ofertada: 500 refeições")
    assert not P.fala_de_refeitorio("DIÁRIO DE OBRAS\nITEM: REFEICAO CONFORME CONVENCAO DO TRABALHO PARA CONSTRUCAO CIVIL\nCAFE DA MANHA")


def test_clausula_que_manda_pagar_so_o_servido():
    t = "20.3 Serão pagos somente os kits efetivamente servidos, registrados e atestados pela fiscalização"
    assert "efetivamente servidos" in P.clausula(t)
    assert "efetivamente fornecidos" in P.clausula("17.2.5. Pagar somente pelos kits de café da manhã efetivamente\nfornecidos, mediante nota")
    assert P.clausula("os serviços efetivamente prestados serão fiscalizados") is None


def test_grau_forte_so_com_a_clausula():
    j = P.julgar([(250,)] * 22)
    assert P.grau([j], "trecho") == "forte" and P.grau([j], None) == "medio"


def test_montar_diz_documento_quantidade_e_regra():
    b = {"processo": "SEI-1/2026", "quadros": [{"dias": 20, "quantidades": [1000, 500], "total": 30000, "doc": "doc 7 (9)"}, {"dias": 25, "quantidades": [1000], "total": 25000, "doc": "doc 8 (10)"}],
         "regra": ("doc 1 (2)", "pagamento pelo quantitativo efetivamente servido"), "quadros_lidos": 3}
    a = P.montar(b)
    assert a["grau"] == "forte" and a["prova"].startswith("doc 8 (10): 1.000 refeições") and "2 de 3 quadros" in a["prova"] and "doc 7 (9)" in a["prova"] and "efetivamente servido" in a["prova"]


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert P.ID in R.ASSUNTO["X2"] and P.ID in R.ASSUNTO["X5"]
