# -*- coding: utf-8 -*-
"""29/12/2026, dono: «todos os dados das fontes precisam ser verificados pra nao ficarem vencidos» — o que não tinha rotina."""
from compliance_agent import siafe_agenda
from compliance_agent.fluxo import grafo


def test_gd_e_cpf_de_socio_tem_rotina_propria():
    r = grafo.carregar().rotinas
    assert "gd" in siafe_agenda.TAREFAS and r["siafe_gd"].agenda
    assert r["resolver_cpf_socios"].agenda


def test_cache_dos_cruzamentos_nao_espera_o_pncp():
    """O teto de 4 h estourava no PNCP (29/12) e conluio/comunidades ficavam sem recálculo."""
    passos = [" ".join(p) for p in grafo.carregar().rotinas["intel_cache"].passos]
    cache = next(i for i, p in enumerate(passos) if p.endswith("cruzamentos_intel cache"))
    pncp = next(i for i, p in enumerate(passos) if "collectors.pncp --incremental" in p)
    assert cache < pncp
