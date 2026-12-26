# -*- coding: utf-8 -*-
"""Régua única de vigência (4/12/2026, dono: «não é possível ter tantos contratos vigentes»): cada classe com
controle positivo e negativo; a ficha do processo e a lente contam igual."""
import sqlite3

from compliance_agent import vigencia as V

H = "2026-12-04"
PREG = "Pregão Eletrônico - 14.133/2021"


def _c(status="Ativo", tipo=PREG, ini="2026-01-01", fim="2027-01-01"):
    return V.Contrato("1", status, tipo, ini, fim, "11222333000181", "133100")


def test_classes_positivo_e_negativo():
    assert V.classificar(_c(), H, "2026-11-01") == "VIGENTE_COM_EXECUCAO"
    assert V.classificar(_c(), H, "2026-05-01") == "VIGENTE_SEM_EXECUCAO_RECENTE"     # OB há > 180 dias
    assert V.classificar(_c(), H, None) == "VIGENTE_SEM_EXECUCAO_RECENTE"
    assert V.classificar(_c(tipo="Solicitação de Compra"), H, "2026-11-01") == "COMPRA_PONTUAL"
    assert V.classificar(_c(status="Cancelado"), H, None) == "CANCELADO"
    assert V.classificar(_c(status="Encerrado"), H, None) == "ENCERRADO_STATUS"
    assert V.classificar(_c(status="Aguard. Liberação"), H, None) == "NAO_FORMALIZADO"
    assert V.classificar(_c(fim="2026-12-03"), H, None) == "ENCERRADO_PRAZO"         # venceu ontem
    assert V.classificar(_c(fim=H), H, "2026-11-01") == "VIGENTE_COM_EXECUCAO"        # vence hoje: ainda vige
    assert V.classificar(_c(ini="2026-12-05"), H, None) == "A_INICIAR"
    assert V.classificar(_c(fim=""), H, None) == "INDETERMINADO_SEM_VIGENCIA"
    assert V.classificar(_c(fim="9201-01-01"), H, None) == "INDETERMINADO_DATA_INVALIDA"
    assert V.classificar(_c(ini="2027-01-01", fim="2026-12-31"), H, None) == "INDETERMINADO_DATA_INVALIDA"


def test_iso_aceita_as_duas_grafias():
    assert V.iso("16/12/2026") == "2026-12-16" and V.iso("2026-12-16 00:00:00") == "2026-12-16"
    assert V.iso("") == "" and V.iso(None) == "" and V.iso("lixo") == ""


def test_situacao_do_processo_precedencia():
    assert V.situacao_do_processo(["ENCERRADO_PRAZO", "VIGENTE_COM_EXECUCAO"]) == "VIGENTE"
    assert V.situacao_do_processo(["ENCERRADO_PRAZO", "CANCELADO"]) == "ENCERRADO"
    assert V.situacao_do_processo(["COMPRA_PONTUAL"]) == "SEM_CONTRATO_CONTINUADO"
    assert V.situacao_do_processo([]) == "SEM_CONTRATO_NO_SIGA"
    assert V.situacao_do_processo(["INDETERMINADO_SEM_VIGENCIA"]) == "INDETERMINADO"


def _base():
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE contratos_siga (contratacao, processo, sei_norm, status, tipo_aquisicao, vig_inicio, "
              "vig_fim, cnpj, cod_ug, fornecedor, valor_contrato, objeto)")
    f.execute("CREATE TABLE contratos_tcerj (num_contratacao, sei_norm, status, vig_fim)")
    f.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, credor, ug_emitente, data_emissao, valor, status)")
    s = "SEI-150016/030820/2026"
    f.executemany("INSERT INTO contratos_siga VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
        ("10", s, "150016030820", "Ativo", PREG, "2026-01-01", "2027-01-01", "11.222.333/0001-81", "133100", "A", 10.0, "x"),
        ("11", s, "150016030820", "Ativo", PREG, "2024-01-01", "2025-01-01", "99888777000100", "133100", "B", 5.0, "y"),
        ("12", "SEI-150016/030821/2026", "150016030821", "Ativo", "Solicitação de Compra", "2026-01-01", "2027-01-01",
         "1", "133100", "C", 1.0, "z"),
    ])
    f.execute("INSERT INTO contratos_tcerj VALUES ('10', '150016030820', 'Ativo', '01/01/2027')")
    f.execute("INSERT INTO contratos_tcerj VALUES ('11', '150016030820', 'Ativo', '01/01/2027')")    # TCE diverge
    f.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('OB1', '11222333000181', '133100', '15/11/2026', 1, "
              "'Contabilizado')")
    return f


def test_ficha_do_processo_com_tce_e_execucao():
    r = V.do_processo(_base(), "150016030820", hoje=H)
    assert r["situacao"] == "VIGENTE"
    c = {x["contratacao"]: x for x in r["contratos"]}
    assert c["10"]["classe"] == "VIGENTE_COM_EXECUCAO" and c["10"]["ultima_ob_ao_contratado"] == "2026-11-15"
    assert c["10"]["tce"]["concorda"] is True
    assert c["11"]["classe"] == "ENCERRADO_PRAZO" and c["11"]["tce"]["concorda"] is False
    assert V.do_processo(_base(), "000000000000", hoje=H)["situacao"] == "SEM_CONTRATO_NO_SIGA"
    vazio = sqlite3.connect(":memory:")
    assert V.do_processo(vazio, "150016030820", hoje=H)["situacao"] == "INDISPONIVEL"


def test_lote_da_lente_bate_com_a_ficha():
    procs, m = V.vigentes(_base(), hoje=H)
    assert len(procs) == 1 and m["por_classe"]["COMPRA_PONTUAL"] == 1
    assert m["por_classe"]["VIGENTE_COM_EXECUCAO"] == 1 and m["por_classe"]["ENCERRADO_PRAZO"] == 1


def _base_com_aditivo(aditivos=1, siga=("2026-08-06", "2027-01-06", 12500.0), tipo="Contrato (termo inicial)", checado=1):
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE contratos_siga (contratacao, processo, sei_norm, status, tipo_aquisicao, vig_inicio, "
              "vig_fim, cnpj, cod_ug, fornecedor, valor_contrato, objeto, url_pncp)")
    f.execute("CREATE TABLE pcrj_contratos (numero_controle_pncp, vigencia_ini, vigencia_fim, valor_inicial, tipo, aditivos_checados)")
    f.execute("CREATE TABLE contrato_aditivo (numero_controle_pncp, tipo_termo)")
    f.execute("INSERT INTO contratos_siga VALUES ('2026005707', 'SEI-180002/001800/2026', '1800020018002026', 'Ativo', "
              "'Inexigibilidade - 14.133/2021', ?, ?, '50866785000158', '154100', 'A', ?, 'x', "
              "'https://pncp.gov.br/app/contratos/42498600000171/2026/3061')", siga)
    f.execute("INSERT INTO pcrj_contratos VALUES ('42498600000171-2-003061/2026', '2026-07-16', '2026-12-16', 10000.0, ?, ?)", (tipo, checado))
    f.executemany("INSERT INTO contrato_aditivo VALUES ('42498600000171-2-003061/2026', 'Termo Aditivo')", [()] * aditivos)
    return f


def _linhas_do_contrato(f):
    from compliance_agent.aplicacao.estagios import pericia_ficha as PF
    return "\n".join(PF.bloco({"vigencia": V.do_processo(f, "1800020018002026", hoje=H)}))


def test_ficha_nao_da_a_vigencia_do_aditivo_como_a_do_contrato():
    """180002/001800/2026: sessões de 16/07 a 03/08/2026, contrato desde 16/07, aditivo desde 06/08 (sei:138390952)."""
    t = _linhas_do_contrato(_base_com_aditivo())
    assert "2026-08-06 a 2027-01-06" in t and "TERMO ORIGINAL" in t and "o contrato começou em 2026-07-16" in t
    assert "dia(s) entre o fim" not in t
    assert "vigência 2026-07-16 a 2026-12-16 | R$ 10.000,00 | 1 termo(s) posterior(es)" in t


def test_sem_diferenca_nada_se_acrescenta_e_divergencia_sem_aditivo_continua_divergencia():
    assert "TERMO ORIGINAL" not in _linhas_do_contrato(_base_com_aditivo(0, ("2026-07-16", "2026-12-16", 10000.0)))
    t = _linhas_do_contrato(_base_com_aditivo(0))
    assert "divergem" in t and "o contrato começou em" not in t
    t = _linhas_do_contrato(_base_com_aditivo(0, checado=0))                  # aditivos nunca consultados: não é «não há»
    assert "NÃO COLETADOS" in t and "divergem" not in t


def test_vao_de_verdade_entre_o_original_e_o_aditivo_continua_a_vista():
    """030001/013588/2025: original até 08/08/2025 e termo desde 13/08. A correção não pode esconder o serviço sem cobertura."""
    t = _linhas_do_contrato(_base_com_aditivo(1, ("2026-12-21", "2027-01-06", 12500.0)))
    assert "4 dia(s) entre o fim do original" in t
    assert "dia(s) entre o fim" not in _linhas_do_contrato(_base_com_aditivo(1, ("2026-12-17", "2027-01-06", 12500.0)))


def test_empenho_no_lugar_do_termo_explica_o_sem_contrato_do_siafe_e_nao_livra_tac():
    igual = ("2026-07-16", "2026-12-16", 10000.0)
    t = _linhas_do_contrato(_base_com_aditivo(0, igual, "Empenho"))
    assert "nota de empenho no lugar do termo" in t and "Não vale para pagamento por TAC" in t and "TERMO ORIGINAL" not in t
    assert "INSTRUMENTO" not in _linhas_do_contrato(_base_com_aditivo(0, igual))
