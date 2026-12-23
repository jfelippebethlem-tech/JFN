# -*- coding: utf-8 -*-
"""Conluio nas propostas dos autos (dono, 23/12/2026): casos de controle. POSITIVOS = fraudes fabricadas a partir de uma
proposta; NEGATIVOS = situações lícitas que parecem fraude. Régua real: 080002/031709/2025."""
import random

import pytest

from compliance_agent.sei import propostas_autos as A

CARGOS = ["ENFERMEIRO", "TECNICO DE ENFERMAGEM", "FISIOTERAPEUTA", "NUTRICIONISTA", "PSICOLOGO", "FARMACEUTICO",
          "ASSISTENTE SOCIAL", "FONOAUDIOLOGO", "MAQUEIRO", "RECEPCIONISTA", "COPEIRO", "AUXILIAR DE FARMACIA"]
ESCALAS = ["DIARISTA", "PL 12X36H SD", "PL 12X36H SN", "PL 24H"]


def br(v: float) -> str:
    return f"{v:,.2f}".replace(",", "x").replace(".", ",").replace("x", ".")


def proposta(empresa: str, semente: int, id_: str, *, fator=None, margem=(0.05, 0.10), texto="", convencao=True) -> dict:
    """Uma proposta como sai do SEI: por posto, uma página de abertura e uma de fechamento, com rodapé. `fator(i)` =
    multiplicador do total do posto i (planilha derivada); sem ele, custos próprios sorteados pela `semente`."""
    base, r = random.Random(7), random.Random(semente)
    paginas, n = [], 0

    def pagina(corpo):
        nonlocal n
        n += 1
        paginas.append(f"{corpo}\nProposta - {empresa} ({id_})         SEI SEI-080002/031709/2025 / pg. {n}")
    if texto:
        pagina(texto)
    for i, (c, e) in enumerate((c, e) for c in CARGOS for e in ESCALAS):
        sal = round(base.uniform(1800, 5200), 2) if convencao else round(r.uniform(1800, 5200), 2)
        fonte = base if fator else r
        enc, unif = sal * fonte.uniform(.55, .80), fonte.uniform(20, 180)
        k = fator(i) if fator else 1.0
        sub = (sal + enc + unif) * k
        m6 = sub * ((1 + margem[0]) * (1 + margem[1]) - 1)
        pagina(f"{c}\nSalário Normativo da Categoria Profissional\n{br(sal)}\nPosto de Trabalho\n{e}\nEncargos\n{br(enc * k)}")
        pagina(f"Uniformes\n{br(unif * k)}\nMódulo 6 – Custos Indiretos, Tributos e Lucro\n{br(m6)}\n{br(sub + m6)}\n"
               "Valor Total por Empregado")
    return {"id": id_, "titulo": f"Proposta - {empresa}", "paginas": dict(enumerate(paginas, 1))}


def tipos(*pecas, **k):
    return {i["tipo"] for i in A.comparar(list(pecas), **k)["indicios"]}


BASE = dict(empresa="ALFA SERVICOS", semente=1, id_="1000001", fator=lambda i: 1.0)


def test_leitura_dos_postos():
    ps = A.postos(proposta(**BASE)["paginas"])
    assert len(ps) == 48 and ps[1]["descricao"] == "ENFERMEIRO PL 12X36H SD" and ps[1]["valor_unitario"] > ps[1]["salario"]


# ── POSITIVOS: têm de acusar ──────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("pct", [-10, -5, -2, 3, 5, 12.5])
def test_positivo_percentual_fixo_em_toda_a_lista(pct):
    r = A.comparar([proposta(**BASE), proposta("BETA GESTAO", 2, "1000002", fator=lambda i: 1 + pct / 100)])
    mu, = [i for i in r["indicios"] if i["tipo"] == "markup_uniforme"]
    assert mu["n_itens"] == 48 and mu["pct"] == pytest.approx(pct, abs=0.05)


def test_positivo_percentual_quase_fixo_para_disfarcar():
    """Reduz 5% com um ruído de até 1 ponto em cada posto."""
    ruido = random.Random(3)
    assert "markup_uniforme" in tipos(proposta(**BASE), proposta("BETA GESTAO", 2, "1000002",
                                                                 fator=lambda i: .95 + ruido.uniform(-.01, .01)))


def test_positivo_copia_com_parte_dos_postos_alterada():
    """Metade dos postos copiada e metade refeita: não há razão única, mas os centavos repetidos entregam."""
    ruido = random.Random(4)
    t = tipos(proposta(**BASE), proposta("BETA GESTAO", 2, "1000002", fator=lambda i: 1.0 if i % 2 else ruido.uniform(.8, 1.2)))
    assert "valores_em_comum" in t and "markup_uniforme" not in t


def test_positivo_mesma_planilha_com_outro_nome():
    assert {"precos_identicos", "valores_em_comum"} <= tipos(proposta(**BASE), proposta("BETA GESTAO", 2, "1000002",
                                                                                     fator=lambda i: 1.0))


COPIA = ("Os preços ofertados contemplão todos os custos diretos e indiretos necessarios à perfeita execução dos serviços de apoio; "
         "Nossa equipe tecnica possue mais de vinte anos de esperiencia na gestão de unidades hospitalares do estado; "
         "O prazo de mobilisação das equipes será de quinze dias corridos contados da assinatura do instrumento contratual; ")


def test_mesmos_paragrafos_e_erros_so_contam_junto_do_preco():
    """No acervo, erro de grafia igual veio da convenção coletiva («FEVERERIO», 350010/001444/2024) e da bula do
    fabricante («inividual», 260006/032196/2026). Sozinho não acusa; com o preço igual, reforça."""
    a = proposta("ALFA SERVICOS", 1, "1000001", texto=COPIA)
    assert "frases_identicas" not in tipos(a, proposta("BETA GESTAO", 2, "1000002", texto=COPIA))
    r = A.comparar([a, proposta("BETA GESTAO", 1, "1000002", texto=COPIA)])["indicios"]
    f, = [x for x in r if x["tipo"] == "frases_identicas"]
    assert f["n_trechos"] == 3 and any("contemplao" in x for x in f["trechos"]) and len(r) > 1


def test_positivo_dupla_no_meio_de_concorrentes_honestos():
    ps = [proposta(**BASE), proposta("BETA GESTAO", 2, "1000002", fator=lambda i: .95)]
    ps += [proposta(n, s, f"100001{s}") for n, s in (("GAMA SAUDE", 5), ("DELTA APOIO", 6), ("OMEGA MED", 8))]
    ind = A.comparar(ps)["indicios"]
    assert ind and {(i["doc_a"], i["doc_b"]) for i in ind} == {("1000001", "1000002")}


# ── NEGATIVOS: não podem acusar ───────────────────────────────────────────────────────────────────────────────
def test_negativo_concorrentes_reais_com_o_mesmo_piso_da_convencao():
    """Salário de convenção coletiva é o mesmo para todos: 48 valores iguais, custos e margens próprios."""
    ps = [proposta(n, s, f"100000{s}") for n, s in (("ALFA SERVICOS", 1), ("BETA GESTAO", 2), ("GAMA SAUDE", 3))]
    assert tipos(*ps) == set() and tipos(*ps[:2]) == set()


def test_negativo_versoes_da_mesma_empresa_nao_sao_concorrentes():
    a, b = proposta(**BASE), proposta("ALFA SERVICOS - RETIFICADA", 1, "1000009", fator=lambda i: 1.0)
    r = A.comparar([a, b, proposta("BETA GESTAO", 2, "1000002")])
    assert r["indicios"] == [] and len(r["empresas"]) == 2 and len(r["versoes"]["ALFA SERVICOS"]) == 2


def test_negativo_filial_e_matriz_contam_como_uma():
    a, b = proposta(**BASE) | {"cnpj": "11222333000181"}, proposta("OUTRO NOME", 1, "1000009", fator=lambda i: .95)
    assert A.comparar([a, b | {"cnpj": "11222333000262"}])["indicios"] == []


def test_negativo_texto_do_modelo_do_orgao():
    a, b = proposta("ALFA SERVICOS", 1, "1000001", texto=COPIA), proposta("BETA GESTAO", 2, "1000002", texto=COPIA)
    assert tipos(a, b, texto_do_orgao=COPIA) == set()                              # está no edital/TR
    assert tipos(a, b, proposta("GAMA SAUDE", 3, "1000003", texto=COPIA)) == set()   # três empresas: formulário comum


def test_negativo_duas_frases_iguais_nao_bastam():
    curto = "; ".join(COPIA.split("; ")[:2])
    assert tipos(proposta("ALFA SERVICOS", 1, "1000001", texto=curto), proposta("BETA GESTAO", 2, "1000002", texto=curto)) == set()


def test_negativo_poucos_itens_na_mesma_razao():
    """Quatro postos 5% abaixo é coincidência possível; a lista inteira, não."""
    a, b = proposta(**BASE), proposta("BETA GESTAO", 2, "1000002", fator=lambda i: .95)
    corta = lambda p: p | {"paginas": {k: v for k, v in p["paginas"].items() if k <= 8}}      # noqa: E731
    assert tipos(corta(a), corta(b)) == set()


def test_negativo_precos_redondos_nao_contam_como_copia():
    pg = lambda k: {1: "\n".join(f"R$ {br(100 * i * k)}" for i in range(1, 90))}              # noqa: E731
    assert A.valores(pg(1)) == set()


# ── leitura ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_separa_o_pdf_unico_pelo_rodape():
    a, b = proposta(**BASE), proposta("BETA GESTAO", 2, "1000002")
    tudo = [*a["paginas"].values(), *b["paginas"].values(), "capa sem rodapé"]
    ps = A.separar("sei:9", "Pesquisa de Preços", tudo)
    assert [(p["titulo"], p["id"], len(p["paginas"])) for p in ps] == [
        ("Proposta - ALFA SERVICOS", "sei:1000001", 96), ("Proposta - BETA GESTAO", "sei:1000002", 96)]
    um, = A.separar("sei:9", "Proposta X", ["sem rodapé", "nenhum"])
    assert um["id"] == "sei:9" and len(um["paginas"]) == 2


def test_numero_e_titulo():
    assert A.numero("R$ 14,099.43") == A.numero("14.099,43") == 14099.43 and A.numero("12/2026") is None
    assert A.eh_proposta("Proposta - ECO RIO (124364455)") and A.eh_proposta("Cotação empresa X")
    assert not A.eh_proposta("Despacho sobre Proposta") and not A.eh_proposta("Proposta Orçamentária 2026")


# ── o que chega à perícia ─────────────────────────────────────────────────────────────────────────────────────
CNPJ = {"ALFA SERVICOS": "11.222.333/0001-81", "BETA GESTAO": "11.444.777/0001-61", "GAMA SAUDE": "14.625.837/0001-30",
        "DELTA": "28.470.707/0001-80"}


def doc(p, cnpj=None):
    nome = p["titulo"].split(" - ", 1)[1]
    pgs = [f"{t}\n\nCNPJ: {cnpj or CNPJ[nome]}" if n == 1 else t for n, t in p["paginas"].items()]
    return (p["id"], p["titulo"], "\f".join(pgs))


def test_regra_so_fala_quando_ha_o_que_apontar():
    from compliance_agent import pericia_regras as PR
    honesta = proposta("GAMA SAUDE", 3, "1000003")
    assert A.regra([doc(honesta)]) == [] and A.regra([doc(honesta), doc(proposta("DELTA", 4, "1000004"))]) == []
    r, = A.regra([doc(proposta(**BASE)), doc(proposta("BETA GESTAO", 2, "1000002", fator=lambda i: .95)), doc(honesta)])
    assert r.sinal is True and "48 itens com a mesma diferença de -5.00%" in r.resumo and "GAMA" not in r.resumo
    assert {e["doc_id"] for e in r.evidencias} == {"sei:1000001", "sei:1000002"} and "R_PROPOSTAS_GEMEAS" in PR.premissas([r])


def test_regra_que_falha_se_declara(monkeypatch):
    monkeypatch.setattr(A, "do_processo", lambda *d: 1 / 0)
    r, = A.regra([])
    assert r.sinal is None and r.estado == "INDISPONIVEL" and "ZeroDivisionError" in r.resumo


def test_modelo_do_orgao_nos_autos_afasta_o_texto_igual():
    a, b = proposta("ALFA SERVICOS", 1, "1000001", texto=COPIA), proposta("BETA GESTAO", 1, "1000002", texto=COPIA)
    achados = lambda *docs: {i["tipo"] for i in A.do_processo([doc(a), doc(b), *docs])["indicios"]}
    assert "frases_identicas" in achados() and "frases_identicas" not in achados(("sei:1", "Edital 10/2026", COPIA))


def lista(id_, nome, precos):
    return {"id": id_, "titulo": f"Proposta - {nome}", "paginas": {1: "x"}, "_itens": [
        {"descricao": f"{c} {e}", "valor_unitario": v} for (c, e), v in
        zip(((c, e) for c in CARGOS for e in ESCALAS), precos)]}


def test_negativo_um_item_caro_nao_vira_reta_de_precos(monkeypatch):
    """Gerador de R$ 900 mil no meio de miudezas: a regressão dá R² ≈ 1 com preços independentes."""
    r1, r2 = random.Random(11), random.Random(12)
    a = [r1.uniform(5, 90) for _ in range(20)] + [900_000.0]
    b = [r2.uniform(5, 90) for _ in range(20)] + [855_000.0]
    monkeypatch.setattr(A, "valores", lambda pgs: set())
    ps = [lista("1", "ALFA SERVICOS", a), lista("2", "BETA GESTAO", b)]
    its = {p["titulo"]: p["_itens"] for p in ps}
    monkeypatch.setattr(A, "itens", lambda pgs: its[pgs[1]])
    for p in ps:
        p["paginas"] = {1: p["titulo"]}
    assert A.comparar(ps)["indicios"] == []


def test_positivo_reta_com_centavos_arredondados(monkeypatch):
    """5% a menos em tudo, com os itens baratos arredondados para o real: continua sendo a mesma lista."""
    r = random.Random(13)
    a = [r.uniform(6, 12_000) for _ in range(30)]
    b = [round(x * .95) if x < 500 else round(x * .95, 2) for x in a]
    ps = [lista("1", "ALFA SERVICOS", a), lista("2", "BETA GESTAO", b)]
    its = {p["titulo"]: p["_itens"] for p in ps}
    monkeypatch.setattr(A, "itens", lambda pgs: its[pgs[1]])
    for p in ps:
        p["paginas"] = {1: p["titulo"]}
    assert {i["tipo"] for i in A.comparar(ps)["indicios"]} & {"markup_uniforme", "markup_linear"}


# ── falsos positivos vistos na varredura do acervo real (23/12/2026) ──────────────────────────────────────────
@pytest.mark.parametrize("titulo", [
    "Pesquisa DE PREÇOS APROVADA - SIGA (96913892)", "Pesquisa de Preços Contrato da Secr. de Est (147225838)",
    "Checklist Pesquisa de Preços (136191200)", "Anexo V - Declaração Independente de Proposta (41885022)",
    "Anexo RESPOSTA DE DILIGÊNCIA - CORREÇÃO DE PROPOSTA - M (110372413)", "Anexo JULGAMENTO DAS PROPOSTAS INICIADO",
    "Relatório analitico de pesquisa de preços", "Pesquisa de Preços Atas SRP (107014052)"])
def test_negativo_peca_do_orgao_nao_e_proposta(titulo):
    assert not A.eh_proposta(titulo)


def test_negativo_a_mesma_empresa_com_dois_titulos():
    """«Proposta» e «Proposta - Jornada do Empreendedor» eram a mesma empresa (020003/000191/2026)."""
    a, b = proposta(**BASE), proposta("JORNADA DO EMPREENDEDOR", 1, "1000009", fator=lambda i: 1.0)
    assert A.regra([doc(a), doc(b, CNPJ["ALFA SERVICOS"])]) == []


def test_negativo_preco_unico_em_varios_lotes(monkeypatch):
    """12 lotes regionais ao mesmo preço em cada empresa: −12,64% «constante» (030029/010224/2021)."""
    its = {"Proposta - A": [(f"LOTE {c}", 5302.60) for c in CARGOS], "Proposta - B": [(f"LOTE {c}", 4632.34) for c in CARGOS]}
    monkeypatch.setattr(A, "itens", lambda pgs: [{"descricao": d, "valor_unitario": v} for d, v in its[pgs[1]]])
    assert A.comparar([{"titulo": t, "id": t, "paginas": {1: t}, "cnpj": c} for t, c in
                       (("Proposta - A", "11222333000181"), ("Proposta - B", "11444777000161"))])["indicios"] == []


def test_negativo_mapa_do_orgao_que_reune_os_precos():
    """A «Planilha de Preços» do órgão traz os valores das duas propostas (040014/035275/2025)."""
    a, b = proposta("ALFA SERVICOS", 1, "1000001"), proposta("BETA GESTAO", 2, "1000002")
    mapa = {"id": "1000003", "titulo": "Planilha de Preços", "cnpj": "14625837000130",
            "paginas": {1: "\n".join([*a["paginas"].values(), *b["paginas"].values()])}}
    assert A.comparar([a, b, mapa])["indicios"] == []


def test_negativo_certidao_lei_e_email_do_orgao():
    chavao = ("Certifica que nesta data a empresa acima identificada encontra-se em situação regular perante o fundo de garantia; "
              "Prezados, solicitamos o envio da proposta de preços com a maior brevidade possível para instruir os autos do processo; "
              "Nos termos do artigo 642-A da Consolidação das Leis do Trabalho acrescentado pela Lei 12.440 de 7 de julho de 2011; "
              "Consulta ao cadastro nacional de empresas punidas no portal da transparência sem nenhum registro encontrado hoje; ")
    a, b = proposta("ALFA SERVICOS", 1, "1000001", texto=chavao), proposta("BETA GESTAO", 2, "1000002", texto=chavao)
    assert A.regra([doc(a), doc(b)]) == []


def test_trio_que_copia_entre_si_continua_acusado():
    """Três propostas iguais entre si não são «mapa do órgão»: todas se repetem com todas."""
    ps = [proposta(n, 1, i, fator=lambda k, f=f: f) for n, i, f in
          (("ALFA SERVICOS", "1000001", 1), ("BETA GESTAO", "1000002", .97), ("GAMA SAUDE", "1000003", .95))]
    r, = A.regra([doc(p) for p in ps])
    assert r.sinal is True and r.resumo.count(" × ") == 3


def test_proposta_sem_cnpj_fica_de_fora_e_e_contada():
    r = A.do_processo([doc(proposta(**BASE)), ("sei:2", "Proposta (2)", "sem empresa identificada")])
    assert r["indicios"] == [] and r["sem_empresa"] == 1


def test_cnpj_do_orgao_cliente_no_cabecalho_nao_tira_a_proposta_da_conta():
    """020006/000335/2024: 3 propostas saíam da comparação porque o cabeçalho traz também o CNPJ da FIPERJ."""
    nobeless = ("Nobeless Comercio Varejista 2020 LTDA\n33.234.252/0001-34\nwww.x.com.br\n(21) 3094-0150\nRua A, 23\nBonsucesso\n21.032-150\n"
                "Proposta Comercial\nPara\nFUNDACAO INSTITUTO DE PESCA\nEndereço do Cliente\n31.930.852/0001-01\nPraça B\n")
    certlimp = "CERTLIMP\nPag.:\n1\n16.959.875/0001-55\n15:23\nPgto:\n0\n136818\nISENTO\n31.930.852/0001-01\nFantasia : FIPERJ\nCliente :\nFUNDACAO INSTITUTO\n"
    assert A.cnpj_do_fornecedor(nobeless) == "33234252000134" and A.cnpj_do_fornecedor(certlimp) == "16959875000155"
    # duas empresas privadas no cabeçalho, nenhuma marcada como cliente: não se adivinha
    assert A.cnpj_do_fornecedor("EMPRESA A\n33.234.252/0001-34\n1\n2\n3\n4\n5\n6\n7\nEMPRESA B\n16.959.875/0001-55\n") is None


def test_cnpj_do_comprador_nunca_vira_fornecedor():
    """080002/009187/2024 e 080001/000957/2024: a MESMA empresa saiu «gêmea» dela própria, porque numa das peças o único
    CNPJ do cabeçalho era o do órgão."""
    carta = "Rio de Janeiro, 26 de Agosto de 2024\nÀ Fundação Saúde\nCNPJ: 10.834.118/0001-79\nProposta\n" + "linha\n" * 90
    assert A.cnpj_do_fornecedor(carta) is None
    assert A.cnpj_do_fornecedor(carta + "MASTERLAB COMERCIAL LTDA CNPJ. 12.235.794/0001-51\n") == "12235794000151"
    # sem pista no texto, vale a lista oficial de entes públicos
    assert A.cnpj_do_fornecedor("CNPJ 42.498.717/0001-55\nproposta\n", {"42498717"}) is None
    # empresa logo abaixo do destinatário continua sendo a empresa
    assert A.cnpj_do_fornecedor("À Secretaria de Estado\nALFA SERVICOS LTDA\nCNPJ 12.235.794/0001-51\n") == "12235794000151"


def test_comprador_visto_numa_peca_sai_de_todas():
    dele = "À Fundação Saúde\nCNPJ: 10.834.118/0001-79\n"
    docs = [("sei:1", "Proposta A", dele + "x\n" * 9 + "ALFA LTDA\n12.235.794/0001-51\n"), ("sei:2", "Proposta B", dele),
            ("sei:3", "Proposta C", "10.834.118/0001-79\nvalor 10,00\n")]
    assert A.do_processo(docs)["sem_empresa"] == 2


def _publicado(p, id_, titulo):
    return (id_, titulo, "\f".join(p["paginas"].values()))


def test_negativo_precos_que_o_edital_ja_publicara():
    """080002/010092/2024: 160 dos 222 valores iguais entre Plasma e São José estavam no termo de referência."""
    a, b = proposta("ALFA SERVICOS", 1, "sei:1000001"), proposta("BETA GESTAO", 1, "sei:1000002")
    assert A.regra([doc(a), doc(b)])
    assert A.regra([doc(a), doc(b), _publicado(a, "sei:999999", "Termo de Referência 999999")]) == []


def test_positivo_edital_posterior_nao_explica_a_copia():
    """Se o termo de referência é posterior às duas propostas, ele é que pode ter saído delas."""
    a, b = proposta("ALFA SERVICOS", 1, "sei:1000001"), proposta("BETA GESTAO", 1, "sei:1000002")
    assert A.regra([doc(a), doc(b), _publicado(a, "sei:2000000", "Termo de Referência 2000000")])


def test_negativo_proposta_refeita_no_empate_ficto():
    """330018/001076/2021: a CONE refez a proposta depois de a comissão lhe mandar o preço da HYDRA (LC 123)."""
    hydra, cone = proposta("ALFA SERVICOS", 1, "sei:1000001"), proposta("BETA GESTAO", 2, "sei:1000002")
    refeita = proposta("BETA GESTAO", 1, "sei:1000009")
    assert A.regra([doc(hydra), doc(refeita)]) and A.regra([doc(hydra), doc(cone), doc(refeita)]) == []


def test_negativo_dois_pacotes_com_as_mesmas_cotacoes():
    """270120/000873/2021: «Orçamentos recebidos» e «Orçamento corrigido» reúnem as mesmas três empresas."""
    a, b = doc(proposta("ALFA SERVICOS", 1, "1000001")), doc(proposta("BETA GESTAO", 1, "1000002"))
    assert A.regra([a, b])
    a2 = (a[0], a[1], a[2] + "\n\nBETA GESTAO LTDA\nCNPJ: " + CNPJ["BETA GESTAO"])
    b2 = (b[0], b[1], b[2] + "\n\nALFA SERVICOS LTDA\nCNPJ: " + CNPJ["ALFA SERVICOS"])
    assert A.regra([a2, b2]) == []


def test_negativo_desconto_parecido_nao_e_percentual_fixo():
    """100005/008369/2023: diferenças de −5% a −8% são concorrência, não reta de preços."""
    r = random.Random(5)
    assert "markup_uniforme" not in tipos(proposta(**BASE), proposta("BETA GESTAO", 2, "1000002",
                                                                     fator=lambda i: r.uniform(.92, .95)))


def test_negativo_percentual_fixo_em_poucos_itens_da_lista(monkeypatch):
    """330002/005946/2024 (ENEX × GEOLOGUS): 6 itens de mão de obra a −22,13% numa lista de centenas — desconto linear
    sobre a tabela oficial de obras, não planilha derivada."""
    r1, r2 = random.Random(21), random.Random(22)
    unicos = lambda r, nome: [{"descricao": f"{nome} exclusivo {chr(65 + i % 26)}{chr(65 + i // 26)} " * 3,
                               "valor_unitario": round(r.uniform(5, 900), 2)} for i in range(60)]
    a = lista("1000001", "ALFA", [10.0 + 3.37 * i for i in range(8)])["_itens"]
    b = [{**i, "valor_unitario": round(i["valor_unitario"] * .78, 2)} for i in a]
    monkeypatch.setattr(A, "_casados", lambda ia, ib: (a, b))
    pecas = lista("1000001", "ALFA SERVICOS", []), lista("1000002", "BETA GESTAO", [])
    listas = iter((a, b, a + unicos(r1, "alfa"), b + unicos(r2, "beta")))
    monkeypatch.setattr(A, "itens", lambda pg: next(listas))
    assert "markup_uniforme" in tipos(*pecas) and "markup_uniforme" not in tipos(*pecas)
