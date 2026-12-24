import sqlite3

import pytest

from compliance_agent.atesto_sem_cargo import atesto_sem_cargo, primeira_nomeacao

NOVO, ANTIGO = "FULANO NOVO DE TAL", "BELTRANA ANTIGA DE TAL"


@pytest.fixture
def fonte():
    c = sqlite3.connect(":memory:")
    c.executescript("CREATE TABLE publicacoes_doerj(id INTEGER PRIMARY KEY, data_publicacao TEXT, texto TEXT);"
                    "CREATE VIRTUAL TABLE fts_doerj USING fts5(texto);"
                    "CREATE TABLE registros_folha(nome TEXT, orgao_nome TEXT, competencia TEXT, fonte TEXT);")
    for i, (dia, texto) in enumerate((
            ("2026-08-05", f"PORTARIA FS/DE Nº 1 - NOMEIA {NOVO}, para exercer o cargo de Diretor Assistencial"),
            ("2024-03-01", f"moção de aplausos a {NOVO}"),
            ("2025-01-10", f"NOMEAR {ANTIGA_COM_ACENTO}, para o cargo de Diretora")), 1):
        c.execute("INSERT INTO publicacoes_doerj VALUES (?,?,?)", (i, dia, texto))
        c.execute("INSERT INTO fts_doerj(rowid, texto) VALUES (?,?)", (i, texto))
    c.executemany("INSERT INTO registros_folha VALUES (?,?,?,'gesperj_estado')",
                  [(NOVO, "FUNDACAO SAUDE DO ESTADO", "2026-09"), (NOVO, "SECRETARIA DE ESTADO DE SAUDE", "2020-01"),
                   (ANTIGO, "FUNDACAO SAUDE DO ESTADO", "2025-02")])
    return c


ANTIGA_COM_ACENTO = "Beltrana Antiga de Tál"


def _a(nome, ate="2026-06", em="2026-08-24", proc="080002/000001/2026"):
    return (proc, "12345678", "EMPRESA X", ate, 100.0, "sei:1", nome, "DIRETOR", em)


def test_assinou_servico_de_antes_da_nomeacao(fonte):
    assert primeira_nomeacao(fonte, NOVO) == "2026-08-05"            # a moção de 2024 não é nomeação
    r = atesto_sem_cargo(fonte, [_a(NOVO), _a(ANTIGO)])
    assert [x["nome"] for x in r] == [NOVO] and r[0]["pago"] == 100.0
    assert r[0]["docs"][0]["outros_no_cargo"] == 1                    # a colega já estava no cargo: o papel não ficou sem fiscal


def test_nao_acusa_quem_ja_estava_na_folha_nem_servico_de_depois(fonte):
    assert not atesto_sem_cargo(fonte, [_a(NOVO, ate="2026-08")])     # mês da própria nomeação
    fonte.execute("INSERT INTO registros_folha VALUES (?, 'FUNDACAO SAUDE DO ESTADO', '2026-05', 'gesperj_estado')", (NOVO,))
    assert not atesto_sem_cargo(fonte, [_a(NOVO)])                    # já trabalhava na Fundação em maio


def test_sem_nomeacao_no_acervo_ou_sem_folha_nao_conclui(fonte):
    assert not atesto_sem_cargo(fonte, [_a("SICRANO SEM DIARIO ALGUM")])
    fonte.execute("DELETE FROM registros_folha WHERE nome = ?", (NOVO,))
    assert not atesto_sem_cargo(fonte, [_a(NOVO)])


def test_filtro_do_quadro_nao_vaza_de_outra_empresa(fonte):
    from compliance_agent.quadro_ilicito import filtrar
    r = {"itens": [], "padroes": [], "pessoas_tac": {"itens": [], "atesto_sem_cargo": atesto_sem_cargo(fonte, [_a(NOVO)])}}
    assert len(filtrar(r, cnpj="12345678000199")["pessoas_tac"]["atesto_sem_cargo"]) == 1
    assert not filtrar(r, cnpj="99999999000199")["pessoas_tac"]["atesto_sem_cargo"]
    assert not filtrar(r, processo="080002/000009/2026")["pessoas_tac"]["atesto_sem_cargo"]
