# -*- coding: utf-8 -*-
"""dupla_proporcional_em_varios_processos. Formato do mapa do SIGA e da planilha de custos da Fundação Saúde (SEI-080007/015787/2023); empresas e preços inventados."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from compliance_agent.padroes import dupla_proporcional_em_varios_processos as P

EMP = {"A": ("ALFA SERVICOS DE APOIO LTDA", "36.366.620/0001-96"), "B": ("BETA GESTAO E SAUDE LTDA", "61.591.459/0001-00"), "C": ("GAMA CONSULTORIA E APOIO LTDA", "11.222.333/0001-81")}
CARGOS = ["ENFERMEIRO", "FISIOTERAPEUTA", "NUTRICIONISTA", "PSICOLOGO", "FARMACEUTICO", "MAQUEIRO", "RECEPCIONISTA", "ASSISTENTE SOCIAL"]
BASE1 = [7779.12, 9944.99, 11361.48, 14679.46, 9052.33, 12614.59, 4989.41, 6931.17]
BASE2 = [5313.51, 5020.76, 5967.71, 6638.42, 7336.15, 10464.06, 12166.53, 3877.19]
TERCEIRA = [1.0731, .9812, 1.0455, 1.1217, .9533, 1.0342, 1.0888, 1.0109]


def br(v, casas=2):
    return f"{v:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def precos(base, f):
    """Alfa; Beta = Alfa × f; Gama sem relação com as duas."""
    return [(a, round(a * f, 2), round(a * t, 2)) for a, t in zip(base, TERCEIRA)]


def planilha(linhas, quais="ABC"):
    corpo = "\n".join(f"{c} DIARISTA {q} " + " ".join(f"{br(u)} R$ {br(u * q)} R$" for u in us) for q, (c, us) in enumerate(zip(CARGOS, linhas), 2))
    return corpo + "\n" + "\n".join(f"{EMP[e][0]} - CNPJ: {EMP[e][1]}" for e in quais)


def siga(linhas, quais="ABC", nomes=None):
    tot = [sum(q * us[i] for q, us in enumerate(linhas, 2)) for i in range(3)]
    return "FORNECEDOR\xa0\n\xa0UF\xa0\n\xa0PREÇO UNITÁRIO\xa0\n\xa0MARCA\xa0\n" + "".join(
        f"\xa0{(nomes or {}).get(e, EMP[e][0])}\xa0\n\xa0RJ\xa0\n\xa0{tot['ABC'.index(e)]:.4f}".replace(".", ",") + "\xa0 \xa0Não se aplica\xa0\n" for e in quais) + "\xa0MINIMO \xa0\n\xa01,0000\n"


@pytest.fixture
def roda(monkeypatch):
    monkeypatch.setattr(P.C, "ler", lambda _p, _m, d, *_a: d["texto_"])
    monkeypatch.setattr(P.C, "docs", lambda man: man["docs"])

    def f(**procs):
        brutos = []
        for tag, docs in procs.items():
            sel = [{"titulo": t, "texto_": x} for t, x in docs]
            brutos += P._do_processo(SimpleNamespace(name=tag.strip("p")), {"docs": sel}, sel)[0]
        return P.consolidar(brutos)
    return f


def proc(base, f, n, **k):
    linhas = precos(base, f)
    return [(f"Planilha de Custos (10000{n})", planilha(linhas)), (f"Mapa de Preços SIGA (20000{n})", siga(linhas, **k))]


P1, P2, P3 = "p080007_015787_2023", "p080007_022707_2023", "p080002_009949_2025"


def test_positivo_mesmo_fator_em_dois_certames(roda):
    r = roda(**{P1: proc(BASE1, 1.1913, 1), P2: proc(BASE2, 1.1913, 2)})
    assert [(a["processo"], a["grau"], a["certames"]) for a in r] == [("SEI-080007/015787/2023", "forte", 2), ("SEI-080007/022707/2023", "forte", 2)]
    assert "ALFA SERVICOS DE APOIO" in r[0]["prova"] and "BETA GESTAO E SAUDE" in r[0]["prova"] and "GAMA" not in r[0]["prova"]
    assert "100001" in r[0]["prova"] and "100002" in r[0]["prova"] and r[0]["fato"] == r[1]["fato"]


def test_fator_diferente_em_dois_e_medio_em_tres_e_forte(roda):
    dois = roda(**{P1: proc(BASE1, 1.1913, 1), P2: proc(BASE2, 1.083, 2)})
    assert {a["grau"] for a in dois} == {"medio"}
    base3 = [round(x * t, 2) for x, t in zip(BASE2, reversed(TERCEIRA))]
    assert {a["grau"] for a in roda(**{P1: proc(BASE1, 1.1913, 1), P2: proc(BASE2, 1.083, 2), P3: proc(base3, 1.0156, 3)})} == {"forte"}


def test_total_do_siga_sozinho_vale_quando_repete_o_fator_de_outro_certame(roda):
    r = roda(**{P1: proc(BASE1, 1.0309, 1), P2: proc(BASE2, 1.0309, 2)[1:]})
    assert len(r) == 2 and {a["certames"] for a in r} == {2}
    assert roda(**{P1: proc(BASE1, 1.0309, 1), P2: proc(BASE2, 1.0452, 2)[1:]}) == []                # só o total, com outro fator, não prova proporção


def test_planilha_de_outro_processo_reaproveitada_nao_e_novo_certame(roda):
    """SEI-080002/009949/2025 repete as cotações de SEI-080007/015879/2023: um certame só."""
    assert roda(**{P1: proc(BASE1, 1.1913, 1), P3: proc(BASE1, 1.1913, 3)}) == []
    r = roda(**{P1: proc(BASE1, 1.1913, 1), P3: proc(BASE1, 1.1913, 3), P2: proc(BASE2, 1.1913, 2)})
    assert len(r) == 3 and {a["certames"] for a in r} == {2}


def test_negativo_empresas_diferentes_e_precos_independentes(roda):
    troca = {"B": "DELTA OUTRA EMPRESA LTDA"}
    linhas = precos(BASE2, 1.1913)
    outro = [("Planilha de Custos (100002)", planilha(linhas).replace(EMP["B"][0], troca["B"]).replace(EMP["B"][1], "28.470.707/0001-80")), ("Mapa (200002)", siga(linhas, nomes=troca))]
    assert roda(**{P1: proc(BASE1, 1.1913, 1), P2: outro}) == []
    solto = [(a, c, b) for a, b, c in precos(BASE1, 1.1)]
    assert roda(**{P1: [("Planilha (1000001)", planilha([(a, b, c) for (a, b, c) in zip(BASE1, BASE2, reversed(BASE1))])), ("Mapa (1000002)", siga(solto))], P2: proc(BASE2, 1.1, 2)}) == []


def test_negativo_preco_de_contrato_de_outro_orgao_e_correcao_por_indice(roda):
    ref = {"B": "CONTRATO Nº 023/2025 FES/RJ UASG 294200"}
    assert roda(**{P1: proc(BASE1, 1.1913, 1, nomes=ref), P2: proc(BASE2, 1.1913, 2, nomes=ref)}) == []
    ipca = [[(t, x + "\nVALOR ATUALIZADO IPCA") for t, x in proc(b, 1.1913, i)] for i, b in ((1, BASE1), (2, BASE2))]
    assert roda(**{P1: ipca[0], P2: ipca[1]}) == []


def test_nome_escrito_de_dois_jeitos_e_a_mesma_empresa_pelo_cnpj(roda):
    nome = {"A": "ALFA ASSESSORIA EMPRESARIAL LTDA"}
    linhas = precos(BASE2, 1.1913)
    dois = [("Planilha (100002)", planilha(linhas).replace(EMP["A"][0], nome["A"])), ("Mapa (200002)", siga(linhas, nomes=nome))]
    assert len(roda(**{P1: proc(BASE1, 1.1913, 1), P2: dois})) == 2


def test_cnpj_do_fornecedor_seguinte_no_siga_nao_vira_o_da_empresa():
    """SEI-080007/020030/2023: a linha de baixo do mapa traz «INSTITUTO AVELAR - CNPJ: …» e a Conserv Iguaçu recebia o CNPJ dele."""
    texto = P._nz("ALFA SERVICOS DE APOIO LTDA RJ 3488825,2200 Não se aplica INSTITUTO GAMA - CNPJ: 11.222.333/0001-81 --- 3498339,0600")
    assert P._raiz("ALFA SERVICOS DE APOIO LTDA", texto) == ""
    assert P._raiz("ALFA SERVICOS DE APOIO LTDA", texto + " ALFA SERVICOS DE APOIO LTDA CNPJ 36 366 620 0001 96") == "36366620"
    assert P._raiz("INSTITUTO GAMA CNPJ 11 222 333 0001 81", texto) == "11222333"


def test_razao_social_antiga_no_siga_e_nova_na_planilha():
    """SEI-080007/000563/2023: «BRAVO ASSESSORIA E SERVICOS EMPRESARIAIS» no SIGA, «BRAVO ENGENHARIA» na planilha."""
    texto = P._nz("TOTAL BRAVO ENGENHARIA E SERVIÇOS LTDA - CNPJ: 36.366.620/0001-96 ENGE SERVICE - CNPJ: 61.591.459/0001-00")
    assert P._raiz("BRAVO ASSESSORIA E SERVICOS EMPRESARIAIS EIRELI", texto) == "36366620"
    assert P._raiz("ENGE SERVICE ENGENHARIA E SERVICOS LTDA ME", texto) == "61591459"
    assert P._raiz("INSTITUTO OUTRO NOME", P._nz("INSTITUTO GAMA - CNPJ: 11.222.333/0001-81")) == ""          # palavra comum não identifica
    assert P._raiz("BRAVO SAUDE LTDA", texto + " BRAVO SAUDE E VIDA CNPJ 11 222 333 0001 81 BRAVO SAUDE SUL CNPJ 28 470 707 0001 80") == ""


def mapa(a, b, c=5_123_456.78, periodo="30/09/2021 até 19/10/2021", familia="SERVICOS DE COZINHA", nomes=None, fora=""):
    """Só o mapa do SIGA, sem planilha (SEI-270042/001221/2021): a proposta traz o total de cada lote."""
    n = {e: (nomes or {}).get(e, EMP[e][0]) for e in "ABC"}
    return [("Mapa de Preço - SIGA (23801353)", f"PERÍODO DE: \n {periodo} \n FAMÍLIA : {familia} \n ITEM : x\nFORNECEDOR \nUF \nPREÇO UNITÁRIO \nMARCA \n" + "".join(
        f"{n[e]}{fora}\nRJ \n{v:.4f}".replace(".", ",") + " Não se aplica \n" for e, v in zip("ABC", (a, b, c))) + "MINIMO \n1,0000 \n")]


L1, L2, L3, P4 = (11_169_957.72, 13_962_447.14), (7_033_598.56, 8_791_998.20), (6_218_845.47, 7_773_556.84), "p270042_001223_2021"


def test_positivo_so_com_o_mapa_do_siga_a_mesma_razao_no_centavo(roda):
    """SEI-270042/001221/2021 e outros oito: Miami = Magma × 1,25 em cada lote, com preços diferentes."""
    r = roda(**{P1: mapa(*L1, fora=" ( Desconsiderado )"), P2: mapa(*L2), P4: mapa(*L3)})
    assert {a["grau"] for a in r} == {"forte"} and len(r) == 3 and r[0]["fator"] == 1.25
    quatro = roda(**{P1: mapa(*L1), P2: mapa(*L2), P4: mapa(*L3), P3: mapa(3_811_483.83, 5_328_585.87)})       # o lote 8 foge da razão: 1,398
    assert len(quatro) == 3 and "nos 3 de 4 totais em que as duas aparecem" in quatro[0]["prova"]
    assert "× 1,25000" in r[0]["prova"] and "desconsiderou" in r[0]["prova"] and "GAMA" not in r[0]["prova"]
    assert {a["grau"] for a in roda(**{P1: mapa(*L1), P2: mapa(*L2)})} == {"medio"}


def test_lotes_da_mesma_pesquisa_em_processos_diferentes_contam_como_uma_pesquisa(roda):
    juntos = roda(**{"p270042_001221_2021": mapa(*L1), "p270042_001222_2021": mapa(*L2), P4: mapa(*L3)})
    assert {(a["certames"], a["grau"]) for a in juntos} == {(1, "forte")} and "uma pesquisa dividida em 3 processos" in juntos[0]["prova"]
    longe = roda(**{"p270042_001221_2021": mapa(*L1), "p270042_001222_2021": mapa(*L2, periodo="02/03/2023 até 30/03/2023")})
    assert {a["certames"] for a in longe} == {2}


def test_negativo_so_com_o_mapa(roda):
    assert roda(**{P1: mapa(*L1), P2: mapa(L2[0], L2[1] + 60)}) == []                                   # 7 em 1 milhão: Bravo × Hawk, 270042/001237 e 001238/2021
    assert roda(**{P1: mapa(1_990_500.0, 1_537_605.96), P2: mapa(10_156_500.0, 7_845_548.88)}) == []       # preço da hora × quantidade (080002/006245/2024)
    assert roda(**{P1: mapa(*L1), P2: mapa(*L1)}) == []                                                 # o mesmo preço nos dois
    assert roda(**{P1: mapa(150.0, 165.0), P2: mapa(230.0, 253.0)}) == []                                 # preço baixo: o centavo não distingue
    remedio = "MEDICAMENTOS - ANTINEOPLASICOS"                                                          # preço regulado (CMED): 270006/009949/2024
    assert roda(**{P1: mapa(16_976.82, 15_775.35, familia=remedio), P2: mapa(47_779.66, 44_398.26, familia=remedio)}) == []
    for ref in ("PREÇO ESTIMADO NO ETP", "ACORDO DE ORDEM DE COMPRA 02/2022 CBMCE"):
        assert roda(**{P1: mapa(*L1, nomes={"B": ref}), P2: mapa(*L2, nomes={"B": ref})}) == []


def test_dois_totais_so_valem_com_percentual_redondo(roda):
    """Duas cotações corrigidas pelo mesmo câmbio guardam a razão sem que uma saia da outra: com 2 totais, só o percentual redondo diz algo.
    SEI-270042/001941/2022 e SEI-270006/001060/2024: € 526.000,00 e € 562.820,00 (× 1,07) a 5,3596 e a 5,4902."""
    cambio = lambda a, b, t: (round(a * t, 2), round(b * t, 2))          # noqa: E731
    r = roda(**{P1: mapa(*cambio(526_000, 562_820, 5.3596)), P4: mapa(*cambio(526_000, 562_820, 5.4902))})
    assert {a["grau"] for a in r} == {"medio"} and "câmbio" in r[0]["porque"]
    assert roda(**{P1: mapa(*cambio(526_000, 573_460, 5.3596)), P4: mapa(*cambio(526_000, 573_460, 5.4902))}) == []
    tres = roda(**{P: mapa(*cambio(a, a * 1.0902357, 1)) for P, a in zip((P1, P2, P4), (5_123_457.11, 7_934_561.37, 9_456_123.93))})
    assert {a["grau"] for a in tres} == {"medio"}
