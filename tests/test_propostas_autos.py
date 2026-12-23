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


COPIA = ("Declaramos que os preços ofertados contemplão todos os custos diretos e indiretos da execução do objeto licitado; "
         "Nossa equipe tecnica possue mais de vinte anos de esperiencia na gestão de unidades hospitalares do estado; "
         "O prazo de mobilisação das equipes será de quinze dias corridos contados da assinatura do instrumento contratual; ")


def test_positivo_mesmos_paragrafos_com_os_mesmos_erros():
    a, b = proposta("ALFA SERVICOS", 1, "1000001", texto=COPIA), proposta("BETA GESTAO", 2, "1000002", texto=COPIA)
    f, = [i for i in A.comparar([a, b])["indicios"] if i["tipo"] == "frases_identicas"]
    assert f["n_trechos"] == 3 and any("contemplao" in x for x in f["trechos"])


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
