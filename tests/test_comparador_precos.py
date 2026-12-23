# -*- coding: utf-8 -*-
"""comparador_precos — quem paga mais/menos pelo mesmo item; eficiência de órgão/fornecedor."""
from __future__ import annotations

import sqlite3

import pytest

from compliance_agent import comparador_precos as CP


@pytest.fixture()
def db(tmp_path):
    p = str(tmp_path / "t.db")
    con = sqlite3.connect(p)
    con.execute("""CREATE TABLE pncp_resultado (item_descricao TEXT, unidade_medida TEXT,
        valor_unitario REAL, quantidade REAL, orgao_nome TEXT, unidade_nome TEXT,
        fornecedor_nome TEXT, fornecedor_cnpj TEXT, ordem_classificacao INTEGER, data_pub TEXT,
        certame TEXT)""")
    ins = ("INSERT INTO pncp_resultado (item_descricao, unidade_medida, valor_unitario, quantidade, "
           "orgao_nome, unidade_nome, fornecedor_nome, fornecedor_cnpj, ordem_classificacao, "
           "certame) VALUES (?,?,?,?,?,?,?,?,1,?)")
    rows = [
        # "Locacao de Veiculo" comprada por 3 órgãos: A barato (10), B mediana (20), C caro (35)
        ("Locacao de Veiculo Picape Cabine Dupla", "Diaria", 10.0, 5, "ORG A", "ORG A", "FORN X", "11111111000111", "c1"),
        ("Locacao de Veiculo Picape Cabine Dupla", "Diaria", 20.0, 5, "ORG B", "ORG B", "FORN Y", "22222222000122", "c2"),
        ("Locacao de Veiculo Picape Cabine Dupla", "Diaria", 35.0, 5, "ORG C", "ORG C", "FORN Z", "33333333000133", "c3"),
    ]
    con.executemany(ins, rows)
    con.commit()
    con.close()
    return p


def test_buscar_grupos_casa_termo(db):
    d = CP.buscar_grupos("veiculo locacao", db_path=db, min_compras=3, min_orgaos=2)
    assert d["ok"] is True and d["n"] == 1
    g = d["grupos"][0]
    assert g["n_orgaos"] == 3 and g["mediana"] == 20.0
    assert g["min"] == 10.0 and g["max"] == 35.0 and g["dispersao"] == 3.5


def test_buscar_termo_sem_match(db):
    d = CP.buscar_grupos("medicamento", db_path=db)
    assert d["ok"] is True and d["n"] == 0


def test_comparar_ranqueia_orgaos_por_preco(db):
    grupo = CP.buscar_grupos("veiculo", db_path=db)["grupos"][0]["grupo"]  # chave normalizada
    d = CP.comparar(grupo, db_path=db)
    assert d["ok"] is True and d["mediana_geral"] == 20.0
    # ORG C é o mais caro (35 = 1,75× a mediana), ORG A o mais barato (10 = 0.5×)
    assert d["orgaos"][0]["nome"] == "ORG C" and d["orgaos"][0]["vs_geral"] == 1.75
    assert d["orgaos"][-1]["nome"] == "ORG A" and d["orgaos"][-1]["vs_geral"] == 0.5
    # fornecedores idem
    assert d["fornecedores"][0]["nome"] == "FORN Z"
    assert d["fornecedores"][0]["id"] == "33333333000133"


def test_comparar_grupo_inexistente(db):
    d = CP.comparar("inexistente", db_path=db)
    assert d["ok"] is False


def test_ranking_orgaos_exige_diversidade_de_itens(db):
    # com min_itens=8 e só 1 item comparável, ninguém entra (evita ranking com 1-2 itens)
    # (órgãos fictícios não são do RJ: 'todas' = ranking sem o corte de escopo de 19/11/2026)
    d = CP.ranking_orgaos(db_path=db, min_itens=8, esfera="todas")
    assert d["ok"] is True and d["n"] == 0
    # com min_itens=1, os 3 órgãos entram e ORG A é o mais eficiente (0.5×)
    d1 = CP.ranking_orgaos(db_path=db, min_itens=1, esfera="todas")
    assert d1["melhores"][0]["nome"] == "ORG A" and d1["melhores"][0]["razao_mediana"] == 0.5
    assert d1["piores"][0]["nome"] == "ORG C"


def test_ranking_sem_aba_so_tem_compra_do_rj(db):
    """Dono, 19/11/2026: "esquece a parte federal". Sem aba, órgão fora do RJ não entra no ranking."""
    c = sqlite3.connect(db)
    c.execute("ALTER TABLE pncp_resultado ADD COLUMN orgao_cnpj TEXT")
    c.execute("ALTER TABLE pncp_resultado ADD COLUMN municipio TEXT")
    c.execute("UPDATE pncp_resultado SET orgao_cnpj='42498600000171', orgao_nome='ESTADO DO RIO DE JANEIRO' "
              "WHERE certame='c3'")
    c.commit()
    c.close()
    d = CP.ranking_orgaos(db_path=db, min_itens=1)
    assert [o["nome"] for o in d["piores"]] == ["ORG C"]      # só a compra do Estado do RJ (c3)


def test_ressalva_presente(db):
    assert "Indício" in CP.buscar_grupos("x", db_path=db)["ressalva"]


def test_rotulo_item_colapsa_so_repeticao_exata():
    from compliance_agent.comparador_precos import rotulo_item
    assert rotulo_item("Controle Qualidade - Laboratório Controle Qualidade - Laboratório") == "Controle Qualidade - Laboratório"
    assert rotulo_item("TREINAMENTO QUALIFICAÇÃO  PROFISSIONAL TREINAMENTO QUALIFICAÇÃO PROFISSIONAL") == "TREINAMENTO QUALIFICAÇÃO PROFISSIONAL"
    assert rotulo_item("Papel A4 papel A4") == "Papel A4 papel A4"          # caixa diferente: não é repetição exata
    assert rotulo_item("Seringa") == "Seringa" and rotulo_item("Óleo óleo") == "Óleo óleo" and rotulo_item(None) == ""


# ── mesma unidade e mesmo produto (dono, 22/12/2026) ──
def _base(tmp_path, linhas, detalhe=()):
    p = str(tmp_path / "u.db")
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE pncp_resultado (item_descricao, unidade_medida, valor_unitario, quantidade, orgao_nome, "
                "unidade_nome, fornecedor_nome, fornecedor_cnpj, ordem_classificacao, data_pub, certame, item)")
    con.executemany("INSERT INTO pncp_resultado VALUES (?,?,?,5,?,?,'F','1',1,'2025-01-01',?,1)",
                    [(d, u, v, f"O{i}", f"O{i}", f"c{i}") for i, (d, u, v) in enumerate(linhas)])
    if detalhe:
        con.execute("CREATE TABLE pncp_item_detalhe (certame, item, cod_catalogo, tipo, pdm, detalhe)")
        con.executemany("INSERT INTO pncp_item_detalhe VALUES (?,1,?,?,NULL,?)",
                        [(f"c{i}", c, t, d) for i, (c, t, d) in enumerate(detalhe)])
    con.commit()
    con.close()
    return p


def test_galao_litro_e_frasco_viram_a_menor_unidade(tmp_path):
    db = _base(tmp_path, [("Alcool Etilico 70%", "Frasco 500 ML", 5.0), ("Alcool Etilico 70%", "Litro", 8.0),
                          ("Alcool Etilico 70%", "Galão 5 L", 35.0)])
    g = CP.buscar_grupos("alcool", db_path=db)["grupos"]
    assert len(g) == 1 and g[0]["unidade_medida"] == "mL"
    assert (g[0]["min"], g[0]["mediana"], g[0]["max"]) == (0.007, 0.008, 0.01)
    assert {e["unidade"] for e in g[0]["embalagens"]} == {"Frasco 500 mL", "Litro", "Galão 5 L"}


def test_carro_so_se_compara_com_a_mesma_categoria(tmp_path):
    d = "Locação de Veículos - Leves / Pesados"
    db = _base(tmp_path, [(d, "Diária", v) for v in (200, 210, 190, 900, 950, 1000, 300)],
               [(None, "S", "LOCAÇÃO VEÍCULO PICK-UP")] * 3 + [(None, "S", "LOCAÇÃO DE ÔNIBUS")] * 3 + [(None, "S", None)])
    r = CP.buscar_grupos("locacao", db_path=db)
    assert sorted(g["mediana"] for g in r["grupos"]) == [200, 950]
    assert "categoria do veículo" in r["nao_comparados"]["motivos"][0]["motivo"]


def test_codigo_do_catalogo_separa_o_que_o_nome_junta(tmp_path):
    db = _base(tmp_path, [("Pneu Veículo Automotivo", "Unidade", v) for v in (400, 420, 410, 1500, 1600, 1550, 9000)],
               [("1", "M", "PNEU ARO 14")] * 3 + [("2", "M", "PNEU ARO 22,5")] * 4)
    g = {x["mediana"]: x for x in CP.buscar_grupos("pneu", db_path=db)["grupos"]}
    assert sorted(g) == [410, 1550]
    d = CP.comparar(g[1550]["grupo"], db_path=db)
    assert [x["preco"] for x in d["a_conferir"]] == [9000]      # o preço isolado não some: vai para conferência


def test_nome_de_classe_nao_e_produto(tmp_path):
    r = CP.catalogo(db_path=_base(tmp_path, [("Seringa", "Unidade", v) for v in (1, 1.1, 1.2)]))
    assert r["n_grupos"] == 0 and r["nao_comparados"]["n"] == 3


def test_dose_diferente_nao_e_o_mesmo_remedio(tmp_path):
    """Estado (SIGA): a dose vem solta ('CONCENTRACAO: 2, UNIDADE: MG/ML') e sumia da chave."""
    t = "PRINCIPIO ATIVO: NOREPINEFRINA, CONCENTRACAO / DOSAGEM: {}, UNIDADE: MG/ML, VOLUME: {} ML, APRESENTACAO: AMPOLA"
    db = _base(tmp_path, [(t.format(2, 4), "UN", 4.0), (t.format(2, 4), "UN", 4.4), (t.format(2, 8), "UN", 8.0),
                          (t.format(8, 4), "UN", 9.0), (t.format(8, 4), "UN", 10.0), (t.format(8, 4), "UN", 11.0)])
    g = CP.buscar_grupos("norepinefrina", db_path=db)["grupos"]
    assert sorted((x["unidade_medida"], x["mediana"]) for x in g) == [("mL", 1.0), ("mL", 2.5)]


def test_acucar_por_quilo_e_produto_tubo_por_unidade_nao(tmp_path):
    db = _base(tmp_path, [("Açúcar", "Quilograma", 4), ("Açúcar", "Pacote 1 KG", 5), ("Açúcar", "Embalagem 500 G", 3)]
               + [("Tubo Para Coleta De Amostra Biológica", "Unidade", v) for v in (1, 1.1, 1.2)])
    d = CP.catalogo(db_path=db)
    assert [(g["unidade_medida"], g["mediana"]) for c in d["categorias"] for g in c["grupos"]] == [("g", 0.005)]


def test_injetavel_sem_dose_nao_se_compara(tmp_path):
    r = CP.catalogo(db_path=_base(tmp_path, [("Dexametasona", "Ampola 2,5 ML", v) for v in (1, 1.1, 1.2)]))
    assert r["n_grupos"] == 0 and "dose" in r["nao_comparados"]["motivos"][0]["motivo"]


def test_uma_so_unidade_por_grandeza_com_a_leitura_usual():
    """22/12/2026: um grupo de açúcar saía em R$/g e o vizinho, só com pacote de 1 kg, em R$/kg."""
    from compliance_agent.comparador_precos import _leitura_usual
    from compliance_agent.equivalencia_item import unidade_do_grupo
    assert unidade_do_grupo("g", {"kg"}) == unidade_do_grupo("g", {"mg", "kg"}) == ("g", 1.0)
    assert unidade_do_grupo("ml", {"L"}) == ("mL", 1.0) and unidade_do_grupo("min", {"hora"}) == ("hora", 60.0)
    assert _leitura_usual("g", 0.0043) == {"unidade": "kg", "mediana": 4.3} and _leitura_usual("unidade", 2.0) is None


def test_so_o_nome_coletivo_nao_e_equivalencia():
    from compliance_agent.equivalencia_item import _so_o_nome
    for n, un, dim in (("verdura in natura*", "quilograma", "g"), ("peixe in natura", "quilograma", "g"),
                       ("tubo cobre", "metro", "cm"), ("lidocaina cloridrato", "frasco 20,00 ml", "ml")):
        assert _so_o_nome(n, un, dim), n
    for n, un, dim in (("acucar", "embalagem 1,00 kg", "g"), ("cafe", "pacote 500,00 g", "g"), ("agua sanitaria", "frasco 1,00 l", "ml"),
                       ("cimento portland", "saco 50,00 kg", "g")):
        assert _so_o_nome(n, un, dim) is None, n


def test_embalagem_e_rotulo_legiveis():
    from compliance_agent.comparador_precos import _embalagem, rotulo_item
    assert {_embalagem(u) for u in ("Embalagem 1,00 KG", "EMBALAGEM 1,00 KG", "Embalagem 1 KG")} == {"Embalagem 1 kg"}
    assert _embalagem("UNIDADE 0,00") == "Unidade" and _embalagem("Frasco 0,50 L") == "Frasco 0,50 L"
    assert rotulo_item('"Açúcar"') == "Açúcar"


def test_servico_por_unidade_nao_se_compara_por_medida_sim():
    """23/12/2026: bufê (R$ 1.500 × R$ 17.190), poda de árvore e «Confecção Sacolas» entravam como equivalentes por serem
    «serviço» vendido por «unidade»; a unidade não diz convidados, porte nem tamanho."""
    from compliance_agent.comparador_precos import _norm_item
    from compliance_agent.equivalencia_item import equivalente, na_menor_unidade

    def eq(d, un, tipo="S"):
        m = na_menor_unidade(d, un)      # quando a própria unidade já não serve, o motivo sai daqui
        return equivalente({"d": d, "un": un, "tipo_catalogo": tipo}, _norm_item, m) if m["ok"] else (None, m["motivo"])

    for d in ("Serviços de buffet para fornecimento de Café da manhã ou da tarde para evento ou solenidade", "Confecção Sacolas",
              "Poda, Corte, Arrancamento de Árvores - prestação eventual de serviço de poda"):
        chave, motivo = eq(d, "UNIDADE")
        assert chave is None and "serviço" in motivo, d
    assert eq("Prestação de Serviços de Lavanderia", "KG")[0]                     # medida de verdade: compara
    assert eq("Serviço de roçada mecanizada de terreno", "M2")[0]
    assert eq("Locação de gerador com operador", "MES")[0]                        # tempo: compara
