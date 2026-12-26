"""Achado verdadeiro descartado pelas regras largas de até 26/12/2026 volta ao laudo por regra, sem IA."""
import copy

import pytest

from compliance_agent.aplicacao.estagios import periciar as P
from tools import devolver_descartados as T

CIT = "o CRF do FGTS venceu em 24/08/2026"


@pytest.fixture(autouse=True)
def _tac(monkeypatch):
    monkeypatch.setenv(P.ENV_TAC_REGRA, "1")


def _a(descricao="Serviço prestado sem contrato e levado a pagamento por indenização", motivo=P.MOTIVO_NEGA_OB, grau=1, **k):
    return {"doc_id": "sei:1", "citacao": CIT, "descricao": descricao, "fundamento": "L14133 art. 68", "ponto": "O4", "forca_prova": "direta",
            "grau": grau, "estado": P.FALHA_CITACAO, "motivo": motivo, "doc_sha": "s", "inicio": 0, "fim": len(CIT), "pagina": 1, **k}


def _laudo(*desc, grau=1, estado=P.PROPOSTA, motivo=None, achados=(), lacunas=()):
    e = {"grau": grau, "estado": estado, "motivo": motivo, "achados": list(achados), "descartados": list(desc), "lacunas": list(lacunas)}
    gg = P.grau_global({"e": e})
    return {"processo": "080002/000001/2026", "chave": "k1", "versao": 3, "grau_global": gg, "estado_global": P.PROPOSTA if gg else P.INCERTO,
            "ob_paga": 10.0, "cobertura": {"fracao": 1.0}, "eixos": {"societario": e}}


def test_volta_guarda_a_marca_e_a_chave_da_leitura_e_nao_repete():
    velho = _laudo(_a(), achados=[{"grau": 1, "ponto": "S1", "doc_id": "sei:2"}])
    copia = copy.deepcopy(velho)
    novo, voltaram = T.laudo_com_devolvidos(velho)
    e = novo["eixos"]["societario"]
    assert [a["ponto"] for a in e["achados"]] == ["S1", "O4"] and not e["descartados"]
    a = e["achados"][1]
    assert a["estado"] == "VERIFICADO" and a["motivo"] is None and a["devolvido"] == P.MOTIVO_NEGA_OB
    assert novo["chave_lida"] == "k1" != novo["chave"] and novo["grau_global"] == 1 and len(voltaram) == 1
    assert velho == copia and T.laudo_com_devolvidos(novo) is None


def test_quem_nega_a_ob_ou_caiu_por_outro_motivo_fica_fora():
    assert T.laudo_com_devolvidos(_laudo(_a("Não há OB nos autos."), _a(motivo="citação não existe no documento"))) is None


def test_ausencia_volta_so_quando_a_peca_declara_a_falta_e_sai_das_lacunas():
    d = "Não consta o documento exigido, segundo o parecer"
    fica, volta = _a("Não consta relatório fotográfico", P.MOTIVO_SO_AUSENCIA), _a(d, P.MOTIVO_SO_AUSENCIA, citacao="Não foi possível verificar documento", ponto="J4")
    novo, voltaram = T.laudo_com_devolvidos(_laudo(fica, volta, lacunas=[d, "outra"]))
    e = novo["eixos"]["societario"]
    assert [a["ponto"] for _, a in voltaram] == ["J4"] and e["descartados"] == [fica] and e["lacunas"] == ["outra"]


def test_nota_sobe_so_com_norma_e_prova_direta():
    assert T.laudo_com_devolvidos(_laudo(_a(grau=2)))[0]["grau_global"] == 2
    novo, _ = T.laudo_com_devolvidos(_laudo(_a(grau=2, forca_prova="indireta")))
    assert novo["grau_global"] == 1 and "R10" in novo["eixos"]["societario"]["achados"][0]["nota"]


def test_eixo_incerto_so_vira_proposta_quando_a_falta_de_achado_era_o_motivo():
    sem_grau = _laudo(_a(), grau=None, estado=P.INCERTO, motivo=P.SEM_GRAU_VALIDADO)
    novo, _ = T.laudo_com_devolvidos(sem_grau)
    assert novo["eixos"]["societario"]["estado"] == P.PROPOSTA and novo["grau_global"] == 1 and novo["estado_global"] == P.PROPOSTA
    assert T.laudo_com_devolvidos(sem_grau, frozenset({"societario"}))[0]["grau_global"] is None      # o modelo já o tinha por incerto
    novo, _ = T.laudo_com_devolvidos(_laudo(_a(grau=2), estado=P.INCERTO, motivo="o modelo declarou o eixo incerto"))
    assert novo["eixos"]["societario"]["estado"] == P.INCERTO and novo["grau_global"] is None


def test_achado_igual_ja_no_laudo_nao_entra_duas_vezes():
    igual = {**_a(), "estado": "VERIFICADO", "motivo": None}
    assert T.laudo_com_devolvidos(_laudo(_a(), achados=[igual])) is None


def test_mesmo_cnpj_em_dois_formatos_nao_e_divergencia():
    falso = "A OB é do mesmo valor, com credor sob outro identificador ({b}); a peça traz {a}. Falta a data do pagamento"
    igual, outro = falso.format(a="12.345.678/0001-90", b="12345678000190"), falso.format(a="12.345.678/0001-90", b="98765432000110")
    assert T.laudo_com_devolvidos(_laudo(_a(igual))) is None and T.laudo_com_devolvidos(_laudo(_a(outro))) is not None
    assert P.regras_do_achado({**_a(igual), "motivo": None}, None)["motivo"] == P.MOTIVO_MESMO_ID
    assert not P.mesmo_id_dito_divergente("O CNPJ 12.345.678/0001-90 coincide com o da OB (12345678000190), mas a razão social diverge")


def test_classes_que_erraram_na_conferencia_ficam_descartadas():
    vencida = _a("O CRF do FGTS venceu em 09/08/2026, antes do pagamento de 11/08/2026", ponto="S2")
    remete = _a("A OB é menor que a condenação, sem sinal de pagamento a maior; só se esclarece com a guia, que está em outra fatia")
    assert T.laudo_com_devolvidos(_laudo(vencida, remete)) is None
