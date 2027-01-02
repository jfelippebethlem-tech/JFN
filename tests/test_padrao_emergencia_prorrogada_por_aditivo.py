# -*- coding: utf-8 -*-
"""emergencia_prorrogada_por_aditivo — contrato de emergência não se prorroga, e o aditivo o levou além do teto legal."""
from datetime import date

import pytest

from compliance_agent.padroes import _extrato_doe as E
from compliance_agent.padroes import emergencia_prorrogada_por_aditivo as P

ORIG = ("INSTRUMENTO: CONTRATO Nº 004/2023. PARTES: INSTITUTO VITAL BRAZIL S.A (IVB) e BETEL DO BRASIL SERVIÇOS DISTRIBUIÇÃO E IMPORTAÇÃO LTDA. OBJETO: Contratação emergencial de empresa especializada, para locação de "
        "Grupo de Geradores. PRAZO: 180 (cento e oitenta) dias. DATA DA ASSINATURA: 05/06/2023. PROCESSO N° SEI-080005/000501/2023")
T1 = ("INSTRUMENTO: PRIMEIRO TERMO ADITIVO AO CONTRATO N° 004/2023. PARTES: INSTITUTO VITAL BRAZIL S/A E BETEL DO BRASIL SERVIÇOS DISTRIBUIÇÃO E IMPORTAÇÃO LTDA. OBJETO: prorrogação do prazo de vigência do Contrato nº 004/2023. "
      "VALOR TOTAL: R$ 543.000,00. DATA DA ASSINATURA: 04/12/2023. PROCESSO Nº SEI-080005/000501/2023.")
T3 = T1.replace("PRIMEIRO", "TERCEIRO").replace("04/12/2023", "03/06/2024").replace("VALOR TOTAL", "PRAZO: 90 (noventa) dias. VALOR TOTAL")


def _x(*ts):
    return [{**E.extratos(t)[0], "publicado": E.extratos(t)[0]["assinatura"]} for t in ts]


def _r(*ts):
    o, *termos = _x(*ts)
    return P.ler(o, termos)


def test_positivo_estatal_tres_termos_passam_de_180_dias():
    r = _r(ORIG, T1, T3)
    assert (r["teto"], r["fim"], len(r["termos"])) == (180, date(2024, 9, 1), 2)
    assert r["total"] == (date(2024, 9, 1) - date(2023, 6, 5)).days and r["excesso"] == r["total"] - 180
    assert P.julgar(r) == "forte"


def test_soma_das_duracoes_quando_o_termo_foi_assinado_antes_do_fim():
    lei = ORIG.replace("INSTITUTO VITAL BRAZIL S.A (IVB)", "UERJ").replace("PROCESSO", "FUNDAMENTO: art. 24, IV, da Lei 8.666/93. PROCESSO")
    t = T1.replace("INSTITUTO VITAL BRAZIL S/A", "UERJ").replace("04/12/2023", "20/11/2023").replace("Contrato nº 004/2023. VALOR", "Contrato nº 004/2023, por 180 dias. VALOR")
    r = _r(lei, t)
    assert (r["teto"], r["total"]) == (180, 360) and P.julgar(r) == "forte"


def test_contrato_sem_processo_no_extrato_usa_o_do_aditivo():
    assert _r(ORIG.replace(" PROCESSO N° SEI-080005/000501/2023", ""), T1, T3)["processo"] == "SEI-080005/000501/2023"


def test_obra_nao_passa_de_medio():
    o = ORIG.replace("INSTITUTO VITAL BRAZIL S.A (IVB)", "DER/RJ").replace("Contratação emergencial de empresa especializada, para locação de Grupo de Geradores", "Execução de obra emergencial de contenção").replace("PROCESSO", "FUNDAMENTO: Lei nº 8.666/93. PROCESSO")
    t = T3.replace("INSTITUTO VITAL BRAZIL S/A", "DER/RJ")
    assert P.julgar(_r(o, t)) == "medio"


@pytest.mark.parametrize("de,para", [
    ("Contratação emergencial de empresa especializada", "Contratação de empresa especializada"),                                     # não é emergência
    ("Contratação emergencial de empresa especializada, para locação", "Pregão Eletrônico 33/2024. Contratação emergencial, para locação"),   # houve licitação
    ("Contratação emergencial de empresa especializada, para locação", "Manutenção preventiva, corretiva e emergencial"),            # atendimento emergencial, não a contratação
    ("004/2023. PARTES: INSTITUTO VITAL BRAZIL S.A (IVB) e BETEL DO BRASIL SERVIÇOS DISTRIBUIÇÃO E IMPORTAÇÃO LTDA. OBJETO: Contratação emergencial",
     "004/2024. PARTES: Universidade do Norte Fluminense e BETEL DO BRASIL LTDA. FUNDAMENTO: Lei 8.666/1993. OBJETO: Aquisição"),       # «2024. PARTES: Univ» não é o art. 24, IV
    ("PRAZO: 180 (cento e oitenta) dias. ", ""),                                                                                      # sem prazo escrito não há conta
    ("PRAZO: 180 (cento e oitenta) dias", "PRAZO: 12 (doze) meses"),                                                                  # já nasceu acima do teto: outra irregularidade
])
def test_negativos_do_contrato(de, para):
    o = ORIG.replace(de, para)
    n = E.extratos(o)[0]["contrato"].split("/")
    assert de in ORIG and _r(o, *(t.replace("004/2023", f"00{n[0]}/{n[1]}") for t in (T1, T3))) is None


def test_negativo_lei_14133_dentro_de_um_ano():
    o = ORIG.replace("INSTITUTO VITAL BRAZIL S.A (IVB)", "DER/RJ").replace("PROCESSO", "FUNDAMENTO: Lei nº 14.133/2021. PROCESSO")
    t = T1.replace("INSTITUTO VITAL BRAZIL S/A", "DER/RJ").replace("Contrato nº 004/2023. VALOR", "Contrato nº 004/2023, por 120 dias. VALOR")
    assert _r(o, t) is None


def test_negativo_termo_sem_prorrogacao_ou_de_outro_contrato():
    assert _r(ORIG, T3.replace("prorrogação do prazo de vigência do Contrato nº 004/2023", "acréscimo de valor")) is None
    assert _r(ORIG, T3.replace("BETEL DO BRASIL SERVIÇOS DISTRIBUIÇÃO E IMPORTAÇÃO", "OUTRA").replace("000501", "000777")) is None


def test_registrado():
    from compliance_agent import pericia_retorno as R
    assert all(P.ID in R.ASSUNTO[a] for a in ("J3", "J5"))
