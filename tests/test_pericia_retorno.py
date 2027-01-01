# -*- coding: utf-8 -*-
"""O que a perícia acha volta para as regras e para o vault (dono, 01/01/2027: «quero tudo automatizado»)."""
from __future__ import annotations

from compliance_agent import pericia_retorno as R

CPF = "123.456." + "789-09"           # fictício


def _a(ponto, grau=2, desc="empenho emitido depois do serviço", cit="NE de 18/11/2026", estado="VERIFICADO"):
    return {"ponto": ponto, "grau": grau, "descricao": desc, "citacao": cit, "estado": estado, "doc_id": "sei:1", "pagina": 1}


def _l(proc, *achados, fracao=1.0):
    return {"processo": proc, "fracao": fracao, "achados": list(achados), "em": "2027-01-01T12:00"}


def test_grave_sem_regra_do_mesmo_assunto_e_lacuna():
    r = R.cruzar([_l("050001/001570/2026", _a("O2"))], {"050001/001570/2026": {"cotacoes_diferenca_fixa"}})
    assert [(x["processo"], x["ponto"]) for x in r["sem_regra"]] == [("050001/001570/2026", "O2")]


def test_grave_com_regra_do_mesmo_assunto_esta_coberto():
    r = R.cruzar([_l("050001/001570/2026", _a("O2"))], {"050001/001570/2026": {"despesa_sem_previo_empenho"}})
    assert r["sem_regra"] == [] and r["cobertos"] == 1


def test_regra_que_ainda_nao_rodou_nao_e_dita_calada():
    """01/01/2027: `ratificacao_depois_da_ob` saiu no índice como «sim, e calou» no processo que lhe deu origem (150013/000410/2025); faltava rodar."""
    p = "150013/000410/2025"
    r = R.cruzar([_l(p, _a("C3"))], {p: set()}, sem_rodar={"ratificacao_depois_da_ob", "placa_cobrada_em_dois_contratos"})
    assert r["sem_regra"][0]["sem_rodar"] == ["ratificacao_depois_da_ob"]                     # só as do assunto
    assert "| C3 | 1 | sim; sem resultado neste nó: ratificacao_depois_da_ob |" in R.indice(r)
    assert "| C3 | 1 | sim, e calou |" in R.indice(R.cruzar([_l(p, _a("C3"))], {p: set()}))


def test_fato_do_tac_e_coberto_pela_regra_do_tac_e_so_por_ela():
    a = _a("O2", desc="serviço sem cobertura contratual, pago por Termo de Ajuste de Contas")
    p = "080002/011172/2026"
    assert R.cruzar([_l(p, a)], {p: {"pago_por_tac"}})["sem_regra"] == []
    assert R.cruzar([_l(p, a)], {p: set()})["sem_regra"][0]["assunto"] == "TAC"
    assert R.cruzar([_l(p, _a("X5", desc="a mesma foto em duas medições"))], {p: {"pago_por_tac"}})["sem_regra"]


def test_empenho_tardio_em_processo_de_tac_e_o_mesmo_fato_do_tac():
    p, a = "080002/018215/2026", _a("O2", desc="O empenho foi emitido em 06/08/2026, depois de encerrado o período do serviço")
    assert R.cruzar([_l(p, a)], {p: {"pago_por_tac"}})["sem_regra"] == []
    assert R.cruzar([_l(p, a)], {p: set()})["sem_regra"][0]["assunto"] == "O2"


def test_sensor_cobra_assunto_com_varios_processos_e_regra_que_a_pericia_nao_confirma():
    from tools.automelhoria_geral import avaliar_retorno
    d = {"por_assunto": {"O2": 9, "C5": 1}, "sem_regra": [{"processo": "1/1/2026", "assunto": "O2", "regra_existe": True, "descricao": "x"}] * 9
         + [{"processo": "1/9/2026", "assunto": "C5", "regra_existe": False, "descricao": "y"}],
         "regras": {"desconto_do_imr_nao_aplicado": {"confirmou": 9, "nao_viu": 39, "conferir": ["1/2/2026"]},
                    "pago_por_tac": {"confirmou": 174, "nao_viu": 0, "conferir": []}}}
    ids = {x["assinatura"] for x in avaliar_retorno(d)}
    assert ids == {"detector:retorno_lacuna:O2", "detector:retorno_regra:desconto_do_imr_nao_aplicado"}


def test_achado_sem_prova_ou_abaixo_de_grave_nao_cobra_regra():
    r = R.cruzar([_l("1/2/2026", _a("O2", grau=1), _a("O2", estado="INCERTO"))], {})
    assert r["graves"] == 0 and r["sem_regra"] == []


def test_mesmo_assunto_repetido_no_processo_conta_uma_vez():
    assert len(R.cruzar([_l("1/2/2026", _a("O2"), _a("O2"))], {})["sem_regra"]) == 1


def test_regra_acesa_e_processo_lido_inteiro_sem_nada_vai_a_conferencia():
    acesos = {"1/1/2026": {"despesa_sem_previo_empenho"}, "1/2/2026": {"despesa_sem_previo_empenho"}, "1/3/2026": {"despesa_sem_previo_empenho"}}
    r = R.cruzar([_l("1/1/2026", _a("O2")), _l("1/2/2026"), _l("1/3/2026", fracao=0.4)], acesos)
    c = r["regras"]["despesa_sem_previo_empenho"]
    assert (c["confirmou"], c["nao_viu"], c["lido_em_parte"]) == (1, 1, 1)
    assert c["conferir"] == ["1/2/2026"]


def test_sinal_fraco_nao_confirmado_nao_desmente_a_regra():
    r = R.cruzar([_l("1/2/2026"), _l("1/3/2026", _a("X7"))], {"1/2/2026": {"desconto_do_imr_nao_aplicado"}, "1/3/2026": {"desconto_do_imr_nao_aplicado"}},
                 fracos={("1/2/2026", "desconto_do_imr_nao_aplicado"), ("1/3/2026", "desconto_do_imr_nao_aplicado")})
    assert r["regras"] == {} and r["cobertos"] == 1


def test_achado_leve_no_mesmo_assunto_nao_desmente_a_regra():
    r = R.cruzar([_l("1/2/2026", _a("O2", grau=1))], {"1/2/2026": {"despesa_sem_previo_empenho"}})
    assert r["regras"]["despesa_sem_previo_empenho"]["confirmou"] == 1


def _de_arquivo():
    return {p.stem for p in (R.RAIZ / "config" / "padroes").glob("*.yaml")}


def test_toda_regra_de_codigo_tem_assunto_ou_e_da_unidade():
    """Regra nova sem assunto ficaria fora da calibração sem ninguém saber (dono, 01/01/2027: «os detectores todos»)."""
    from compliance_agent.sinais_regras import _PESSOAS
    todas = _de_arquivo() | {r for d in _PESSOAS.values() for r in d}
    assert sorted(todas - R.regras_do_mapa() - R.DA_UNIDADE) == []


def test_regra_do_mapa_existe():
    from compliance_agent.sinais_regras import _PESSOAS
    conhecidas = _de_arquivo() | {r for d in _PESSOAS.values() for r in d} | set(R.TAC)
    assert sorted(r for r in R.regras_do_mapa() - conhecidas if r.islower() and not r.startswith("e10.")) == []


def test_regra_acesa_sem_assunto_e_dita():
    assert R.cruzar([_l("1/2/2026")], {"1/2/2026": {"regra_nova_qualquer", "e10.c_sede_fachada"}})["sem_assunto"] == ["regra_nova_qualquer"]


def test_nota_tem_processo_citacao_e_aviso_e_mascara_cpf():
    t = R.nota(_l("050001/001570/2026", _a("O2", cit=f"pago a {CPF} em 18/11/2026")), {"despesa_sem_previo_empenho"})
    assert "050001/001570/2026" in t and "18/11/2026" in t and CPF not in t and R.AVISO in t


def test_fato_do_cerebro_tem_chave_estavel_e_nao_diz_pago():
    f = R.fato(_l("050001/001570/2026", _a("O2")))
    assert f["chave"] == "laudo-motor:050001/001570/2026" and "empenho" in f["texto"].lower() and " pago" not in f["texto"].lower()
