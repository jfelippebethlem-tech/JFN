# -*- coding: utf-8 -*-
"""Paleta única por órgão/UG (config/cores_orgaos.yaml) — grafo do Obsidian e galáxia do painel."""
import json
import re

from compliance_agent import cores_orgaos as co

NOMES = {"180100": "Secretaria de Estado de Educacao", "133100": "ITERJ — Instituto de Terras e Cartografia do ERJ",
         "999900": "Órgão Qualquer do Estado"}


def test_paleta_e_contrato_principais_distintas_e_resto_estavel():
    cfg = co.carregar()
    assert len(cfg["principais"]) <= len(cfg["paleta"]) and len(set(cfg["paleta"])) == len(cfg["paleta"])
    principais = [co.cor(u) for u in cfg["principais"]]
    assert len(set(principais)) == len(principais)
    assert co.cor("180100") == cfg["paleta"][cfg["principais"].index("180100")]
    assert co.cor("ug:180100") == co.cor("180100")                    # a galáxia chama pelo aglomerado
    assert co.cor("999900") == co.cor("999900") and re.fullmatch(r"#[0-9A-F]{6}", co.cor("999900"))
    assert co.cor("999900") != co.cor("999901")
    for vazio in ("", None, "sem:orgao", "vault:dossies", "indeterminado", "sem:sem_ob", "sem:so_tfe",
                  "sem:dossie_sem_sei_cnpj", "vault:dossies_x"):        # baldes por motivo da galáxia: cinza também
        assert co.cor(vazio) == cfg["indeterminado"]


def test_slug_usa_sigla_curada_ou_do_nome_canonico_e_nunca_inventa():
    assert co.slug_orgao("180100", NOMES) == "seeduc"
    assert co.slug_orgao("133100", NOMES) == "iterj"
    assert co.slug_orgao("999900", NOMES) == "orgao-qualquer-do-estado"
    assert co.slug_orgao("555555", NOMES) == "indeterminado" and co.slug_orgao("", NOMES) == "indeterminado"


def test_marcar_nota_poe_tags_e_propriedades_sem_tocar_no_resto_e_e_idempotente():
    nota = "---\ntipo: caso\ntags: [caso, tac]\nresumo: x\n---\n# corpo\n#ug/000000 no corpo fica\n"
    m = co.marcar_nota(nota, "180100", NOMES)
    assert "tags: [caso, tac, ug/180100, orgao/seeduc]" in m and 'ug: "180100"' in m
    assert "orgao: Secretaria de Estado de Educacao" in m and m.endswith("# corpo\n#ug/000000 no corpo fica\n")
    assert co.marcar_nota(m, "180100", NOMES) == m
    assert co.marcar_nota(m, "133100", NOMES) == m                    # a UG declarada na nota vence a lida de fora
    troca = co.marcar_nota(m.replace('ug: "180100"', 'ug: "133100"'), None, NOMES)   # corrigiu a UG: a tag antiga sai
    assert "ug/180100" not in troca and "orgao/iterj" in troca
    assert co.marcar_nota("sem frontmatter", "180100", NOMES) is None


def test_marcar_nota_respeita_ug_do_autor_lista_em_bloco_e_desconhecido():
    autor = '---\nug: "133100"\norgao: ITERJ\ntags:\n  - caso\n  - ug/999999\n# jfn:propriedades — x\ncnpj:\n# jfn:propriedades:fim\n---\ncorpo\n'
    m = co.marcar_nota(autor, None, NOMES)                            # None = usar a UG que a nota já declara
    assert "  - caso\n  - ug/133100\n  - orgao/iterj\n" in m and "ug/999999" not in m
    assert m.count("ug:") == 1 and "orgao: ITERJ\n" in m             # chave do autor não é repetida nem trocada
    sem = co.marcar_nota("---\ntipo: caso\nug:\n# jfn:propriedades — x\n# jfn:propriedades:fim\n---\nc\n", None, NOMES)
    assert "tags: [orgao/indeterminado]\n# jfn:propriedades — x" in sem and "ug/" not in sem


def test_grupos_do_grafo_principais_primeiro_e_cor_igual_a_da_paleta():
    g = co.grupos_obsidian({"999900", "180100", "296100"})
    assert [x["query"] for x in g] == ["tag:#ug/296100", "tag:#ug/180100", "tag:#ug/999900", "tag:#orgao/indeterminado"]
    assert g[1]["color"] == {"a": 1, "rgb": int(co.cor("180100")[1:], 16)}


def test_aplicar_vault_marca_casos_e_grava_grafo_preservando_o_resto(tmp_path):
    (tmp_path / "casos").mkdir()
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / "casos" / "a.md").write_text('---\ntipo: caso\nug: "180100"\ntags: [caso]\n---\nx\n', encoding="utf-8")
    (tmp_path / "casos" / "b.md").write_text("---\ntipo: caso\ntags: [caso]\n---\nx\n", encoding="utf-8")
    (tmp_path / ".obsidian" / "graph.json").write_text(json.dumps({"scale": 0.5, "colorGroups": []}), encoding="utf-8")
    r = co.aplicar_vault(tmp_path, NOMES, pastas=("casos",), idade_min_s=0)
    assert r == {"notas": 2, "marcadas": 2, "indeterminadas": 1, "grupos": 2}
    assert "orgao/indeterminado" in (tmp_path / "casos" / "b.md").read_text(encoding="utf-8")
    grafo = json.loads((tmp_path / ".obsidian" / "graph.json").read_text(encoding="utf-8"))
    assert grafo["scale"] == 0.5 and grafo["colorGroups"][0]["query"] == "tag:#ug/180100"
    assert co.aplicar_vault(tmp_path, NOMES, pastas=("casos",), idade_min_s=0)["marcadas"] == 0


def test_ug_declarada_que_nao_e_ug_cede_a_lida_de_fora_e_lista_vale_a_primeira_valida():
    # 19/11/2026: DEGASE declarava ug "030002" (prefixo SEI, não UG) e a nota ficava orgao/indeterminado para sempre
    degase = '---\nug: "030002"\ntags: [caso, orgao/indeterminado]\n---\nc\n'
    m = co.marcar_nota(degase, "180100", NOMES)
    assert "tags: [caso, ug/180100, orgao/seeduc]" in m and 'ug: "030002"' in m      # chave do autor não é reescrita
    assert "orgao/indeterminado" in co.marcar_nota(degase, None, NOMES)            # sem fonte: segue indeterminado
    lista = '---\nug: "555555, 133100, 180100"\ntags: [caso]\n---\nc\n'
    assert "ug/133100" in co.marcar_nota(lista, "180100", NOMES)                   # 1ª UG válida declarada vence
    assert co._declara_ug_valida(degase, NOMES) is False and co._declara_ug_valida(lista, NOMES) is True


def test_esfera_e_poder_cnf12_sem_chute():
    # 19/11/2026: 132 casos abertos sem esfera (CNF-12). UG válida → estadual + Poder; Prefeitura → municipal; nada → nada
    m = co.marcar_nota("---\ntipo: caso\ntags: [caso]\n---\nc\n", "180100", NOMES)
    assert "esfera: estadual" in m and "poder: Executivo" in m
    pm = co.marcar_nota("---\ntipo: caso\norgao: Prefeitura do Rio de Janeiro\ntags: [caso]\n---\nc\n", None, NOMES)
    assert "esfera: municipal" in pm and "poder: Executivo" in pm
    nada = co.marcar_nota("---\ntipo: caso\nentidade: Varredura de concentração\ntags: [caso]\n---\nc\n", None, NOMES)
    assert "esfera:" not in nada
    autor = co.marcar_nota("---\ntipo: caso\nesfera: federal\ntags: [caso]\n---\nc\n", "180100", NOMES)
    assert "esfera: federal" in autor and autor.count("esfera:") == 1          # o autor vence
    assert co.esfera_poder("x", {"x": "Tribunal de Justiça do Estado"}, "") == ("estadual", "Judiciário")


def test_esfera_pelo_orgao_estadual_escrito_por_extenso_cnf12():
    # 25/12/2026: nota com `orgao` estadual por extenso e sem UG ficava sem esfera
    nota = "---\ntipo: caso\norgao: {}\nug:\ntags: [caso]\n---\nc\n"
    m = co.marcar_nota(nota.format("Fundação Saúde do Estado do Rio de Janeiro (FSERJ)"), None, NOMES)
    assert "esfera: estadual" in m and "poder: Executivo" in m and "orgao/indeterminado" in m      # esfera não vira UG
    tj = co.marcar_nota(nota.format("Tribunal de Justiça do Estado do Rio de Janeiro"), None, NOMES)
    assert "esfera: estadual" in tj and "poder: Judiciário" in tj
    for fora in ("Secretaria de Estado de Saúde", "Governo do Estado de São Paulo", "Universidade Federal do Rio de Janeiro"):
        assert "esfera:" not in co.marcar_nota(nota.format(fora), None, NOMES)                    # sem marca do RJ ou de outro ente


def test_esfera_pelos_processos_citados_sem_o_prefixo_sei_cnf12(tmp_path, monkeypatch):
    # 25/12/2026: caso com vários órgãos (sem UG única) cita os processos como 150001/001884/2024, sem "SEI-"
    import sqlite3
    from compliance_agent import orgao_fonte as of
    nomes = {**NOMES, "140100": "Secretaria de Estado da Casa Civil", "390200": "Fundo Qualquer", "030100": "Tribunal de Justiça"}
    pref = {"150001": {"140100": 5, "390200": 5}, "180001": {"180100": 9}, "030001": {"030100": 9}, "770001": {"180100": 1}}
    fm = "---\ntipo: caso\norgao:\ntags: [caso]\n---\n"
    ep = of.esfera_poder_dos_processos
    assert ep(fm + "| **150001/001884/2024** | 180001/003216/2025 |", pref, nomes) == ("estadual", "Executivo")
    assert ep(fm + "SEI-150001/001884/2024 e 030001/000001/2024", pref, nomes) == ("estadual", "")     # Poderes diferentes: não escolhe
    assert ep(fm + "150001/001884/2024 e 999999/000001/2024", pref, nomes) == ("", "")            # um sem prova: não decide
    assert ep(fm + "770001/000001/2024", pref, nomes) == ("", "")                                 # menos que o mínimo de OB
    assert ep(fm + "Prefeitura de Magé; 150001/001884/2024", pref, nomes) == ("", "")             # cita município: não decide
    assert ep(fm + "sem processo", pref, nomes) == ("", "")

    (tmp_path / "casos").mkdir()
    (tmp_path / "casos" / "x.md").write_text(fm + "150001/001884/2024 e 180001/003216/2025\n", encoding="utf-8")
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))
    sqlite3.connect(tmp_path / "compliance.db").close()
    monkeypatch.setattr(of, "mapa_prefixos", lambda con: pref)
    co.aplicar_vault(tmp_path, nomes, pastas=("casos",), idade_min_s=0)
    x = (tmp_path / "casos" / "x.md").read_text(encoding="utf-8")
    assert "esfera: estadual" in x and "poder: Executivo" in x and "orgao/indeterminado" in x and "ug:" not in x


def test_caso_escrito_a_mao_dispara_o_marcador_cnf12():
    # 05/12/2026: caso novo com ug válida ficou sem esfera (CNF-12) — o marcador só roda em `cerebro_ponte sincronizar`,
    # que só era disparado por perícia/automelhoria; editar caso no vault (fonte `vault_casos_md`) não o acordava
    import yaml
    nota = ('---\ntipo: caso\nstatus: aberto\ntags: [caso, locacao]\n# jfn:propriedades — x\norgao: "Departamento X"\n'
            'ug: "263100"\ncnpj:\n# jfn:propriedades:fim\n---\nc\n')
    m = co.marcar_nota(nota, None, {"263100": "Departamento de Transito do RIO de Janeiro"})
    assert "esfera: estadual" in m and "poder: Executivo" in m
    prop = yaml.safe_load((co.RAIZ / "config" / "propagacao.yaml").read_text(encoding="utf-8"))
    assert "vault_casos_md" in prop["derivados"]["cerebro_ponte"]["depende"]
    fluxo = yaml.safe_load((co.RAIZ / "config" / "fluxo.yaml").read_text(encoding="utf-8"))
    assert "vault_casos_md" in fluxo["rotinas"]["cerebro_ponte"]["evento"]["depende"]
