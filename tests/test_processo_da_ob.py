# -*- coding: utf-8 -*-
"""O processo da OB: vale o da nota de liquidação quando o empenho concorda com ela e o valor pago é o de um termo de ajuste desse processo; nos demais, o gravado na OB, com a divergência marcada.
Caso (02/01/2027): 2026OB14839 diz 080002/030476/2026; a 2026NL06390 e a 2026NE04338 dizem 080002/030476/2025."""
import sqlite3

import pytest

from compliance_agent import processo_da_ob as PO

CERTO, ERRADO, TRES, PAR = "080002/030476/2025", "080002/030476/2026", "080002/000003/2026", "080002/000004/2026"
MAE, FILHO = "080007/012488/2023", "080002/005836/2024"
CNPJ = "11222333000144"


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, ug_liquidante, exercicio, data_emissao, status, status_envio, nl, credor, nome_credor, "
              "valor, competencia, processo)")
    c.execute("CREATE TABLE nl_siafe(numero, ug_emitente, exercicio, ne, processo)")
    c.execute("CREATE TABLE ne_siafe(numero, ug_emitente, exercicio, processo)")
    c.execute("CREATE TABLE doerj_tac(processo, valor, fornecedor)")
    c.execute("INSERT INTO doerj_tac VALUES (?,105.0,'Empresa X Ltda.')", (f"SEI-{CERTO}",))
    def cadeia(n, ob, nl, ne, ano=2026):
        c.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,'294200','',?,'22/04/2026','Contabilizado','Enviado',?,?,'EMPRESA X LTDA',100.0,'03/2026',?)",
                  (f"2026OB{n}", ano, f"2026NL{n}", CNPJ, f"SEI-{ob}"))
        if nl:
            c.execute("INSERT INTO nl_siafe VALUES (?,'294200',?,?,?)", (f"2026NL{n}", ano, f"2026NE{n}", f"SEI-{nl}"))
        if ne:
            c.execute("INSERT INTO ne_siafe VALUES (?,'294200',?,?)", (f"2026NE{n}", ano, f"SEI-{ne}"))
    cadeia(1, ERRADO, CERTO, CERTO)          # o caso: NE concorda com a NL
    cadeia(2, TRES, CERTO, TRES)             # a NE concorda com a OB
    cadeia(3, PAR, PAR, PAR)                 # tudo igual
    cadeia(4, TRES, CERTO, None)             # NE não colhida
    cadeia(5, FILHO, MAE, MAE)               # NL e NE no processo do contrato, OB no do pagamento: 2024OB09316, e assim em 24% das OBs
    return c


def test_vale_a_liquidacao_so_quando_o_empenho_concorda(con):
    d = PO.divergencias(con)
    assert {k: (x.na_ob, x.na_nl, x.vale) for k, x in d.items()} == {1: (ERRADO, CERTO, CERTO), 2: (TRES, CERTO, TRES), 4: (TRES, CERTO, TRES),
                                                                   5: (FILHO, MAE, FILHO)}


def test_a_ob_esta_certa_quando_o_valor_e_do_termo_dela(con):
    """2026OB27552: a NL e a NE trazem o 014018, mas o valor pago é o do termo do 014058, o processo da OB."""
    con.execute("INSERT INTO doerj_tac VALUES (?,105.0,'Empresa X Ltda.')", (f"SEI-{ERRADO}",))
    assert PO.divergencias(con)[1].vale == ERRADO


def test_termo_de_outra_empresa_ou_de_outro_valor_nao_decide(con):
    for troca in ("valor = 30000", "valor = 105, fornecedor = 'OUTRA EMPRESA LTDA'"):
        con.execute(f"UPDATE doerj_tac SET {troca}")
        assert PO.divergencias(con)[1].vale == ERRADO


def test_os_leitores_da_ob_recebem_o_processo_certo(con):
    from compliance_agent import reincidencia, tac_irregularidades
    from compliance_agent.padroes import _pagamento_comum as C
    obs = C.obs_pagas(con, [f"SEI-{p}" for p in (CERTO, ERRADO, TRES)])
    assert {k: [(o["numero_ob"], o.get("processo_na_ob"), o.get("processo_na_nl")) for o in v] for k, v in obs.items()} == {
        f"SEI-{CERTO}": [("2026OB1", f"SEI-{ERRADO}", None)], f"SEI-{TRES}": [("2026OB2", None, f"SEI-{CERTO}"), ("2026OB4", None, f"SEI-{CERTO}")]}
    muitos = C.obs_pagas(con, [f"SEI-{CERTO}", f"SEI-{ERRADO}", *(f"SEI-990000/{i:06d}/2026" for i in range(300))])
    assert {k: [o["numero_ob"] for o in v] for k, v in muitos.items()} == {f"SEI-{CERTO}": ["2026OB1"]}
    assert set(reincidencia.credores(con, {CERTO, ERRADO, TRES})) == {CERTO, TRES}
    assert {k: [o["ob"] for o in v] for k, v in tac_irregularidades.pagamentos(con, {CERTO, ERRADO}).items()} == {CERTO: ["2026OB1"]}


def test_atesto_depois_da_ob_nao_acusa_o_processo_errado(con):
    """O sinal acusava o 030476/2026 com a OB do 030476/2025."""
    from compliance_agent import pessoas_tac as PT
    def a(proc):
        return (proc, CNPJ[:8], "sei:1", "FULANO", "FISCAL", "2026-05-25", "atestou")
    assert PT.atesto_depois(con, [a(ERRADO)]) == []
    x, = PT.atesto_depois(con, [a(CERTO)])
    assert (x["ob"], x["ligacao"]) == ("2026OB1", f"a OB traz o processo {ERRADO}; a NL, a NE e o valor do termo de ajuste dizem {CERTO}")
    x, = PT.atesto_depois(con, [a(TRES)])
    assert x["ligacao"] == f"a NL da OB diz outro processo, {CERTO}, que pode ser o do contrato"


def test_sem_as_tabelas_de_liquidacao_vale_o_gravado():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ob_orcamentaria_siafe(processo, valor)")
    assert PO.divergencias(c) == {} and PO.coluna(c) == "processo"


def test_o_sinal_diz_que_a_ordem_veio_de_outro_numero(con, tmp_path):
    from compliance_agent import sinais_regras as SR
    from tests.test_sinais_regras import _Tac
    banco = sqlite3.connect(tmp_path / "compliance.db")
    con.commit()
    con.backup(banco)
    banco.close()
    avisos = SR.ligacoes_das_obs(tmp_path / "compliance.db")
    assert avisos == {"0800020304762025": f"a OB traz o processo {ERRADO}; a NL, a NE e o valor do termo de ajuste dizem {CERTO}", "0800020058362024": f"a NL da OB diz outro processo, {MAE}, que pode ser o do contrato", "0800020000032026": f"a NL da OB diz outro processo, {CERTO}, que pode ser o do contrato"}
    linha, = SR.do_tac(_Tac([(CERTO, "EMPRESA X", None, None, 100.0, 1, 100.0, False, False)]), avisos=avisos)[0]
    assert linha[3].endswith(f". Conferir o número: a OB traz o processo {ERRADO}; a NL, a NE e o valor do termo de ajuste dizem {CERTO}")
    x = {"processo": CERTO, "empresa": "EMPRESA X", "doc_id": "sei:1", "pago_em": "2026-04-22", "ob": "2026OB1", "pago": 100.0, "dias": 33,
         "quem": [{"cargo": "FISCAL", "em": "2026-05-25"}], "outros_antes": 0}
    com, sem = ([*SR._atesto_depois({"atesto_depois": [{**x, **y}]})][0][3] for y in ({"ligacao": "a NL da OB diz outro processo, Z"}, {}))
    assert com == sem + ". Conferir o número: a NL da OB diz outro processo, Z"
