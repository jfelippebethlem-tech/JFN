# -*- coding: utf-8 -*-
"""Agente público na folha de ponto ou na escala da contratada paga por TAC (24/12/2026). Nomes e CPFs inventados."""
import json
import sqlite3

import pytest

from compliance_agent import pessoas_tac as PT
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura

P = "080002/000001/2026"


def _cpf(base: str) -> str:
    """CPF sintético: nove dígitos inventados e os dois verificadores calculados, para o número inteiro não ficar escrito aqui."""
    s = base
    for n in (10, 11):
        s += str(sum(int(a) * b for a, b in zip(s, range(n, 1, -1))) * 10 % 11 % 10)
    return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:]}"


CPF, OUTRO = _cpf("900982247"), _cpf("900111222")
FOLHA = f"4ID\nControle de Produção do Associado\nMédico: MARIA JOANA TESTE SOUZA\nCPF: {CPF}\nEntrada Saída"


def _folha(*linhas):
    f = sqlite3.connect(":memory:")
    f.execute("CREATE TABLE registros_folha(cpf, nome, orgao_nome, cargo, vinculo, competencia, fonte)")
    f.executemany("INSERT INTO registros_folha VALUES (?,?,?,?,?,?,'gesperj_estado')", linhas)
    return f


def _linha(texto, doc="sei:1", de="2026-10"):
    return [(P, "11222333", "EMPRESA X", de, de, 1000, doc, *x) for x in PT.pessoas(texto)]


DIR = ("XX982247XXX", "MARIA JOANA TESTE SOUZA", "FUNDACAO SAUDE", "DIRETOR ASSISTENCIAL", "CARGO COMISSAO", "2026-10")


def test_diretor_na_folha_assinada_e_apontado_e_o_cpf_nao_sai():
    r = PT.cruzar(_folha(DIR), _linha(FOLHA))
    x, = r["itens"]
    assert x["assinou"] and x["direcao"] and x["do_orgao"] and x["pecas"] == ["folha"] and x["processos"][0]["docs"] == ["sei:1"]
    assert "982247" not in json.dumps(r) and CPF not in json.dumps(PT.pessoas(FOLHA))


def test_escala_nao_vira_presenca():
    r = PT.cruzar(_folha(DIR), _linha(FOLHA.replace("Controle de Produção do Associado", "ESCALA - OUTUBRO")))
    assert r["itens"][0]["assinou"] is False and "escala" in r["itens"][0]["pecas"]


@pytest.mark.parametrize("muda", [
    {"nome": "MARIA JOANA TESTE SILVA"},                 # mesmo número, outro nome
    {"cpf": "XX982248XXX"},                              # homônimo
    {"comp": "2026-08"},                                 # deixou o cargo antes do serviço
])
def test_outra_pessoa_ou_outro_mes_nao_acusa(muda):
    d = (muda.get("cpf", DIR[0]), muda.get("nome", DIR[1]), *DIR[2:5], muda.get("comp", DIR[5]))
    assert PT.cruzar(_folha(d), _linha(FOLHA))["itens"] == []


def test_medico_concursado_e_contado_mas_nao_apontado():
    r = PT.cruzar(_folha((*DIR[:3], "MEDICO", "ESTATUTARIO", DIR[5])), _linha(FOLHA))
    assert r["itens"] == [] and r["outros_servidores"] == 1


def test_contrato_social_e_numero_mal_lido_ficam_fora():
    assert PT.pessoas(FOLHA + "\nCONTRATO SOCIAL da sociedade") == []
    assert PT.pessoas(FOLHA.replace(CPF, CPF[:-1] + str((int(CPF[-1]) + 1) % 10))) == []
    assert PT.pessoas(f"Ofício. MARIA JOANA TESTE SOUZA CPF {CPF}") == []        # papel que não é relação de pessoal


GUIA = "FGTS Relação de Trabalhadores " + " ".join(
    f"07/2026 {n} 77 {c} 101 20/08/2026 Mensal 1.980,50" for n, c in (
        ("MARIA JOANA TESTE SOUZA", CPF), ("B", OUTRO), ("C", _cpf("900111333")), ("D", _cpf("900111444")), ("E", _cpf("900111555"))))


def _cargo(*meses):
    return _folha(*((*DIR[:5], m) for m in meses), ("XX000000XXX", "OUTRA PESSOA QUALQUER", "X", "Y", "Z", "2026-06"),
                  ("XX000000XXX", "OUTRA PESSOA QUALQUER", "X", "Y", "Z", "2026-07"), ("XX000000XXX", "OUTRA PESSOA QUALQUER", "X", "Y", "Z", "2026-08"))


def test_guia_vale_pelo_mes_dela_e_nao_pelo_do_servico():
    assert {x[3] for x in PT.pessoas(GUIA)} == {"2026-07"}
    x, = PT.cruzar(_cargo("2026-06", "2026-07", "2026-08"), _linha(GUIA, de="2026-08"))["itens"]
    assert x["meses"] == ["2026-07"] and not x["conferir_data"] and not x["assinou"]
    assert PT.cruzar(_cargo("2026-08"), _linha(GUIA, de="2026-08"))["itens"] == []      # assumiu o cargo depois do salário


def test_mes_de_entrada_ou_saida_do_cargo_pede_conferencia():
    x, = PT.cruzar(_cargo("2026-06", "2026-07"), _linha(GUIA, de="2026-07"))["itens"]    # exonerado em julho: pode ter ido depois
    assert x["conferir_data"]


ATESTO = ("ATESTADO DE REALIZAÇÃO DOS SERVIÇOS ... ATESTO que os serviços foram prestados. Documento assinado eletronicamente por "
          "Maria Joana Teste Souza, Diretoria Administrativa e Recursos Humanos, em 09/09/2026, às 15:34, conforme horário")


def test_quem_atesta_e_esta_na_relacao_da_empresa():
    ass = [(P, "11222333", "sei:9", *x) for x in PT.atestos(ATESTO)]
    assert [x[3:] for x in ass] == [("MARIA JOANA TESTE SOUZA", "DIRETORIA ADMINISTRATIVA E RECURSOS HUMANOS", "2026-09-09", "atestou")]
    x, = PT.atesta_e_recebe(_folha(DIR), _linha(GUIA, de="2026-08"), ass)
    assert x["cpf_confere"] and x["meses"] == ["2026-07"] and x["assina_de"] == "2026-09-09" and x["distancia"] == 2 and x["empresas_que_assina"] == 1 and "982247" not in json.dumps(x)
    assert PT.atesta_e_recebe(_folha(), _linha(GUIA, de="2026-08"), ass)[0]["cpf_confere"] is False       # só o nome: fica dito
    assert PT.atesta_e_recebe(_folha(DIR), _linha(GUIA, de="2026-08"), [(P, "99888777", *ass[0][2:])]) == []   # atestou outra empresa


def test_carimbo_do_diretor_na_escala_nao_e_emprego():
    ass = [(P, "11222333", "sei:9", *x) for x in PT.atestos(ATESTO)]
    escala = FOLHA.replace("Controle de Produção do Associado", "ESCALA").replace(CPF, OUTRO)      # nome dela, CPF do plantonista
    assert PT.atesta_e_recebe(_folha(DIR), _linha(escala), ass) == []
    assert PT.atesta_e_recebe(_folha(), _linha(escala), ass) == []                                  # sem a folha para conferir, também não


def test_indice_que_cita_o_atestado_nao_e_atesto():
    corpo = "Governo do Estado INFORMAÇÃO COMPLEMENTAR " + "Contrato nº 08/2024 (124554651), " * 20 + "* Atestação: Atestado de Realização de Serviços 131731614 "
    assert PT.atestos(corpo + ATESTO[ATESTO.index("Documento assinado"):]) == []


def test_papel_da_assinatura():
    sem = ATESTO.replace("ATESTADO DE REALIZAÇÃO DOS SERVIÇOS", "DESPACHO")
    assert PT.atestos(sem.replace("ATESTO que os serviços foram prestados", "Conforme atesto constante nos autos, encaminho")) == []
    assert PT.atestos(sem.replace("ATESTO que os serviços foram prestados", "aprovo e autorizo o pagamento"))[0][3] == "autorizou"
    assert PT.atestos(ATESTO.replace("Diretoria Administrativa e Recursos Humanos", "Usuário Externo")) == []
    volume = "Aprovo e autorizo o pagamento. " + "cotação de preço do item " * 900 + ATESTO[ATESTO.index("Documento assinado"):]
    assert PT.atestos(volume) == []                       # volume de anexos: a frase está longe de quem assina
    assert PT.atestos("cotação de preço do item " * 900 + ATESTO)[0][3] == "atestou"      # longo, mas a frase está junto da assinatura


def test_mes_furado_da_folha_nao_e_saida_do_cargo():
    f = _cargo("2026-06", "2026-08")
    f.execute("INSERT INTO registros_folha SELECT cpf, nome, orgao_nome, cargo, vinculo, '2026-05', fonte FROM registros_folha WHERE nome LIKE 'MARIA%' LIMIT 1")
    x, = PT.cruzar(f, _linha(GUIA.replace("07/2026", "06/2026"), de="2026-06"))["itens"]
    assert not x["conferir_data"]


def test_quadro_filtra_as_pessoas_pela_empresa_e_pelo_processo():
    from compliance_agent import quadro_ilicito as Q
    base = {"itens": [], "padroes": [], "pessoas_tac": PT.cruzar(_folha(DIR), _linha(FOLHA))}
    assert len(Q.filtrar(base, "11222333")["pessoas_tac"]["itens"]) == len(Q.filtrar(base, processo=P)["pessoas_tac"]["itens"]) == 1
    assert Q.filtrar(base, "99888777")["pessoas_tac"]["itens"] == []
    assert Q.filtrar({**base, "pessoas_tac": None}, "11222333")["pessoas_tac"] is None
    x = {"cnpj_raiz": "11222333", "processos": [{"processo": P}]}
    com = {**base, "pessoas_tac": {**base["pessoas_tac"], "diretor_socio": [x], "diretor_na_escala": [x]}}
    for k in ("diretor_socio", "diretor_na_escala"):          # o quadro de uma empresa não aparece no dossiê de outra
        assert Q.filtrar(com, "11222333")["pessoas_tac"][k] == Q.filtrar(com, processo=P)["pessoas_tac"][k] == [x]
        assert Q.filtrar(com, "99888777")["pessoas_tac"][k] == []


@pytest.mark.parametrize("depois,mes", [(" 14183 2.618,13 07/07/2026 CC", "2026-06"), (" Conta 31/08/2026 2.778,55", "2026-08"),
                                        (" 05/01/2026", "2025-12"), (" 15/08/2026", ""), ("", "")])
def test_mes_pela_data_do_pagamento(depois, mes):
    assert PT._mes_ao_lado("", depois) == mes


def test_vencimento_cortado_pela_janela_nao_vira_competencia():
    """Guia real (23/12/2026): a competência saiu como «/2026» e o vencimento da linha de cima, cortado, virava «agosto»."""
    antes = "08/2026\nMensal\n3.866,15\n309,29\n0,00\n/2026\nMARIA JOANA TESTE SOUZA\n145-1\n"
    assert PT._mes_ao_lado(antes, "\n101\n20/08/2026\nMensal\n7.395,43") == "2026-07"


def test_horario_ao_lado_do_nome():
    """Relatório diário real (24/12/2026), nomes trocados. Carimbo de diretor não tem hora ao lado."""
    t = ("DIA 01 Função Nome do Médico Hora Entrada Hora Saída CLINICOS Dia MARIA JOANA TESTE SOUZA 08:10 20:00 0,00 12,00 "
         "CLINICOS Noite MARIA JOANA TESTE SOUZA 20:00 08:00 0,00 12,00 PEDIATRIA Dia JOSÉ DE EXEMPLO 07:59 14:00 6,00 CARLOS CARIMBO SILVA Diretor Geral ID 5117")
    assert PT.horarios(t) == {"MARIA JOANA TESTE SOUZA": 2, "JOSE DE EXEMPLO": 1}


def test_sem_mes_do_servico_nao_cruza_e_e_dito():
    r = PT.cruzar(_folha(DIR), _linha(FOLHA, de=None))
    assert r["itens"] == [] and r["sem_mes"] == 1


def test_mes_sem_folha_e_dito_e_nao_vira_zero_mudo():
    r = PT.cruzar(_folha(DIR), _linha(FOLHA, de="2024-03"))
    assert (r["itens"], r["cruzados"], r["sem_folha"], r["folha_de"]) == ([], 0, 1, "2026-10")


@precisa_pg
def test_le_uma_vez_e_conta_o_que_nao_esta_no_no(pg, tmp_path, monkeypatch):  # noqa: F811
    from compliance_agent.aplicacao.estagios import texto as E5
    con, _ = pg
    assert PT.gravar_alvos(con, [(P, "11222333", "EMPRESA X", "2026-10", "2026-10", 1000)]) == 1
    arq = tmp_path / "a.json"
    arq.write_text(json.dumps({"compostas": [FOLHA + "\n" + OUTRO + "\n" + ATESTO]}), encoding="utf-8")
    sha = E5.sha256_bytes(arq.read_bytes())
    for doc, lat, s in (("sei:1", str(arq), sha), ("sei:2", str(tmp_path / "x.json"), "z"), ("sei:3", str(arq), "velho")):
        con.execute("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, motor, versao_motor, parametros) "
                    "VALUES (%s,%s,'ocr','a','b','m','1',%s)", (P, doc, json.dumps({"lateral": lat, "lateral_sha": s})))
    monkeypatch.setattr(E5, "lateral_local", lambda g: __import__("pathlib").Path(g))
    assert PT.ler(con) == {"lidos": 1, "pessoas": 2, "atestos": 1, "ausentes": 1, "de_outra_versao": 1, "faltam": 0}
    assert PT.ler(con)["lidos"] == 0
    assert con.execute(PT._SQL_ASSINAM).fetchall()[0][3:] == ("MARIA JOANA TESTE SOUZA", "DIRETORIA ADMINISTRATIVA E RECURSOS HUMANOS", "2026-09-09", "atestou")
    r = PT.cruzar(_folha(DIR), con.execute(PT._SQL_CRUZAR).fetchall())
    assert [x["nome"] for x in r["itens"]] == ["MARIA JOANA TESTE SOUZA"]


def test_atesto_assinado_depois_do_pagamento():
    """Caso real: OB de 08/07 e assinatura em 22/07, num papel que outros já tinham assinado em maio."""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe(processo, credor, status, status_envio, data_emissao, numero_ob, valor, nome_credor)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?)", [
        (f"SEI-{P}", "11222333000144", "Contabilizado", "Enviado", "08/07/2026", "2026OB1", 900.0, "EMPRESA X"),
        (f"SEI-{P}", "11222333000144", "Contabilizado", "Erro no Pagamento", "01/08/2026", "2026OB2", 900.0, "EMPRESA X"),    # devolvida pelo banco
        (f"SEI-{P}", "99888777000100", "Contabilizado", "Enviado", "30/06/2026", "2026OB0", 100.0, "OUTRA")])
    def a(em, papel="atestou", raiz="11222333"):
        return (P, raiz, "sei:9", f"FULANO DE TAL {em[-2:]}", "DIRETOR", em, papel)
    x, = PT.atesto_depois(con, [a("2026-05-25"), a("2026-07-22")])
    assert (x["dias"], x["outros_antes"], x["pago"], x["ob"], [q["em"] for q in x["quem"]]) == (14, 1, 900.0, "2026OB1", ["2026-07-22"])
    assert PT.atesto_depois(con, [a("2026-07-08")]) == []                       # no mesmo dia não é depois
    assert PT.atesto_depois(con, [a("2026-07-22", "autorizou")]) == []
    assert PT.atesto_depois(con, [a("2026-07-22", raiz="55555555")]) == []      # sem OB à empresa: não se sabe


@pytest.mark.parametrize("de, ate, d", [("2026-09-09", "2026-10-01", 1), ("2026-04-15", "2026-04-17", -2), ("2026-07-28", "2026-10-16", 0), ("2026-01-02", "2026-12-01", 0)])
def test_distancia_entre_a_folha_e_a_assinatura(de, ate, d):
    assert PT._distancia(["2026-06", "2026-08"], de, ate) == d
    assert PT._distancia([], de, ate) is None


def test_filtro_por_empresa_e_por_processo_alcanca_as_tres_listas():
    from compliance_agent import quadro_ilicito as Q
    um = {"cnpj_raiz": "11222333", "processos": [{"processo": P}], "docs": [[P, "sei:1"]], "docs_assina": [], "processo": P}
    dois = {"cnpj_raiz": "99888777", "processos": [{"processo": "080002/000002/2026"}], "docs": [["080002/000002/2026", "sei:2"]],
            "docs_assina": [], "processo": "080002/000002/2026"}
    r = {"itens": [], "padroes": [], "pessoas_tac": {k: [um, dois] for k in ("itens", "atesta_e_recebe", "atesto_depois")}}
    for f in ({"cnpj": "11.222.333/0001-44"}, {"processo": P}):
        assert all(Q.filtrar(r, **f)["pessoas_tac"][k] == [um] for k in ("itens", "atesta_e_recebe", "atesto_depois")), f


def test_atesto_do_substituto_cargo_com_virgula():
    t = "ATESTADO DE REALIZAÇÃO DOS SERVIÇOS. Documento assinado eletronicamente por Fulana de Tal Souza, Diretora, Substituta, em 08/01/2026, às 12:31"
    assert PT.atestos(t) == [("FULANA DE TAL SOUZA", "DIRETORA SUBSTITUTA", "2026-01-08", "atestou")]


def test_cruzar_guarda_so_a_folha_da_pessoa_corrente():
    """25/12/2026: 959 mil linhas e a folha de todos na memória passavam de 1 GB, e o kernel matou o job 11 vezes."""
    import tracemalloc
    n = 1500
    folha = _folha(*((f"XX{i:06d}XXX", f"PESSOA NUMERO TESTE {i} " + "X" * 2000, "O", "MEDICO", "EFETIVO", "2026-10") for i in range(n)))
    linhas = ((P, "11222333", "E", "2026-10", "2026-10", 1, "sei:1", f"{i:06d}", "", "folha", "") for i in range(n))
    tracemalloc.start()
    try:
        assert PT.cruzar(folha, linhas)["cruzados"] == 1
        assert tracemalloc.get_traced_memory()[1] < 1_000_000
    finally:
        tracemalloc.stop()


@precisa_pg
def test_linhas_do_cruzamento_vem_aos_poucos_em_ordem_e_se_repetem(pg):  # noqa: F811
    con, _ = pg
    PT.gravar_alvos(con, [(P, "11222333", "EMPRESA X", "2026-10", "2026-10", 1000)])
    for i in (3, 1, 2):
        con.execute("INSERT INTO tac_pessoa(processo, doc_id, cpf6, contexto, peca, mes) VALUES (%s,'sei:1',%s,'C','folha','')", (P, f"00000{i}"))
    linhas = PT.Linhas(con)
    assert [x[7] for x in linhas] == [x[7] for x in linhas] == ["000001", "000002", "000003"]
    assert con.info.transaction_status == 0                                  # nenhuma transação aberta no banco da fila


@precisa_pg
def test_pesquisa_de_precos_nao_e_relacao_de_pessoal(pg):  # noqa: F811
    """31/12/2026: «escala» dentro da pesquisa de preços trazia gente de contrato de outro órgão; 17 de 80 indícios de INSS eram isso."""
    con, _ = pg
    PT.gravar_alvos(con, [(P, "11222333", "EMPRESA X", "2026-10", "2026-10", 1000)])
    for i, titulo in enumerate(("Pesquisa de Preços do processo SEI (1)", "Anexo Pesquisa banco de preços (2)", "Escala de serviço (3)", "Planilha de Medição (4)"), 1):
        con.execute("INSERT INTO documentos(processo, doc_id, titulo, visto_em) VALUES (%s,%s,%s,now())", (P, f"sei:{i}", titulo))
        con.execute("INSERT INTO tac_pessoa(processo, doc_id, cpf6, contexto, peca, mes) VALUES (%s,%s,%s,'C','escala','')", (P, f"sei:{i}", f"00000{i}"))
    assert [x[6] for x in PT.Linhas(con)] == ["sei:3", "sei:4"]


def test_alvo_leva_o_periodo_do_termo_que_a_ordem_pagou():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE doerj_tac(processo, valor, objeto, data_doe)")
    con.execute("CREATE TABLE ob_orcamentaria_siafe(processo, credor, status, status_envio, data_emissao, numero_ob, valor, nome_credor, competencia, ug_emitente, nl)")
    con.executemany("INSERT INTO doerj_tac VALUES (?,?,?,?)", [
        (f"SEI-{P}", 53027.80, "serviços prestados no período de 01/05/2026 a 30/06/2026.", "2026-08-14"),
        (f"SEI-{P}", 97872.47, "serviços prestados no período de 02/01/2026 a 28/02/2026.", "2026-04-01")])
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
        f"SEI-{P}", "11222333000144", "Contabilizado", "Enviado", "07/04/2026", "2026OB1", 82408.62, "EMPRESA X LTDA", "02/2026", "313300", "2026NL1"))
    assert PT.alvos(con) == [(P, "11222333", "EMPRESA X LTDA", "2026-01", "2026-02", 82408.62)]
