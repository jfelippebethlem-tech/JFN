# -*- coding: utf-8 -*-
"""reajuste_pedido_fora_do_prazo — trechos literais dos contratos 030/2023, 009/2020 e 035/2022."""
from datetime import date
from pathlib import Path

import pytest

from compliance_agent.padroes import reajuste_pedido_fora_do_prazo as P

CONTRATO = ("PARÁGRAFO TERCEIRO — As partes convencionam que o prazo decadencial para o Contratado solicitar o pagamento "
            "do reajuste contratual, que deverá ser protocolizado na Unidade Protocoladora do órgão contratante, é de 60 "
            "(sessenta) dias, contados da publicação do índice ajustado contratualmente")
APOSTILA = ("tem por objeto o reajuste dos preços do Contrato de Obras nº 030/2023, divulgados pelos Boletins da EMOP nos "
            "733/23 e 745/24, (período de Novembro/2023 a Novembro/2024), obedecendo a solicitação da EMPRESA (indexadores "
            "nos 118061397, 120775032). CLÁUSULA SEGUNDA- DO VALOR O valor deste Termo de Apostilamento é de R$ 548.184,47")


def _candidatos(monkeypatch, documentos, tag="330018_001148_2022"):
    sel = [{"i": i, "titulo": t, "texto": x} for i, (t, x) in enumerate(documentos)]
    monkeypatch.setattr(P.C, "ler", lambda pasta, man, d, teto=None: d["texto"])
    return P._processo(Path(tag), {}, sel)[0]


def _roda(monkeypatch, documentos):
    return P.fora_do_prazo(_candidatos(monkeypatch, documentos))


BASE = [("Contrato 030/2023 (59873671)", CONTRATO), ("Termo de apostilamento de contrato 121518827", APOSTILA)]


def test_le_clausula_periodo_e_valor():
    assert P.prazo(CONTRATO) == 60
    a = P.apostila(APOSTILA)
    assert a["fim"] == (2024, 11) and min(a["pedidos"]) == 118061397 and a["valor"] == 548184.47
    assert P.ultimo_dia((2024, 11), 60) == date(2025, 3, 1) and P.ultimo_dia((2023, 10), 60) == date(2024, 1, 29)


@pytest.mark.parametrize("trecho,fim", [
    ("no período de JUNHO/2019 (índice EMOP inicial) a JUNHO/2021 (índice EMOP final)", (2021, 6)),
    ("relativo ao período de 11/2024 a 10/2025", (2025, 10)),
    ("período de Março/2022 (6710) a Março/2023 (7325)", (2023, 3))])
def test_formatos_do_periodo(trecho, fim):
    assert P.apostila(f"fica reajustado, {trecho}, conforme solicitação da Contratada (doc. SEI 32255524)")["fim"] == fim


def test_positivo_pedido_quase_um_ano_depois(monkeypatch):
    r = _roda(monkeypatch, BASE)
    assert len(r) == 1 and r[0]["grau"] == "medio" and r[0]["valor_reajuste"] == 548184.47
    assert "não antes de 01/11/2025" in r[0]["prova"] and "548.184,47" in r[0]["prova"]


def test_fraco_quando_o_parecer_trata_do_prazo(monkeypatch):
    r = _roda(monkeypatch, BASE + [("Parecer 120900000", "a decadência do reajuste foi afastada")])
    assert r[0]["grau"] == "fraco" and "o prazo é tratado em" in r[0]["prova"]
    regra = "desde que protocolize o pedido de reajuste no prazo decadencial estabelecido na cláusula nona"
    for titulo, texto in (("Parecer 120900000", CONTRATO + ", nos termos do art. 211 do Código Civil"),
                          ("Termo Aditivo 4º TA (120900000)", regra),
                          ("Parecer 120900001", "sob pena de preclusão da proposta; " + "x " * 200 + " do reajuste")):
        assert _roda(monkeypatch, BASE + [(titulo, texto)])[0]["grau"] == "medio", titulo


def test_negativo_primeiro_pedido_no_prazo(monkeypatch):
    antes = [("Carta Solicitação de Reajuste (90000000)", "sem data")]
    assert _roda(monkeypatch, BASE + antes) == []


def test_negativo_repactuacao_e_contrato_sem_a_clausula(monkeypatch):
    assert P.apostila(APOSTILA.replace("reajuste dos preços", "reajuste e repactuação")) is None
    assert _roda(monkeypatch, [("Contrato 030/2023 (59873671)", "sem prazo")] + BASE[1:]) == []


def test_numeracao_do_sei_so_cresce():
    pares = P._numeracao()
    assert len(pares) > 40 and [d for _, d in pares] == sorted(d for _, d in pares)
    assert P.nao_antes_de(118061397) == date(2025, 11, 1)      # carta de 29/10/2025, juntada em 04/11
    assert P.nao_antes_de(147663537) >= date(2026, 11, 1)      # apostila assinada em 01/12/2026
    assert P.nao_antes_de(1) is None


def test_tabela_resiste_a_numero_mal_lido_e_recusa_serie_que_nao_cresce():
    from tools.sei_numeracao import tabela
    jan = [(1000 + i, date(2025, 1, 2)) for i in range(9)] + [(9, date(2025, 1, 3)), (99999, date(2025, 1, 3))]
    fev = [(2000 + i, date(2025, 2, 2)) for i in range(9)]
    t = tabela(jan + fev + [(3000, date(2025, 3, 1))])
    assert list(t) == ["2025-01", "2025-02"] and 1000 <= t["2025-01"] <= 1008      # março tem um ato só: fora
    with pytest.raises(ValueError):
        tabela(jan + [(10 + i, date(2025, 2, 2)) for i in range(9)])


def test_negativo_pedido_no_prazo_em_outro_processo(monkeypatch):
    """Hydra: o pagamento (330001/000884/2024) só cita o pedido refeito; o primeiro está no processo da obra."""
    refeito = _candidatos(monkeypatch, BASE, "330001_000884_2024")
    no_prazo = _candidatos(monkeypatch, BASE + [("Carta Solicitação de Reajuste (90000000)", "sem data")])
    assert P.fora_do_prazo([dict(a) for a in refeito]) and P.fora_do_prazo(refeito + no_prazo) == []


def test_negativo_contrato_posterior_ao_indice_e_atraso_dentro_da_folga():
    base = {"processo": "SEI-1", "grau": "medio", "valor_reajuste": None, "_dias": 60, "_doc": "doc 1", "_tratam": None}
    verona = {**base, "contrato": "4/2024", "_pedido": 78317529, "_fim": (2023, 9)}
    por_pouco = {**base, "contrato": "5/2022", "_pedido": 64522287, "_fim": (2023, 8)}      # 2 dias
    assert P.fora_do_prazo([dict(verona), por_pouco]) == []
    assert len(P.fora_do_prazo([{**verona, "contrato": "4/2023"}])) == 1


def test_papel_que_paga_o_reajuste_anterior_nao_e_pedido(monkeypatch):
    pagos = [("Anexo 8.1 - Nota Fiscal  17º Medição de Reajustamento (90000001)", ""),
             ("Anexo 02.  MED. Reajuste 21ª (90000002)", ""), ("Anexo 2 - Publicação do Reajuste (90000003)", "")]
    assert "118061397" in _roda(monkeypatch, BASE + pagos)[0]["prova"]


def test_o_mesmo_reajuste_em_varios_processos_conta_uma_vez(monkeypatch):
    def soma(*tags, extra=()):
        return P.fora_do_prazo([a for t in tags for a in _candidatos(monkeypatch, BASE + list(extra), t)])
    r = soma("420001_003229_2026", "420001_004000_2026", "420001_005038_2026")
    assert len(r) == 1 and r[0]["processo"].endswith("003229/2026") and len(r[0]["outros_processos"]) == 2 and "_periodo" not in r[0]
    assert len(soma("420001_003229_2026", "510001_000068_2023")) == 2              # mesmo número em outro órgão é outro contrato
    tratado = _candidatos(monkeypatch, BASE + [("Parecer 120900000", "a decadência do reajuste foi afastada")], "420001_009999_2026")
    r = P.fora_do_prazo(_candidatos(monkeypatch, BASE, "420001_003229_2026") + tratado)
    assert len(r) == 1 and r[0]["grau"] == "fraco"


def test_contrato_de_mesmo_numero_em_outro_orgao_nao_empresta_o_pedido(monkeypatch):
    """SEGOV 002/2023 (pedido 94184571) saía com o pedido do 002/2023 da secretaria 510001."""
    segov = _candidatos(monkeypatch, BASE, "420001_003298_2026")
    outro = _candidatos(monkeypatch, BASE + [("Carta Solicitação de Reajuste (90000000)", "sem data")], "510001_000068_2023")
    r = P.fora_do_prazo(segov + outro)
    assert [x["processo"] for x in r] == ["SEI-420001/003298/2026"] and "118061397" in r[0]["prova"]
