# -*- coding: utf-8 -*-
"""Testes da Skilltree (JFN 2.0, Onda 1): registro vivo de capabilities.yaml.

Cobre os criterios de aceite do spec (docs/refs/JFN-SPEC-SKILLTREE-YODA): render por
dominio, detalhe, reload com diff, fail-safe (YAML invalido mantem estado anterior),
validate (reusa o validador unico) e tool_specs (so PRONTO).
"""
from __future__ import annotations

import textwrap

import pytest


def _registry_fresh():
    from compliance_agent.skilltree import SkillTree

    st = SkillTree()
    st.reload()
    return st


def test_reload_popula_estado_e_diff():
    """reload() carrega capacidades, calcula sha e retorna o diff add/rm."""
    st = _registry_fresh()
    r = st.reload()
    assert st.capacidades, "deveria carregar capacidades"
    assert len(r["sha"]) == 12
    assert r["total"] == len(st.capacidades)
    # 2o reload identico => sem add/rm
    assert r["add"] == [] and r["rm"] == []


def test_cinco_skills_sistema_presentes():
    """As 5 capacidades de dominio 'sistema' da skilltree existem (aceite §5 do spec)."""
    st = _registry_fresh()
    esperadas = {"skills", "skill_detalhe", "skills_reload", "skills_sync", "skills_validate"}
    assert esperadas <= set(st.capacidades), f"faltam: {esperadas - set(st.capacidades)}"
    for cid in esperadas:
        assert st.capacidades[cid]["dominio"] == "sistema"


def test_render_agrupa_por_dominio_e_filtra():
    """/skills agrupa por dominio; /skills <filtro> reduz (aceite 1)."""
    st = _registry_fresh()
    full = st.render()
    assert "*SISTEMA*" in full and "Skilltree" in full
    so_sistema = st.render("sistema")
    assert "skills_reload" in so_sistema
    # filtro que nao casa nada
    assert "Nenhuma skill" in st.render("zzz_nao_existe_zzz")


def test_detalhe_skill_e_inexistente():
    """/skill <id> mostra rota/args/quando usar; id inexistente => mensagem amigavel (aceite 2)."""
    st = _registry_fresh()
    d = st.detalhe("skills_reload")
    assert "skills_reload" in d and "Quando usar" in d and "PRONTO" in d
    assert "nao existe" in st.detalhe("nao_existe_999")


def test_validate_reusa_validador_unico():
    """validate() delega ao validador unico e o YAML atual e valido (aceite 6)."""
    st = _registry_fresh()
    assert st.validate() == []


def test_tool_specs_ignora_ondas():
    """tool_specs() inclui PRONTO e exclui capacidades em ONDA N."""
    st = _registry_fresh()
    specs = st.tool_specs()
    nomes = {s.get("function", {}).get("name") or s.get("name") for s in specs}
    # 'trace' esta em ONDA 0 -> nao deve aparecer; 'skills' (PRONTO) deve
    assert "skills" in nomes
    assert "trace" not in nomes


def test_fail_safe_yaml_invalido_mantem_estado(tmp_path):
    """INVARIANTE: YAML novo invalido => reload levanta e o estado anterior e preservado.

    E o coracao da skilltree: nunca derrubar o roteador por um YAML quebrado."""
    from compliance_agent.skilltree import SkillTree

    bom = tmp_path / "cap.yaml"
    bom.write_text(textwrap.dedent(
        """
        meta: {versao: "9.9"}
        capacidades:
          - {id: x1, agente: jfn, dominio: teste, tipo: http, status: PRONTO, descricao: ok}
        """
    ), encoding="utf-8")
    st = SkillTree(path=bom)
    st.reload()
    assert set(st.capacidades) == {"x1"}
    sha_bom = st.sha

    # agora corrompe o arquivo e tenta recarregar
    bom.write_text(": : : [[[ invalido", encoding="utf-8")
    with pytest.raises(Exception):
        st.reload()
    # estado anterior intacto
    assert set(st.capacidades) == {"x1"}
    assert st.sha == sha_bom


def test_rotas_http_skilltree():
    """Onda 13 (parte JFN): /api/skills|skill|skills/reload|skills/validate respondem (o /skills do Yoda chama estas)."""
    import warnings
    warnings.filterwarnings("ignore")
    from fastapi.testclient import TestClient
    import server

    c = TestClient(server.app)
    assert c.get("/api/skills").json()["ok"] is True
    assert "SISTEMA" in c.get("/api/skills", params={"filtro": "sistema"}).json()["texto"]
    assert c.get("/api/skill", params={"id": "skills_reload"}).json()["ok"] is True
    assert c.post("/api/skills/reload").json()["ok"] is True
    assert c.get("/api/skills/validate").json()["ok"] is True


def test_id_duplicado_e_rejeitado(tmp_path):
    """_parse rejeita id duplicado (contrato unico, sem ambiguidade no roteador)."""
    from compliance_agent.skilltree import SkillTree

    p = tmp_path / "dup.yaml"
    p.write_text(textwrap.dedent(
        """
        capacidades:
          - {id: a, agente: jfn, dominio: t, tipo: http, status: PRONTO, descricao: a}
          - {id: a, agente: jfn, dominio: t, tipo: http, status: PRONTO, descricao: a2}
        """
    ), encoding="utf-8")
    st = SkillTree(path=p)
    with pytest.raises(ValueError):
        st.reload()


def test_render_menu_curado_e_enxuto():
    """/lista (render_menu) é CURADO e enxuto (não despeja as ~47 capacidades — UX, pedido do dono). O
    catálogo COMPLETO fica no /skills (render). Atualizado 2026-06-09."""
    from compliance_agent.skilltree import SkillTree
    st = SkillTree()
    st.reload()
    m = st.render_menu()
    n_itens = m.count("\n• ")
    # 25 em 2026-07-28: entrou "Responsáveis de um processo SEI" (/responsaveis). Teto subiu
    # depois de ler o menu inteiro — 25 capacidades distintas, nenhuma repetida nem variante
    # da outra. O teto existe contra despejo do catálogo, não contra capacidade nova.
    # 28 em 2026-07-29: entraram três do eixo de VÍNCULOS — beneficiário final (sobe a cadeia
    # societária até a pessoa física), parentesco entre sócios (hipótese medida por prevalência) e
    # "era sócio nesta data?" (série de 19 snapshots mensais da Receita). São capacidades distintas,
    # com pergunta própria; o teto existe contra despejo do catálogo, não contra capacidade nova. As
    # outras três do eixo (trocas societárias, histórico de uma pessoa, estado da série) entraram SEM
    # item de menu, de propósito: são detalhamento das três acima.
    # 29 em 2026-07-30: entrou `instrumento_mandato` — a minuta de requerimento (ALERJ) /
    # representação (TCE) em .docx, a PEÇA que o gabinete assina. Ela estava PRONTA e sem
    # nenhuma porta de entrada; quem a achou foi a catraca nova
    # (`test_capacidade_pronta_tem_superficie`), no primeiro uso. Capacidade distinta, com
    # pergunta própria e produto próprio — é exatamente o caso que o teto NÃO existe para barrar.
    # 30 em 2026-08-02: o menu chegou a 31 e a catraca pegou — mas o excedente eram DUAS coisas
    # diferentes. Uma era duplicata real: `processo_360_avaliar` (POST assíncrono) tinha item
    # próprio, e o leitor via "Avaliação 360 de um processo SEI" e "Avaliar um processo SEI (360)"
    # como se fossem capacidades distintas — mecanismo interno não é capacidade, o menu dele saiu.
    # A outra é capacidade nova de verdade (a avaliação 360 de processo, produto de 2026-08-01),
    # e para essa o teto sobe: ele existe contra despejo do catálogo, não contra capacidade nova.
    # 33 em 2026-09-09: o lote 1/4 pegou 33 > 30. As três a mais são capacidades novas com superfície
    # própria — "Lentes cruzadas (empresa em 2+ detectores)" (800ce1f2, 22/08) e as duas que 953e8fb5
    # (01/09) achou defasadas na superfície ("Lentes municipais", "Achados de gastos da Prefeitura").
    # Nenhuma é mecanismo interno nem duplicata; o teto existe contra despejo do catálogo.
    # 36 em 2026-09-15: três capacidades novas com produto e pergunta próprios — `tac_recorrente`
    # (quem o Estado paga por TAC, 12/09) e `imprensa_orgaos` (Google News por órgão, 12/09), que
    # entraram sem esta catraca rodar, e `lai_requerimento` (LAI automatizada: um botão → .docx
    # fundamentado com os documentos SEI nomeados e prazo registrado). `lai_prazos` e `pcrj_saude`
    # ficaram SEM item de menu, de propósito (detalhamento). O teto existe contra despejo do catálogo.
    # 37 em 2026-09-20: `acervo_buscar` — a busca ÚNICA de processos nas duas esferas (a ficha `acervo_processo` fica sem menu).
    # 38 em 2026-12-23: `reincidencia_fornecedor` — o mesmo problema da MESMA empresa em 3+ processos. Menu lido inteiro: não
    # repete «Lentes cruzadas» (uma empresa em vários detectores).
    # 39 em 2026-12-23: `quadro_ilicito` — os casos mais fortes e o que falta provar em cada um. É o objetivo declarado do dono
    # («descobrir improbidade, corrupção e irregularidades»), e nenhum item do menu respondia «quais são os casos fortes?».
    assert 6 <= n_itens <= 39                          # curado (grupos + exemplos), não as ~47 prontas
    assert "Relatório de um fornecedor" in m           # linguagem humana, não id técnico
    assert "/skills" in m                              # aponta o catálogo completo
    assert "GET /api" not in m                         # sem clutter técnico de rota
    assert st.render().count("`") > 40                 # o /skills (render) segue com o catálogo inteiro
