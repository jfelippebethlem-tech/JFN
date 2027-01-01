# -*- coding: utf-8 -*-
"""cobertura_cobrada_sem_data — plantões de cobertura cobrados a mais que as datas anotadas na própria planilha, e mais plantões que dias no ciclo. Pessoas e CPF fictícios."""
from compliance_agent.padroes import cobertura_cobrada_sem_data as P

CAB = ("Unidade | CPF | Data de Nascimento | Nome | Admissão | Demissão | Função | Escala | Lotação | Salário ($) | Custo ($) | Dias não ocupados | Descontos (R$) | Extras | "
       "Horas Extras (R$) | Valor Faturado (R$)\n")
NOMES = ("ALFA", "BETA", "GAMA", "DELTA", "SIGMA", "OMEGA", "KAPA", "LAMBDA", "ZETA", "TETA", "IOTA", "PSI", "RO", "TAU")


def _cpf(n):
    d = f"{100200300 + 7 * n:09d}"
    for k in (9, 10):
        d += str(sum(int(d[i]) * (k + 1 - i) for i in range(k)) * 10 % 11 % 10)
    return d


def _linha(n, *numeros, escala="ESCALA 12H X 36H - NOTURNO", nome=None):
    return f"HX | {_cpf(n)} | 1980-01-01 00:00:00 | {nome or 'PESSOA ' + NOMES[n]} | 13/03/2023 | PORTEIRO | {escala} | HX | 1800.0 | " + " | ".join(str(x) for x in numeros) + "\n"


def _extra(n, q, custo=4800.0, um=300.0, **k):
    return _linha(n, custo, float(q), q * um, custo + q * um, **k)


def _nota(n, *datas, motivo="PLANTAO VAGO"):
    return f"PESSOA {NOMES[n]} | ({' + '.join(datas)}) {motivo}\n"


D = [f"{d:02d}/07" for d in range(1, 21)]
OUTROS = [_extra(n, 2) for n in range(5)]
NOTAS = [_nota(n, "22/06", "04/07") for n in range(5)]
CHEIOS = [_linha(n, 4800.0, 4800.0) for n in range(5, 12)]


def _plan(linhas=(), notas=(), mes="JULHO/2024"):
    return f"Planilha de medição - HOSPITAL X - {mes}\n" + CAB + "".join([*CHEIOS, *OUTROS, *linhas]) + "Total Geral | 12 | 57600.0\n" + "".join([*NOTAS, *notas])


def _julgar(*a, mes_do_processo=None, **k):
    return P.julgar(P.ler(_plan(*a, **k)), mes_do_processo)


def test_le_a_linha_e_conta_as_datas_da_mesma_pessoa():
    r = P.ler(_plan([_linha(12, 4800.0, 1, 300.0, 3, 900.0, 5400.0)], [_nota(12, "24/06", "27/06") + _nota(12, "01/07", motivo="FÉRIAS")]))
    assert r["mes"] == "07/2024" and r["nao_lidas"] == 0 and len(r["linhas"]) == 13
    assert r["linhas"][-1] == {"custo": 4800.0, "desconto": 300.0, "extra": 900.0, "qtd": 3.0, "datas": 3}


def test_positivo_dezenove_coberturas_com_quatro_datas():
    r = _julgar([_extra(12, 19)], [_nota(12, "24/06", "27/06", "29/06", "01/07")])
    assert r["grau"] == "forte" and (r["sem_data"], r["valor"]) == (15, 4500.0)
    assert r["acima_do_ciclo"] == 1 and r["maior"] == 35


def test_medio_faltam_cinco_datas_ou_passa_dos_dias_com_as_datas_todas():
    assert _julgar([_extra(12, 7)], [_nota(12, *D[:2])])["grau"] == "medio"
    r = _julgar([_extra(12, 16)], [_nota(12, *D[:16])])      # 16 da escala + 16 anotados = 32 em ciclo de 31
    assert r["grau"] == "medio" and r["sem_data"] == 0 and r["acima_do_ciclo"] == 1


def test_fraco_duas_datas_a_menos():
    assert _julgar([_extra(12, 4)], [_nota(12, *D[:2])])["grau"] == "fraco"


def test_negativo_datas_bastam_em_qualquer_grafia():
    assert _julgar([_extra(12, 4)], [_nota(12, *D[:4])]) is None
    assert _julgar([_extra(12, 4)], ["PESSOA RO | SOLICITAÇÃO DIAS 04, 08, 12 E 16/07\n"]) is None
    assert _julgar([_extra(12, 3)], ["PESSOA RO | (23/050 - LIC MED) // (24/06) VAGO // (28/06) FÉRIAS\n"]) is None


def test_negativo_intervalo_de_datas_nao_se_conta():
    assert _julgar([_extra(12, 9)], ["PESSOA RO | (01/07 A 17/07) FÉRIAS\n"]) is None


def test_negativo_diarista_um_plantao_de_fim_de_semana_vale_varios_dias():
    assert _julgar([_extra(12, 6, custo=6600.0, escala="DIARISTA 30H")], [_nota(12, "06/07")]) is None


def test_negativo_sem_anotacao_da_pessoa_nao_ha_o_que_comparar():
    assert _julgar([_extra(12, 9)]) is None


def test_negativo_homonimo_na_mesma_planilha():
    assert _julgar([_extra(12, 9, nome="PESSOA RO"), _extra(13, 9, nome="PESSOA RO")], [_nota(12, *D[:2])]) is None


def test_nome_da_anotacao_que_segue_a_ultima_linha_nao_e_o_dono_dela():
    t = _plan([_extra(12, 7), _linha(13, 4800.0, 4800.0)], [_nota(12, *D[:2])]).replace("Total Geral | 12 | 57600.0\n", "").replace("".join(NOTAS), "")
    assert P.julgar(P.ler(t))["sem_data"] == 5


def test_cpf_digitado_igual_em_duas_pessoas_nao_esconde_a_anotacao():
    outra = _linha(12, 9000.0, 9000.0, nome="PESSOA TAU")
    assert _julgar([outra, _extra(12, 7)], [_nota(12, *D[:2])])["sem_data"] == 5


def test_negativo_linha_repetida_em_outra_aba_conta_uma_vez():
    assert _julgar([_extra(12, 7)] * 3, [_nota(12, *D[:2])])["sem_data"] == 5


def test_negativo_ciclo_de_21_a_20_tem_os_dias_do_mes_anterior():
    notas = [_nota(12, *D[:15])]
    assert _julgar([_extra(12, 15)], notas, mes="JUNHO/2025") is None      # 31 plantões; de 21/05 a 20/06 há 31 dias
    assert _julgar([_extra(12, 15)], notas, mes="2024", mes_do_processo="03/2023") is None


def test_negativo_planilha_mal_lida_ou_sem_coluna_de_extras():
    ruins = [_linha(13, 4800.0, 1, 2, 3, 700.0 + k) for k in range(3)]
    assert _julgar([_extra(12, 19), *ruins], [_nota(12, "24/06")]) is None
    assert P.ler("Nome | CPF | Salário | Valor Faturado\n" + _linha(0, 4800.0, 4800.0)) is None


def test_mes_do_papel_ignora_a_assinatura():
    assert P.mes_do_papel("Atesto os serviços de junho de 2024. Documento assinado eletronicamente, Decreto de abril de 2022") == "06/2024"
    assert P.mes_do_papel("serviços de junho de 2024 e de julho de 2024") is None


def test_frase_sem_nome_nem_cpf():
    t = _plan([_extra(12, 19)], [_nota(12, "24/06", "27/06")])
    f = P._frase({**P.julgar(P.ler(t)), "doc": "doc 20 (1)"})
    assert "PESSOA" not in f and _cpf(12) not in f and "R$ 5.100,00" in f


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert "cobertura_cobrada_sem_data" in R.ASSUNTO["X2"]
