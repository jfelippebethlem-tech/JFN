"""Achados por código: controle positivo e negativo de cada regra (base sintética)."""
import re
import sqlite3

import pytest

from compliance_agent import achados as A


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.executescript("""
      CREATE TABLE ob_orcamentaria_siafe (numero_ob TEXT, ug_emitente TEXT, ug_pagadora TEXT, data_emissao_iso TEXT,
        status TEXT, status_envio TEXT, tipo_regularizacao TEXT, credor TEXT, nome_credor TEXT, valor REAL, exercicio INT);
      CREATE TABLE ob_reemitida (ob TEXT, ug TEXT);
      CREATE TABLE orgao_esfera (cnpj TEXT, natureza TEXT);
      CREATE TABLE contratos_siga (cod_ug TEXT, unidade TEXT, ano_contratacao INT);
      CREATE TABLE siga_sancoes (doc TEXT, enquadramento TEXT, data_efetivacao TEXT);
      CREATE TABLE sancoes_federais (cadastro TEXT, cpf_cnpj TEXT, nome TEXT, categoria TEXT, data_inicio TEXT,
        data_fim TEXT, orgao TEXT, uf TEXT, processo TEXT, fundamentacao TEXT, abrangencia TEXT, esfera_sancionador TEXT);
    """)
    c.execute("INSERT INTO contratos_siga VALUES ('100','ORG - ÓRGÃO DE TESTE',2025)")
    n = [0]

    def ob(cnpj, nome, v, d, status="Contabilizado"):
        n[0] += 1
        c.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (f"OB{n[0]}", "100", "100", d, status, "", "", re.sub(r"\D", "", cnpj), nome, v, int(d[:4])))   # SIAFE: só dígitos
    ob("11.111.111/0001-11", "GRANDE LTDA", 600.0, "2025-03-10")
    ob("22.222.222/0001-22", "MEDIA LTDA", 300.0, "2025-04-10")
    ob("33.333.333/0001-33", "PEQUENA LTDA", 100.0, "2025-05-10")
    ob("33.333.333/0001-33", "PEQUENA LTDA", 9999.0, "2025-05-11", status="Cancelado")   # não é pagamento
    ob("44.444.444/0001-44", "MUNICIPIO DE X", 5000.0, "2025-06-10")                     # ente público fora
    c.execute("INSERT INTO orgao_esfera VALUES ('44444444000144','1244')")
    return c


def test_concentracao_controle_positivo(con):
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    a = r["achados"][0]
    assert a["regra"] == "concentracao" and a["k"] == 1 and a["n"] == 3 and a["valor"] == 1000.0
    assert "1 de 3 fornecedores receberam metade (60,0%)" in a["frase"] and "ORG" in a["frase"]
    assert r["sigla"] == "ORG" and a["estado"] == "VERIFICADO"


def test_concentracao_fora_da_cobertura_e_indisponivel_nunca_zero(con):
    r = A.achados(con, "orgao", "100", governo="pezao", casos={})
    a = r["achados"][0]
    assert a["estado"] == "PARCIAL" or a["estado"] == "INDISPONIVEL"
    r2 = A.achados(con, "orgao", "100", de="2014-04-04", ate="2015-12-31", casos={})
    assert r2["achados"][0]["estado"] == "INDISPONIVEL" and "Sem Ordem Bancária" in r2["achados"][0]["frase"]


def test_cruzamento_pesa_sancao_impeditiva_e_caso(con):
    con.execute("INSERT INTO siga_sancoes VALUES ('11.111.111/0001-11','Lei 8.666/93, art. 87, Inc. IV. (Inidoneidade)','2024-01-02')")
    con.execute("INSERT INTO siga_sancoes VALUES ('22.222.222/0001-22','Lei 8.666/93, art. 87, Inc. I. (Advertência)','2024-01-02')")
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={"33333333000133": "caso-x"})
    cz = {a["cnpj"]: a for a in r["achados"] if a["regra"] == "cruzamento"}
    assert cz["11111111000111"]["gravidade"] == 3 and cz["22222222000122"]["gravidade"] == 1
    assert cz["33333333000133"]["gravidade"] == 2 and "caso-x" in cz["33333333000133"]["frase"]
    assert all(a["natureza"] == "INDÍCIO" and "não acusação" in a["frase"] for a in cz.values())
    # impedida e ainda recebe: a OB de 10/03/2025 caiu dentro da sanção (desde 02/01/2024, sem fim)
    assert cz["11111111000111"]["pago_na_sancao"] == 600.0 and "enquanto a sanção valia" in cz["11111111000111"]["frase"]
    assert "Advertência (não impede contratar)" in cz["22222222000122"]["frase"]
    assert "pago_na_sancao" not in cz["22222222000122"]                 # advertência: não se soma "pago na sanção"


def test_sancao_depois_do_pagamento_nao_soma(con):
    con.execute("INSERT INTO siga_sancoes VALUES ('11.111.111/0001-11','Lei 8.666/93, art. 87, Inc. IV. (Inidoneidade)','2025-11-01')")
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    a = next(x for x in r["achados"] if x["regra"] == "cruzamento")
    assert a["pago_na_sancao"] == 0 and a["gravidade"] == 2 and "pagou a ela" not in a["frase"]
    assert "a base não tem Ordem Bancária" in a["frase"]          # o zero medido é dito, não calado


def test_entre_duas_sancoes_abertas_vale_a_que_comecou_antes(con):
    """24/12/2026: a ficha do IDEAS olhava a mais nova e dizia «sem pagamento enquanto valia»."""
    for dia in ("2025-11-01", "2025-01-02"):
        con.execute("INSERT INTO siga_sancoes VALUES ('11.111.111/0001-11','Lei 8.666/93, art. 87, Inc. IV. (Inidoneidade)',?)", (dia,))
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    assert next(x for x in r["achados"] if x["regra"] == "cruzamento")["pago_na_sancao"] == 600.0


def test_sancao_federal_aberta_vence_a_encerrada(con, monkeypatch):
    con.execute("CREATE TABLE IF NOT EXISTS sancoes_federais(x)")
    reg = lambda v: {"vigencia": v, "rotulo": "Inidoneidade", "cadastro": "CEIS", "veda_alvo": True}
    monkeypatch.setattr(A, "detalhar", lambda c, con: {"sancoes": [reg("2026-08-07→2031-08-06"), reg("2019-01-01→2020-01-01"),
                                                                   reg("2026-03-10→")]})
    assert A._sancionados(con, {"24006302000488"})["24006302000488"]["de"] == "2026-03-10"


def test_cruzamento_controle_negativo_sem_registro(con):
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    assert not [a for a in r["achados"] if a["regra"] == "cruzamento"]


def test_dezembro_so_com_ano_completo_e_pico(con):
    for m in range(1, 13):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (f"D{m}", "100", "100", f"2024-{m:02d}-15", "Contabilizado", "", "", "55555555000155", "D LTDA",
                     10_000_000.0 if m == 12 else 1_000_000.0, 2024))
    r = A.achados(con, "orgao", "100", de="2024-01-01", ate="2024-12-31", casos={})
    dz = [a for a in r["achados"] if a["regra"] == "dezembro"]
    assert len(dz) == 1 and dz[0]["ano"] == 2024
    r2 = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})   # 2025 incompleto: nada
    assert not [a for a in r2["achados"] if a["regra"] == "dezembro"]


def test_governo_que_nao_comecou(con):
    assert A.achados(con, "orgao", "100", governo="douglas_ruas", casos={})["achados"] == []


def test_nao_fornecedor_por_cnpj_em_qualquer_grafia(con):
    """O mesmo CNPJ com dois nomes (associação de apoio à escola × nome curto): fica fora em QUALQUER recorte."""
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('A1','100','100','2025-07-01','Contabilizado','','','66666666000166',"
                "'ASSOCIACAO DE APOIO A ESCOLA DO CIEP 201',500.0,2025)")
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('A2','100','100','2025-08-01','Contabilizado','','','66666666000166',"
                "'Gp 201 - Aarao Streinbruch',500.0,2025)")
    assert A.nao_fornecedores(con, ["66.666.666/0001-66", "11111111000111"]) == {"66666666000166"}
    so_agosto = A.pago_por_fornecedor(con, "100", "2025-08-01", "2025-08-31")      # só o nome curto aparece aqui
    assert all(f["cnpj"] != "66666666000166" for f in so_agosto)


# ── aditivos acima do teto do art. 125 (régua única `limites_aditivo.avaliar_contrato`) ─────────────────────────────
def _aditivos(con):
    con.executescript("""
      ALTER TABLE contratos_siga ADD COLUMN url_pncp TEXT;
      ALTER TABLE contratos_siga ADD COLUMN cnpj TEXT;
      CREATE TABLE pcrj_contratos (numero_controle_pncp TEXT, fornecedor_nome TEXT, fornecedor_documento TEXT,
        objeto TEXT, valor_inicial REAL, valor_global REAL, aditivos_checados INT);
      CREATE TABLE contrato_aditivo (numero_controle_pncp TEXT, sequencial_termo INT, objeto TEXT, valor_acrescido REAL,
        valor_global REAL, prazo_aditado_dias INT, qualif_acrescimo TEXT, qualif_vigencia TEXT, qualif_reajuste TEXT,
        fundamento_legal TEXT, data_assinatura TEXT, tipo_termo TEXT);
    """)

    def contrato(seq, ug, cnpj, vi, termos):
        cc = f"99999999000199-2-{seq:06d}/2024"
        con.execute("INSERT INTO contratos_siga (cod_ug, unidade, ano_contratacao, url_pncp, cnpj) VALUES (?,?,?,?,?)",
                    (ug, "ORG - ÓRGÃO DE TESTE", 2024, f"https://pncp.gov.br/app/contratos/99999999000199/2024/{seq}", cnpj))
        con.execute("INSERT INTO pcrj_contratos VALUES (?,?,?,?,?,?,1)",
                    (cc, f"FORN {seq} LTDA", cnpj, "Prestação de serviços de limpeza", vi, vi + sum(t[0] for t in termos)))
        for i, (v, obj, data) in enumerate(termos, 1):
            con.execute("INSERT INTO contrato_aditivo VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (cc, i, obj, v, None, None, None, None, None, "art. 125 da Lei 14.133/2021", data, "Termo Aditivo"))
    ac = "Acréscimo quantitativo do objeto"
    contrato(1, "100", "77777777000177", 100_000.0, [(40_000.0, ac, "2025-02-01")])            # 40%: estoura
    contrato(2, "100", "88888888000188", 100_000.0, [(20_000.0, ac, "2025-02-01")])            # 20%: dentro
    contrato(3, "100", "88888888000188", 100_000.0, [(30_000.0, "Prorrogação do prazo de vigência por 12 meses", "2025-03-01")])
    contrato(4, "200", "77777777000177", 100_000.0, [(90_000.0, ac, "2025-02-01")])            # outro órgão
    contrato(5, "100", "66666666000166", 100_000.0,                                            # termo declara 25%
             [(60_000.0, "Acréscimo de 25% (vinte e cinco por cento) do valor inicial atualizado", "2025-04-01")])


def test_aditivo_acima_do_teto_controle_positivo(con):
    _aditivos(con)
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    ad = [a for a in r["achados"] if a["regra"] == "aditivo_teto"]
    assert len(ad) == 1 and ad[0]["contrato"] == "99999999000199-2-000001/2024"
    a = ad[0]
    assert a["natureza"] == "INDÍCIO" and a["gravidade"] == 3 and a["valor"] == 40_000.0
    assert "40,0%" in a["frase"] and "25%" in a["frase"] and "art. 125" in a["frase"] and "não acusação" in a["frase"]


def test_aditivo_pendente_e_dito_sem_virar_estouro(con):
    _aditivos(con)
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    p = [a for a in r["achados"] if a["regra"] == "aditivo_teto_pendente"]
    assert len(p) == 1 and p[0]["gravidade"] == 1 and p[0]["contratos"][0]["contrato"].endswith("000005/2024")
    assert "a prova não fecha" in p[0]["frase"]


def test_aditivo_controle_negativo_prorrogacao_e_dentro_do_teto(con):
    _aditivos(con)
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})
    citados = {a.get("contrato") for a in r["achados"]} | {c["contrato"] for a in r["achados"] for c in a.get("contratos", [])}
    assert not any(c and (c.endswith("000002/2024") or c.endswith("000003/2024") or c.endswith("000004/2024")) for c in citados)


def test_aditivo_fornecedor_e_janela(con):
    _aditivos(con)
    r = A.achados(con, "fornecedor", "77777777000177", de="2025-01-01", ate="2025-12-31", casos={})
    assert {a["contrato"] for a in r["achados"] if a["regra"] == "aditivo_teto"} == {
        "99999999000199-2-000001/2024", "99999999000199-2-000004/2024"}
    fora = A.achados(con, "orgao", "100", de="2025-06-01", ate="2025-12-31", casos={})   # termos antes da janela
    assert not [a for a in fora["achados"] if a["regra"].startswith("aditivo_teto")]


def test_aditivo_fora_da_cobertura_e_indisponivel(con):
    _aditivos(con)
    r = A.achados(con, "orgao", "100", de="2016-01-01", ate="2018-12-31", casos={})
    a = [x for x in r["achados"] if x["regra"] == "aditivo_teto"]
    assert len(a) == 1 and a[0]["estado"] == "INDISPONIVEL" and "não se mede" in a[0]["frase"]


def test_sem_tabela_de_aditivo_nao_quebra(con):
    assert not [a for a in A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={})["achados"]
                if a["regra"].startswith("aditivo")]


def test_termo_publicado_sem_valor_e_indisponivel_nunca_dentro_do_limite(con):
    """Medido 29/11: o Executivo publica no PNCP os 1.103 termos com valor_acrescido = 0 — não se mede o percentual."""
    _aditivos(con)
    con.execute("INSERT INTO contratos_siga (cod_ug, unidade, ano_contratacao, url_pncp, cnpj) VALUES "
                "('300','OUTRO - OUTRO ÓRGÃO',2024,'https://pncp.gov.br/app/contratos/99999999000199/2024/9','12121212000112')")
    con.execute("INSERT INTO pcrj_contratos VALUES ('99999999000199-2-000009/2024','F9','12121212000112','Serviço',"
                "100000,190000,1)")
    con.execute("INSERT INTO contrato_aditivo VALUES ('99999999000199-2-000009/2024',1,'Termo aditivo',0,190000,0,'0','0',"
                "'0',NULL,'2025-05-01','Termo Aditivo')")
    r = A.achados(con, "orgao", "300", de="2025-01-01", ate="2025-12-31", casos={})
    a = [x for x in r["achados"] if x["regra"] == "aditivo_teto"]
    assert len(a) == 1 and a[0]["estado"] == "INDISPONIVEL" and "sem o valor acrescido" in a[0]["frase"]
    assert "passou do limite" not in a[0]["frase"]


def test_apostilamento_e_rescisao_nao_contam_como_aditivo(con):
    _aditivos(con)
    con.execute("INSERT INTO contratos_siga (cod_ug, unidade, ano_contratacao, url_pncp, cnpj) VALUES "
                "('400','QUARTO - ÓRGÃO',2024,'https://pncp.gov.br/app/contratos/99999999000199/2024/8','13131313000113')")
    con.execute("INSERT INTO pcrj_contratos VALUES ('99999999000199-2-000008/2024','F8','13131313000113','Serviço',100000,100000,1)")
    for tipo in ("Termo de Apostilamento", "Termo de Rescisão"):
        con.execute("INSERT INTO contrato_aditivo VALUES ('99999999000199-2-000008/2024',1,'x',0,0,0,'0','0','0',NULL,"
                    "'2025-05-01',?)", (tipo,))
    r = A.achados(con, "orgao", "400", de="2025-01-01", ate="2025-12-31", casos={})
    assert not [a for a in r["achados"] if a["regra"].startswith("aditivo")]


# ── dinheiro sem cidade (contratos do TCE-RJ no território que não dizem onde o serviço acontece) ─────────────────────
def _territorio(con):
    con.executescript("ALTER TABLE contratos_siga ADD COLUMN url_pncp TEXT;")
    con.execute("INSERT INTO contratos_siga (cod_ug, unidade, ano_contratacao) VALUES ('100','ORG - ANTIGO NOME',2019)")
    t = sqlite3.connect(":memory:")
    t.execute("CREATE TABLE territorio_contrato_estado (contrato_id TEXT, orgao TEXT, valor REAL, cod_ibge TEXT, multi INT,"
              " regiao TEXT, abrangencia TEXT, objeto TEXT, data_assinatura TEXT)")
    for cid, org, v, ibge, ab, obj, d in [
            ("c1", "ORG - ÓRGÃO DE TESTE", 600.0, None, None, "CONFORME PROCESSO", "2025-03-01"),   # sem cidade, vago
            ("c2", "ORG - ANTIGO NOME", 100.0, None, None, "Limpeza", "2025-04-01"),                # sem cidade, nome antigo
            ("c3", "ORG - ÓRGÃO DE TESTE", 300.0, "3304557", None, "Obra", "2025-05-01"),           # com cidade
            ("c4", "ORG - ÓRGÃO DE TESTE", 900.0, None, "estado_inteiro", "Rede", "2025-06-01"),    # estado inteiro: não é «sem cidade»
            ("c5", "OUTRO - ÓRGÃO", 5000.0, None, None, "x", "2025-03-01")]:                        # outro órgão
        t.execute("INSERT INTO territorio_contrato_estado VALUES (?,?,?,?,0,NULL,?,?,?)", (cid, org, v, ibge, ab, obj, d))
    return t


def test_sem_cidade_controle_positivo(con):
    t = _territorio(con)
    r = A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={}, territorio=t)
    a = next(x for x in r["achados"] if x["regra"] == "sem_cidade")
    assert a["valor"] == 700.0 and a["n"] == 2 and a["total"] == 1900.0 and a["n_objeto_vago"] == 1
    assert a["natureza"] == "FATO" and "36,8%" in a["frase"] and "conforme processo" in a["frase"].lower()


def test_sem_cidade_fora_da_janela_e_controle_negativo(con):
    t = _territorio(con)
    r = A.achados(con, "orgao", "100", de="2025-05-01", ate="2025-12-31", casos={}, territorio=t)
    z = [x for x in r["achados"] if x["regra"] == "sem_cidade"]                  # só com cidade e estado inteiro:
    assert len(z) == 1 and z[0]["valor"] == 0 and "0,0%" in z[0]["frase"] and z[0]["gravidade"] == 0   # zero é dito
    t.execute("DROP TABLE territorio_contrato_estado")                           # base do território ausente: não quebra
    assert not [x for x in A.achados(con, "orgao", "100", de="2025-01-01", ate="2025-12-31", casos={}, territorio=t)["achados"]
                if x["regra"] == "sem_cidade"]


# ── achados por CIDADE (código IBGE) ───────────────────────────────────────────────────────────────────────────────
def _cidade(con):
    t = sqlite3.connect(":memory:")
    t.executescript("""
      CREATE TABLE territorio_contrato_estado (contrato_id TEXT, orgao TEXT, fornecedor_cnpj TEXT, fornecedor_nome TEXT,
        valor REAL, cod_ibge TEXT, multi INT, data_assinatura TEXT);
      CREATE TABLE territorio_mun_agg (cod_ibge TEXT, nome TEXT);
      CREATE TABLE territorio_repasse (cod_ibge TEXT, credor_cnpj TEXT, credor_nome TEXT, natureza_cod TEXT, ano_mes TEXT,
        n_obs INT, valor REAL);
      INSERT INTO territorio_mun_agg VALUES ('3300100', 'Angra dos Reis');
      INSERT INTO territorio_repasse VALUES ('3300100', '29172467000109', 'MUNICIPIO DE ANGRA DOS REIS', '1244', '2025-03', 1, 0);
    """)
    for cid, cnpj, nm, v, ibge, multi, d in [
            ("k1", "11111111000111", "GRANDE LTDA", 700.0, "3300100", 0, "2025-02-01"),
            ("k2", "22222222000122", "MEDIA LTDA", 200.0, "3300100", 0, "2025-03-01"),
            ("k3", "33333333000133", "PEQUENA LTDA", 100.0, "3300100", 0, "2025-04-01"),
            ("k4", "99999999000199", "VARIAS LTDA", 9000.0, None, 1, "2025-04-01"),       # vários municípios: fora
            ("k5", "88888888000188", "OUTRA CIDADE LTDA", 9000.0, "3304557", 0, "2025-04-01")]:
        t.execute("INSERT INTO territorio_contrato_estado VALUES (?,?,?,?,?,?,?,?)", (cid, "ORG", cnpj, nm, v, ibge, multi, d))
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('R1','100','100','2025-03-10','Contabilizado','','',"
                "'29172467000109','MUNICIPIO DE ANGRA DOS REIS',5000.0,2025)")
    return t


def test_cidade_concentracao_do_contratado(con):
    t = _cidade(con)
    r = A.achados(con, "cidade", "3300100", de="2025-01-01", ate="2025-12-31", casos={}, territorio=t)
    assert r["nome"] == "Angra dos Reis"
    a = next(x for x in r["achados"] if x["regra"] == "concentracao_cidade")
    assert a["k"] == 1 and a["n"] == 3 and a["valor"] == 1000.0 and "contratad" in a["frase"] and "GRANDE LTDA" in a["frase"]
    assert "VARIAS" not in a["frase"] and "OUTRA CIDADE" not in a["frase"]


def test_cidade_repasse_pago_com_data_exata(con):
    t = _cidade(con)
    rep = lambda de, ate: next(x for x in A.achados(con, "cidade", "3300100", de=de, ate=ate, casos={},  # noqa: E731
                                                     territorio=t)["achados"] if x["regra"] == "repasse_cidade")
    assert rep("2025-01-01", "2025-12-31")["valor"] == 5000.0
    assert rep("2025-03-11", "2025-12-31")["valor"] == 0                           # a OB é de 10/03: fora


def test_cidade_cruzamento_com_sancao_e_caso(con):
    t = _cidade(con)
    con.execute("INSERT INTO siga_sancoes VALUES ('11.111.111/0001-11','Lei 8.666/93, art. 87, Inc. IV. (Inidoneidade)','2024-01-02')")
    r = A.achados(con, "cidade", "3300100", de="2025-01-01", ate="2025-12-31", casos={"22222222000122": "caso-y"}, territorio=t)
    cz = {x["cnpj"]: x for x in r["achados"] if x["regra"] == "cruzamento_cidade"}
    assert cz["11111111000111"]["gravidade"] == 2 and cz["22222222000122"]["gravidade"] == 2 and "caso-y" in cz["22222222000122"]["frase"]
    assert all("não acusação" in x["frase"] for x in cz.values())


def test_cidade_desconhecida_e_erro(con):
    with pytest.raises(ValueError):
        A.achados(con, "cidade", "9999999", casos={}, territorio=_cidade(con))


def test_preposicao_da_cidade():
    assert A._em("Rio de Janeiro") == "no Rio de Janeiro" and A._em("Rio das Ostras") == "em Rio das Ostras"
    assert A._em("Angra dos Reis") == "em Angra dos Reis" and A._em("Rio Bonito") == "em Rio Bonito"


def test_so_nota_de_caso_vale_como_caso(tmp_path):
    """Minuta/anexo com o CNPJ do caso não é «caso aberto» (medido 30/11: minuta de requerimento do IDESI aparecia
    como título do caso). Nota sem `tipo` é caso (18 no vault)."""
    (tmp_path / "a-minuta.md").write_text('---\ntipo: minuta\ncnpj: "11.111.111/0001-11"\n---\n# MINUTA — REQUERIMENTO\n')
    (tmp_path / "b-caso.md").write_text('---\ntipo: caso\ncnpj: "11111111000111"\n---\n# Caso — Grande\n')
    (tmp_path / "c-sem-tipo.md").write_text('---\ncnpj: "22222222000122"\n---\n# Média — achado\n')
    assert A._casos_por_cnpj(tmp_path) == {"11111111000111": "Caso — Grande", "22222222000122": "Média — achado"}


def test_nome_terminado_em_ponto_nao_dobra_o_ponto(con):
    t = _cidade(con)
    t.execute("UPDATE territorio_contrato_estado SET fornecedor_nome = 'GRANDE LTDA.' WHERE contrato_id = 'k1'")
    a = next(x for x in A.achados(con, "cidade", "3300100", de="2025-01-01", ate="2025-12-31", casos={}, territorio=t)["achados"]
             if x["regra"] == "concentracao_cidade")
    assert ".." not in a["frase"]


# ── contratações por governo (SIGA, 2012+ — responde Pezão, Witzel e Castro 2020–22 sem nova coleta) ─────────────────
def _siga(con):
    con.executescript("""
      ALTER TABLE contratos_siga ADD COLUMN data_contratacao TEXT; ALTER TABLE contratos_siga ADD COLUMN status TEXT;
      ALTER TABLE contratos_siga ADD COLUMN valor_contrato REAL; ALTER TABLE contratos_siga ADD COLUMN emergencial INT;
      ALTER TABLE contratos_siga ADD COLUMN cnpj TEXT; ALTER TABLE contratos_siga ADD COLUMN fornecedor TEXT;
      ALTER TABLE contratos_siga ADD COLUMN codigo TEXT;
    """)
    for cod, d, st, v, em, cnpj in [("a", "2018-03-01", "Ativo", 1000.0, 0, "11111111000111"),
                                    ("b", "2018-05-01", "Encerrado", 3000.0, 1, "22222222000122"),
                                    ("c", "2018-06-01", "Cancelado", 9999.0, 0, "11111111000111"),
                                    ("d", "2019-06-01", "Ativo", 500.0, 0, "11111111000111")]:
        con.execute("INSERT INTO contratos_siga (cod_ug, unidade, ano_contratacao, codigo, data_contratacao, status, "
                    "valor_contrato, emergencial, cnpj, fornecedor) VALUES ('100','ORG - ÓRGÃO DE TESTE',?,?,?,?,?,?,?,?)",
                    (int(d[:4]), cod, d, st, v, em, cnpj, f"F {cnpj[:2]}"))


def test_contratacoes_do_orgao_no_recorte(con):
    _siga(con)
    a = next(x for x in A.achados(con, "orgao", "100", de="2018-01-01", ate="2018-12-31", casos={})["achados"]
             if x["regra"] == "contratacoes")
    assert a["n"] == 2 and a["valor"] == 4000.0 and a["n_emergenciais"] == 1 and a["valor_emergenciais"] == 3000.0
    assert "2 contratos" in a["frase"] and "75,0%" in a["frase"] and "cancelados" in a["frase"] and a["natureza"] == "FATO"
    assert "1 marcado como emergencial no SIGA soma" in a["frase"]


def test_contratacoes_do_fornecedor_e_fora_da_cobertura(con):
    _siga(con)
    a = next(x for x in A.achados(con, "fornecedor", "11111111000111", de="2018-01-01", ate="2019-12-31", casos={})["achados"]
             if x["regra"] == "contratacoes")
    assert a["n"] == 2 and a["valor"] == 1500.0                  # o cancelado de R$ 9.999 fica fora
    z = [x for x in A.achados(con, "orgao", "100", de="2008-01-01", ate="2010-12-31", casos={})["achados"] if x["regra"] == "contratacoes"]
    assert len(z) == 1 and z[0]["estado"] == "INDISPONIVEL"


def _tfe(con):
    con.execute("CREATE TABLE ordens_bancarias (ug_codigo TEXT, favorecido_cpf TEXT, favorecido_nome TEXT, valor REAL, data_emissao TEXT)")
    con.executemany("INSERT INTO ordens_bancarias VALUES (?,?,?,?,?)", [
        ("200", "55555555000155", "ANTIGA LTDA", 700.0, "2019-05-10"), ("200", "66666666000166", "OUTRA LTDA", 300.0, "2020-02-10"),
        ("200", "***.123.456-**", "PESSOA", 900.0, "2020-02-11"), ("200", "55555555000155", "ANTIGA LTDA", 5000.0, "2021-03-01")])


def test_witzel_usa_a_transparencia_e_diz_que_e_parcial(con):
    _tfe(con)
    a = A.achados(con, "orgao", "200", governo="witzel", casos={})["achados"][0]
    assert a["valor"] == 1000.0 and a["n"] == 2 and a["fonte"] == A.FONTE_TFE and a["estado"] == "PARCIAL"
    assert "Portal da Transparência" in a["frase"]


def test_transparencia_nunca_entra_em_janela_com_2021_nem_antes_de_2019(con):
    _tfe(con)
    assert not A.usa_transparencia("2020-08-28", "2026-03-22") and not A.usa_transparencia("2014-04-04", "2018-12-31")
    assert not A.usa_transparencia(None, "2020-12-31")
    assert A.pago_por_fornecedor(con, "200", "2020-01-01", "2021-12-31", transparencia=True) == []
    assert A.pago_por_fornecedor(con, "200", "2019-01-01", "2020-08-27") == []       # regra que diz «não estava» segue só no SIAFE


def test_nota_de_cobertura_por_governo_diz_o_que_falta():
    from compliance_agent import recorte as R
    nota = {g: A.cobertura_ob(*R.janela(governo=g)).get("nota", "") for g in ("pezao", "witzel", "castro", "couto")}
    assert "Assembleia" in nota["pezao"] and "Transparência" in nota["witzel"] and "01/01/2021" in nota["castro"] and not nota["couto"]


def test_ranking_e_linha_do_tempo_tiram_o_ente_publico_e_somam_igual(con, monkeypatch):
    """28/12/2026: o ranking comparava o CNPJ inteiro com a lista de RAÍZES e nunca tirava o ente público."""
    from rotas import achados as RA
    _tfe(con)
    class Aberta:                                    # a rota fecha a conexão; a base do teste vive na memória
        def __getattr__(self, n): return getattr(con, n)
        def close(self): pass
    monkeypatch.setattr(RA, "_con", Aberta)
    r = RA._ranking("2025-01-01", "2025-12-31")()["orgaos"]
    assert [(o["ug"], o["pago_fornecedores"]) for o in r] == [("100", 1000.0)]                  # sem os 5.000 do município
    meses = {m: (s, t) for m, s, t in RA._serie_meses()["meses"]}
    assert sum(s for m, (s, _) in meses.items() if m[:4] == "2025") == 1000.0
    assert meses["2019-05"] == (0, 700.0) and "2021-03" not in meses


def test_novo_dominante_so_quando_ha_com_o_que_comparar(con):
    """28/12/2026: dizia «no governo Witzel não estava entre os 10 maiores» de órgão sem um único pagamento daquele tempo na base."""
    def novos():
        return [a for a in A.r_mudanca_governos(con, "100", "ORG") if "GRANDE" in a["frase"]]
    assert novos() == []                                                         # sem base anterior: nada a afirmar
    _tfe(con)
    con.execute("INSERT INTO ordens_bancarias VALUES ('100','77777777000177','VELHA LTDA',50.0,'2019-08-01')")
    a = novos()
    assert len(a) == 1 and "Witzel" in a[0]["frase"] and a[0]["estado"] == "PARCIAL"        # com base: afirma, e diz que é parcial
    con.execute("INSERT INTO ordens_bancarias VALUES ('100','11111111000111','GRANDE LTDA',40.0,'2019-08-02')")
    assert novos() == []                                                         # já recebia: não é novo
