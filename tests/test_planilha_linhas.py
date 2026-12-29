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


def test_valor_no_meio_da_frase_tambem_nunca_sai():
    frase = ["Valor Estimado: R$ 24.039,0000 aceito"]
    texto, r = PL.condensar([[frase, frase, ["Valor: R$ 0,00"], ["Valor: R$ 0,00"]] + [["texto corrido"], ["mais texto"]] * 50])
    assert texto.count("24.039,0000") == 2 and r["repetidas"] == 99


def test_letra_espacada_vira_palavra_e_numero_mas_so_na_pagina_espacada():
    def letras(cel, x, y):
        return [(x + 6 * k, y, x + 6 * k + 5, y + 10, c) for k, c in enumerate(cel)]
    folha = [w for y in range(5) for w in letras("INSS", 0, 20 * y) + letras("2.594,11", 60, 20 * y)]
    assert PL.linhas(folha) == [["INSS", "2.594,11"]] * 5
    comum = [(6 * k, 0, 6 * k + 5, 10, c) for k, c in enumerate("123")] + _palavras([["Balde azul grande", "Total geral"]] * 9)[8:]
    assert ["1 2 3"] in PL.linhas(comum)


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


def test_percentual_e_memoria_de_calculo_nao_sao_apontados():
    extra = [["99", "Ferramentas", "%", "1,00", "R$ 159,99", "R$ 4,80"], ["Cortina", "19,00", "x", "14,00", "x", "0,60"]]
    r = PL.contas([[*ITENS, *extra]])
    assert (r["linhas"], r["destoam"]) == (19, [])


def test_folha_de_pagamento_nao_vira_quantidade_vezes_preco():
    rubrica = [["070", "GRATIFICACAO", "20,00", "896,64", "17.932,80"]] * 30 + [["071", "SALARIO", "1,00", "950,10", "950,10"]] * 30
    assert PL.contas([[*rubrica, ["072", "GRATIFICACAO", "20,00", "896,64", "223,56"]]])["linhas"] == 0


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
    (tmp_path / "x.pdf").write_bytes(b"x")
    ex = {"chars": 200_000, "texto_sha": "t1"}
    assert T.gravar_planilha(tmp_path / "x.pdf", ex | {"chars": 10}, e4) is None
    assert T.gravar_planilha(tmp_path / "x.pdf", ex, e4).name == "sei_1.abc.tab.json"
    tr = {"parametros": {"lateral": str(e4)}, "saida_sha": "t1"}
    e4.write_text("{}")
    assert T.planilha_de(tr, 200_000).startswith(PL.MARCA) and T.planilha_de(tr, 10) is None
    assert T.planilha_de(tr | {"saida_sha": "outro"}, 200_000) is None


def test_o_que_nao_e_planilha_fica_marcado_e_nao_volta_a_lista(tmp_path, monkeypatch):
    from compliance_agent.sei import planilha_linhas
    from tools import remontar_planilhas as RP
    e4 = tmp_path / "sei_1.abc.e4.json"
    e4.write_text("{}")
    con = type("C", (), {"execute": lambda *a: [("P", "sei:1", "s", "t1", str(e4), "Planilha de custos", 200_000)]})()
    monkeypatch.setattr(T, "lateral_local", lambda g: e4)
    monkeypatch.setattr(T, "_eh_pdf", lambda p: True)
    ex = {"chars": 200_000, "texto_sha": "t1"}
    monkeypatch.setattr(PL, "remontar", lambda p: int("x"))            # o remontador quebrou: não é resposta, volta
    (tmp_path / "x.pdf").write_bytes(b"x")
    assert T.gravar_planilha(tmp_path / "x.pdf", ex, e4) is None and len(RP.alvos(con)) == 1
    monkeypatch.setattr(PL, "remontar", lambda p: None)
    assert T.gravar_planilha(tmp_path / "x.pdf", ex, e4) is None and RP.alvos(con) == []
    assert T.planilha_de({"parametros": {"lateral": str(e4)}, "saida_sha": "t1"}, 200_000) is None
    monkeypatch.setattr(planilha_linhas, "VERSAO", "outra")               # regra nova relê
    assert len(RP.alvos(con)) == 1


def test_pericia_parada_no_meio_nao_paga_de_novo_pela_planilha_remontada(monkeypatch):
    from types import SimpleNamespace as NS
    feitas = {"remontada": ["r1", "r2"], "crua": ["c1", "c2"], "inteira": ["i1", "i2", "i3"]}

    def preparar(processo, fatos, inteiro=False, crua=False):
        return NS(nome=(n := "inteira" if inteiro else "crua" if crua else "remontada"), fatias=[NS(chave=c) for c in feitas[n]])
    monkeypatch.setattr(P, "preparar", preparar)
    monkeypatch.setenv(P.ENV_PLANILHA_INICIO, "1")
    monkeypatch.setenv(P.ENV_PLANILHA_REMONTADA, "1")

    def escolha(*salvas):
        con = NS(execute=lambda *a: NS(fetchall=lambda: [(c,) for c in salvas]))
        return P.preparar_sem_repagar(con, "p", []).nome
    assert escolha() == "remontada" and escolha("x") == "remontada"      # nada pago deste texto: vai a nova
    assert escolha("c1") == "crua" and escolha("i1", "i2", "i3") == "inteira" and escolha("r1", "c1") == "remontada"


def test_leitura_de_fatos_recebe_a_remontada_inteira_e_ancora_no_original(monkeypatch):
    tab = PL.montar([ITENS])["texto"]
    cru = "\n".join(f"Balde azul {i} entregue conforme a proposta apresentada pela empresa vencedora" for i in range(2000))
    d = {"doc_id": "d1", "titulo": "Planilha de preços", "texto": cru, "sha": "s", "planilha": tab}
    assert E8.trocar_planilhas([d], set()) == [d]                                    # interruptor desligado
    monkeypatch.setenv(E8.ENV_PLANILHA_REMONTADA, "1")
    (n,) = E8.trocar_planilhas([d], set())
    assert n["texto"] == tab and n["sha"] == "s:remontada" and E8._sha_do_original(n["sha"]) == "s"
    assert E8._sha_do_original("s:remontada:inicio") == "s"
    assert E8.trocar_planilhas([d], {"s"}) == [d]                                    # já lido inteiro não é relido
    linha = "7\tBalde azul 7\tUND\t8\tR$ 25,00\tR$ 200,00"
    f = E8.ancorar({"doc_id": "d1", "tipo": "valor", "valor": "200,00", "citacao": linha}, {"d1": {**n, "texto": n["citavel"], "sha": "s"}}, {})
    assert f["estado"] == E8.VERIFICADO and E8.texto_citavel(d)[f["inicio"]:f["fim"]] == linha


def test_dossie_acha_a_planilha_pelo_texto_que_foi_lido(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "raiz_texto", lambda: tmp_path)
    p = T.caminho_lateral("080001/000001/2026", "sei:1", "ab" * 32, "e4")
    bruto = "[Planilha]\nBalde azul\n"
    T.gravar_lateral(p, {"paginas": [{"texto": bruto}]})
    T.gravar_lateral(T._lateral_da_planilha(p), {"texto": "TAB", "texto_sha": T.sha256_texto(bruto)})
    sha = E8._sha(E8.normalizar_texto(bruto, "Planilha")[0])
    assert T.planilha_do_documento("080001/000001/2026", "sei:1", "Planilha", sha) == "TAB"
    assert T.planilha_do_documento("080001/000001/2026", "sei:1", "Planilha", "outro") is None


def test_planilha_de_excel_usa_a_linha_do_extrator(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "_eh_pdf", lambda p: False)
    texto = "\n".join(" | ".join(ls) for ls in ITENS)
    p = T.gravar_planilha(tmp_path / "x.html", {"chars": 200_000, "texto_sha": "t", "paginas": [{"texto": texto}]}, tmp_path / "a.e4.json")
    lat = T.ler_lateral(p)[0]
    assert lat["contas"] == {"linhas": 19, "fecham": 19, "destoam": []} and "Balde azul 7\tUND\t8" in lat["texto"]
    assert T.gravar_planilha(tmp_path / "x.html", {"chars": 200_000, "texto_sha": "t"}, tmp_path / "b.e4.json") is None


def test_leitura_de_fatos_parada_no_meio_segue_na_crua(monkeypatch):
    from types import SimpleNamespace as NS

    def preparar(processo, lidos, tabs, crua=False):
        ch, sha = (["c1", "c2", "c3", "c4"], "s") if crua else (["r1", "r2"], "s:remontada")
        return NS(crua=crua, telas=[], fatias=[NS(chave=c, shas=[(sha, "d1")]) for c in ch])
    monkeypatch.setattr(E8, "preparar", preparar)
    salvas = set()
    monkeypatch.setattr(E8, "fatia_gravada", lambda con, chave: chave in salvas)
    monkeypatch.setenv(E8.ENV_PLANILHA_REMONTADA, "1")
    assert E8.preparar_sem_repagar(None, "p", set(), set()).crua is False
    salvas |= {"c1", "c2"}                                                           # faltam 2 e 2: a remontada, que é menor
    assert E8.preparar_sem_repagar(None, "p", set(), set()).crua is False
    salvas.add("c3")
    assert E8.preparar_sem_repagar(None, "p", set(), set()).crua is True


def test_planilha_dentro_de_pacote_sai_remontada_com_excel_e_pdf(tmp_path, monkeypatch):
    """26/12/2026: planilha em ZIP saía sem remontar e sem marca (115 em 2 dias), calada."""
    import pymupdf
    from compliance_agent.sei import pacote as PC
    derivado, doc = tmp_path / "derivado.pdf", pymupdf.open()
    doc.new_page()                                          # página do Excel: vale o texto do E4
    pg = doc.new_page()
    for i, ls in enumerate(ITENS[:30]):
        for j, c in enumerate(ls):
            pg.insert_text((30 + 90 * j, 40 + 20 * i), c, fontsize=8)
    doc.save(derivado)
    doc.close()
    monkeypatch.setattr(PC, "documento", lambda p: derivado)
    excel = "=== PLANILHA.xlsx ===\n" + "\n".join(" | ".join(ls) for ls in ITENS)
    ex = {"chars": 200_000, "texto_sha": "t", "pacote": "pacote-4", "paginas": [{"texto": excel}, {"texto": "coluna\nsolta"}]}
    p = T.gravar_planilha(tmp_path / "x.zip", ex, tmp_path / "a.e4.json")
    tab = T.ler_lateral(p)[0]
    assert "=== PLANILHA.xlsx ===" in tab["texto"] and tab["contas"]["linhas"] == 2 * 19 == tab["contas"]["fecham"]
    # página a mais ou a menos: não é resposta, e o documento continua na lista das que faltam
    e4 = tmp_path / "b.e4.json"
    assert T.gravar_planilha(tmp_path / "x.zip", ex | {"paginas": ex["paginas"][:1]}, e4) is None
    assert not T._lateral_da_planilha(e4).exists() and not T.marca_nao_e_planilha(e4).exists()


def test_planilha_abre_a_mesma_revisao_que_o_texto_e_folha_danificada_nao_derruba(tmp_path, monkeypatch):
    """29/12/2026: o texto saía da revisão boa do PDF e a planilha reabria o arquivo cru, com folha danificada: trabalho perdido."""
    from pymupdf.mupdf import FzErrorFormat
    from compliance_agent.aplicacao.estagios import texto as T
    from compliance_agent.sei import pacote as PC
    from compliance_agent.sei import planilha_linhas as PL
    cru, boa = tmp_path / "x.pdf", tmp_path / "boa.pdf"
    cru.write_bytes(b"%PDF-1.7")
    monkeypatch.setattr(PC, "documento", lambda p: boa)
    abertos = []

    def remontar(p, *a):
        abertos.append(p)
        raise FzErrorFormat("cycle in page tree")
    monkeypatch.setattr(PL, "remontar", remontar)
    ex = {"chars": 200_000, "texto_sha": "t", "paginas": [{"texto": "a"}]}
    assert T.gravar_planilha(cru, ex, tmp_path / "a.e4.json") is None and abertos == [boa]
