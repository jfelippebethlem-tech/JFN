"""Diretor de unidade × sócio da empresa paga por TAC × unidade atendida (casos reais de 23/12/2026, nomes trocados)."""
import sqlite3

from compliance_agent import diretor_socio as D

UPA = "Unidade de Pronto Atendimento - UPA 24H "


def _ato(verbo, nome, cargo, uni):
    return (f"Portaria FS/DE nº 1/2026 - {verbo} {nome}, Id. Funcional nº 1, a contar da data da publi- cação no DOERJ, o cargo de livre "
            f"provimento de {cargo}, com lotação no {uni}, da Fundação Saúde do Estado do Rio de Janeiro.")


def _base(atos, socios, folha, tacs):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE VIRTUAL TABLE fts_doerj USING fts5(texto)")
    c.execute("CREATE TABLE publicacoes_doerj(id INTEGER PRIMARY KEY, data_publicacao, texto)")
    for i, (d, t) in enumerate(atos, 1):
        c.execute("INSERT INTO publicacoes_doerj VALUES(?,?,?)", (i, d, t))
        c.execute("INSERT INTO fts_doerj(rowid, texto) VALUES(?,?)", (i, t))
    c.execute("CREATE TABLE socios_receita(cnpj_basico, nome_socio, doc_socio, data_entrada, qualificacao_txt)")
    c.executemany("INSERT INTO socios_receita VALUES('1', ?, ?, ?, 'Sócio')", socios)
    c.execute("CREATE TABLE registros_folha(nome, cpf, cargo, competencia, fonte)")
    c.executemany("INSERT INTO registros_folha VALUES(?,?,?,?,'gesperj_estado')", folha)
    c.execute("CREATE TABLE doerj_tac(processo, objeto)")
    c.executemany("INSERT INTO doerj_tac VALUES(?,?)", [("SEI-" + p, o) for p, o, *_ in tacs])
    return c, [(p, "1", "EMPRESA", m, m, v) for p, _, m, v in tacs]


FULANA = "FULANA TAVARES MANHAES"
TACS = [("a", "serviços médicos, para UPA 24h Campos dos Goytacazes, no período", "2026-07", 10.0),
        ("m", "serviços médicos, para UPA 24h Campos dos Goytacazes, no período", "2026-08", 5.0),      # saiu no dia 5: não conta
        ("b", "serviços médicos, para UPA 24h Campos dos Goytacazes, no período", "2026-10", 20.0)]
NOMEIA = ("2023-09-21", _ato("NOMEIA", "FULANA TAVARES MANHÃES", "DIRETOR ASSIS- TENCIAL", UPA + "Campos dos Goyta- cazes"))
FOLHA = [(FULANA, "XX123456XXX", "DIRETOR ASSISTENCIAL", "2026-07")]


def test_mesma_unidade_so_conta_o_servico_do_mandato():
    c, alvos = _base([NOMEIA, ("2026-08-05", _ato("EXONERAR", FULANA, "Diretor Assisten- cial", UPA + "Cam- pos dos Goytacazes"))],
                     [(FULANA, "***123456**", "20230605")], FOLHA, TACS)
    (x,) = D.diretor_socio(c, alvos)
    assert x["mesma_unidade"] and x["pago"] == 10.0 and x["cargo_ate"] == "2026-08-05"      # outubro é depois da exoneração


def test_virou_socia_depois_de_sair_do_cargo_nao_entra():
    c, alvos = _base([NOMEIA, ("2024-08-18", _ato("EXONERAR", FULANA, "Diretor Assistencial", UPA + "Campos dos Goytacazes"))],
                     [(FULANA, "***123456**", "20250127")], FOLHA, TACS)
    assert D.diretor_socio(c, alvos) == []


def test_cpf_diferente_e_homonimo_e_nao_entra():
    c, alvos = _base([NOMEIA], [(FULANA, "***999999**", "20230605")], FOLHA, TACS)
    assert D.diretor_socio(c, alvos) == []


def test_empresa_que_atende_outra_unidade_fica_marcada():
    c, alvos = _base([NOMEIA], [(FULANA, "***123456**", "20230605")], FOLHA, [("a", "para o Hospital Estadual Azevedo Lima - HEAL", "2026-07", 10.0)])
    (x,) = D.diretor_socio(c, alvos)
    assert x["mesma_unidade"] is False


def test_sem_extrato_nao_vira_outra_unidade_e_mostra_os_outros_meses():
    c, alvos = _base([("2026-08-24", NOMEIA[1])], [(FULANA, "***123456**", "20261015")], [(FULANA, "XX123456XXX", "DIRETOR ASSISTENCIAL", "2026-11")],
                     [TACS[0], ("z", None, "2026-11", 7.0)])
    (x,) = D.diretor_socio(c, alvos)
    assert not x["mesma_unidade"] and x["sem_extrato"] == 1 and x["outros_meses"] == ["2026-07"] and x["pago"] == 7.0


def test_unidade_i_nao_casa_com_unidade_ii():
    assert D.atende("para UPA 24h Campo Grande I e Campo Grande II, no período", UPA + "Campo Grande II")
    assert not D.atende("para UPA 24h Campo Grande II, no período", UPA + "Campo Grande I")


def test_exonerar_com_traco_fecha_o_mandato():
    ato = _ato("EXONERAR -", FULANA, "Di- retor Assistencial", UPA + "Campos dos Goytacazes")
    assert D.mandatos([NOMEIA, ("2024-01-31", ato)])[FULANA][0]["ate"] == "2024-01-31"


def test_diretor_na_escala_da_contratada():
    c, _ = _base([NOMEIA, ("2026-08-05", _ato("EXONERA", FULANA, "Diretor Assistencial", UPA + "Campos dos Goytacazes"))],
                 [(FULANA, "***123456**", "20230605")], FOLHA, TACS)
    h = [("a", "1", "EMPRESA", "2026-07", 10.0, "sei:1", "DIA " + FULANA, 12), ("a", "1", "EMPRESA", "2026-07", 10.0, "sei:2", FULANA, 9),
         ("b", "1", "EMPRESA", "2026-10", 20.0, "sei:3", FULANA, 4),                      # depois de sair do cargo
         ("a", "1", "EMPRESA", "2026-07", 10.0, "sei:1", "FULANA TAVARES", 5)]            # nome incompleto não identifica
    (x,) = D.diretor_na_escala(c, h)
    assert (x["plantoes"], x["pago"], x["folha"], x["socio"], x["mesma_unidade"]) == (12, 10.0, ["2026-07"], True, True)
    assert x["processos"][0]["doc_id"] == "sei:1"


def test_exoneracao_a_pedido_e_de_nome_comprido_fecham_o_mandato():
    """24/12/2026: dois «diretores na escala» exonerados em 2022 apareciam como diretores em 2026 (conferido nas portarias)."""
    from compliance_agent import diretor_socio as D
    n = ("NOMEIA {}, Id Funcional nº 1, para exercer o cargo de livre provimento de Diretor Assistencial, com lotação na {}, "
         "da Fundação Saúde")
    e = ("{} {}, Id Funcional nº 1, do cargo de livre provimento de Diretor Assistencial, com lotação na {}, da Fundação Saúde")
    curto = "UPA Complexo Penitenciário de Bangu"
    longo = "UPA Pronto Socorro Geral Dr. Hamilton Agostinho do Complexo Penitenciário de Bangu"
    m = D.mandatos([("2022-03-09", n.format("FULANO ANDRADE PRADO", curto)), ("2022-07-01", e.format("EXONERA, a pedido,", "FULANO ANDRADE PRADO", curto)),
                    ("2022-03-09", n.format("BELTRANO COSTA LEITE", curto)), ("2022-11-04", e.format("EXONERA", "BELTRANO COSTA LEITE", longo))])
    assert [x["ate"] for x in m["FULANO ANDRADE PRADO"]] == ["2022-07-01"]
    assert [x["ate"] for x in m["BELTRANO COSTA LEITE"]] == ["2022-11-04"]
