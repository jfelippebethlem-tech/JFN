# -*- coding: utf-8 -*-
"""inss_da_nota_nao_retido — notas reais de SEI-260005/008221/2024 e SEI-330001/001611/2024 (sem nomes)."""
from compliance_agent.padroes import inss_da_nota_nao_retido as M

NF = "Nota Fiscal de Serviços Eletrônica - NFS-e Número 00001001785 VALOR TOTAL R$ 5.983.878,53 VALOR IR: R$ 71.806,54 VALOR INSS: R$ 329.113,32 VALOR CSLL: R$ 0,00"
BASE = ("NFS-e Número da Nota 147 Valor R$ 11.555.545,98 MÃO DE OBRA 51% R$ 5.893.328,45 BASE DE CÁLCULO PARA RETENÇÃO DE INSS: R$ 1.155.554,60. "
        "RETENÇÃO PARA PREVIDÊNCIA SOCIAL: R$ 127.111,01")


def nl(ret, soma, nota="1001785", total="5.983.878,53"):
    return (f"Nota de Liquidação 2024NL02856 Retenção Classificação da Retenção Base de Cálculo Valor {' '.join(ret)} Total Retenção (-) 0,00 {soma} "
            f"Documentos Comprobatórios Nota Fiscal {nota} -260005/008221/2024 06/2024 10/07/2024 {total} Total Documentos Comprobatórios {total}")


def _roda(monkeypatch, tmp_path, *textos):
    monkeypatch.setattr(M.C, "ler", lambda p, m, d, teto=None: textos[d["i"]])
    monkeypatch.setattr(M.C, "numero_doc", lambda d: f"doc {d['i']}")
    return M._do_processo(tmp_path / "260005_008221_2024", {}, [{"i": i} for i in range(len(textos))])


def _ob(v):
    return [{"nl": "2024NL02856", "valor": v}]


def test_positivo_inss_declarado_e_nao_retido(monkeypatch, tmp_path):
    (r,), _ = _roda(monkeypatch, tmp_path, nl(["71.806,54"], "71.806,54"), NF)
    a = M.achado(r, _ob(5912071.99))
    assert a["grau"] == "forte" and a["valor_inss"] == 329113.32 and "nota 1001785" in a["prova"]
    assert M.achado(r, _ob(5582958.67)) is None                                         # a OB mostra o desconto
    assert M.achado(r, [])["grau"] == "fraco"
    (r,), _ = _roda(monkeypatch, tmp_path, nl(["71.806,54"], "71.806,54"), NF + " Optante pelo Simples Nacional")
    assert M.achado(r, _ob(5912071.99))["grau"] == "medio"


def test_negativo_retido_base_de_calculo_e_outro_tributo_na_linha(monkeypatch, tmp_path):
    assert _roda(monkeypatch, tmp_path, nl(["71.806,54", "329.113,32"], "400.919,86"), NF)[0] == []
    a, cob = _roda(monkeypatch, tmp_path, nl(["250.000,00"], "250.000,00"), NF)
    assert a == [] and cob["inss_diferente"] == 1                                        # INSS por outra base
    assert M.inss_da_nota(BASE, "147", 11555545.98) == (0.0, False)
    cofins = "NFS-e 381 R$ 392.328,96 Retenção de COFINS Retenção de CSLL Retenção de INSS R$ 11.769,87 R$ 3.923,29 R$ 0,00"
    assert M.inss_da_nota(cofins, "381", 392328.96) == (0.0, False)
    ir = "NFS-e 257 R$ 2.461.392,93 IRRF Contribuição Previdenciária - Retida R$ 36.920,89"
    assert M.inss_da_nota(ir, "257", 2461392.93) == (0.0, False)
    assert M.inss_da_nota(NF, "1001785", 10.0) is None


def test_inss_de_onze_por_cento_da_mao_de_obra():
    t = "NFS-e 11 Valor da Nota R$ 960.568,87 Mão de obra (30%): R$ 288.170,66 Retenção do INSS (11%): R$ 31.698,77"
    assert M.inss_da_nota(t, "11", 960568.87)[0] == 31698.77


def test_documento_com_duas_notas_conta_o_inss_uma_vez(monkeypatch, tmp_path):
    t = nl(["71.806,54"], "71.806,54").replace("Nota Fiscal 1001785", "Nota Fiscal 77 -260005/008221/2024 06/2024 10/07/2024 100.000,00 Nota Fiscal 1001785")
    t = t.replace("Total Documentos Comprobatórios 5.983.878,53", "Total Documentos Comprobatórios 6.083.878,53")
    (r,), _ = _roda(monkeypatch, tmp_path, t, NF + " NFS-e 77 R$ 100.000,00")
    assert r["nls"][0]["ir"] == 329113.32
