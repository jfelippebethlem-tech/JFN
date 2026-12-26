"""Padrão consorcio_reparte_diferente — Malvinas (positivo) × RJ Cidadão e Bom Retiro (negativos)."""
from compliance_agent.padroes import consorcio_reparte_diferente as K

ART = ("CONSÓRCIO BAIRRO MALVINAS, FIRMADO ENTRE AS EMPRESAS: COFRANZA CONSTRUTORA LTDA - 34%, CONS TRUSAN SERVIÇOS "
       "INDUSTRIAIS LTDA - 33%, E M PAES VIDEIRA MACEDO CONSTRUÇÃO CIVIL EIRELLI - 33% Número 1 Logradouro")
CHECKLIST = ("(Cofranza Construtora Ltda. - Lider - 34% - CNPJ 03.396.992/0001-06; Construsan Serviços Industriais Ltda. "
             "- 33% - CNPJ 28.955.565/0001-41 e M Paes Videira Macedo Construção Civil Eireli - 33% - "
             "CNPJ39.351.847/0001-56) Fiscalização")
CARTA_NF = ("COFRANZA CONSTRUTORA LTDA – CNPJ: 03.396.992/0001-06 - (66,90%) – R$ 4.859.143,51 BASE DE CÁLCULO 35% - "
            "R$ 1.700.700,23 - RETENÇÃO PARA O INSS 11% – R$ 187.077,02 CONSTRUSAN SERVIÇOS INSDUSTRIAIS LTDA - CNPJ: "
            "28.955.565/0001-41 - (0,10%) – R$ 7.263,29 BASE DE CÁLCULO 35% - R$ 2.542,15 - RETENÇÃO PARA O INSS 11% – "
            "R$ 279,64 M PAES VIDEIRA MACEDO CONSTRUÇÃO CIVIL EIRELI - CNPJ: 39.351.847/0001-56 - (33%) – "
            "R$ 2.396.866,93 BASE DE CÁLCULO 35%")
CIX = ("EMPRESAS CONSORCIADAS: 95% - CIX CITIZEN EXPERIENCE S/A - 07.917.303/0001-12 5% - INVESTTECH CONSULTORIA E "
       "PARTICIPACOES - 07.154.873/0001-06 RETENÇÕES: IRRF 4,8%:R$ 373.363,20")
HFB = ("SENDO ESTE CONSTITUIDO PELAS EMPRESAS HYDRA ENGENHARIA E SANEAMENTO LTDA COM 98% DE PARTICIPAÇÃO, FABIO BRUNO "
       "CONSTRUCOES LTDA COM 1% DE PARTICIPAÇÃO E BR INFRA CONSTRUCOES LTDA COM 1% DE PARTICIPAÇÃO.")
VIEIRA = ("VIEIRA ENGENHARIA LTDA- CNPJ n.º 14.180.324/0001-63 (Líder– participação: 51%); - R C VIEIRA ENGENHARIA LTDA "
          "EM RECUPERAÇÃO JUDICIAL- CNPJ n.º01.992.029/0001-60 (participação: 49%) “Esta Apólice")


def _pcts(t):
    return sorted(p for _, p in K.quadro(t))


def test_le_os_quadros_reais():
    assert _pcts(ART) == [33.0, 33.0, 34.0]
    assert _pcts(CHECKLIST) == [33.0, 33.0, 34.0]
    assert _pcts(CARTA_NF) == [0.1, 33.0, 66.9]
    assert _pcts(CIX) == [5.0, 95.0]
    assert _pcts(HFB) == [1.0, 1.0, 98.0]
    assert _pcts(VIEIRA) == [49.0, 51.0]


def test_controle_positivo_malvinas_fatura_diferente_do_contrato():
    for contrato in (ART, CHECKLIST):
        grau, dif = K.classificar([("doc 25", K.quadro(contrato)), ("doc 5", K.quadro(CARTA_NF))])
        assert grau == "forte" and abs(dif["pontos"] - 32.9) < 0.01


def test_socio_simbolico_sem_divergencia_e_medio():
    assert K.classificar([("doc 17", K.quadro(HFB))])[0] == "medio"


def test_negativo_repartição_igual_nos_dois_documentos():
    assert K.classificar([("a", K.quadro(CIX)), ("b", K.quadro(CIX))])[0] is None
    assert K.classificar([("a", K.quadro(ART)), ("b", K.quadro(CHECKLIST))])[0] is None
    assert K.classificar([("a", K.quadro(VIEIRA))])[0] is None


def test_negativo_quadro_que_nao_soma_cem_ou_de_outro_consorcio():
    assert K.quadro("ALFA OBRAS LTDA - 34%, BETA OBRAS LTDA - 33%") == []
    assert K.quadro("BASE DE CÁLCULO 35% - RETENÇÃO PARA O INSS 11% ISS 5%") == []
    assert K.classificar([("a", K.quadro(CIX)), ("b", K.quadro(VIEIRA))])[0] is None


def test_contrato_e_nota_em_processos_diferentes():
    """Malvinas no acervo: o checklist (34/33/33) está num processo e a carta da nota (66,90/0,10/33) em outro."""
    por_tag = {"490002_002641_2025": [("a", K.quadro(CHECKLIST))], "490002_001373_2026": [("b", K.quadro(CARTA_NF))],
               "150001_000217_2025": [("c", K.quadro(CIX))]}
    achados = {a["processo"]: a["grau"] for a in K.julgar(por_tag)}
    assert set(achados.values()) == {"forte"} and len(achados) == 2


def test_negativo_partes_iguais_de_cinco_empresas_sem_percentual():
    saraiva = ("CONSTRUSAN SERVIÇOS INDUSTRIAIS LTDA - R$ 91.906,04 CONSTRUTORA AVENIDA LTDA - R$ 91.906,04 "
               "COFRANZA CONSTRUTORA LTDA - R$ 91.906,04 OBS: BASE DE INSS TOTAL DA NOTA - 35% R$ 160.835,57")
    assert K.quadro(saraiva) == []
