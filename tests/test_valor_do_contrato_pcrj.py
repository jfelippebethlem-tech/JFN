"""29/12/2026: R$ 1.087.521.358,00 no PNCP, R$ 10.875.213,58 no contrato assinado. O texto vence, com prova guardada."""
import sqlite3

from compliance_agent.pcrj import valor_do_contrato as V

T = "CLÁUSULA SÉTIMA – A QUOTA DE PATROCÍNIO terá valor tot al correspondente a R$ 10.875.213,58 (dez milhões...)"


def test_so_troca_quando_a_clausula_traz_a_centesima_ou_a_decima_parte():
    assert V.no_texto(1087521358.0, T)[0] == 10875213.58
    assert V.no_texto(108752135.8, T)[0] == 10875213.58
    assert V.no_texto(10875213.58, T) is None                                   # confere
    assert V.no_texto(99999999.0, T) is None                                    # diverge, mas não é erro de vírgula
    assert V.no_texto(0.01, "valor total de R$ 0,00") is None                   # «sem valor» do PNCP
    assert V.no_texto(2000000.0, "valor total de R$ 2.000.000,00; diária R$ 20.000,00") is None
    assert V.no_texto(160000.0, "garantia no valor de R$ 1.600,00") is None     # não é a cláusula de valor total


def test_a_coleta_seguinte_nao_traz_o_erro_de_volta():
    from tools.pcrj_gastos_coletar import gravar_contratos
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE pcrj_contratos (numero_controle_pncp TEXT PRIMARY KEY, valor_global REAL, valor_inicial REAL, aditivos_checados INT, num_aditivos INT)")
    c.execute("CREATE TABLE contrato_integra (numero_controle_pncp TEXT PRIMARY KEY, valor_global REAL, texto TEXT)")
    it = {"numero_controle_pncp": "x", "valor_global": 1087521358.0, "valor_inicial": 1087521358.0}
    c.execute("INSERT INTO contrato_integra VALUES ('x', 1087521358.0, ?)", (T,))
    gravar_contratos(c, [it])
    assert V.ler_e_aplicar(c) == 3
    gravar_contratos(c, [it])                                                   # o PNCP devolve o errado de novo
    assert c.execute("SELECT valor_global, valor_inicial FROM pcrj_contratos").fetchone() == (10875213.58, 10875213.58)
    assert V.ler_e_aplicar(c) == 0
    assert c.execute("SELECT valor_publicado FROM contrato_valor_lido").fetchone()[0] == 1087521358.0
