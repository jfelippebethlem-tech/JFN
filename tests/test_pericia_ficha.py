# -*- coding: utf-8 -*-
"""Ficha oficial da perícia (4/12/2026): família embutida na cópia distribuída da fonte e lida pelo E11."""
import json
import sqlite3

from compliance_agent.aplicacao.estagios import pericia_ficha as PF
from compliance_agent.fluxo import fonte_coleta as FC


def test_familia_embutida_e_lida_pelos_digitos_do_processo(tmp_path):
    arq = tmp_path / "sei_familia.json"
    arq.write_text(json.dumps({"cita": {"SEI-140001/057912/2025": {"SEI-140001/000001/2024": 7}},
                               "citado_por": {"SEI-140001/057912/2025": {"SEI-140001/099999/2026": 2}},
                               "no_acervo": ["SEI-140001/000001/2024"]}), encoding="utf-8")
    con = sqlite3.connect(":memory:")
    assert FC.embutir_familia(con, arq) == 2
    f = PF.familia(con, "140001/057912/2025")                       # sem o prefixo SEI-: casa pelos dígitos
    assert f["estado"] == "OK"
    assert f["cita"] == [{"processo": "SEI-140001/000001/2024", "n_docs": 7, "no_acervo": True}]
    assert f["citado_por"] == [{"processo": "SEI-140001/099999/2026", "n_docs": 2, "no_acervo": False}]
    assert PF.familia(con, "999999/000001/2020") == {"estado": "OK", "cita": [], "citado_por": []}


def test_sem_json_nao_cria_tabela_e_o_leitor_declara_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setattr(FC, "FAMILIA_DB", tmp_path / "nao.db")
    con = sqlite3.connect(":memory:")
    assert FC.embutir_familia(con, tmp_path / "nao_existe.json") == 0
    assert PF.familia(con, "140001/057912/2025")["estado"] == "INDISPONIVEL"
    assert any("FAMÍLIA: INDISPONIVEL" in x for x in PF.bloco({"familia": PF.familia(con, "1/1/2020")}))


def test_instalar_familia_grava_arquivo_proprio_sem_tocar_a_base(tmp_path, monkeypatch):
    js = tmp_path / "f.json"
    js.write_text(json.dumps({"cita": {"SEI-1/2/2020": {"SEI-3/4/2021": 1}}, "citado_por": {}, "no_acervo": []}))
    fam = tmp_path / "familia.db"
    assert FC.instalar_familia(js, "0" * 32, fam).startswith("familia: md5 divergente")       # controle negativo
    assert not fam.exists()
    assert FC.instalar_familia(js, FC._md5(js), fam) == "familia ok: 1 linhas"
    monkeypatch.setattr(FC, "FAMILIA_DB", fam)
    base = sqlite3.connect(":memory:")                       # a fonte do nó NÃO tem a tabela: lê o arquivo próprio
    assert PF.familia(base, "1/2/2020")["cita"][0]["processo"] == "SEI-3/4/2021"
    monkeypatch.setattr(FC, "FAMILIA_DB", tmp_path / "nao.db")
    assert PF.familia(base, "1/2/2020")["estado"] == "INDISPONIVEL"


def _linhas_ob(nls, obs):
    import sqlite3

    from compliance_agent.aplicacao.estagios import pericia_ficha as PF
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE nl_siafe (numero, ug_emitente, status, valor, valor_retido)")
    f.executemany("INSERT INTO nl_siafe VALUES (?, '294200', 'Contabilizado', ?, ?)", nls)
    itens = [{"data": "2026-11-24", "valor": v, "nl": nl, "numero_ob": f"OB{i}", "credor": "1", "ug": "294200"}
             for i, (nl, v) in enumerate(obs)]
    getattr(PF, "anotar_retencao", lambda *a: None)(f, itens)
    return [x for x in PF.bloco({"obs": {"estado": "OK", "total": 1.0, "n": len(itens), "itens": itens}}) if "| OB" in x]


def test_ob_menor_que_a_nl_por_retencao_sai_com_a_conta_fechada():
    """080002/022394/2026: NL 2026NL19632 de R$ 24.026,98, retido R$ 1.153,30 (4,8%), OB 2026OB42517 de R$ 22.873,68."""
    x, = _linhas_ob([("2026NL19632", 24026.98, 1153.3)], [("2026NL19632", 22873.68)])
    assert "NL bruta R$ 24.026,98, retido na fonte R$ 1.153,30: bruto menos retido = pago" in x


def test_diferenca_de_verdade_continua_a_vista_e_nl_em_duas_ob_fecha():
    x, = _linhas_ob([("N1", 1000.0, 48.0)], [("N1", 900.0)])                  # faltam R$ 52,00 que a retenção não explica
    assert "NÃO fecha" in x and "R$ 52,00" in x and "= pago" not in x
    x, = _linhas_ob([("N1", 1000.0, 0.0)], [("N1", 952.0)])                   # 4,8% exatos, mas a NL não reteve nada
    assert "NÃO fecha" in x and "R$ 48,00" in x
    assert all("= pago" in x for x in _linhas_ob([("N1", 1000.0, 48.0)], [("N1", 500.0), ("N1", 452.0)]))
    assert "NL bruta" not in _linhas_ob([("N1", 1000.0, 0.0)], [("N1", 1000.0)])[0]


def test_tac_do_processo_vai_na_ficha_e_o_de_outro_processo_nao():
    import sqlite3

    from compliance_agent.aplicacao.estagios import pericia_ficha as PF
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_emitente, ug_liquidante, data_emissao, valor, credor, nl, pd, processo, "
              "status, status_envio, gd, tipo_regularizacao)")
    f.execute("CREATE TABLE doerj_tac (data_doe, numero_tac, fornecedor, valor, processo, objeto, data_assinatura)")
    f.executemany("INSERT INTO doerj_tac VALUES ('2026-09-28', ?, 'G', ?, ?, 'UPA', '24/09/2026')",
                  [("3021/2026", 1076636.82, "SEI-080002/025990/2026"), ("3004/2026", 503225.28, "SEI-080002/025989/2026")])
    t = "\n".join(PF.bloco(PF.ficha(f, "080002/025990/2026")))
    assert "TAC 3021/2026 | G | R$ 1.076.636,82" in t and "3004/2026" not in t
    assert "TAC DESTE PROCESSO" not in "\n".join(PF.bloco(PF.ficha(f, "080002/000001/2026")))     # sem extrato: nada se afirma


def test_roteiro_do_tac_traz_os_outros_termos_da_mesma_empresa_na_mesma_unidade(monkeypatch):
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, ug_emitente, ug_liquidante, data_emissao, valor, credor, nl, pd, processo, "
              "status, status_envio, gd, tipo_regularizacao)")
    f.execute("CREATE TABLE doerj_tac (data_doe, numero_tac, fornecedor, valor, processo, objeto, data_assinatura)")
    f.executemany("INSERT INTO doerj_tac VALUES (?, ?, ?, ?, ?, ?, '24/09/2026')", [
        ("2026-09-28", "10/2026", "GAMA LTDA", 100.0, "SEI-080002/000010/2026", "apoio assistencial para a UPA QUEIMADOS no período de 01 a 30 de agosto de 2026"),
        ("2026-08-28", "9/2026", "Gama Ltda.", 90.0, "SEI-080002/000009/2026", "apoio assistencial para a UPA QUEIMADOS no período de 01 a 30 de julho de 2026"),
        ("2026-08-28", "8/2026", "GAMA LTDA", 80.0, "SEI-080002/000008/2026", "apoio assistencial para a UPA MESQUITA no período de 01 a 30 de julho de 2026"),
        ("2026-08-28", "7/2026", "DELTA LTDA", 70.0, "SEI-080002/000007/2026", "apoio assistencial para a UPA QUEIMADOS no período de 01 a 30 de julho de 2026")])
    ficha = PF.ficha(f, "080002/000010/2026")
    monkeypatch.delenv(PF.ENV_TAC_ROTEIRO, raising=False)
    assert "ROTEIRO DO TAC" not in "\n".join(PF.bloco(ficha))                       # desligado: o prompt de hoje
    monkeypatch.setenv(PF.ENV_TAC_ROTEIRO, "1")
    t = "\n".join(PF.bloco(ficha))
    assert "ROTEIRO DO TAC" in t and "TAC 9/2026 | R$ 90,00" in t and "TAC 8/2026" not in t and "TAC 7/2026" not in t
    assert "ROTEIRO DO TAC" not in "\n".join(PF.bloco(PF.ficha(f, "080002/000001/2026")))      # processo sem TAC


def _fonte_incorporada(baixa=True):
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE contratos_siga (fornecedor, cnpj)")
    f.executemany("INSERT INTO contratos_siga VALUES (?, ?)", [
        ("EMPRESA BRASILEIRA DE ENGENHARIA E COMÉRCIO S/A EBEC (INCORPORADA PELA LETS RENT A CAR SA)", "17162280000137"),
        ("LETS RENT A CAR S/A", "00873894000124"), ("ARKCON CONSTRUTORA E INCORPORADORA LTDA", "11111111000111"), ("OUTRA LTDA", "22222222000122")])
    if baixa:
        f.execute("CREATE TABLE receita_credor (cnpj, situacao, data_situacao, motivo)")
        f.execute("INSERT INTO receita_credor VALUES ('17162280000137', 'BAIXADA', '20240131', '02')")
    return f


def test_contrato_da_incorporada_e_ob_da_incorporadora_saem_ligados_com_a_data():
    xs = PF.incorporadas(_fonte_incorporada(), {"00873894000124"})
    t = "\n".join(PF.bloco({"incorporadas": xs}))
    assert "EBEC (CNPJ 17162280000137) como incorporada pelo credor 00873894000124" in t and "em 31/01/2024" in t
    assert "OB anterior a essa data continua a pedir explicação" in t


def test_credor_sem_incorporacao_ou_sem_a_data_da_receita_nao_e_dado_como_explicado():
    assert PF.incorporadas(_fonte_incorporada(), {"22222222000122", "11111111000111", ""}) == []
    t = "\n".join(PF.bloco({"incorporadas": PF.incorporadas(_fonte_incorporada(baixa=False), {"00873894000124"})}))
    assert "a Receita não confirma a data" in t and "divergência de credor" not in t


def _base_com_empenho(processo_ob="SEI-080002/000546/2026", ug_nl="296100"):
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, ug_liquidante, data_emissao, valor, credor, nl, pd, processo,
            status, status_envio, gd, tipo_regularizacao);
        CREATE TABLE ne_siafe(numero, ug_emitente, processo, valor);
        CREATE TABLE nl_siafe(numero, ug_emitente, ne, valor, valor_retido, status);
        CREATE TABLE contratos_siga(sei_norm, cnpj, fornecedor);
        INSERT INTO ne_siafe VALUES ('2026NE00018', '296100', 'SEI-080002/000996/2024', 900);
    """)
    con.execute("INSERT INTO nl_siafe VALUES ('2026NL00001', ?, '2026NE00018', 100, 0, 'Contabilizado')", (ug_nl,))
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('2026OB00001', '296100', '296100', '10/02/2026', 100, '11222333000144', "
                "'2026NL00001', '', ?, 'Contabilizado', 'Processado e Pago', '', '')", (processo_ob,))
    return con


def test_ficha_acha_o_que_foi_pago_com_o_numero_de_outro_processo(monkeypatch, tmp_path):
    # 27/12/2026, dono: «os que tem processo com ob em outro lugar vc tem que buscar»
    monkeypatch.setattr(FC, "FAMILIA_DB", tmp_path / "nao.db")
    ob = PF.obs(_base_com_empenho(), "SEI-080002/000996/2024")
    assert ob["estado"] == "INDISPONIVEL"                               # não vira pago deste processo: a OB já conta no outro
    assert ob["pago_em_outros"] == {"via": "empenho", "total": 100.0, "n": 1, "n_processos": 1, "empenhos": ["2026NE00018"],
                                    "processos": {"SEI-080002/000546/2026": {"n": 1, "total": 100.0}}}
    texto = "\n".join(PF.bloco({"obs": ob}))
    assert "vínculo contábil" in texto and "SEI-080002/000546/2026 | 1 OB | R$ 100,00" in texto
    assert "pago_em_outros" not in PF.obs(_base_com_empenho(ug_nl="180100"), "SEI-080002/000996/2024")   # mesmo número, outra UG


def test_ficha_vinculo_provavel_so_com_a_empresa_do_contrato():
    con = _base_com_empenho(ug_nl="180100")
    con.executescript("""CREATE TABLE sei_familia(processo_norm, outro, direcao, n_docs, no_acervo);
        INSERT INTO sei_familia VALUES ('0800020009962024', 'SEI-080002/000546/2026', 'citado_por', 3, 1);
        INSERT INTO contratos_siga VALUES ('0800020009962024', '11222333000225', 'EMPRESA');""")
    ob = PF.obs(con, "SEI-080002/000996/2024")
    assert ob["pago_em_outros"]["via"] == "citacao" and ob["pago_em_outros"]["total"] == 100.0
    assert "PROVÁVEL" in "\n".join(PF.bloco({"obs": ob}))
    con.execute("UPDATE contratos_siga SET cnpj = '99888777000100'")
    assert "pago_em_outros" not in PF.obs(con, "SEI-080002/000996/2024")


def test_ordem_da_fila_vale_o_que_o_empenho_pagou_em_outro_processo():
    from compliance_agent.aplicacao.estagios.fatos import ob_paga_por_processo
    m = ob_paga_por_processo(_base_com_empenho())
    assert {k: v[0] for k, v in m.items()} == {"080002/546/2026": 100.0, "080002/996/2024": 100.0}
    proprio = _base_com_empenho(processo_ob="SEI-080002/000996/2024")
    assert ob_paga_por_processo(proprio)["080002/996/2024"][0] == 100.0                                # nunca dobra


def test_ficha_acha_o_pago_que_a_observacao_da_ob_liga_ao_contrato(monkeypatch, tmp_path):
    """31/12/2026: a 2025OB14154 saiu no SEI-030001/069189/2025 (fatura) e diz «processo SEI-030029/015493/2023» (contrato)."""
    from compliance_agent.aplicacao.estagios.fatos import ob_paga_por_processo
    monkeypatch.setattr(FC, "FAMILIA_DB", tmp_path / "nao.db")
    contrato = "SEI-080002/000996/2024"

    def base(texto, valor=100, ug="296100", ug_nl="180100"):
        con = _base_com_empenho(ug_nl=ug_nl)
        con.execute("CREATE TABLE ordens_bancarias(numero_ob, ug_codigo, valor, observacao)")
        con.execute("INSERT INTO ordens_bancarias VALUES ('2026OB00001', ?, ?, ?)", (ug, valor, texto))
        return con
    con = base("PD CONFORME PROCESSO PE nº 001/2024, processo SEI-080002/000996/2024. Ref. junho/25")
    ob = PF.obs(con, contrato)
    assert ob["estado"] == "INDISPONIVEL" and ob["pago_em_outros"]["via"] == "observacao" and ob["pago_em_outros"]["total"] == 100.0
    assert "a observação da própria OB diz" in "\n".join(PF.bloco({"obs": ob}))
    assert ob_paga_por_processo(con)["080002/996/2024"][0] == 100.0
    sem_numero = base("PROCESSO SEI-080002/000996/2024")
    sem_numero.execute("UPDATE ob_orcamentaria_siafe SET processo = ''")                    # OB de 2021 a 2023: o SIAFE não traz o número
    assert ob_paga_por_processo(sem_numero)["080002/996/2024"][0] == 100.0
    # negativos: dois processos citados, valor diferente, outra UG, só o próprio número da fatura
    for ruim in (base("SEI-080002/000996/2024 e SEI-080002/000111/2024"), base("SEI-080002/000996/2024", valor=99),
                 base("SEI-080002/000996/2024", ug="180100"), base("SEI-080002/000546/2026")):
        assert "pago_em_outros" not in PF.obs(ruim, contrato)
    ja = PF.obs(base("SEI-080002/000996/2024", ug_nl="296100"), contrato)["pago_em_outros"]      # o empenho já alcança: não soma de novo
    assert ja["via"] == "empenho" and "mais_pela_observacao" not in ja


def test_ficha_processo_de_pagamento_nomeado_nos_autos(monkeypatch, tmp_path):
    """Dono, 31/12/2026: «em algum lugar o processo de pagamento é citado dentro do processo ou está no SIAFE»."""
    from compliance_agent import ob_processo as OP
    con, proc = _base_com_empenho(ug_nl="180100"), "SEI-080002/000996/2024"
    pago, cnpj = con.execute("SELECT processo, credor FROM ob_orcamentaria_siafe LIMIT 1").fetchone()
    n = pago.removeprefix("SEI-")
    def autos(texto):
        (tmp_path / "a.txt").write_text(texto, encoding="utf-8")
        monkeypatch.setattr(OP, "_carregar_autos", lambda _: {"_pasta": str(tmp_path), "docs": [{"texto": "a.txt"}]})
        return PF.obs(con, proc).get("pago_em_outros")
    r = autos(f"Contratada CNPJ {cnpj}. Fiscalização: SEI-080002/072033/2026 e Processo de Pagamento: SEI-{n} Comissão")
    assert r["via"] == "autos" and list(r["processos"]) == [pago]
    assert "CHAMAM DE PROCESSO DE PAGAMENTO" in "\n".join(PF.bloco({"obs": PF.obs(con, proc)}))
    assert autos(f"Contratada CNPJ {cnpj}. PROCESSO Nº SEI-{n} - RECONHEÇO a dívida em favor de outra") is None      # página do Diário Oficial
    assert autos(f"Contratada CNPJ 99.888.777/0001-00. Processo de Pagamento: SEI-{n}") is None                      # OB a outra empresa
