"""Planilha remontada linha a linha por código (24/12/2026)."""
from compliance_agent.aplicacao.estagios import fatos as E8
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.sei import planilha_linhas as PL

ITENS = [["Item", "Descrição", "Un", "Qtd", "Preço", "Total"]] + [
    [str(i), f"Balde azul {i}", "UND", str(i + 1), "R$ 25,00", f"R$ {(i + 1) * 25},00"] for i in range(1, 20)]


def _palavras(linhas, dx=90.0):
    return [(x * dx + 40 * k, 20.0 * y, x * dx + 40 * k + 38, 20.0 * y + 10, w)
            for y, ls in enumerate(linhas) for x, cel in enumerate(ls) for k, w in enumerate(cel.split())]


def test_palavras_da_pagina_voltam_a_ser_linha():
    por_coluna = sorted(_palavras([["Balde", "UND", "60", "1.500,00"], ["Bico", "UND", "2", "40,00"]]), key=lambda w: w[0])
    assert PL.linhas(por_coluna) == [["Balde", "UND", "60", "1.500,00"], ["Bico", "UND", "2", "40,00"]]


def test_linha_com_valor_nunca_sai_e_o_resto_e_contado():
    folha = [["Fulano", "R$ 4.442,94"], ["Fulano", "R$ 4.442,94"], ["Subtotal"], ["Vazia", "R$ 0,00"], ["Obs"], ["Obs"]]
    texto, r = PL.condensar([folha])
    assert texto.count("4.442,94") == 2 and "Subtotal" in texto and "0,00" not in texto
    assert (r["so_zeros"], r["repetidas"], r["linhas"], r["mantidas"]) == (1, 1, 6, 4)


def test_catalogo_sem_quantidade_sai_com_marca_e_paginas():
    cat = [[f"TB{i}-A", f"Tubo {i}", "M", "R$ 7,50"] for i in range(1, 1700)]
    texto, r = PL.condensar([ITENS, cat, ITENS])
    assert r["catalogo"] > 1600 and "linhas de catálogo" in texto and "págs. 2 a 2" in texto and "Balde azul 19" in texto


def test_contas_apontam_so_a_linha_que_destoa():
    certo = PL.contas([ITENS])
    assert (certo["linhas"], certo["fecham"], certo["destoam"]) == (19, 19, [])
    errada = [*ITENS, ["20", "Balde caro", "UND", "10", "R$ 25,00", "R$ 900,00"]]
    r = PL.contas([errada])
    assert len(r["destoam"]) == 1 and "Balde caro" in r["destoam"][0][1]
    outra = [["Gás", "Mês", "x", "3", "R$ 80,00", "R$ 15,00"] for _ in range(20)]      # não é tabela de quantidade × preço
    assert PL.contas([outra])["linhas"] == 0


def test_prosa_nao_e_planilha():
    assert PL.montar([[["O contrato foi assinado"], ["em 2024 pelo secretário"]] * 50]) is None


def test_pericia_recebe_a_remontada_e_a_citacao_tem_pagina(monkeypatch):
    tab = PL.montar([[["Capa", "1"]], ITENS])["texto"]
    cru = "Balde azul 7\nBalde azul 8\n25,00\n" * 5000
    monkeypatch.setenv(P.ENV_PLANILHA_INICIO, "1")
    assert P.texto_a_enviar("Planilha de preços", cru, 60_000, tab) == cru[:P.so_o_comeco("Planilha de preços", cru, 60_000)]
    monkeypatch.setenv(P.ENV_PLANILHA_REMONTADA, "1")
    assert P.texto_a_enviar("Planilha de preços", cru, 60_000, tab) == tab
    assert P.texto_a_enviar("Relatório do fiscal", cru, 60_000, tab) is None
    curto = P.texto_a_enviar("Planilha de preços", cru, 400, tab)
    assert len(curto) <= 400 and tab.startswith(curto) and tab[len(curto)] == "\n"
    d = {"texto": cru, "sha": "s", "planilha": tab}
    linha = "7\tBalde azul 7\tUND\t8\tR$ 25,00\tR$ 200,00"
    r = P.ancorar_achado({"doc_id": "d1", "grau": 1, "citacao": linha.replace("\t", " "), "descricao": "x"},
                         {"d1": {"texto": E8.texto_citavel(d), "sha": "s"}}, {})
    assert r["estado"] == E8.VERIFICADO and r["pagina"] == 2 and E8.texto_citavel(d)[r["inicio"]:r["fim"]] == linha
    assert E8.pagina_de("a\fb", 2) == 2          # documento sem planilha: como sempre


def test_lateral_da_planilha_fica_ao_lado_do_e4(tmp_path, monkeypatch):
    e4 = tmp_path / "080001_000001_2026" / "sei_1.abc.e4.json"
    monkeypatch.setattr(T, "_eh_pdf", lambda p: True)
    monkeypatch.setattr(PL, "remontar", lambda p: PL.montar([ITENS]))
    ex = {"chars": 200_000, "texto_sha": "t1"}
    assert T.gravar_planilha(tmp_path / "x.pdf", ex | {"chars": 10}, e4) is None
    assert T.gravar_planilha(tmp_path / "x.pdf", ex, e4).name == "sei_1.abc.tab.json"
    tr = {"parametros": {"lateral": str(e4)}, "saida_sha": "t1"}
    e4.write_text("{}")
    assert T.planilha_de(tr, 200_000).startswith(PL.MARCA) and T.planilha_de(tr, 10) is None
    assert T.planilha_de(tr | {"saida_sha": "outro"}, 200_000) is None
