# -*- coding: utf-8 -*-
"""multa_de_tributo_recolhido_tarde — Fundação Saúde (SEI-080002/024121/2026) × UERJ por estimativa (SEI-260007/004859/2026)."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from compliance_agent.padroes import multa_de_tributo_recolhido_tarde as M


def nl(valor, numero="2026NL14567", credor="00394460010880 - MINISTÉRIO DA FAZENDA", obs="MULTA E JUROS DO INSS"):
    return ("Governo do Estado do Rio de Janeiro Nota de Liquidação Identificação Unidade Gestora Documento Emissão 294200 - FUNDACAO "
            f"SAUDE {numero} 26/08/26 Credor {credor} Natureza 339047 - Obrigações Tributárias Valor Obrigações Tributárias e "
            f"Contributivas 97 - MULTAS,\nJUROS E DEMAIS\nENCARGOS 71 - Reconhecimento da Obrigação (IMP. UNIÃO) {valor} Documentos "
            f"Comprobatórios Outros Total 9.999.999,99 Observação {obs}")


def pd(valor, numero="2026PD20053", da_nl="2026NL08783"):
    return ("Governo do Estado do Rio de Janeiro Programação de Desembolso Orçamentária Identificação 294200 - FS "
            f"{numero} 25/05/26 Detalhamento Nota Liquidação {da_nl} Credor 00394460010880 - MINISTÉRIO DA FAZENDA Natureza 339047 "
            "97 - MULTAS, JUROS E DEMAIS ENCARGOS 3698 - Pagamento da despesa empenhada e liquidada no Exercício Atual Consumindo "
            f"Limite de Saque - INTER União 93 - Obrigações Patronais, Tributárias e Contributivas {valor} Pagamentos 6.246.723,24")


def test_positivo_fundacao_saude_mede_so_o_encargo():
    e = M.encargo(nl("3.426.790,38"))
    assert (e["valor"], e["nl"], e["ug"], e["estimativa"]) == (3426790.38, "2026NL14567", "294200", False)
    assert M.grau(M.somar([e])) == "forte"


def test_positivo_banco_que_recebe_a_guia_tambem_e_fisco():
    assert M.encargo(nl("692.755,90", credor="60746948000112 - Banco Bradesco S.a."))["valor"] == 692755.90


def test_sem_a_liquidacao_vale_a_programacao_e_nunca_as_duas():
    p1, p2 = M.encargo(pd("744.941,02")), M.encargo(pd("7.875,06", numero="2026PD20051"))
    assert [i["valor"] for i in M.somar([p1, p1, p2])] == [752816.08]
    com_nl = M.somar([M.encargo(nl("752.816,08", numero="2026NL08783")), p1, p2])
    assert [i["valor"] for i in com_nl] == [752816.08]


def test_negativo_estimativa_e_fornecedor():
    uerj = M.encargo(nl("100.000,00", obs="PROCESSO DE DESPESA POR ESTIMATIVA JUROS E MULTAS ENCARGOS INSS"))
    assert uerj["estimativa"] and M.somar([uerj]) == []
    hupe = M.encargo(nl("150.000,00", numero="2025NL00198", obs="Previdência social / MULTAS /JUROS - HUPE - EXERC. 2025"))
    real = M.encargo(pd("1.815,79", numero="2025PD13132", da_nl="2025NL00198"))
    assert [i["valor"] for i in M.somar([hupe, real])] == [1815.79]
    assert M.encargo(nl("9,20", credor="12345678000190 - Tekno Sistemas De Engenharia Ltda")) is None
    assert M.encargo("Nota Fiscal. Multas, juros e demais encargos por conta da contratada.") is None


@pytest.mark.parametrize("valor,obs,esperado", [
    ("341.878,99", "MULTAS E JUROS. MEDIANTE O EFEITO DO AGRAVO DE INSTRUMENTO", "medio"),
    ("10.383,00", "MULTA INSS", "medio"), ("89,54", "MULTA INSS", "fraco")])
def test_grau(valor, obs, esperado):
    assert M.grau(M.somar([M.encargo(nl(valor, obs=obs))])) == esperado


def test_varrer_le_as_duas_fontes(tmp_path, monkeypatch):
    for tag in ("080002_024121_2026", "080002_099999_2026"):        # a mesma nota juntada em dois processos conta uma vez
        (tmp_path / tag).mkdir()
        (tmp_path / tag / "sei_139961199.aa.e4.json").write_text(json.dumps(
            {"doc_id": "sei:139961199", "paginas": [{"texto": nl("3.426.790,38")}]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(M, "TEXTO", tmp_path)
    monkeypatch.setattr(M.C, "grep_candidatos", lambda *a, **k: {})
    monkeypatch.setattr(M.C, "completar_com_ob", lambda a: None)
    monkeypatch.setattr(M.C, "travar_ocr_ia", lambda a: a)
    monkeypatch.setattr(M.C, "con_ro", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(M, "notas_com_ob", lambda con, notas: notas)
    r = M.varrer()
    assert [(a["processo"], a["grau"], a["valor_encargo"]) for a in r["achados"]] == [("SEI-080002/024121/2026", "forte", 3426790.38)]
    assert "sei:139961199" in r["achados"][0]["prova"] and r["achados"][0]["encargo_com_ob"] == 3426790.38


def test_nota_refeita_nao_entra_no_pago_e_a_complementar_entra():
    """SEI-020001/004811/2026: 2026NL01573 foi refeita como 01574, paga por OB «Pagamento Complementar» (enviada à mão)."""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (ug_emitente, nl, status, status_envio)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?)", [
        ("130100", "2026NL01574", "Contabilizado", "Enviado Manualmente"), ("130100", "2026NL01574", "Contabilizado", "Enviado Manualmente"),
        ("999999", "2026NL01573", "Contabilizado", "Processado e Pago"), ("130100", "2026NL00001", "Contabilizado", "Erro no Pagamento")])
    a = {"ug": "130100", "liquidacoes": [{"nl": "2026NL01573", "valor": 13553.80}, {"nl": "2026NL01574", "valor": 13553.80}]}
    b = {"ug": "130100", "liquidacoes": [{"nl": "2026NL00001", "valor": 5.0}]}
    M.com_ob([a, b], M.notas_com_ob(con, {("130100", n) for n in ("2026NL01573", "2026NL01574", "2026NL00001")}))
    assert (a["encargo_com_ob"], b["encargo_com_ob"]) == (13553.80, None)


def test_a_busca_acha_o_subitem_quebrado_em_duas_linhas():
    linhas = nl("2.092.277,40").splitlines()
    assert any(M.GREP in x for x in linhas) and not any("MULTAS, JUROS" in x for x in linhas)
