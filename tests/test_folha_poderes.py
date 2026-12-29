"""29/12/2026: MPRJ, TCE e ALERJ entram na folha, e o sistema passa a saber até onde cada FONTE publicou."""
import sqlite3
from datetime import datetime, timedelta

import pytest

from compliance_agent.collectors import folha_alerj as A
from compliance_agent.collectors import folha_mes as F
from compliance_agent.collectors import folha_mprj as M
from compliance_agent.collectors import folha_tcerj as T
from compliance_agent.nomeados_candidatos import frescor_folhas

REG = {"nome": "FULANO", "matricula": "1", "cargo": "C", "vinculo": "V", "bruto": 60000.0, "liquido": 40000.0, "abonos": 0.0,
       "descontos": 20000.0, "verbas": {"x": 60000.0}, "verbas_descontos": {}}
ORGAO = ("X", "Órgão X")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))
    p = tmp_path / "t.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE registros_folha (id INTEGER PRIMARY KEY, cpf TEXT, nome TEXT, orgao_codigo TEXT, orgao_nome TEXT, cargo TEXT, "
                "vinculo TEXT, competencia TEXT, remuneracao_bruta REAL, remuneracao_liquida REAL, abonos REAL, descontos REAL, fonte TEXT, "
                "matricula TEXT, created_at TEXT)")
    con.commit()
    con.close()
    return p


def _n(db, tab="registros_folha"):
    return sqlite3.connect(db).execute(f"SELECT count(*) FROM {tab}").fetchone()[0]


def test_regravar_o_mes_troca_e_nao_repete(db):
    pobre = {**REG, "bruto": 3000.0}
    assert F.gravar_mes("f", ORGAO, "2026-10", [REG, REG, pobre], db) == 3          # homônimo com o mesmo valor também é gente
    F.gravar_mes("f", ORGAO, "2026-10", [REG, REG, pobre], db)
    assert _n(db) == 3 and _n(db, "folha_verbas") == 2                                # verbas só de quem chega perto do teto


def test_leitura_quebrada_nao_apaga_o_mes_bom(db):
    F.gravar_mes("f", ORGAO, "2026-10", [REG] * 10, db)
    with pytest.raises(ValueError, match="já havia 10"):
        F.gravar_mes("f", ORGAO, "2026-10", [REG] * 4, db)
    assert _n(db) == 10


def test_coleta_o_que_falta_e_rele_os_dois_ultimos(db):
    for c in ("2026-08", "2026-09", "2026-10"):
        F.gravar_mes("f", ORGAO, c, [REG], db)
    pedidos = []
    r = F.coletar_meses("f", ORGAO, F.meses("2026-07", datetime(2026, 12, 5).date()),
                        lambda c: pedidos.append(c) or ([] if c > "2026-10" else [REG]), 9, db)
    assert pedidos == ["2026-12", "2026-11", "2026-10", "2026-09", "2026-07"]
    assert (r["publicado_ate"], r["sem_publicacao"], r["faltam"], r["ok"]) == ("2026-10", ["2026-12", "2026-11"], 0, True)


def test_mprj_incompleto_e_recusado():
    x = {"nome": "A", "matricula": 1, "cargo": "P", "totalBruto": 98767.41, "liquido": 75484.44, "descontos": 23282.97, "teto": 6734.84,
         "indenizacoes": 45666.38, "remuneracaoCargoEfetivo": 39753.2}
    (r,) = M.linhas({"total_de_registros": 1, "servidores": [x]}, "MATIV")
    assert r["vinculo"] == "Membro ativo" and r["verbas"]["Auxílios e indenizações"] == 45666.38
    assert r["verbas_descontos"] == {"Desconto Excedente": 6734.84}
    with pytest.raises(ValueError, match="1 de 2"):
        M.linhas({"total_de_registros": 2, "servidores": [x]}, "MATIV")


CSV_TCE = '''"Despesas com Pessoal"

"Referência";"01/11/2026";

"Nome";"Situação atual:";"Remuneração Cargo Efetivo (1)";"Indenizações (5)";"13º salário (7)";"Redutor (8)";"Imposto de Renda (9)";"Remuneração após deduções: (13)";"Categoria padrão";"Cargo em Comissão:";
"FULANO";"NORMAL";"45.667,01";"4.664,00";"0,00";"-3.821,53";"-13.854,35";"32.655,13";"AUDITOR";"Não se Aplica";
'''


def test_tce_le_as_verbas_e_recusa_mes_trocado():
    (r,) = T.ler_csv(CSV_TCE, "2026-11")
    assert r["bruto"] == 50331.01 and r["verbas_descontos"]["Desconto Excedente"] == 3821.53 and r["cargo"] == "AUDITOR"
    with pytest.raises(ValueError, match="pedi 2026-10"):
        T.ler_csv(CSV_TCE, "2026-10")


TRU = '''"Relação de Magistrados TRU"
"Referência";"01/11/2026";
"Nome";"Cargo";"Órgão";"Vículo";
"FULANO";"Conselheiro";"Gabinete";"CONSELHEIROS/PROCURADORES";
"Grupo";"TRU";"Descrição";"Valor";
"Parcelas remuneratórias";"TRU-1001";"Subsídio / Provento";"R$ 41.845,48";
"Parcelas remuneratórias";"TRU-1010";"Gratificação por Exercício Cumulativo (GAJU)";"R$ 13.948,49";
"Parcelas Indenizatórias";"TRU-2007";"Auxílio-Saúde";"R$ 2.101,68";
"Descontos";"TRU-9001";"Abate Teto";"R$ 9.427,78";
"TOTAIS";"Total Bruto";"";"R$ {}";
"TOTAIS";"Descontos";"";"R$ 9.427,78";
"TOTAIS";"Total Líquido";"";"R$ 46.366,19";
'''


def test_conselheiros_somam_o_total_publicado():
    (r,) = T.ler_tru(TRU.format("55.793,97"), "2026-11")
    assert (r["bruto"], r["liquido"], r["descontos"]) == (57895.65, 48467.87, 9427.78)      # com o auxílio que o total esconde
    assert r["verbas"]["Auxílios e indenizações"] == 2101.68 and r["verbas_descontos"] == {"Desconto Excedente": 9427.78}
    with pytest.raises(ValueError, match="não somam"):
        T.ler_tru(TRU.format("60.000,00"), "2026-11")


CAB = ("Competência;Nome;Cargo;Função;Lotação;Rendimento funcionário;Comissão;Representação e gratificações;Incorporado;Triênio;"
       "Abono de permanência;Férias;Redutor;IPALERJ mensal;Pensão alimentícia;Previdência;Imposto de renda;Indenizatória;Rendimento líquido\n")


def test_alerj_confere_o_liquido():
    linha = "11/2023;FULANO;;AUXILIAR I;;0,00;1.982,23;5.207,99;0,00;0,00;0,00;0,00;0,00;;0,00;1.092,35;0,00;2.842,92;{}\n"
    (r,) = A.ler_csv(CAB + linha.format("6.097,87"), "2023-11")
    assert (r["bruto"], r["liquido"], r["cargo"]) == (10033.14, 8940.79, "AUXILIAR I")
    with pytest.raises(ValueError, match="não dá o líquido"):
        A.ler_csv(CAB + linha.format("5.000,00"), "2023-11")


def test_alerj_redutor_devolvido_vem_sem_sinal():
    linha = "05/2025;FULANO;ANALISTA;;;0,00;0,00;2.093,57;5.486,34;0,00;0,00;0,00;2.442,49;;0,00;0,00;1.175,74;0,00;8.846,66\n"
    (r,) = A.ler_csv(CAB + linha, "2025-05")
    assert r["bruto"] == 10022.4 and r["verbas"]["Outras vantagens"] == 2442.49 and "Desconto Excedente" not in r["verbas_descontos"]


def test_em_dia_com_a_fonte_nao_e_atraso_e_fonte_muda_avisa(db):
    hoje = datetime(2026, 12, 29, 9, 0).astimezone()
    F.gravar_mes("mprj_cnmp115", ORGAO, "2026-10", [REG], db)
    con = sqlite3.connect(db)
    F.conferencia("mprj_cnmp115", {"no_ar": True, "ok": True, "publicado_ate": "2026-10"}, hoje.replace(tzinfo=None))
    F.conferencia("tcerj_folha", {"no_ar": False, "acao": "fora do ar"}, hoje.replace(tzinfo=None))
    por = {f["chave"]: f for f in frescor_folhas(con, hoje, F.ler_conferencia())}
    assert por["mprj_cnmp115"]["estado"] == "ok" and "último que a fonte publicou" in por["mprj_cnmp115"]["detalhe"]
    assert por["tcerj_folha"]["estado"] == "critico"                       # nunca entrou: aparece, não some
    F.conferencia("mprj_cnmp115", {"no_ar": True, "ok": True, "publicado_ate": "2026-11"}, hoje.replace(tzinfo=None))
    por = {f["chave"]: f for f in frescor_folhas(con, hoje, F.ler_conferencia())}
    assert por["mprj_cnmp115"]["estado"] == "critico"                      # a fonte andou e nós não
    assert set(F.sem_conferir(agora=hoje.replace(tzinfo=None))) == {"tcerj_folha"}
    assert set(F.sem_conferir(agora=hoje.replace(tzinfo=None) + timedelta(days=4))) == {"tcerj_folha", "mprj_cnmp115"}


def test_coleta_vizinha_espera_a_troca_de_um_mes(tmp_path, monkeypatch):
    """29/12/2026: o Executivo morreu com «database is locked» enquanto o TJRJ trocava um mês inteiro."""
    from compliance_agent.collectors import folha_estado_verbas, folha_mes
    esperas = []

    def abrir(db=None, timeout=60):
        esperas.append(timeout)
        raise RuntimeError("basta saber quanto espera")

    monkeypatch.setattr(folha_mes, "abrir_banco", abrir)
    monkeypatch.setattr(folha_estado_verbas, "abrir_banco", abrir)
    for chamada in (lambda: folha_estado_verbas.coletar(1), lambda: folha_mes.gravar_mes("f", ("1", "o"), "2026-01", [{}])):
        try:
            chamada()
        except RuntimeError:
            pass
    assert len(esperas) == 2 and min(esperas) >= 300
