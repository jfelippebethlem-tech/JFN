from compliance_agent import bolsas_universidades as B


def test_cada_credor_generico_no_seu_grupo():
    casos = {"FOLHA DE PAGAMENTOS": B.SALARIO, "UERJ-AC/SERVS DE PF": B.PROJETO, "UERJ-AC/BOLSISTAS": B.BOLSA, "Bolsa ¿ Prociência": B.SERVIDOR,
             "Projeto Prodocência - Programa de Incentivo à Docência": B.SERVIDOR, "CDA - Médico Residentes": B.RESIDENCIA, "UERJ/AC-A.FIN.ESTUD": B.BOLSA,
             "PAPIC - Auxílio ao Pesquisador": B.BOLSA, "AUXILIO ALIMENTAÇÃO": B.SERVIDOR, "BOLSA PROUENF": B.BOLSA,
             "3º Vara Cível - Cabo Frio": None, "Bruker Switzerland AG": None}
    assert {k: B.grupo(k) for k in casos} == casos


def test_numero_do_processo_com_ano_curto():
    assert B._numero("SEI-260003/000987/24") == B._numero("260003/000987/2024") == "260003/000987/2024"
    assert B._numero("E-26/2024") is None
