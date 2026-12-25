# -*- coding: utf-8 -*-
"""Camada determinística do funil (pericia_regras): cada regra com controle POSITIVO e NEGATIVO, e a regra-mãe
de honestidade (insumo ausente = INDISPONÍVEL, nunca 'sem sinal'; ausência de peça nunca é bandeira — R1)."""
from datetime import date

import pytest

from compliance_agent import pericia_regras as PR


def F(tipo, valor, descricao, citacao, doc="sei:1"):
    return {"doc_id": doc, "tipo": tipo, "valor": valor, "descricao": descricao, "citacao": citacao}


def test_datas_e_valores_em_formato_dos_autos():
    assert PR.data_de("19/12/2025") == date(2025, 12, 19)
    assert PR.data_de("07 de novembro de 2024") == date(2024, 11, 7)
    assert PR.data_de("Janeiro/2026") is None            # competência não é data: não se chuta o dia
    # 29/11/2026: 1.711 de 15.776 datas verificadas do E8 vêm com ano de 2 dígitos (NE do SIAFE: «09/10/26»)
    assert PR.data_de("09/10/26") == date(2026, 10, 9)
    assert PR.data_de("emitida em 06/11/24 para DRA") == date(2024, 11, 6)
    assert PR.data_de("31/12/98") == date(1998, 12, 31)  # aa acima do ano corrente + 1 → século passado
    assert PR.data_de("processo 12/34/567") is None       # não casa pedaço de número maior
    assert PR.data_de("1/2/345") is None
    assert PR.data_de("31/02/26") is None                 # data impossível não vira data
    assert PR.valor_de("R$ 1.127.083,91") == 1127083.91
    assert PR.valor_de("sem valor") is None               # ausência ≠ 0


@pytest.mark.parametrize("texto,valor", [
    ("R$ 15000,00", 15000.0), ("R$24384,34", 24384.34), ("1127083,91", 1127083.91),          # sem ponto de milhar
    ("R$ 341,785.47", 341785.47), ("16,360,472.80", 16360472.80), ("R$ 7.90", 7.90),         # planilha em inglês
    ("12000,0000", 12000.0), ("R$ 65.625,015", 65625.015), ("0,87", 0.87), ("R$ 1.518,00 (mensal)", 1518.0),
    ("12.10.2026", None), ("1.234", None), ("item 3.10 do edital", None), ("1,234", None)])
def test_valor_e_lido_inteiro_em_qualquer_grafia(texto, valor):
    """25/12/2026: 3.531 fatos sem ponto de milhar e 30.906 em grafia inglesa eram lidos pelo pedaço."""
    assert PR.valor_de(texto) == valor


# ── R_REGIME ──
def test_regime_positivo_14133_pela_citacao():
    r, lei = PR.regime([F("fundamento", "", "fundamento", "com fundamento no art. 75, II, da Lei nº 14.133, de 2021")])
    assert lei == "14133" and r.estado == PR.VERIFICADO and r.sinal is False


def test_regime_negativo_sem_citacao_nem_data_e_indisponivel():
    r, lei = PR.regime([F("valor", "R$ 10,00", "valor", "R$ 10,00")])
    assert lei is None and r.sinal is None and r.estado == PR.INDISPONIVEL


def test_regime_duas_leis_citadas_nao_e_bandeira_e_premissa_indeterminada():
    r, lei = PR.regime([F("fundamento", "", "f", "nos termos da Lei 8.666/93"),
                        F("fundamento", "", "f", "nos termos da Lei 14.133/2021")])
    assert lei is None and r.sinal is None and r.estado == PR.INDISPONIVEL


# ── R_DISPENSA_TETO ──
def _disp(valor, data="10/03/2024"):
    return [F("fundamento", "", "f", "dispensa de licitação com base no art. 75, II, da Lei 14.133/2021"),
            F("valor", valor, "Valor global da contratação", f"valor global de {valor}"),
            F("data", data, "Data de assinatura do contrato", f"Rio de Janeiro, {data}")]


def test_dispensa_positivo_acima_do_teto():
    r = PR.dispensa_teto(_disp("R$ 900.000,00"), "14133")
    assert r.sinal is True and r.estado == PR.VERIFICADO and r.precisa_efeito


def test_dispensa_negativo_dentro_do_teto():
    r = PR.dispensa_teto(_disp("R$ 10.000,00"), "14133")
    assert r.sinal is False and r.estado == PR.VERIFICADO


def test_dispensa_sem_citacao_de_dispensa_por_valor_nao_avalia():
    fatos = [f for f in _disp("R$ 900.000,00") if f["tipo"] != "fundamento"]
    assert PR.dispensa_teto(fatos, "14133").sinal is None


def test_dispensa_valor_de_outro_documento_nao_conta():
    fatos = _disp("R$ 900.000,00")
    fatos[1] = {**fatos[1], "doc_id": "sei:2"}                 # o valor é de outra peça (outra contratação)
    assert PR.dispensa_teto(fatos, "14133").sinal is None


def test_dispensa_emergencial_inciso_viii_nao_e_dispensa_por_valor():
    fatos = _disp("R$ 900.000,00")
    fatos[0] = F("fundamento", "", "f", "emergencial, art. 75, VIII, da Lei 14.133/2021")
    assert PR.dispensa_teto(fatos, "14133").sinal is None


# ── R_OB_CONTRATO ──
_CT = [F("valor", "R$ 1.000.000,00", "Valor total do contrato", "valor total do contrato R$ 1.000.000,00")]


def test_ob_positivo_acima_do_contrato_mais_25():
    r = PR.ob_acima_do_contrato(_CT, 1_400_000.00)
    assert r.sinal is True and r.estado == PR.VERIFICADO


def test_ob_negativo_dentro():
    assert PR.ob_acima_do_contrato(_CT, 1_200_000.00).sinal is False


def test_ob_indisponivel_nunca_vira_zero():
    r = PR.ob_acima_do_contrato(_CT, None)
    assert r.sinal is None and r.estado == PR.INDISPONIVEL


def test_ob_reforma_usa_50_por_cento():
    fatos = _CT + [F("objeto", "", "objeto", "reforma de edifício da sede")]
    assert PR.ob_acima_do_contrato(fatos, 1_400_000.00).sinal is False


# ── R_SEQ_PAGAMENTO ──
_AT = [F("data", "20/05/2025", "Data do atestado de realização dos serviços", "atesto em 20/05/2025")]


def test_seq_positivo_toda_ob_antes_do_atesto():
    r = PR.seq_pagamento(_AT, ["02/05/2025", "10/05/2025"])
    assert r.sinal is True and r.precisa_efeito and r.estado == PR.VERIFICADO


def test_seq_negativo_ob_depois_do_atesto():
    assert PR.seq_pagamento(_AT, ["02/06/2025"]).sinal is False


def test_seq_ciclos_misturados_nao_acusa():
    assert PR.seq_pagamento(_AT, ["02/05/2025", "02/06/2025"]).sinal is False


def test_seq_despacho_que_solicita_atesto_nao_e_atesto():
    fatos = [F("data", "01/01/2025", "Data do despacho solicitando atesto expresso", "solicito o atesto")]
    assert PR.seq_pagamento(fatos, ["02/05/2025"]).sinal is None


def test_seq_sem_ob_e_indisponivel():
    assert PR.seq_pagamento(_AT, []).estado == PR.INDISPONIVEL


# ── R_DOCS (R1) ──
def test_docs_presenca_e_ausencia_nunca_e_bandeira():
    r = PR.documentos([F("parecer", "", "Parecer da assessoria jurídica favorável", "opina a assessoria jurídica")])
    assert "parecer_juridico" in r.resumo.split("lidos")[0]
    assert r.sinal is None and "LACUNA" in r.resumo


# ── R_SANCAO ──
def test_sancao_positivo_vigente():
    r = PR.sancao("12.345.678/0001-90", sancoes=lambda c: [{"status": "Vigente"}], suja=lambda c: None)
    assert r.sinal is True and r.estado == PR.VERIFICADO


def test_sancao_negativo():
    r = PR.sancao("12345678000190", sancoes=lambda c: [{"status": "Extinta"}], suja=lambda c: None)
    assert r.sinal is False


def test_sancao_base_quebrada_e_indisponivel():
    def boom(c):
        raise OSError("sem base")
    assert PR.sancao("12345678000190", sancoes=boom, suja=boom).estado == PR.INDISPONIVEL


def test_bandeiras_e_premissas():
    rs = PR.avaliar(_disp("R$ 900.000,00") + _AT, ob_paga=None, datas_ob=["01/05/2025"], cnpj=None)
    nomes = {r.regra for r in PR.bandeiras(rs)}
    assert {"R_DISPENSA_TETO", "R_SEQ_PAGAMENTO"} <= nomes
    assert "BANDEIRA" in PR.premissas(rs) and "não avaliável" in PR.premissas(rs)


# ── R_DEA_INDENIZACAO ──
def test_dea_positivo_vai_ao_juizo():
    r = PR.dea_indenizacao([F("ato", "", "Reconhecimento de DEA", "reconhecimento de despesa de exercício anterior")])
    assert r.sinal is True and r.precisa_efeito and r.estado == PR.VERIFICADO


def test_dea_negativo():
    r = PR.dea_indenizacao([F("valor", "R$ 10,00", "Valor da medição", "valor da 3ª medição R$ 10,00")])
    assert r.sinal is False


def test_triagem_nao_afirma_sem_sinal_com_regra_de_efeito_nao_medida():
    from compliance_agent.aplicacao.estagios import pericia_funil as FU
    rs = PR.avaliar([], ob_paga=5_000.0, datas_ob=None, cnpj=None)
    t = FU.triar(rs, ob_paga=5_000.0, chave="x")
    assert t["vai_ao_juizo"] and any(m.startswith("regras_nao_medidas") for m in t["motivos"])


# ── R_OB_LIQUIDA (29/11, auditoria P7): a «discrepância NF × OB» que o rascunho grátis aponta é, quase sempre, a
#    retenção (bruto − guias = OB). A conta sai do código; a IA não recalcula.
def test_ob_liquida_positivo_guias_fecham_a_conta_verificado():
    fatos = [F("nf", "R$ 186.565,56", "valor da nota fiscal", "NFS-e nº 7823 no valor de R$ 186.565,56"),
             F("valor", "R$ 2.238,79", "retenção de IRRF", "guia de recolhimento do IRRF de R$ 2.238,79")]
    r = PR.ob_liquida(fatos, [184326.77])
    assert r.estado == PR.VERIFICADO and r.sinal is False and "retenç" in r.resumo.lower()


def test_ob_liquida_faixa_de_retencao_sem_guia_e_pendente():
    fatos = [F("nf", "R$ 100.000,00", "valor da nota fiscal", "Nota Fiscal nº 12 — R$ 100.000,00")]
    r = PR.ob_liquida(fatos, [95000.00])
    assert r.estado == PR.PENDENTE and r.sinal is False      # 5% cabe em retenção; falta a guia nos autos


def test_ob_liquida_negativo_ob_maior_que_a_nf_e_bandeira():
    fatos = [F("nf", "R$ 100.000,00", "valor da nota fiscal", "Nota Fiscal nº 12 — R$ 100.000,00")]
    r = PR.ob_liquida(fatos, [130000.00])
    assert r.sinal is True                                   # pagou mais que o bruto de toda NF citada


def test_ob_liquida_sem_ob_ou_sem_nf_e_indisponivel():
    nf = [F("nf", "R$ 100.000,00", "valor da nota fiscal", "Nota Fiscal nº 12 — R$ 100.000,00")]
    assert PR.ob_liquida(nf, None).estado == PR.INDISPONIVEL and PR.ob_liquida(nf, None).sinal is None
    assert PR.ob_liquida([], [95000.0]).sinal is None


# ── R_EMPENHO_PREVIO (O2, 29/11): execução iniciada antes do 1º empenho — conservadora contra NE não capturada ──
def _ini(d):
    return F("data", d, "Data de início da execução dos serviços", f"início da execução em {d}")


def _ne(d, extra=""):
    return F("data", d, f"Data de emissão da nota de empenho{extra}", f"Nota de Empenho emitida em {d}")


def test_empenho_previo_positivo_mesmo_exercicio():
    r = PR.empenho_previo([_ini("02/03/2025"), _ne("20/05/25")])
    assert r.sinal is True and r.estado == PR.VERIFICADO and r.precisa_efeito and "79 dias" in r.resumo


def test_empenho_previo_negativo_empenho_antes():
    r = PR.empenho_previo([_ini("02/03/2025"), _ne("10/02/2025"), _ne("20/05/2025", " de reforço")])
    assert r.sinal is False and r.estado == PR.VERIFICADO


def test_empenho_previo_reforco_nao_conta_como_primeiro():
    # só o reforço está datado depois do início: não há empenho ORIGINAL datado → não avaliável
    r = PR.empenho_previo([_ini("02/03/2025"), _ne("20/05/2025", " — reforço")])
    assert r.sinal is None and r.estado == PR.INDISPONIVEL


def test_empenho_previo_outro_exercicio_ou_ne_sem_data_e_pendente():
    assert PR.empenho_previo([_ini("02/03/2024"), _ne("15/01/2025")]).estado == PR.PENDENTE
    sem_data = F("ne", "2025NE00774", "Nota de empenho vinculada ao processo", "2025NE00774")
    com_data = F("ne", "2025NE00900", "NE 2025NE00900 emitida em 20/05/25", "2025NE00900\n20/05/25")
    r = PR.empenho_previo([_ini("02/03/2025"), com_data, sem_data])
    assert r.estado == PR.PENDENTE and r.sinal is None
    anterior = F("ne", "2024NE01234", "Nota de empenho do exercício anterior", "2024NE01234")
    assert PR.empenho_previo([_ini("02/03/2025"), _ne("20/05/25"), anterior]).estado == PR.PENDENTE


def test_empenho_previo_sem_datas_e_indisponivel():
    assert PR.empenho_previo([_ne("20/05/25")]).estado == PR.INDISPONIVEL
    assert PR.empenho_previo([_ini("02/03/2025")]).sinal is None
    assert any(r.regra == "R_EMPENHO_PREVIO" for r in PR.avaliar([_ini("02/03/2025")], ob_paga=None, datas_ob=None, cnpj=None))


def test_empenho_previo_ne_original_sem_data_nao_e_compensada_por_fatos_repetidos():
    # caso real 080001/040644/2026: a NE original (07719) sem data; DOIS fatos datados da MESMA NE posterior (09565)
    fs = [F("data", "27/10/2026", "Data de emissão da ordem de serviço", "Data da Emissão: 27/10/2026"),
          F("ne", "2026NE07719", "Nota de empenho vinculada à liquidação", "Nota de Empenho\n2026NE07719"),
          F("ne", "2026NE09565", "Nota de Empenho original emitida em 29/10/26 para a Huna", "2026NE09565"),
          F("data", "29/10/26", "Data de emissão e contabilização da nota de empenho", "Emitido/contabilizado em 29/10/26")]
    r = PR.empenho_previo(fs)
    assert r.estado == PR.PENDENTE and r.sinal is None, r.resumo


# ── R_SITUACAO_NA_DATA (F4, 29/11): o teste é a situação NA DATA DO ATO, não o retrato de hoje ──
def test_situacao_na_data_ramos():
    d = date(2024, 1, 10)
    assert PR.situacao_na_data(("BAIXADA", d), ["01/03/2024", "15/12/2023"]).sinal is True            # pago depois
    r = PR.situacao_na_data(("08", d), ["15/12/2023", "05/01/2024"])
    assert r.sinal is False and r.estado == PR.VERIFICADO and "posterior a TODA OB" in r.resumo         # tudo antes
    assert PR.situacao_na_data(("02", None), ["01/03/2024"]).sinal is False                           # ativa
    assert PR.situacao_na_data(("INAPTA", None), ["01/03/2024"]).estado == PR.PENDENTE                # sem data
    assert PR.situacao_na_data(("BAIXADA", d), None).estado == PR.PENDENTE                           # sem OB
    assert PR.situacao_na_data(None, ["01/03/2024"]).estado == PR.INDISPONIVEL
    assert any(x.regra == "R_SITUACAO_NA_DATA" for x in PR.avaliar([], ob_paga=None, datas_ob=None, cnpj=None))


# ── R_IDADE_FORNECEDOR (F2, 29/11): régua da casa — aberta ≤ 365 dias antes da 1ª OB e ≥ R$ 500 mil ──
def test_idade_fornecedor_ramos():
    ab = date(2024, 1, 10)
    r = PR.idade_fornecedor(ab, [("01/06/2024", 400_000.0), ("01/07/2024", 200_000.0)])
    assert r.sinal is True and "143 dias" in r.resumo and "R$ 600.000,00" in r.resumo
    assert PR.idade_fornecedor(ab, [("01/06/2024", 100_000.0)]).sinal is False                 # recente, valor baixo
    assert PR.idade_fornecedor(ab, [("01/06/2026", 9e6)]).sinal is False                        # antiga
    assert PR.idade_fornecedor(ab, [("01/06/2023", 9e6)]).estado == PR.PENDENTE                 # OB antes da abertura
    assert PR.idade_fornecedor(ab, None).estado == PR.PENDENTE
    assert PR.idade_fornecedor(None, [("01/06/2024", 9e6)]).estado == PR.INDISPONIVEL
    assert PR.idade_fornecedor(date(2023, 6, 1), [("31/05/2024", 5e5)]).sinal is True           # limite inclusivo (365, 500 mil)


# ── R_PORTE_FATURAMENTO (F3, 29/11): régua do Couto D04 — ano de pico da empresa > 1,2 × teto ──
def test_porte_faturamento_ramos():
    epp, me = "Empresa de Pequeno Porte", "Microempresa"
    assert PR.porte_faturamento(epp, (2025, 6_000_000.0)).sinal is True                      # > 5,76 mi
    r = PR.porte_faturamento(epp, (2025, 5_500_000.0))
    assert r.sinal is False and "tolerância" in r.resumo                                     # entre teto e 1,2×
    assert PR.porte_faturamento(epp, (2025, 5_760_000.0)).sinal is False                     # limite inclusivo
    assert PR.porte_faturamento(me, (2024, 432_000.01)).sinal is True
    assert PR.porte_faturamento("Demais", (2024, 9e9)).sinal is False
    assert PR.porte_faturamento(me, None).estado == PR.PENDENTE
    assert PR.porte_faturamento(None, (2024, 1.0)).estado == PR.INDISPONIVEL


def test_ob_contrato_usa_valor_do_siga_sem_fato_e_fica_pendente():
    """5/12: sem valor de contrato nos fatos, o registrado no SIGA (soma do processo) — PENDENTE (aditivo pode faltar)."""
    siga = [{"valor": 200000.0}, {"valor": 52658.02}, {"valor": None}]
    r = PR.ob_acima_do_contrato([], 546118.08, siga)
    assert r.sinal is True and r.estado == PR.PENDENTE and "R$ 252.658,02" in r.resumo and "2 contrato(s)" in r.resumo
    assert PR.ob_acima_do_contrato([], 300000.0, siga).sinal is False               # controle negativo (≤ 1,25×)
    assert PR.ob_acima_do_contrato([], 546118.08, []).estado == PR.INDISPONIVEL      # sem registro: não afirma
    assert PR.ob_acima_do_contrato([], None, siga).estado == PR.INDISPONIVEL


def _elo(fim, ne, **k):
    return {"ob": "2026OB1", "credor": "11222333000181", "fim_competencia": fim, "ne": "2026NE1", "data_ne": ne,
            "natureza": "339039", "reforco": False} | k


def test_empenho_previo_pela_cadeia_do_siafe():
    """Sem as datas nos fatos, a cadeia OB→NL→NE responde; não vira bandeira de efeito (caso 080001/038649/2026)."""
    set26, out22 = date(2026, 9, 30), date(2026, 10, 22)
    r = PR.empenho_previo([], [_elo(set26, out22)])
    assert r.sinal is True and not PR.bandeiras([r]) and "SIAFE" in r.fonte and "2026-10-22" in r.resumo
    assert PR.empenho_previo([], [_elo(set26, date(2026, 9, 1))]).sinal is False


@pytest.mark.parametrize("cadeia", [
    None, [], [_elo(date(2026, 9, 30), None)],                                                     # sem NE coletada
    [_elo(date(2026, 9, 30), date(2026, 9, 1)), _elo(date(2026, 8, 31), None)],                     # cadeia parcial sem sinal
    [_elo(date(2026, 9, 30), date(2026, 10, 22), natureza="319011")],                              # folha
    [_elo(date(2026, 9, 30), date(2026, 10, 22), natureza="339092")],                              # exercício anterior
    [_elo(date(2026, 9, 30), date(2026, 10, 22), natureza="334041")],                              # repasse
    [_elo(date(2026, 9, 30), date(2026, 10, 22), credor="***.111.222-**")]])                       # pessoa física
def test_cadeia_que_nao_mede_segue_indisponivel(cadeia):
    r = PR.empenho_previo([], cadeia)
    assert r.sinal is None and r.estado == PR.INDISPONIVEL


def test_reforco_posterior_nao_e_falta_de_empenho():
    assert PR.empenho_previo([], [_elo(date(2026, 9, 30), date(2026, 10, 22), reforco=True)]).sinal is False
