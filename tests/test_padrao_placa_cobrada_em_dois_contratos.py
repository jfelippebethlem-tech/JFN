# -*- coding: utf-8 -*-
"""placa_cobrada_em_dois_contratos — SEGOV × Let's Rent a Car, 2024 (positivo) e as inocentes reais que caíram na
leitura de 26/12/2026 (negativos). Linhas copiadas das medições."""
import json

from compliance_agent.padroes import placa_cobrada_em_dois_contratos as D

CAB = "MODELO\nVEÍCULO\nPLACA\nSTATUS\n"


def _lets(ct, placa, ini, fim, unit, fator="1,000000", total=None):
    return (f"{placa}\nMOBILIZADO\n{ini}\n{fim}\n30\n{unit}\nR$       \n{fator}\n{total or unit}\nR$        \nOSP\n{ct}\n"
            "DUCATO MINIBUS 16L\n")


# SEI-420001/003297/2024, doc 038 (contrato 055/2021): a linha de abril sai com «0,02721425» no lugar do contrato,
# e a de junho traz a data da mobilização no lugar do início do mês
C55 = CAB + (_lets("CT 055-2021", "RTO5H48", "01/03/2024", "31/03/2024", "8.294,28")
             + _lets("0,02721425", "RTO5H48", "01/04/2024", "30/04/2024", "8.294,28")
             + _lets("CT 055-2021", "RTO5H48", "01/05/2024", "31/05/2024", "8.294,28")
             + _lets("CT 055-2021", "RTO5H48", "14/12/2021", "30/06/2024", "8.294,28")
             + _lets("CT 055-2021", "RTO5H48", "01/07/2024", "31/07/2024", "8.294,28"))
# SEI-420001/003306/2024, docs 043 a 047 (contrato 007/2019): em julho a RKE5E98 entra no lugar
C07 = CAB + "".join(_lets("CT 007/2019", "RTO5H48", a, b, "7.802,04") for a, b in (
    ("01/03/2024", "31/03/2024"), ("01/04/2024", "30/04/2024"), ("01/05/2024", "31/05/2024"),
    ("01/06/2024", "30/06/2024"))) + _lets("CT 007/2019", "RKE5E98", "01/07/2024", "31/07/2024", "7.802,04")


def _cruzar(*textos):
    return D.cruzar([x for t in textos for x in D.linhas(t)])


def test_positivo_van_da_segov_em_dois_contratos():
    (g,) = _cruzar(C55, C07)
    assert (g["placa"], g["contratos"]) == ("RTO5H48", ["055/2021", "007/2019"])
    assert [y["ini"].month for _, y in g["pares"]] == [3, 4, 5, 6]               # julho não: já é a RKE5E98
    assert round(sum(y["valor"] for _, y in g["pares"]), 2) == 31208.16


def test_negativo_contrato_sucessor():
    # RJY5F87: Detran, 038/2020, até 03/12/2025; SEGOV, 021/2025, a partir de 05/01/2026
    antes = CAB + _lets("CT 038/2020", "RJY5F87", "01/12/2025", "03/12/2025", "962,56")
    depois = CAB + _lets("CT 21/2025", "RJY5F87", "05/01/2026", "31/01/2026", "10.098,00")
    assert len(D.linhas(antes)) == len(D.linhas(depois)) == 1 and _cruzar(antes, depois) == []


def test_negativo_reserva_sem_custo_e_substituicao_em_dias_distintos():
    reserva = CAB + _lets("CT 007/2019", "QXV1H83", "01/03/2024", "31/03/2024", "7.802,04", "0,000000", "-")
    outro = CAB + _lets("CT 055-2021", "QXV1H83", "01/03/2024", "31/03/2024", "8.294,28")
    # RLX3G89, SEI-150001/012360/2025: linha de março/2024 com 0 dia e valor 0, só o preço unitário preenchido
    assert D.linhas("PLACA | RLX3G89 | 2979.07 | 2024-03-01 00:00:00 | 2024-03-01 00:00:00 | 2024-03-31 00:00:00 | "
                    "2022-01-31 00:00:00 | 0 | 0 | EFETIVO") == []
    assert D.linhas(reserva) == [] and _cruzar(reserva, outro) == []
    a = CAB + _lets("CT 007/2019", "RJS4G73", "01/10/2024", "06/10/2024", "1.560,41")
    b = CAB + _lets("CT 002/2022", "RJS4G73", "07/10/2024", "31/10/2024", "6.911,90")
    assert _cruzar(a, b) == []


def test_negativo_mesmo_contrato_em_dois_processos_e_aba_velha_colada():
    # CS Brasil: a aba de dezembro/2023 segue colada nas planilhas de 2025 dos contratos 064/2021 e 013/2022
    linha = ("PLACA | RJL8C89 | 3451.73 | 2023-12-01 00:00:00 | 2023-12-01 00:00:00 | 2023-12-31 00:00:00 | "
             "2022-10-31 00:00:00 | 30 | 3451.73 | EFETIVO")
    a, b = "CONTRATO 064/2021 " + linha, "CONTRATO 013/2022 " + linha
    (x,) = D.linhas(a)
    assert (x["contrato"], x["valor"], x["ini"].isoformat(), x["fim"].isoformat()) == (
        "064/2021", 3451.73, "2023-12-01", "2023-12-31")
    assert _cruzar(a, a) == [] and _cruzar(a, b) == []


def test_contrato_na_coluna_depois_de_edital_e_ata():
    # SEI-420001/006282/2025, doc 121615609: o cabeçalho não diz o contrato, a linha diz (3ª coluna, depois de edital e ata)
    def linha(ct, valor):
        return (f"SEGURANÇA PRESENTE | 010/2021 | 010/2021 | {ct} | - | GOL 1.6 | 9BWAB45U3NT069925 | RTG9C09 | {valor} | "
                f"2025-12-01 00:00:00 | 2025-12-01 00:00:00 | 2025-12-31 00:00:00 | 2022-04-29 00:00:00 | 30 | {valor}\n")
    (x,) = D.linhas("PLACA\n" + linha("064/2021", "3610.53"))
    assert (x["contrato"], x["valor"]) == ("064/2021", 3610.53)
    (g,) = _cruzar("PLACA\n" + linha("064/2021", "3610.53"), "PLACA\n" + linha("013/2022", "3222.51"))
    assert g["contratos"] == ["064/2021", "013/2022"]


def test_placa_antiga_e_mercosul_sao_a_mesma_e_contrato_incerto_nao_acusa():
    assert D.placa("LPX-7843") == D.placa("LPX7I43") == "LPX7I43"
    dois = CAB + "CONTRATO 001/2020 CONTRATO 053/2021 " + _lets("", "RTO5H48", "01/03/2024", "31/03/2024", "500,00")
    assert D.linhas(dois)[0]["contrato"] is None and _cruzar(dois, C55) == []


def test_varrer_grava_o_caso(tmp_path, monkeypatch):
    for tag, texto in (("420001_003297_2024", C55), ("420001_003306_2024", C07)):
        (tmp_path / tag / "texto").mkdir(parents=True)
        (tmp_path / tag / "texto" / "038_anexo_medicoes.txt").write_text(texto, encoding="utf-8")
        (tmp_path / tag / "manifest.json").write_text(json.dumps({"total_arvore": 1, "docs": [
            {"i": 38, "titulo": "Anexo Medições (84961000)", "texto": "texto/038_anexo_medicoes.txt"}]}), encoding="utf-8")
    monkeypatch.setattr(D.C, "ACERVO", tmp_path)
    monkeypatch.setattr(D.C, "grep_candidatos", lambda *a, **k: {t: ["038_anexo_medicoes.txt"] for t in (
        "420001_003297_2024", "420001_003306_2024")})
    monkeypatch.setattr(D.C, "completar_com_ob", lambda a: None)
    r = D.varrer()
    (a,) = r["achados"]
    assert (a["grau"], a["meses"], a["valor_a_explicar"], a["placa"]) == ("medio", 4, 31208.16, "RTO5H48")
    assert {a["processo"], a["outro_processo"]} == {"SEI-420001/003306/2024", "SEI-420001/003297/2024"}
    assert "R$ 7.802,04" in a["prova"] and "Não prova carro inexistente" in a["porque"]
