# -*- coding: utf-8 -*-
"""marcacao_de_quadra_pela_area_cheia — SEI-260005/002605/2026 (doc 128108826) e SEI-260005/001192/2026 (doc 125079155)."""
from compliance_agent.padroes import marcacao_de_quadra_pela_area_cheia as Q

DESCR = ("MARCACAO DE QUADRA DE ESPORTE OU VAGA DE GARAGEM COM TINTA ACRILICA PROPRIA PARA PINTURA DE PISOS,COM UTILIZACAO DE SELADOR E SOLVENTE "
         "PROPRIO E FITA CREPE COMO LIMITADOR DE LINHAS,MEDIDA PELA AREA REAL DE PINTURA")
CHEIA = (f"02.03.09 17.040.0021-A {DESCR} M2 72,32 R$ 952,56 68.889,13 R$ ITEM CÓDIGO 02.03.08 17.013.0030-A M2 1225,98 COMPRIMENTO LARGURA ÁREA "
         "37,80 m 25,20 m 952,56 m² 1225,98 m² 02.03.09 17.040.0021-A M2 952,56 COMPRIMENTO LARGURA ÁREA 37,80 m 25,20 m 952,56 m² 952,56 m² "
         "02.04 02.04.01 11.090.0535-A M2 3,31 ÁREA 3,31 m²")
FRACAO = (f"02.11.03 17.040.0020-A {DESCR} M2 77,49 R$ 372,60 28.872,77 R$ 02.11.04 58.002.0425-B M2 1,00 02.11.03 17.040.0020-A M2 372,60 COMPRIMENTO "
          "LARGURA ALTURA QUANTIDADE PERC.APLIC. ÁREA 63,00 m 21,00 m ―――――――― 1,00 und 20% 264,60 m² 30,00 m 18,00 m ―――――――― 1,00 und 20% 108,00 m² 372,60 m² 02.11.04")


def test_positivo_area_inteira_da_quadra():
    assert Q.medir(CHEIA) == [{"codigo": "17.040.0021", "preco": 72.32, "quantidade": 952.56, "valor": 68889.13, "base": "area_cheia", "percentual": 100.0,
                               "conta": "37,80 m × 25,20 m"}]


def test_percentual_arbitrado_sobre_a_area():
    (m,) = Q.medir(FRACAO)
    assert (m["base"], m["percentual"], m["quantidade"], m["valor"], m["conta"]) == ("percentual", 20.0, 372.60, 28872.77, "63,00 m × 21,00 m × 20% + 30,00 m × 18,00 m × 20%")


def test_percentual_que_a_memoria_nao_escreve_sai_da_conta():
    oculto = CHEIA.replace("R$ 952,56 68.889,13 R$", "R$ 486,58 35.189,47 R$").replace("M2 952,56 COMPRIMENTO LARGURA ÁREA 37,80 m 25,20 m 952,56 m² 952,56 m² 02.04",
                                                                                        "M2 486,58 COMPRIMENTO LARGURA ÁREA 35,15 m 27,69 m 486,58 m² 486,58 m² 02.04")
    (m,) = Q.medir(oculto)                                                                                # SEI-260005/003310/2026, doc 129426518
    assert (m["base"], m["percentual"], m["conta"]) == ("percentual", 50.0, "35,15 m × 27,69 m × 50%")


def test_negativo_linha_medida_item_zerado_e_outro_servico():
    linha = CHEIA.replace("952,56 COMPRIMENTO LARGURA ÁREA 37,80 m 25,20 m 952,56 m² 952,56 m² 02.04", "13,00 COMPRIMENTO LARGURA ÁREA 260,00 m 0,05 m 13,00 m² 13,00 m² 02.04")
    assert "260,00 m" in linha and Q.medir(linha) == []                                                  # comprimento da linha × 5 cm
    assert Q.medir(f"02.09.05 17.040.0020-A {DESCR} M2 77,49 R$ 0,00 - R$ 02.09.06 58.002.0425-B") == []     # nada medido no mês
    assert Q.medir(CHEIA.replace("17.040.0021", "17.040.0024").replace("MARCACAO DE QUADRA", "PINTURA DE PISO")) == []      # piso inteiro é pela área


def test_graus_e_mesma_medida_em_dois_documentos(monkeypatch, tmp_path):
    textos = {"1": CHEIA, "2": CHEIA, "3": FRACAO}
    monkeypatch.setattr(Q.C, "ler", lambda p, m, d, teto=None: textos[d["n"]])
    monkeypatch.setattr(Q.C, "numero_doc", lambda d: "doc " + d["n"])
    (a,), _ = Q._do_processo(tmp_path / "260005_002605_2026", {}, [{"n": n} for n in "123"])
    assert a["grau"] == "forte" and a["valor_medido"] == 97761.90 and len(a["docs"]) == 2
    (b,), _ = Q._do_processo(tmp_path / "260005_001192_2026", {}, [{"n": "3"}])
    assert b["grau"] == "medio"
