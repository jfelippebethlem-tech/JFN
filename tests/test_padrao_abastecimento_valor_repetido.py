# -*- coding: utf-8 -*-
"""abastecimento_valor_repetido — SEI-100003/000175/2026 (AGETRANSP × Prime, contrato 001/2024): faturas de julho/2026
(positivos) × fatura de janeiro/2026 do MESMO processo (negativo). Linhas reais, com o condutor omitido (LGPD)."""
import json

from compliance_agent.padroes import abastecimento_valor_repetido as D

CARVALHO = "POSTO DE GASOLINA CARVALHO E\nGOMES LTDA\n39.515.614/0001-\n41"
MASTER = "POSTO MASTER\n45.181.198/0001-\n95"
KM13 = "POSTO KM 13\n00.118.442/0001-\n37"
CATEDRAL = "POSTO DE GASOLINA CATEDRAL\n27.838.044/0001-\n41"


def _fatura(numero, linhas):
    corpo = "".join(f"{600000 + i}\n{data}\n{posto}\n{placa}\nGASOLINA\nR$ {bruto}\nR$ 1,00\nR$ 1,00\n-\nCONDUTOR\n"
                    for i, (data, posto, placa, bruto) in enumerate(linhas))
    return ("TICKETS DE TRANSAÇÕES\nTransação\nData\nEstabelecimento\nCNPJ\nPlaca\nServiço\nBruto\nLíquido\nConsiderado\n"
            f"Num Nota\nCondutor\n{corpo}FATURA: #{numero}\n")


# doc 138594625, fatura 3017414 (16 a 31/07/2026): as 12 linhas da SRO6C86 e parte das da RJZ9J89
JULHO_2 = _fatura("3017414", [
    ("16/07/2026", CATEDRAL, "RJZ9J89", "310,74"), ("17/07/2026", MASTER, "SRO6C86", "266,90"),
    ("17/07/2026", CATEDRAL, "RJZ9J89", "341,62"), ("18/07/2026", CARVALHO, "SRO6C86", "299,98"),
    ("20/07/2026", CARVALHO, "SRO6C86", "240,75"), ("20/07/2026", CATEDRAL, "RJZ9J89", "316,03"),
    ("21/07/2026", CARVALHO, "SRO6C86", "299,97"), ("21/07/2026", CATEDRAL, "RJZ9J89", "330,56"),
    ("22/07/2026", CARVALHO, "SRO6C86", "299,90"), ("22/07/2026", CATEDRAL, "RJZ9J89", "296,19"),
    ("23/07/2026", MASTER, "SRO6C86", "224,76"), ("23/07/2026", CATEDRAL, "RJZ9J89", "320,96"),
    ("24/07/2026", CARVALHO, "SRO6C86", "299,87"), ("24/07/2026", CATEDRAL, "RJZ9J89", "311,27"),
    ("25/07/2026", CARVALHO, "SRO6C86", "299,90"), ("27/07/2026", MASTER, "SRO6C86", "300,00"),
    ("27/07/2026", CATEDRAL, "RJZ9J89", "319,96"), ("28/07/2026", CARVALHO, "SRO6C86", "299,97"),
    ("28/07/2026", CATEDRAL, "RJZ9J89", "308,74"), ("29/07/2026", MASTER, "SRO6C86", "300,00"),
    ("29/07/2026", CATEDRAL, "RJZ9J89", "315,12"), ("31/07/2026", MASTER, "SRO6C86", "300,00")])
# doc 138581106, fatura 2987996 (1 a 15/07/2026): SRD1D01 no Posto KM 13
JULHO_1 = _fatura("2987996", [
    ("04/07/2026", KM13, "SRD1D01", "337,48"), ("04/07/2026", KM13, "SRD1D01", "324,50"),
    ("05/07/2026", KM13, "SRD1D01", "337,48"), ("07/07/2026", KM13, "SRD1D01", "337,48"),
    ("08/07/2026", KM13, "SRD1D01", "324,50"), ("08/07/2026", KM13, "SRD1D01", "330,59"),
    ("09/07/2026", KM13, "SRD1D01", "337,48"), ("11/07/2026", KM13, "SRD1D01", "337,48"),
    ("11/07/2026", KM13, "SRD1D01", "337,48"), ("13/07/2026", KM13, "SRD1D01", "337,48"),
    ("14/07/2026", KM13, "SRD1D01", "337,48")])
# doc 125482761, fatura 2746939 (1 a 15/01/2026): mesmas placas, uso frequente, valores do tanque de cada dia
JANEIRO = _fatura("2746939", [
    ("02/01/2026", CARVALHO, "SRO6C86", "286,28"), ("06/01/2026", CARVALHO, "SRO6C86", "248,56"),
    ("08/01/2026", CARVALHO, "SRO6C86", "173,14"), ("12/01/2026", CARVALHO, "SRO6C86", "291,69"),
    ("13/01/2026", CARVALHO, "SRO6C86", "132,39"), ("15/01/2026", CARVALHO, "SRO6C86", "217,75"),
    ("02/01/2026", CATEDRAL, "SRO6C85", "298,16"), ("05/01/2026", CATEDRAL, "SRO6C85", "294,08"),
    ("07/01/2026", CATEDRAL, "SRO6C85", "304,91"), ("09/01/2026", CATEDRAL, "SRO6C85", "302,47"),
    ("12/01/2026", CATEDRAL, "SRO6C85", "299,37"), ("14/01/2026", CATEDRAL, "SRO6C85", "299,14"),
    ("06/01/2026", KM13, "SRD1D03", "220,00"), ("07/01/2026", KM13, "SRD1D03", "205,00"),
    ("08/01/2026", KM13, "SRD1D03", "220,00"), ("13/01/2026", KM13, "SRD1D03", "225,50"),
    ("14/01/2026", KM13, "SRD1D03", "230,00"), ("15/01/2026", KM13, "SRD1D03", "215,00")])


def test_positivo_processo_de_origem():
    (r,) = D.avaliar_texto(JULHO_2)                       # só a SRO6C86: a RJZ9J89 é frequente, mas o valor varia
    assert (r["placa"], r["dias"], r["valor_min"], r["valor_max"]) == ("SRO6C86", 9, 299.87, 300.0)
    assert "18/07/2026 R$ 299,98" in r["trecho"]
    assert "17/07/2026" not in r["trecho"]                # a perícia disse R$ 300,00; a fatura diz R$ 266,90


def test_positivo_dois_abastecimentos_no_mesmo_dia_contam_um_dia():
    (r,) = D.avaliar_texto(JULHO_1)
    assert (r["placa"], r["dias"], r["abastecimentos"], r["valor_max"]) == ("SRD1D01", 7, 8, 337.48)


def test_negativo_fatura_regular_do_mesmo_processo():
    assert len(D.transacoes(JANEIRO)) == 18
    assert D.avaliar_texto(JANEIRO) == []


def test_negativo_cota_semanal_fixa_em_fatura_mensal():
    datas = ("01/06/2026", "08/06/2026", "15/06/2026", "22/06/2026", "29/06/2026", "30/06/2026")
    assert D.avaliar_texto(_fatura("1", [(d, KM13, "ABC1D23", "200,00") for d in datas])) == []


def test_varrer_le_o_texto_da_esteira_e_nao_conta_a_fatura_juntada_duas_vezes(tmp_path, monkeypatch):
    pasta = tmp_path / "sei_texto" / "100003_000175_2026"
    pasta.mkdir(parents=True)
    for doc, texto in (("138594625", JULHO_2), ("138594999", JULHO_2), ("125482761", JANEIRO)):
        (pasta / f"sei_{doc}.abc.e4.json").write_text(json.dumps(
            {"doc_id": f"sei:{doc}", "paginas": [{"texto": texto}]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(D, "TEXTO", tmp_path / "sei_texto")
    monkeypatch.setattr(D.C, "grep_candidatos", lambda *a, **k: {})
    monkeypatch.setattr(D.C, "completar_com_ob", lambda achados: None)
    r = D.varrer()
    (a,) = r["achados"]
    assert a["processo"] == "SEI-100003/000175/2026" and a["grau"] == "medio" and a["n_casos"] == 1
    assert "138594625" in a["prova"] and "CONDUTOR" not in a["prova"]
    assert r["universo"] == 1 and r["cobertura"]["faturas_lidas"] == 2
