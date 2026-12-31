# -*- coding: utf-8 -*-
"""desconto_do_imr_nao_aplicado: SAMU (SEI-080002/033274/2026) × medição dentro da meta."""
from __future__ import annotations

from compliance_agent.padroes import desconto_do_imr_nao_aplicado as I

SAMU = """R$ 2.915.555,60
20646,17
R$ 2.638.798,34
%
% 
APLICADO
HORAS CONTRATADAS
% EXECUTADO
0% DA FATURA
2% DA FATURA
4% DA FATURA
6% DA FATURA
ART. 155, LEI 14.133/21
0%
22854,00
21982,00
20646,17
1335,83
93,92%
INSTRUMENTO DE MEDIÇÃO DE RESULTADO (IMR)
DE 96 À 100% DAS HORAS MENSAIS CONTRATADAS
DE 94 A 95,9% DAS HORAS MENSAIS CONTRATADAS
DE 92 À 93,9% DAS HORAS MENSAIS CONTRATADAS
DE 90 À 91,9% DAS HORAS MENSAIS CONTRATADAS
ABAIXO DE 89,9% DAS HORAS MENSAIS CONTRATADAS
21982,00
"""
FICHA = """INSTRUMENTO DE MEDIÇÃO DE RESULTADO (IMR)
Execução das horas contratadas no mês Desconto
De 96 a 100% das horas mensais contratadas 0% da fatura
De 94 a 95,9% das horas mensais contratadas 2% da fatura
De 92 a 93,9% das horas mensais contratadas 4% da fatura
De 90 a 91,9% das horas mensais contratadas 6% da fatura
Presteza no atendimento dos pacientes X
"""


def _rodar(monkeypatch, tmp_path, **docs):
    pasta = tmp_path / "080002_033274_2026"
    pasta.mkdir(exist_ok=True)
    monkeypatch.setattr(I.C, "ler", lambda p, man, d, teto=None: docs[d["k"]])
    monkeypatch.setattr(I.C, "numero_doc", lambda d: "doc " + d["k"])
    return I._do_processo(pasta, {}, [{"k": k, "titulo": "Relatório de medição"} for k in docs])


def test_positivo_samu_cobriu_93_92_e_marcou_zero(monkeypatch, tmp_path):
    (a,), _ = _rodar(monkeypatch, tmp_path, a=SAMU, b="O valor \ntotal faturado em OUTUBRO de 2026 foi de R$ 2.638.798,34. (Dois")
    assert (a["sinal"], a["grau"], a["percentual"], a["desconto_pct"], a["valor"]) == ("desconto_nao_aplicado", "forte", 93.92, 4.0, 105551.93)
    assert "20.646,17 de 21.982,00 horas" in a["prova"] and "Inocentes não excluídas" in a["porque"]
    (a,), _ = _rodar(monkeypatch, tmp_path, a=SAMU.replace("\n0%\n", "\n4%\n"))
    assert (a["grau"], a["valor"]) == ("medio", 0.0), "sem a marca de 0% nem o valor faturado, não se afirma nenhum dos dois"


def test_abaixo_da_ultima_faixa_pede_sancao(monkeypatch, tmp_path):
    (a,), _ = _rodar(monkeypatch, tmp_path, a=SAMU.replace("20646,17", "17585,60").replace("93,92%", "80,00%"))
    assert (a["sinal"], a["grau"], a["percentual"]) == ("abaixo_do_piso", "medio", 80.0) and "art. 155" in a["prova"]


def test_negativo_dentro_da_meta_e_limite_da_faixa_nao_e_medicao(monkeypatch, tmp_path):
    bom = SAMU.replace("20646,17", "21322,54").replace("93,92%", "97,00%")
    assert I.executado(bom)[0] == 97.0 and _rodar(monkeypatch, tmp_path, a=bom)[0] == []
    assert I.executado(FICHA + "R$ 95.900,00 R$ 95.900,00 R$ 100.000,00 R$ 100.000,00") is None
    assert I.executado("93,92% 21982,00 20646,17") is None, "número que aparece uma vez só não é total"
    assert I.faixas("De 96 a 100% das horas 0% da fatura De 94 a 95,9% das horas") == []
    assert _rodar(monkeypatch, tmp_path, a="Relatório de atividades, sem tabela") [0] == []


def test_ficha_assinada_sem_o_percentual_e_fraca(monkeypatch, tmp_path):
    (a,), _ = _rodar(monkeypatch, tmp_path, a=FICHA)
    assert (a["sinal"], a["grau"], a["valor"]) == ("imr_sem_percentual", "fraco", 0.0)
    assert _rodar(monkeypatch, tmp_path, a=FICHA, b="obtendo o atingimento de 98,10% da meta")[0] == []
    assert I.desconto(I.faixas(FICHA), 93.92) == 4.0 and I.desconto(I.faixas(FICHA), 85.0) == 0.0
