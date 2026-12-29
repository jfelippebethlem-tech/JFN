# -*- coding: utf-8 -*-
"""Texto de tela em português comum (29/12/2026): etapa e limite de fonte têm nome e resumo legíveis, sem código."""
import re

import yaml

from compliance_agent.limites_de_fonte import limites
from compliance_agent.qualidade.manchete_painel import motivo_legivel
from tools.pipelines_slo import CFG

_CODIGO = re.compile(r"`|\w_\w|\bstale\b|\bsweep\b|\bcron\b|\bjob\b|\.py\b")


def test_etapa_e_limite_tem_nome_e_resumo_sem_codigo():
    etapas = [(i["nome"], i.get("titulo"), i.get("resumo")) for i in yaml.safe_load(CFG.read_text(encoding="utf-8"))["pipelines"]]
    fontes = [(x["fonte"], x["titulo"], x["em_resumo"], x["o_que_fazer"]) for x in limites()]
    for chave, *textos in etapas + fontes:
        assert all(textos), chave
        assert not any(_CODIGO.search(t) for t in textos), chave


def test_motivo_do_nivel_em_portugues():
    assert motivo_legivel("n=2<30; amostra_nao_estratificada; ic95_sup=65.8%>25%") == (
        "só 2 casos decididos, de 30 exigidos; amostra não estratificada; limite superior de erro 65,8%, acima de 25%")
