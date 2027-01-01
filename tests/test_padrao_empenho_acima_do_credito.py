# -*- coding: utf-8 -*-
"""empenho_acima_do_credito — SECC × CS Brasil (SEI-150001/001811/2026) e SES/FSERJ (SEI-080002/007095/2025)."""
from compliance_agent.padroes.empenho_acima_do_credito import avaliar, quadro

MOLDE = ("Nota de Empenho\n2026NE00145\nSaldo Dotação\nCréd. Disp.\nIndisponível antes NE\n{ind} Valor NE\nSaldo após NE\n"
         "{disp} Pré-Empenhado\n0,00 Bloqueado\n0,00\n{ne}\n{saldo}\nObservação\n1,00")


def _q(ind, disp, ne, saldo):
    return quadro(MOLDE.format(ind=ind, disp=disp, ne=ne, saldo=saldo))


def test_positivo_nota_de_origem_e_fraco_porque_so_o_indisponivel_negativa():
    q = _q("-70.483.656,00", "57.333.789,41", "95.202,64", "-13.245.069,23")
    assert q["ne"] == "2026NE00145" and q["saldo"] == -1324506923 and avaliar(q) == "fraco"


def test_positivo_nota_maior_que_o_disponivel_e_medio():
    assert avaliar(_q("0,00", "9.999,00", "6.315.373,29", "-6.305.374,29")) == "medio"


def test_negativo_saldo_positivo_ou_zerado():
    assert avaliar(_q("-100,00", "1.000,00", "500,00", "400,00")) is None
    assert avaliar(_q("0,00", "500,00", "500,00", "0,00")) is None
    q = _q("18.095.946,96", "945.096,39", "5.000.000,00", "14.041.043,35")      # indisponível positivo soma no saldo
    assert q["indisponivel"] == 1809594696 and avaliar(q) is None


def test_negativo_conta_que_nao_fecha_anulacao_e_quadro_antigo_nao_sao_lidos():
    assert _q("0,00", "830,23", "13.999,93", "463.830,30") is None
    assert _q("-900,00", "100,00", "200,00", "-600,00") is None                    # anulação: soma em vez de subtrair
    antigo = ("Saldo Dotação\nCrédito disponível Antes NE\nCrédito indisponível Antes NE\nValor do Empenho\nSaldo Após "
              "Empenho\n30.521,75\n0,00\n0,00\n27.431,75")
    assert quadro(antigo) is None and avaliar(None) is None


def test_estouro_de_centavos_ou_de_poucos_reais_e_fraco():
    """SEI-260006/053876/2026: nota de R$ 1,00, saldo de −R$ 2,00."""
    from compliance_agent.padroes.empenho_acima_do_credito import avaliar
    assert avaliar({"disponivel": -100, "indisponivel": 0, "valor": 100, "saldo": -200}) == "fraco"
    assert avaliar({"disponivel": 0, "indisponivel": 0, "valor": 1_000_000, "saldo": -1_000_000}) == "medio"
