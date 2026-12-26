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
    f.execute("CREATE TABLE doerj_tac (data_doe, numero_tac, fornecedor, valor, processo, objeto, data_assinatura)")
    f.executemany("INSERT INTO doerj_tac VALUES ('2026-09-28', ?, 'G', ?, ?, 'UPA', '24/09/2026')",
                  [("3021/2026", 1076636.82, "SEI-080002/025990/2026"), ("3004/2026", 503225.28, "SEI-080002/025989/2026")])
    t = "\n".join(PF.bloco(PF.ficha(f, "080002/025990/2026")))
    assert "TAC 3021/2026 | G | R$ 1.076.636,82" in t and "3004/2026" not in t
    assert "TAC DESTE PROCESSO" not in "\n".join(PF.bloco(PF.ficha(f, "080002/000001/2026")))     # sem extrato: nada se afirma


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
