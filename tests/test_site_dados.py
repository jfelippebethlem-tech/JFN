"""27/11/2026 — dados reais do site: «pago a fornecedores» exclui ente público (nome OU natureza 1xxx) e credor sem
CNPJ (credor genérico CG…, UG). Sem isso o «maior fornecedor» do Fundo Estadual de Saúde era um FUNDO MUNICIPAL."""
import sqlite3

import pytest

from tools import site_dados as S


@pytest.fixture(autouse=True)
def _sem_o_motor_real(monkeypatch):
    """Aqui se provam os números da compliance.db. Com o motor à mão, o teste lia a produção (93 s na VM-1) ou um PG vazio (VM-2)."""
    from compliance_agent.fluxo import fila

    def fora(*_a, **_k):
        raise OSError("sem motor no teste")
    monkeypatch.setattr(fila, "conectar", fora)


def _con():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_pagadora, data_emissao, status, status_envio, "
                "tipo_regularizacao, credor, nome_credor, valor, exercicio, ug_emitente AS (ug_pagadora), "
                "data_emissao_iso AS (substr(data_emissao,7,4)||'-'||substr(data_emissao,4,2)||'-'||substr(data_emissao,1,2)))")
    con.execute("CREATE TABLE orgao_esfera (cnpj, nome, esfera, poder, uf, natureza, via, prova)")
    ob = [("1", "294200", "10/11/2026", "Contabilizado", "", "", "11.222.333/0001-81", "EMPRESA REAL LTDA", 1000.0, 2026),
          ("2", "294200", "11/11/2026", "Contabilizado", "", "", "22.333.444/0001-81", "FUNDO MUNICIPAL DE SAUDE DE X", 9000.0, 2026),
          ("3", "294200", "12/11/2026", "Contabilizado", "", "", "33.444.555/0001-81", "CONSORCIO INTERMUNICIPAL Y", 8000.0, 2026),
          ("4", "294200", "12/11/2026", "Contabilizado", "", "", "CG0006030", "ISS", 7000.0, 2026),
          ("5", "294200", "26/11/2026", "Contabilizado", "", "", "123400", "FUNDO UNICO DE PREVIDENCIA", 6000.0, 2026)]
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?)", ob)
    con.execute("INSERT INTO orgao_esfera VALUES ('33444555000181','CONSORCIO','municipal','','RJ','1155','','')")  # 1xxx
    return con


def test_so_fornecedor_privado_entra(tmp_path, monkeypatch):
    d = S.gerar(_con(), tmp_path)
    assert d["inicio"]["pago_fornecedores"]["valor"] == 1000.0                  # só a empresa privada
    assert d["inicio"]["fora_por_ser_ente_publico"]["valor"] == 17000.0         # fundo (nome) + consórcio (natureza 1xxx)
    assert [f["nome"] for f in d["orgao"]["fornecedores"]] == ["EMPRESA REAL LTDA"]
    assert d["inicio"]["siafe_ultima_ob"]["valor"] == "2026-11-26"               # data TEXTO convertida, não ordenada crua
    assert d["dinheiro"]["empenhado"]["estado"] == "INDISPONIVEL"


def test_repasse_a_municipio_casa_com_ibge_e_fora_do_rj_fica_listado(tmp_path, monkeypatch):
    con = _con()
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('6','296100','01/11/2026','Contabilizado','','',"
                "'44.555.666/0001-81','Fundo Municipal De Saude De Duque De Caxias',500.0,2026)")
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('7','296100','01/11/2026','Contabilizado','','',"
                "'55.666.777/0001-81','FUNDO MUN. DE SAUDE DE S. PEDRO DA ALDEIA',300.0,2026)")
    t = S.gerar(con, tmp_path)["transferencias"]
    nomes = {m["nome_oficial"]: m["valor"] for m in t["por_municipio"]}
    assert nomes["Duque de Caxias"] == 500.0 and nomes["São Pedro da Aldeia"] == 300.0     # abreviação «S.» expandida
    assert "X" in t["municipios_sem_casar"]                                                  # o «fundo de X» não some


def test_contagem_de_ob_da_base_e_do_ultimo_dia(tmp_path, monkeypatch):
    i = S.gerar(_con(), tmp_path)["inicio"]
    assert i["ob_pagas_na_base"]["valor"] == 5 and i["ob_no_ultimo_dia"]["valor"] == 1      # só a de 26/11


def test_main_grava_atomico_nos_destinos_e_a_marca(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "gerar", lambda con, vault: {"gerado_em": "x", "inicio": {
        "pago_fornecedores": {"valor": 1.0, "recorte": "r"}, "siafe_ultima_ob": {"valor": "2026-11-26"}},
        "orgao": {"nome": "O", "fornecedores": []}})
    monkeypatch.setattr(S.sqlite3, "connect", lambda *a, **k: None)
    monkeypatch.setenv("JFN_SITE_ESPELHOS", str(tmp_path / "sem_espelhos"))     # nunca o arquivo real da máquina
    monkeypatch.chdir(tmp_path); (tmp_path / "data").mkdir(); (tmp_path / "pub").mkdir()
    assert S.main(["x", str(tmp_path / "pub" / "dados.json"), str(tmp_path / "sem_pasta" / "dados.json")]) == 0
    assert (tmp_path / "pub" / "dados.json").exists() and not list((tmp_path / "pub").glob("*.tmp"))
    assert "pub" in (tmp_path / "data" / "site_dados_marca.json").read_text()


def test_espelho_que_falha_falha_a_rotina_sem_marca(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "gerar", lambda con, vault: {"gerado_em": "x", "inicio": {
        "pago_fornecedores": {"valor": 1.0, "recorte": "r"}, "siafe_ultima_ob": {"valor": "2026-11-26"}},
        "orgao": {"nome": "O", "fornecedores": []}})
    monkeypatch.setattr(S.sqlite3, "connect", lambda *a, **k: None)
    (tmp_path / "esp").write_text("host:/x/dados.json\n")
    monkeypatch.setenv("JFN_SITE_ESPELHOS", str(tmp_path / "esp"))
    def falha(*a, **k):
        raise S.subprocess.CalledProcessError(1, a[0])
    monkeypatch.setattr(S.subprocess, "run", falha)
    monkeypatch.chdir(tmp_path); (tmp_path / "data").mkdir(); (tmp_path / "pub").mkdir()
    assert S.main(["x", str(tmp_path / "pub" / "dados.json")]) == 1
    assert not (tmp_path / "data" / "site_dados_marca.json").exists()       # site velho nunca passa como «ok»


def _trilha_con(emp, anul, liq, pago):
    con = _con()
    con.execute("CREATE TABLE ne_siafe (numero, ug_emitente, exercicio, status, tipo_alt, valor)")
    con.execute("CREATE TABLE nl_siafe (numero, ug_emitente, exercicio, status, tipo_alt, valor)")
    con.executemany("INSERT INTO ne_siafe VALUES (?,?,?,?,?,?)", [
        ("N1", "294200", 2026, "Contabilizado", "", emp), ("N2", "294200", 2026, "Contabilizado", "Anulação", anul),
        ("N3", "294200", 2026, "Anulado", "", 999999.0)])                  # documento desfeito: não conta
    con.execute("INSERT INTO nl_siafe VALUES ('L1','294200',2026,'Contabilizado','',?)", (liq,))
    con.execute("UPDATE ob_orcamentaria_siafe SET valor = ? WHERE numero_ob = '1'", (pago,))
    return con


def test_trilha_liquida_de_anulacao_e_confere_a_ordem(tmp_path, monkeypatch):
    d = S.gerar(_trilha_con(50000.0, 1000.0, 40000.0, 1000.0), tmp_path)["dinheiro"]   # a UG já tem R$ 31 mil em OB
    assert (d["empenhado"]["valor"], d["liquidado"]["valor"]) == (49000.0, 40000.0) and d["exercicio"] == 2026
    assert d["pago"]["valor"] == 31000.0 and d["empenhado"]["estado"] == "VERIFICADO"
    ruim = S.gerar(_trilha_con(500.0, 0.0, 3000.0, 1000.0), tmp_path)["dinheiro"]   # liquidado > empenhado
    assert ruim["empenhado"]["estado"] == "INDISPONIVEL" and "violada" in ruim["nota"]


def test_casos_publicos_so_empresa_rj_e_valor_da_ob(tmp_path, monkeypatch):
    """28/11/2026 (dono: «pode colocar nome das empresas»): o nome vem do SIAFE; federal fica fora (escopo RJ);
    CNPJ de ente público (Estado/Prefeitura) nunca aparece como empresa — vale a linha «Fornecedor» do parecer;
    valor = OB paga, e sem OB é INDISPONIVEL (nunca 0)."""
    fm = "---\nstatus: aberto\ngrau: \"🔴\"\nesfera: {e}\ncnpj: \"{c}\"\nug: \"{u}\"\nseveridade: 🔴 alto (motivo 123.456.789-00)\n---\n{corpo}"
    (tmp_path / "a.md").write_text(fm.format(e="estadual", c="11.222.333/0001-81", u="294200", corpo=""))
    (tmp_path / "b.md").write_text(fm.format(e="federal", c="55.666.777/0001-81", u="", corpo=""))
    (tmp_path / "c.md").write_text(fm.format(e="municipal-rio", c="42.498.733/0001-48", u="",
                                             corpo="| **Fornecedor** | EMPRESA DO PARECER LTDA |\n"))
    (tmp_path / "d.md").write_text(fm.format(e="estadual", c="42.498.600/0001-71", u="", corpo="").replace("aberto", "aberto"))
    c = S.casos_publicos(_con(), S._ob_paga(_con()), tmp_path)
    assert [x["empresa"] for x in c] == ["EMPRESA REAL LTDA", "EMPRESA DO PARECER LTDA"]
    assert c[0]["pago"]["valor"] == 1000.0 and "123.456.789-00" not in c[0]["motivo"]
    assert c[1]["pago"]["estado"] == "INDISPONIVEL" and c[1]["pago"]["valor"] is None


def test_esteira_por_estagio_soma_nativo_e_legado_e_ignora_expandir():
    """29/11/2026 (site v2, aba Sistema): a esteira E1–E18 com o número de cada estágio. Rotina legada conta no
    estágio declarado; `expandir:*` e tipo desconhecido não são chutados para estágio nenhum."""
    from types import SimpleNamespace as N
    est = {"E10": N(tipo="detectar", nome="Detectar"), "E2": N(tipo="arvore", nome="Árvore"), "E1": N(tipo="coletar", nome="Coletar")}
    linhas = [("arvore", 159, 4528, 14), ("legado:sweep_sei", 3, 1, 0), ("expandir:arvore", 99, 99, 99),
              ("detectar", 14, 0, 0), ("misterio", 7, 7, 7), ("legado:sem_rotina", 5, 5, 5)]
    e = S.estagios_da_esteira(est, {"sweep_sei": "E2"}, linhas)
    assert [x["id"] for x in e] == ["E1", "E2", "E10"]                          # ordem numérica, não alfabética
    assert e[1] == {"id": "E2", "nome": "Árvore", "feitos_24h": 162, "fila": 4529, "quarentena": 14}
    assert e[0]["feitos_24h"] == 0 and e[2]["feitos_24h"] == 14                 # estágio sem job = 0 medido


def test_motivos_nao_sao_cortados_no_meio_da_frase():
    from tools.site_dados import _ate_300
    ms = ["a" * 200, "b" * 90, "c" * 90, "d"]
    assert _ate_300(ms) == "a" * 200 + "; " + "b" * 90 + "; e mais 2 motivo(s)"
    assert _ate_300(["x"]) == "x" and _ate_300([]) == "" and _ate_300(["z" * 400]) == "z" * 400


def test_so_motor_troca_o_bloco_do_sistema_e_preserva_o_resto(tmp_path, monkeypatch):
    import json

    from tools import site_dados as SD
    alvo, falta = tmp_path / "dados.json", tmp_path / "nao_existe.json"
    alvo.write_text(json.dumps({"inicio": {"pago": 7}, "sistema": {"quarentena": {"valor": 3850}}}))
    novo = {"jobs_24h": {"valor": 10, "recorte": ""}, "quarentena": {"valor": 201}}
    monkeypatch.setattr(SD, "sistema", lambda: novo)
    assert SD.so_motor([alvo, falta]) == 0
    assert json.loads(alvo.read_text()) == {"inicio": {"pago": 7}, "sistema": novo} and not falta.exists()
    # motor fora do ar: o que estava no ar fica, e a rotina acusa
    monkeypatch.setattr(SD, "sistema", lambda: {"jobs_24h": {"valor": None, "recorte": "motor inacessível"}})
    assert SD.so_motor([alvo]) == 1 and json.loads(alvo.read_text())["sistema"] == novo


def test_motivo_curto_junta_iguais_e_nao_leva_dado_do_processo():
    from tools.site_dados import motivo_curto as m
    a = m("[permanente] 080002/016271/2026: sha256 diferente do declarado (tentativa 3 de 5)")
    assert a == m("[permanente] 150001/002598/2024: sha256 diferente do declarado (tentativa 1 de 5)")
    assert "sha256" not in a and not any(c.isdigit() for c in a) and "diferente do declarado" in a
    assert m(None) == m("") == "sem motivo registrado"


def test_detalhe_de_estagio_desconhecido_nao_toca_o_banco():
    from tools.site_dados import detalhe_estagio
    assert detalhe_estagio("E99") == {"erro": "estágio desconhecido"}
