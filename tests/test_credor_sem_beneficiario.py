import sqlite3

from compliance_agent import credor_sem_beneficiario as C


def test_credor_generico_positivo_e_negativo():
    assert C.eh_generico("266500", "CG0004663", "BOLSISTAS")
    assert C.eh_generico("404340", "CG0014099", "237 6897 -175-9-DA HUPE - Departamento de Administração")
    assert C.eh_generico("170100", "170100", "Secretaria de Esporte")
    assert not C.eh_generico("010100", "CG0004700", "FOLHA DE PAGAMENTOS")          # salário tem contracheque
    assert not C.eh_generico("404340", "CG0013039", "STRATTNER B.V.")               # empresa estrangeira tem nome
    assert not C.eh_generico("404340", "12345678000199", "Empresa de Bolsas Ltda")  # CNPJ é quem recebeu


def test_so_e_indicio_com_o_processo_lido_inteiro_e_sem_relacao():
    lido = [("Despacho (1)", False, True), ("Nota de Empenho (2)", False, True)]
    assert C.classificar(lido) == "indício"
    assert C.classificar(lido + [("Relação de Pagamentos (3)", False, True)]) == "identificado"
    assert C.classificar(lido + [("Folha (3)", True, False)]) == "peça fechada"
    assert C.classificar(lido + [("Ofício (3)", False, False)]) == "peça sem texto"
    assert C.classificar(lido + [("Anexo Bolsa Auxílio (3)", False, True)]) == "anexo a conferir"
    assert C.classificar([]) == "não lido"


def test_montar_so_conta_ob_paga(monkeypatch):
    con = sqlite3.connect(":memory:")
    monkeypatch.setattr(C, "ob_paga_sql", lambda _: "status='Contabilizado'")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (ug_emitente, credor, nome_credor, processo, data_emissao_iso, valor, exercicio, status)")
    for processo, status in (("SEI-260006/000001/2026", "Contabilizado"), ("SEI-260006/000002/2026", "Anulado")):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('406100','CG0006052','BOLSAS DE AUXÍLIOS',?,'2026-03-01',10,2026,?)", (processo, status))
    d = C.montar(con, lambda ps: {p: [("Despacho (1)", False, True)] for p in ps})
    assert [(a["processo"], a["valor"]) for a in d["indicios"]] == [("260006/000001/2026", 10)]


def test_conta_de_setor_e_suprimento_e_nao_rubrica_de_pessoas(monkeypatch):
    """01/01/2027: 260006/053172/2026 e 260006/051029/2026, lidos no original: suprimento (SIDES) depositado na conta do setor da UERJ. Quem recebeu depois está na
    prestação de contas do suprimento. Rubrica de pessoas no mesmo processo mantém o grau."""
    con = sqlite3.connect(":memory:")
    monkeypatch.setattr(C, "ob_paga_sql", lambda _: "1=1")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (ug_emitente, credor, nome_credor, processo, data_emissao_iso, valor, exercicio, status)")
    setor, gente = "237 6897 -103-1-HURHC-Hospital Universitário", "UERJ-AC/SERVS DE PF"
    for n, nome in ((1, setor), (2, gente), (3, setor), (3, gente)):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('404340','CG0013983',?,?,'2026-11-24',10,2026,'')", (nome, f"SEI-260006/00000{n}/2026"))
    d = C.montar(con, lambda ps: {p: [("Despacho (1)", False, True)] for p in ps})
    assert {a["processo"][10:13]: a["suprimento"] for a in d["indicios"]} == {"001": True, "002": False, "003": False}


def test_pede_ao_sei_so_o_que_ninguem_pediu_e_o_maior_na_frente(monkeypatch):
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.fluxo import fila as F
    pag = {("406100", "260006/000001/2026"): 5_000.0, ("406100", "260006/000002/2026"): 900_000.0,
           ("406100", "260006/000003/2026"): 700_000.0, ("406100", "sem processo"): 9e9}
    monkeypatch.setattr(C, "pagamentos", lambda con: {k: {"valor": v} for k, v in pag.items()})

    class _Pg:
        autocommit, linhas = True, [("arvore:260006/000003/2026",)]
        execute = lambda self, *a: self
        fetchall = lambda self: self.linhas
        close = lambda self: None
    monkeypatch.setattr(A, "conectar", _Pg)
    pedidos = []
    monkeypatch.setattr(F, "enfileirar", lambda con, tipo, chave, payload, prioridade, **k: pedidos.append((chave, prioridade)) or 1)
    assert C.pedir(object()) == 2
    assert [c for c, _ in pedidos] == ["arvore:260006/000002/2026", "arvore:260006/000001/2026"]
    assert pedidos[0][1] == 30 < pedidos[1][1]
