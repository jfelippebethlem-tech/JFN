# -*- coding: utf-8 -*-
"""agua_cobrada_pela_media — perícia: SEI-360017/000178/2026 (131327738); VM-1: SEI-210001/017173/2025 (penitenciária, hidrômetro parado)."""
from compliance_agent.padroes import agua_cobrada_pela_media as R


def conta(ref, ant, atual, tipo="MEDIA CONSUMO", fat=5436, media=5436, hid="J21BU00919", mat="401488500-2", eco=1, resid=0, valor="96.249,75", dias=29):
    return (f"Segunda Via {mat} {ref} 05/03/2025 1 25/03/2025 RUA X, 17 BENFICA {hid} 1018814 05/03/2025 0 0 0 {eco} {ant} {atual} 28/01/2025 26/02/2025 28/03/2025 {tipo} {resid} {fat} {media} {dias} "
            f"JAN/2025 5316 182.972,80 PAGA EXTRAS 9.239,98 - TAXAS 3.849,99 + Total Valor Referente Esgoto {valor} + Total Valor Referente Água {valor} + PUB. ")


def _j(*contas):
    return R.julgar(R.juntar([(f"doc {i}", c) for i, c in enumerate(contas)]))


def test_positivo_tres_contas_seguidas_com_o_hidrometro_parado():
    r = _j(*(conta(m, 151418, 151418) for m in ("Jan/2025", "Fev/2025", "Mar/2025")))
    assert (r["grau"], len(r["paradas"]), r["valor_sem_medicao"]) == ("medio", 3, 577498.50)


def test_positivo_leitura_feita_e_conta_pela_media():
    """210001/017173/2025, 129479525: o hidrômetro andou 397 m³ e a conta veio com 888, que é a média."""
    a = conta("Mar/2026", 38510, 38907, "LEITURA NORMAL", 888, 888, valor="16.863,37")
    r = _j(a)
    assert (r["grau"], r["acima"][0]["lido"], r["valor_acima_do_lido"]) == ("medio", 397, 18648.46)
    assert _j(a, conta("Abr/2026", 38907, 39168, "LEITURA NORMAL", 902, 902, valor="17.000,00"))["grau"] == "forte"      # repetiu-se e passa de R$ 10 mil


def test_negativo_media_acertada_na_leitura_seguinte():
    """030002/001009/2025: 43749 parado em março (1.271 pela média); em abril 43749→48404 cobrou só a diferença."""
    ms = [conta(m, 43749, 43749) for m in ("Jan/2025", "Fev/2025", "Mar/2025")]
    assert _j(*ms, conta("Abr/2025", 43749, 62000, "LEITURA NORMAL", 1943, 1296)) is None
    assert _j(*ms[:2]) is None                                                                            # dois meses: leitura que falhou


def test_negativo_tarifa_minima_leitura_normal_e_medidor_trocado():
    assert _j(conta("Jun/2026", 1131, 1171, "LEITURA NORMAL", 105, 105, eco=7)) is None                    # mínimo de 15 m³ por economia
    assert _j(conta("Jun/2026", 273, 1540, "LEITURA NORMAL", 1267, 1264)) is None
    assert _j(conta("Jul/2025", 151418, 2704, "LEITURA NORMAL", 5403, 5403)) is None                       # aparelho novo: não dá para subtrair
    assert _j(conta("Jul/2025", 0, 56, "LEITURA NORMAL", 1264, 1264)) is None


def test_hidrometro_parado_na_tarifa_minima_ou_sem_aparelho_nao_conta():
    """360017/000178/2026: 401488510-0 paga o mínimo de 15 m³; 402177766-0 não tem leitura nenhuma (0 e 0)."""
    meses = ("Jan/2026", "Fev/2026", "Mar/2026")
    assert _j(*(conta(m, 2944, 2944, fat=15, media=15) for m in meses)) is None
    assert _j(*(conta(m, 0, 0, fat=61, media=61) for m in meses)) is None


def test_segunda_via_nao_faz_mes_novo():
    assert _j(*[conta("Jan/2025", 151418, 151418)] * 3) is None


def test_meses_que_nao_se_seguem_nao_somam():
    assert _j(*(conta(m, 151418, 151418) for m in ("Jan/2025", "Fev/2025", "Dez/2025"))) is None


def test_positivo_media_cobrada_sem_somar_o_residuo():
    """210001/017173/2025, matrícula 402205989-2, out/2025: 4629→5205 com resíduo 150 (726 m³) e 1.978 cobrados, que é a média."""
    r = _j(conta("Out/2025", 4629, 5205, "LEITURA NORMAL", 1978, 1978, resid=150, valor="47.378,50"))
    assert r["acima"][0]["lido"] == 726
