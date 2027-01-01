# -*- coding: utf-8 -*-
"""ir_da_nota_nao_retido — modelo real da NL do SIAFE (SEI-270006/033371/2026) e da NFS-e nacional."""
from compliance_agent.padroes import ir_da_nota_nao_retido as M

NF = ("Documento Auxiliar da NFS-e Número da NFS-e {n} Simples Nacional Não Optante Valor do Serviço R$ {v} TRIBUTAÇÃO FEDERAL (EXCETO CBS)\nIRRF\nR$ {ir}\n"
      "Contribuição Previdenciária - Retida\nR$ 5.980,82")


def nl(ret, notas=(("992", "92.951,97"), ("993", "54.371,13")), total="147.323,10"):
    bloco = "" if ret is None else "Retenção Classificação da Retenção Base de Cálculo Valor " + " ".join(f"0,00 {v}" for v in ret[0]) + f" Total Retenção (-) 0,00 {ret[1]} "
    return ("Nota de Liquidação 2026NL01234 I t e n s 194 - Reconhecimento da obrigação " + total + " " + bloco + "Documentos Comprobatórios Tipo Número Processo Competência Data Valor "
            + " ".join(f"Nota Fiscal {n} -270006/033371/2026 10/2026 13/10/2026 {v}" for n, v in notas) + f" Total Documentos Comprobatórios {total} Observação")


def test_le_a_nl_e_o_ir_da_nota():
    r = M.ler_nl(nl((("7.071,50", "14.717,65"), "21.789,15")))
    assert r["notas"] == [("992", 92951.97), ("993", 54371.13)] and r["retencoes"] == [7071.50, 14717.65]
    assert M.ler_nl(nl((("7.071,50",), "21.789,15"))) is None                                      # não fecha: não se lê
    assert M.ir_da_nota(NF.format(n=993, v="54.371,13", ir="2.609,81"), "993", 54371.13) == 2609.81
    assert M.ir_da_nota(NF.format(n=993, v="54.371,13", ir="2.700,00"), "993", 54371.13) is None    # não é alíquota legal
    assert M.ir_da_nota(NF.format(n=993, v="54.371,13", ir="2.609,81").replace("Não Optante", "Optante - ME/EPP"), "993", 54371.13) is None


def _roda(monkeypatch, tmp_path, *textos):
    monkeypatch.setattr(M.C, "ler", lambda p, m, d, teto=None: textos[d["i"]])
    monkeypatch.setattr(M.C, "numero_doc", lambda d: f"doc {d['i']}")
    return M._do_processo(tmp_path / "270006_033371_2026", {}, [{"i": i} for i in range(len(textos))])


A, B = NF.format(n=992, v="92.951,97", ir="4.461,69"), NF.format(n=993, v="54.371,13", ir="2.609,81")


def _ob(valor, nl_="2026NL01234"):
    return [{"nl": nl_, "valor": valor}]


def test_positivo_ir_declarado_e_nao_retido(monkeypatch, tmp_path):
    (r,), _ = _roda(monkeypatch, tmp_path, nl(None), A, B)
    a = M.achado(r, _ob(147323.10))
    assert a["grau"] == "forte" and a["valor_ir"] == 7071.50 and "nota 993 de R$ 54.371,13 declara IR de R$ 2.609,81" in a["prova"]
    (r,), _ = _roda(monkeypatch, tmp_path, nl((("14.717,65",), "14.717,65")), A, B)                 # só o INSS
    assert M.achado(r, _ob(132605.45))["grau"] == "forte"
    assert M.achado(r, [])["grau"] == "fraco" and M.achado(r, _ob(999.0))["grau"] == "medio"


def test_negativo_retido_outra_aliquota_e_ob_com_desconto(monkeypatch, tmp_path):
    assert _roda(monkeypatch, tmp_path, nl((("7.071,50", "14.717,65"), "21.789,15")), A, B)[0] == []
    so_ret = nl((("7.071,50",), "7.071,50"), (("5", "90.000,00"),), "90.000,00")
    assert _roda(monkeypatch, tmp_path, nl(None), A, B, so_ret)[0] == []                            # retido em outra NL
    assert _roda(monkeypatch, tmp_path, nl(None), A)[0] == []                                       # uma das notas não está nos autos
    a, cob = _roda(monkeypatch, tmp_path, nl((("7.100,00",), "7.100,00")), A, B)
    assert a == [] and cob["ir_diferente"] == 1
    a, cob = _roda(monkeypatch, tmp_path, nl((("1.767,88",), "1.767,88")), A, B)                    # 1,2% do total
    assert a == [] and cob["ir_outra_aliquota"] == 1
    (r,), _ = _roda(monkeypatch, tmp_path, nl(None), A, B)
    assert M.achado(r, _ob(140251.60)) is None                                                      # 210001/122443/2026: a OB mostra o desconto
    (r,), _ = _roda(monkeypatch, tmp_path, nl((("14.717,65",), "14.717,65")), A, B)
    assert M.achado(r, _ob(140251.60)) is None                                                      # 080002/014407/2026: desconto só do IR na OB
    assert M.ler_nl(nl((("147.323,10",), "147.323,10"))) is None                                    # a base de cálculo lida como retenção
