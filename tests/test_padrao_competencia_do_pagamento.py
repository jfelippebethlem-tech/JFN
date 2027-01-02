# -*- coding: utf-8 -*-
"""competencia_do_pagamento — mês pago duas vezes e serviço de ano anterior fora da DEA. Históricos copiados de OB reais; CNPJ fictício."""
from compliance_agent.padroes import competencia_do_pagamento as D

A = "11111111000191"


def _ob(num, data, comp, hist="", valor=166023.50, nl=None, ug="210700", tipo="Orçamentária"):
    return {"numero_ob": num, "ug": ug, "data": data, "nl": nl or "NL" + num, "credor": A, "nome": "Alfa", "competencia": comp,
            "processo": "SEI-030002/000001/2024", "tipo_ob": tipo, "valor": valor, "historico": hist}


SERIE = [_ob("S1", "05/09/2024", "08/2024"), _ob("S2", "05/11/2024", "10/2024")]
NF25 = "LIQUIDAÇÃO DO (S)  DOCUMENTO (S)  25 CONFORME PROCESSO Prestação de serviços de limpeza"


def _dobra(a, b, outras=SERIE):
    r = [D.mes_dobrado(x, y, s) for x, y, s in D.pares_iguais([a, b, *outras]) if x["numero_ob"] == a["numero_ob"]]
    return r[0] if r else None


def test_positivo_mesma_nota_paga_duas_vezes_com_a_serie_completa():
    grau, motivo = _dobra(_ob("1", "08/10/2024", "09/2024", NF25), _ob("2", "12/11/2024", "09/2024", NF25))
    assert grau == "medio" and "nota fiscal 25" in motivo


def test_mes_vizinho_faltando_e_texto_copiado_fica_fraco():
    """SEI-030002/011202/2024: a 2ª OB repete «documento 25» e «09/2024», mas os autos mostram o acompanhamento de outubro."""
    grau, _ = _dobra(_ob("1", "08/10/2024", "09/2024", NF25), _ob("2", "05/11/2024", "09/2024", NF25), SERIE[:1])
    assert grau == "fraco"


def test_negativo_o_historico_distingue_os_dois_pagamentos():
    a, b = "08/10/2024", "12/11/2024"
    for x, y in [("Pagamento das notas fiscais 45 e 46, referente", "Pagamento das NFs: 47 e 48 referente"),
                 ("PAGAMENTO DA NOTA FISCAL 50349 - JANEIRO/2024", "PAGAMENTO DA NOTA FISCAL 50369 - FEVEREIRO/2024"),
                 ("9ª Parcela do Programa", "10ª Parcela do Programa"),
                 ("CONTRATO 276/2024 - UNIDADE HMHS", "CONTRATO 276/2024 - UNIDADE HEAT")]:
        assert _dobra(_ob("1", a, "09/2024", x), _ob("2", b, "09/2024", y)) is None


def test_negativo_mesmo_dia_mesma_liquidacao_e_tres_iguais():
    assert _dobra(_ob("1", "08/10/2024", "09/2024", NF25), _ob("2", "08/10/2024", "09/2024", NF25)) is None
    assert _dobra(_ob("1", "08/10/2024", "09/2024", NF25, nl="N"), _ob("2", "12/11/2024", "09/2024", NF25, nl="N")) is None
    assert _dobra(_ob("1", "08/10/2024", "09/2024", NF25), _ob("2", "12/11/2024", "09/2024", NF25),
                  [*SERIE, _ob("3", "12/12/2024", "09/2024", NF25)]) is None


def test_repasse_de_janeiro_rotulado_dezembro_nao_e_duplicidade():
    """SEI-080001/005089/2022: 12/2024 aparece duas vezes e 01/2025, nenhuma."""
    outras = [_ob("S1", "08/11/2024", "11/2024"), _ob("S2", "06/02/2025", "02/2025")]
    assert _dobra(_ob("1", "16/12/2024", "12/2024"), _ob("2", "09/01/2025", "12/2024", "repasse"), outras) is None


def test_historico_le_lista_de_notas_sem_confundir_valor_empenho_e_contrato():
    h = D.ler_historico("NF: 1455(R$77.319,07) , 1456(R$318.485,92) e 1457 (R$99.833,75) EMITIDAS 09/10/2025 - Contrato 57/2023")
    assert h["notas"] == {1455, 1456, 1457}
    assert D.ler_historico("PAGAMENTO DO (S)  DOCUMENTO (S)  2025NE10581 CONFORME PROCESSO")["notas"] == set()
    assert D.ler_historico("DOCUMENTO (S)  126411118 CONFORME PROCESSO; Campanha Rio Nota 10")["notas"] == set()
    assert D.ler_historico("COMPETENCIA 01/2025 - MES FEVEREIRO/2025")["meses"] == {2025 * 12, 2025 * 12 + 1}


def test_ano_anterior_fora_da_dea():
    o = _ob("1", "21/03/2025", "11/2024", "NF 9 - serviço de novembro/2024")
    assert D.ano_anterior(o, 2025, "39")[0] == "medio"
    assert D.ano_anterior({**o, "historico": "limpeza"}, 2025, "39")[0] == "fraco"
    assert D.ano_anterior({**o, "historico": "limpeza"}, 2025, "30") is None
    assert D.ano_anterior({**o, "historico": "repactuação de novembro/2024"}, 2025, "39")[0] == "fraco"
    assert D.ano_anterior({**o, "competencia": "12/2024", "historico": "mês 12/2024"}, 2025, "39")[0] == "fraco"


def test_negativo_ano_anterior():
    o = _ob("1", "21/02/2025", "01/2024", "CONTRATO 276/2024 - COMPETENCIA 01/2025 - UNIDADE HMHS")
    assert D.ano_anterior(o, 2025, "34") is None                                # SEI-080002/003678/2025: só o ano foi digitado errado
    o = _ob("1", "21/03/2025", "11/2024", "serviço de novembro/2024")
    assert D.ano_anterior(o, 2025, "92") is None and D.ano_anterior(o, 2024, "39") is None      # DEA; empenho do próprio ano
    assert D.ano_anterior({**o, "tipo_ob": "RPP"}, 2025, "39") is None
    assert D.ano_anterior({**o, "historico": "assistência financeira complementar, piso da enfermagem"}, 2025, "34") is None


def test_numero_do_contrato_nao_e_mes_de_servico():
    """SEI-030001/007991/2026: a 2ª OB repete «documento 112», mas paga agosto; o «06/2025» comum às duas é o número do contrato."""
    t = "DOCUMENTO (S)  112 CONFORME PROCESSO refeições, Contrato nº 06/2025, competência ({}/2026)."
    assert D.ler_historico(t.format("junho"))["meses"] == {2026 * 12 + 5}
    assert D.ler_historico("3º T.A ao Termo de Credenciamento 012/2022")["meses"] == set()
    assert _dobra(_ob("1", "08/10/2024", "09/2024", t.format("junho")), _ob("2", "12/11/2024", "09/2024", t.format("agosto"))) is None


def test_restituicao_de_glosa_nasce_depois():
    o = _ob("1", "06/05/2024", "10/2023", "Restituição de glosa referente a outubro de 2023")
    assert D.ano_anterior(o, 2024, "39")[0] == "fraco"


def test_ob_com_guia_de_devolucao_nao_forma_par():
    """SEI-040014/038006/2025: a 1ª OB tem a 2025GD00147 e a 2ª é a reemissão."""
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (credor, ug_emitente, competencia, valor, nl, gd)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?, 'u', '07/2025', 12000, ?, ?)",
                    [(A, "1", "2025GD00147"), (A, "2", ""), ("2" * 14, "1", "OB já encaminhada ao banco"), ("2" * 14, "2", None)])
    assert con.execute(D._SQL_PARES.format(paga="1=1"), (1,)).fetchall() == [("2" * 14, "u")]


def test_sem_nota_nos_dois_historicos_nao_e_achado():
    """Três pares assim conferidos nos autos, nenhum repetido: Buzzline (parcelas do mesmo evento), Funrio (4ª e 5ª parcelas), Ferreiras Up (notas 81 e 84/85)."""
    assert _dobra(_ob("1", "08/10/2024", "09/2024", NF25), _ob("2", "12/11/2024", "09/2024", "prestação sob demanda")) is None
    assert _dobra(_ob("1", "08/10/2024", "09/2024"), _ob("2", "12/11/2024", "09/2024")) is None


def test_nota_com_ponto_de_milhar_e_nota_paga_em_partes():
    assert D.ler_historico("SEGURANÇA PATRIMONIAL. NF 20.584.")["notas"] == {20584}
    a, b = "08/10/2024", "12/11/2024"
    for x, y in [("PAGAMENTO DA NF 003582", "PAGAMENTO DA NF 003582 OBS: A NF 003582 ESTÁ SENDO PAGA COM 2 NLS"),
                 ("PAGAMENTO DA NOTA FISCAL 635295 - COMPLEMENTO", "PAGAMENTO DA NOTA FISCAL 635295 - PARTE CONFORME PROCESSO")]:
        assert _dobra(_ob("1", a, "09/2024", x), _ob("2", b, "09/2024", y)) is None


def test_valor_avulso_nao_precisa_da_serie_completa():
    """SEI-350005/010030/2024 × 005570/2024: conserto de viatura sob demanda, valor que só aparece nessas duas OB, mesmas notas 160 e 164."""
    nf = "PD DO (S)  DOCUMENTO (S)  164, 160 CONFORME PROCESSO manutenção por demanda"
    outras = [_ob(c, "05/06/2024", c, valor=50211.61) for c in ("04/2024", "06/2024", "08/2024")]
    assert _dobra(_ob("1", "17/09/2024", "07/2024", nf, 18536.53), _ob("2", "30/09/2024", "07/2024", nf, 18536.53), outras)[0] == "medio"


def test_liquidacoes_feitas_juntas_sao_partes_da_mesma_nota():
    """SEI-270006/017896/2024: 2024NL03472 e 2024NL03473, duas turmas da mesma nota."""
    assert _dobra(_ob("1", "08/10/2024", "09/2024", NF25, nl="2024NL03473"), _ob("2", "12/11/2024", "09/2024", NF25, nl="2024NL03472")) is None


def test_valor_avulso_com_o_mes_seguinte_faltando_continua_fraco():
    """SEI-030002/011202/2024 de novo, com o valor mudando de mês a mês: falta 10/2024, logo o texto pode ter sido copiado."""
    outras = [_ob("S1", "05/07/2024", "06/2024", valor=150000.0)]
    assert _dobra(_ob("1", "08/10/2024", "09/2024", NF25), _ob("2", "05/11/2024", "09/2024", NF25), outras)[0] == "fraco"
