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
    assert x["cpf_confere"] and x["meses"] == ["2026-07"] and x["assina_de"] == "2026-09-09" and x["distancia"] == 2 and "982247" not in json.dumps(x)
    assert PT.atesta_e_recebe(_folha(), _linha(GUIA, de="2026-08"), ass)[0]["cpf_confere"] is False       # só o nome: fica dito
    assert PT.atesta_e_recebe(_folha(DIR), _linha(GUIA, de="2026-08"), [(P, "99888777", *ass[0][2:])]) == []   # atestou outra empresa


def test_carimbo_do_diretor_na_escala_nao_e_emprego():
    ass = [(P, "11222333", "sei:9", *x) for x in PT.atestos(ATESTO)]
    escala = FOLHA.replace("Controle de Produção do Associado", "ESCALA").replace(CPF, OUTRO)      # nome dela, CPF do plantonista
    assert PT.atesta_e_recebe(_folha(DIR), _linha(escala), ass) == []
    assert PT.atesta_e_recebe(_folha(), _linha(escala), ass) == []                                  # sem a folha para conferir, também não


def test_papel_da_assinatura():
    sem = ATESTO.replace("ATESTADO DE REALIZAÇÃO DOS SERVIÇOS", "DESPACHO")
    assert PT.atestos(sem.replace("ATESTO que os serviços foram prestados", "Conforme atesto constante nos autos, encaminho")) == []
    assert PT.atestos(sem.replace("ATESTO que os serviços foram prestados", "aprovo e autorizo o pagamento"))[0][3] == "autorizou"
    assert PT.atestos(ATESTO.replace("Diretoria Administrativa e Recursos Humanos", "Usuário Externo")) == []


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


@pytest.mark.parametrize("depois,mes", [(" 14183 2.618,13 07/07/2026 CC", "2026-06"), (" Conta 31/08/2026 2.778,55", "2026-08"),
                                        (" 05/01/2026", "2025-12"), (" 15/08/2026", ""), ("", "")])
def test_mes_pela_data_do_pagamento(depois, mes):
    assert PT._mes_ao_lado("", depois) == mes


def test_vencimento_cortado_pela_janela_nao_vira_competencia():
    """Guia real (23/12/2026): a competência saiu como «/2026» e o vencimento da linha de cima, cortado, virava «agosto»."""
    antes = "08/2026\nMensal\n3.866,15\n309,29\n0,00\n/2026\nMARIA JOANA TESTE SOUZA\n145-1\n"
    assert PT._mes_ao_lado(antes, "\n101\n20/08/2026\nMensal\n7.395,43") == "2026-07"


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
