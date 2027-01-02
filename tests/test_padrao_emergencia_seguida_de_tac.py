# -*- coding: utf-8 -*-
"""emergencia_seguida_de_tac — contrato emergencial vencido, mesma empresa paga por termo de ajuste. Empresas fictícias."""
from compliance_agent import pericia_retorno as R
from compliance_agent.padroes import emergencia_seguida_de_tac as P


def _termo(n, mes, proc=None):
    return {"numero": f"{n}/2026", "processo": proc or f"080002/00000{n}/2026", "empresa": "ALFA", "valor": 999.0, "de": f"2026-{mes:02d}-01", "ate": f"2026-{mes:02d}-28"}


def _caso(termos, fim="2025-11-30", num="2024009141", **extra):
    return {"sei_norm": "08000200474332024", "contratacao": num, "unidade": "FS", "empresa": "ALFA LTDA", "cnpj": "11222333000181", "contratado": "2024-11-07",
            "fim": fim, "contratos_a_conferir": [], "termos": termos, **extra}


def _obs(*ns, credor="11222333000181", valor=100.0):
    return {f"SEI-080002/00000{n}/2026": [{"numero_ob": f"OB{n}", "credor": credor, "valor": valor}] for n in ns}


def test_positivo_tres_meses_de_termo_pago_depois_do_fim():
    a = P.julgar(_caso([_termo(1, 1), _termo(2, 2), _termo(3, 3)]), _obs(1, 2, 3))
    assert a["grau"] == "forte" and a["termos_pagos"] == 3 and a["valor_pago_nos_termos"] == 300.0
    assert a["processo"] == "SEI-080002/004743/2024" and "30/11/2025" in a["prova"] and "R$ 300,00" in a["prova"]


def test_valor_e_o_da_ob_e_nunca_o_do_termo():
    assert P.julgar(_caso([_termo(1, 1)]), _obs(1))["valor_pago_nos_termos"] == 100.0


def test_um_mes_de_transicao_ou_contrato_a_conferir_e_medio():
    assert P.julgar(_caso([_termo(1, 1)]), _obs(1))["grau"] == "medio"
    a = P.julgar(_caso([_termo(1, 1), _termo(2, 2), _termo(3, 3)], contratos_a_conferir=["2024000418"]), _obs(1, 2, 3))
    assert a["grau"] == "medio" and "2024000418" in a["prova"]


def test_negativo_termo_sem_ob_paga_ou_pago_a_outra_empresa():
    assert P.julgar(_caso([_termo(1, 1)]), {}) is None
    assert P.julgar(_caso([_termo(1, 1)]), _obs(1, credor="99888777000100")) is None


def test_dois_termos_no_mesmo_processo_nao_somam_a_ob_duas_vezes():
    a = P.julgar(_caso([_termo(1, 1), _termo(2, 2, "080002/000001/2026")]), _obs(1))
    assert a["valor_pago_nos_termos"] == 100.0


def test_termo_de_dois_lotes_fica_no_que_venceu_por_ultimo():
    t = _termo(1, 1)
    cs = P.sem_repetir([_caso([t], "2025-10-31", "A"), _caso([t], "2025-11-13", "B"), _caso([t], "2025-11-13", "C")])
    assert [c["contratacao"] for c in cs] == ["C"]


def test_a_pericia_conhece_a_regra():
    assert P.ID in R.ASSUNTO["J3"] and P.ID in R.ASSUNTO["O4"]


# --- segundo braço: o contrato emergencial lido no Diário (Instituto Vital Brazil × Betel, 02/01/2027) ---
def _contrato(**k):
    from datetime import date
    x = {"contrato": "4/2023", "termo": False, "ordinal": None, "processo": "SEI-080005/000501/2023", "assinatura": date(2023, 6, 5), "publicado": date(2023, 6, 7), "cabecalho": "CONTRATO Nº 004/2023",
         "partes": "INSTITUTO VI- TAL BRAZIL S.A (IVB) e EMPRESA ALFA SERVIÇOS DISTRIBUI- ÇÃO LTDA", "texto": "Contratação emergencial 13.303", "orgao": "",
         "campos": {"OBJETO": "Contratação emergencial de empresa especializada, para locação de Grupo de Geradores, para fornecimento de energia alternativa", "PRAZO": "180 (cento e oitenta) dias"}}
    return {**x, **k}


def _termo_doe(n, dia, **k):
    from datetime import date
    from compliance_agent.nome_empresa import nome_empresa
    emp = k.pop("empresa", "EMPRESA ALFA SERVIÇOS DISTRIBUIÇÃO LTDA")
    return {"processo": f"080004/00{n:04d}/2024", "numero": f"{n:03d}/2024", "assinado": date(2024, *dia), "orgao": "INSTITUTO VITAL BRAZIL S/A", "empresa": emp, "chave": nome_empresa(emp), "cnpj": None,
            "valor": 100.0, "periodo": None, "objeto": "Reconhecer valores do serviço de locação de grupo de geradores, para fornecimento de energia alternativa", **k}


def test_no_diario_junta_contrato_e_termos_depois_do_fim():
    ts = [_termo_doe(1, (1, 10)), _termo_doe(2, (2, 10)), _termo_doe(3, (3, 10)), _termo_doe(4, (4, 10), empresa="OUTRA EMPRESA BETA LTDA"), _termo_doe(5, (5, 10), orgao="SECRETARIA DE ESTADO DE POLÍCIA CIVIL"),
          _termo_doe(6, (6, 10), objeto="Reconhecer valores do serviço de limpeza predial")]
    meus, fim, outros = P.no_diario(_contrato(), ts, [_contrato()])
    assert [t["numero"] for t in meus] == ["001/2024", "002/2024", "003/2024"] and str(fim) == "2023-12-02" and not outros
    obs = {f"SEI-080004/00{n:04d}/2024": [{"valor": 170000.0, "nome_credor": "Empresa Alfa Serviços Distribuição Ltda"}] for n in (1, 2, 3)}
    a = P.julgar_no_diario(_contrato(), meus, fim, obs)
    assert (a["grau"], a["termos_pagos"], a["valor_pago_nos_termos"]) == ("forte", 3, 510000.0)
    assert P.julgar_no_diario(_contrato(), meus, fim, {}) is None                  # termo sem OB não conta


def test_no_diario_aditivo_estica_o_fim_e_outro_contrato_tira_o_caso():
    from datetime import date
    adit = _contrato(termo=True, ordinal=1, assinatura=date(2023, 12, 1), cabecalho="PRIMEIRO TERMO ADITIVO AO CONTRATO Nº 004/2023", campos={"OBJETO": "prorrogação do prazo"})
    ts = [_termo_doe(1, (1, 10)), _termo_doe(7, (7, 10))]
    meus, fim, _ = P.no_diario(_contrato(), ts, [_contrato(), adit])
    assert str(fim) == "2024-05-30" and [t["numero"] for t in meus] == ["007/2024"]      # aditivo sem duração no extrato supõe a do contrato
    novo = _contrato(contrato="9/2024", assinatura=date(2024, 6, 1))
    caso = (_contrato(), *P.no_diario(_contrato(), ts, [_contrato(), novo]))
    assert caso[3] == ["9/2024"] and P.so_os_limpos([caso]) == ([], 1)


def test_no_diario_cada_termo_num_contrato_so():
    from datetime import date
    t = _termo_doe(1, (7, 10))
    limpos, fora = P.so_os_limpos([(_contrato(), [t], date(2023, 12, 2), []), (_contrato(contrato="5/2023"), [t], date(2024, 1, 2), [])])
    assert [(x["contrato"], len(m)) for x, m, _ in limpos] == [("5/2023", 1)] and fora == 0
