"""amontoado_teto_ug — degrau de pagamentos logo abaixo do teto de dispensa, por UG e exercício (05/12/2026)."""
import sqlite3

from compliance_agent import amontoado_teto_ug as M
from compliance_agent.limites_dispensa import limite_dispensa


def _base(tmp_path, linhas):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, data_emissao, status, tipo_ob, credor, "
                "valor REAL, exercicio, status_envio, tipo_regularizacao)")
    for i, (ug, ex, credor, frac) in enumerate(linhas):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (f"OB{i}", ug, f"01/01/{ex}", "Contabilizado", "", credor,
                     round(limite_dispensa(ex, "compras") * frac, 2), ex, "", ""))
    con.commit()
    return db


def _cnpj(i):
    return f"{11111111000100 + i:014d}"


def test_controle_positivo_degrau_com_credores_diferentes(tmp_path):
    """12 credores diferentes pagos entre 90% e 100% do teto de 2023 (R$ 17.600 — Lei 8.666) e 2 na faixa de baixo."""
    linhas = [("100100", 2023, _cnpj(i), 0.91 + i * 0.007) for i in range(12)] + \
             [("100100", 2023, _cnpj(50 + i), 0.85) for i in range(2)]
    r = M.amontoado_por_ug(_base(tmp_path, linhas))
    assert r["n"] == 1
    g = r["grupos"][0]
    assert g["ug"] == "100100" and g["teto"] == 17600.00 and g["n_faixa_90_100"] == 12 and g["credores_90_100"] == 12
    assert "8.666" in g["ato"]


def test_controle_negativo_distribuicao_suave_nao_sinaliza(tmp_path):
    """Faixa de cima com MENOS pagamentos que a de baixo: a distribuição normal (cai com o valor)."""
    linhas = [("200200", 2025, _cnpj(i), 0.95) for i in range(10)] + \
             [("200200", 2025, _cnpj(30 + i), 0.85) for i in range(14)]
    assert M.amontoado_por_ug(_base(tmp_path, linhas))["n"] == 0


def test_parcela_fixa_do_mesmo_credor_nao_sinaliza(tmp_path):
    """Contrato contínuo: o MESMO credor pago 12 vezes logo abaixo do teto — hipótese inocente, conta credores."""
    linhas = [("300300", 2024, _cnpj(1), 0.97) for _ in range(12)]
    assert M.amontoado_por_ug(_base(tmp_path, linhas))["n"] == 0


def test_teto_do_ano_certo_2023_nao_usa_o_da_14133(tmp_path):
    """Pagamentos a 95% do teto da 14.133 de 2023 (R$ 54.348) estão ACIMA do teto da 8.666 — não são amontoado."""
    linhas = [("400400", 2023, _cnpj(i), 0.95 * 57208.33 / 17600.00) for i in range(12)]
    assert M.amontoado_por_ug(_base(tmp_path, linhas))["n"] == 0


def test_valor_tabelado_pago_a_muitos_credores_nao_sinaliza(tmp_path):
    """Prêmio/auxílio de valor fixo: o MESMO valor exato para 20 credores (medido: R$ 60.000,00 × 109 na UG 156100)."""
    linhas = [("156100", 2026, _cnpj(i), 60000.00 / limite_dispensa(2026, "compras")) for i in range(20)]
    assert M.amontoado_por_ug(_base(tmp_path, linhas))["n"] == 0


def _base_mes(tmp_path, linhas, exercicio_txt=None):
    """linhas: (credor, fração do teto, mês)."""
    db = tmp_path / "m.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, data_emissao, status, tipo_ob, credor, "
                "valor REAL, exercicio, status_envio, tipo_regularizacao)")
    for i, (credor, frac, mes) in enumerate(linhas):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (f"OB{i}", "210700", f"20/{mes:02d}/2022", "Contabilizado", "", credor,
                     round(17600.00 * frac, 2), exercicio_txt or 2022, "", ""))
    con.commit()
    return db


def test_parcela_mensal_de_varios_credores_sai_e_lote_no_mesmo_mes_fica(tmp_path):
    """Triagem de 05/12: Oracle 12×, CS Brasil 7×, Simpress — parcela MENSAL de contrato contínuo dominava a faixa.
    Credor pago na faixa em ≥ 3 meses distintos sai; lote no MESMO mês (Bio Service, 7 × R$ 16.300 em 20/12) fica."""
    mensais = [(_cnpj(c), 0.95, m) for c in range(3) for m in range(1, 5)]                  # 3 credores × 4 meses
    avulsos = [(_cnpj(10 + i), 0.92 + i * 0.01, 6) for i in range(3)]
    baixa = [(_cnpj(40), 0.85, 2)]
    assert M.amontoado_por_ug(_base_mes(tmp_path, mensais + avulsos + baixa))["n"] == 0     # sobram 3 < 10
    lote = [(_cnpj(20), 16300 / 17600, 12) for _ in range(7)]
    r = M.amontoado_por_ug(_base_mes(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path,
                                     mensais + avulsos + lote + baixa))
    assert r["n"] == 1 and r["grupos"][0]["n_faixa_90_100"] == 10


def test_exercicio_gravado_como_texto_decimal_nao_some(tmp_path):
    linhas = [(_cnpj(i), 0.91 + i * 0.007, 1 + i % 2) for i in range(12)] + [(_cnpj(50), 0.85, 1)]
    r = M.amontoado_por_ug(_base_mes(tmp_path, linhas, exercicio_txt="2022.0"))
    assert r["n"] == 1 and r["grupos"][0]["teto"] == 17600.00
