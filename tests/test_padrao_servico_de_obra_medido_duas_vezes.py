# -*- coding: utf-8 -*-
"""servico_de_obra_medido_duas_vezes — FAETEC (SEI-260005): o preparo da parede medido à parte e de novo dentro da pintura; caçamba e andaime do mesmo jeito."""
from compliance_agent.padroes import servico_de_obra_medido_duas_vezes as M

PREPARO = ("17.018.0060-A PREPARO DE SUPERFICIES NOVAS,COM REVESTIMENTO LISO INTERNO OU EXTERNO,INCLUSIVE LIMPEZA,UMA DEMAO DE SELADOR ACRILICO,"
           "DUAS DEMAOS DE MASSA ACRILICA E LIXAMENTOS NECESSARIOS M2 {} R$ {} {} R$ ")
PINTURA = ("02.01.03 {} PINTURA COM TINTA LATEX SEMIBRILHANTE,FOSCA OU ACETINADA,SOBRE TIJOLO E REVESTIMENTO,INCLUSIVE LIXAMENTO,UMA DEMAO DE SELADOR "
           "ACRILICO,{} E DUAS DEMAOS DE ACABAMENTO M2 {} R$ {} {} R$ 02.01.04 17.035.0030-A REMOCAO DE PINTURA M2 1,00 R$ 0,00 - R$ 03.01 ")
DUAS = "DUAS DEMAOS DE MASSA ACRILICA"


def test_positivo_preparo_inteiro_ja_esta_na_pintura():
    """SEI-260005/005464/2026, 134403445: 3.415,31 m² nos dois itens."""
    t = PREPARO.format("34,61", "3415,31", "118.203,75") + PINTURA.format("17.018.0115-A", DUAS, "50,16", "3415,31", "171.311,76")
    (r,) = M.avaliar(t)
    assert (r["tipo"], r["grau"], r["valor"]) == ("preparo", "forte", 118203.75)


def test_pintura_com_menos_massa_repete_so_uma_parte():
    meia = PREPARO.format("34,11", "947,20", "32.309,05") + PINTURA.format("17.018.0252-A", "DEMAO DE MEIA MASSA", "32,04", "947,20", "30.348,34")
    (r,) = M.avaliar(meia)
    assert r["grau"] == "medio"


def test_mesmas_paredes_na_memoria_com_quantidades_diferentes():
    """SEI-260005/006097/2026, 136601237: 2.391,58 e 2.034,67 m², com as mesmas quatro fachadas nas duas memórias."""
    fach = "".join(f" P{i} 40,92 m 11,00 m 1,00 und 100% {a} m²" for i, a in enumerate(("450,14", "304,15", "450,14", "304,15"), 1))
    t = (PREPARO.format("34,61", "2391,58", "82.772,46") + PINTURA.format("17.018.0115-A", DUAS, "50,16", "2034,67", "102.059,26")
         + "17.018.0060-A M2 2391,58 COMPRIMENTO PAREDES 6,60 m 462,20 m²" + fach + " 2391,58 m² 02.01.03 17.018.0115-A M2 2034,67 COMPRIMENTO" + fach + " 2034,67 m² 17.035.0030-A")
    (r,) = M.avaliar(t)
    assert r["grau"] == "medio" and r["comum"] == 1508.58 and r["valor"] == 52211.95


def test_negativo_preparo_e_pintura_que_nao_se_repetem():
    sobre = ("02.01.03 17.018.0031-A PINTURA COM TINTA LATEX,EM TRES DEMAOS E MAIS UMA DEMAO DE MASSA CORRIDA E LIXAMENTO,SOBRE SUPERFICIE JA PREPARADA,CONFORME O ITEM "
             "17.018.0010 EXCLUSIVE ESTE PREPARO M2 23,90 R$ 947,20 22.638,08 R$ 03.01 ")
    assert M.avaliar(PREPARO.format("34,11", "947,20", "32.309,05") + "02.01.03 " + sobre) == []
    outra = PREPARO.format("34,11", "15,10", "515,06") + PINTURA.format("17.018.0115-A", DUAS, "50,16", "1202,06", "60.295,33")
    assert M.avaliar(outra) == []                                       # outras paredes
    zero = PREPARO.format("34,61", "0,00", "-") + PINTURA.format("17.018.0115-A", DUAS, "50,16", "0,00", "-")
    assert M.avaliar(zero) == []
    so_tinta = PREPARO.format("34,11", "947,20", "32.309,05") + PINTURA.format("17.018.0110-A", "SEM EMASSAR", "30,00", "947,20", "28.416,00")
    assert M.avaliar(so_tinta) == []


CACAMBA = ("04.014.0095-A RETIRADA DE ENTULHO DE OBRA COM CACAMBA DE ACO TIPO CONTAINER COM 5M3 DE CAPACIDADE,INCLUSIVE CARREGAMENTO,TRANSPORTE E "
           "DESCARREGAMENTO UN 371,84 R$ {} {} R$ 01.02.02 04.005.0122-A TRANSPORTE DE CARGA DE QUALQUER NATUREZA,EXCLUSIVE AS DESPESAS DE CARGA E DESCARGA,EM "
           "CAMINHAO BASCULANTE T X KM 1,53 R$ {} {} R$ 01.03 ")


def test_entulho_na_cacamba_e_de_novo_no_caminhao():
    """SEI-260005/001122/2026, 125057074: 13,00 m³ em três caçambas, e os mesmos 13,00 m³ em t x km."""
    itens = CACAMBA.format("3,00", "1.115,52", "936,00", "1.432,08")
    memoria = ("04.014.0095-A UN 3,00 VOLUME 13,00 m³ 13,00 m³ 01.02.02 04.005.0122-A T X KM 936,00 VOLUME PESO ESPECÍFICO T X KM 13,00 m³ 2,40 t/m³ 31,20 t 30,00 km 936,00 t x km 01.03 ")
    (r,) = M.avaliar(itens + memoria)
    assert (r["tipo"], r["grau"], r["valor"], r["comum"]) == ("entulho", "forte", 1432.08, 13.0)
    sem_volume = memoria.replace("UN 3,00 VOLUME 13,00 m³ 13,00 m³", "UN 3,00 QUANTIDADE 3,00 und")
    assert M.avaliar(itens + sem_volume)[0]["grau"] == "medio"            # as caçambas comportam o volume todo
    assert M.avaliar(itens + sem_volume.replace("13,00 m³", "77,02 m³")) == [], "parte no caminhão, parte na caçamba"


ANDAIME = ("04.020.0122-A TRANSPORTE DE ANDAIME TUBULAR,CONSIDERANDO-SE A AREA DE PROJECAO VERTICAL DO ANDAIME M2 X KM 0,21 R$ {} {} R$ 01.01.03 "
           "05.006.0001-B M2XMES {} QUANTIDADE COMPRIMENTO ALTURA MÊS(ES) {} und 1,50 m 4,50 m {} mês(es) 01.01.02 04.020.0122-A M2XKM {} "
           "ÁREA DISTÂNCIA QUANTIDADE {} m² 30,00 km {} und 01.01.03 ")


def test_andaime_com_a_area_total_multiplicada_de_novo_pelas_pecas():
    """SEI-260005/005537/2026, 134400910: 67,50 m² já são as 10 peças; a memória multiplica por 10 outra vez."""
    (r,) = M.avaliar(ANDAIME.format("20250,00", "4.252,50", "67,50", "10,00", "1,00", "20250,00", "67,50", "10,00"))
    assert (r["tipo"], r["grau"]) == ("andaime", "forte")
    assert r["valor"] == 3402.0                                         # 20.250 menos ida e volta (4.050), a R$ 0,21
    assert M.avaliar(ANDAIME.format("4050,00", "850,50", "67,50", "10,00", "1,00", "4050,00", "67,50", "2,00")) == [], "ida e volta"
    assert M.avaliar(ANDAIME.format("2025,00", "425,25", "202,50", "10,00", "3,00", "2025,00", "67,50", "1,00")) == []
    viagens = M.avaliar(ANDAIME.format("10125,00", "2.126,25", "67,50", "10,00", "1,00", "10125,00", "67,50", "5,00"))
    assert viagens[0]["grau"] == "medio"                                  # cinco não é o número de peças


def test_o_mesmo_boletim_juntado_de_novo_conta_uma_vez_e_o_valor_pequeno_nao_e_forte():
    a = {"tipo": "preparo", "grau": "forte", "valor": 515.06, "comum": 15.1, "texto": "x"}
    r = M.juntar("SEI-1", [{**a, "doc": "doc 1"}, {**a, "doc": "doc 2"}])
    assert r["grau"] == "fraco" and r["valor_repetido"] == 515.06
    r = M.juntar("SEI-1", [{**a, "doc": "doc 1"}, {**a, "doc": "doc 2", "valor": 118203.75, "comum": 3415.31}])
    assert r["grau"] == "forte" and r["valor_repetido"] == 118718.81
    parte = M.juntar("SEI-1", [{**a, "doc": "doc 1", "grau": "medio", "valor": 2000.0}])
    assert "por inteiro, R$ 0,00" in parte["prova"] and "até R$ 2.000,00" in parte["prova"]      # o que repete em parte não sai como duplicado
    assert M.juntar("SEI-1", []) is None
