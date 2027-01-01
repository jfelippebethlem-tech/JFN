# -*- coding: utf-8 -*-
"""Controles do detector "ISS declarado retido na NF × OB paga sem a retenção" (COR-03, COR-05).

Textos sintéticos no layout REAL de cada emissor (ISSnet de Duque de Caxias, Nota Carioca, Futurize de Matias
Barbosa, DANFSe nacional), com os números dos casos-índice de 18/11/2026. Os controles no acervo real ficam no fim
(pulados onde `data/sei_arquivo` não existe, como na nuvem)."""
from __future__ import annotations

from pathlib import Path

import pytest

from compliance_agent import detector_iss_retido as D

# ─────────────────────────── layouts ───────────────────────────


def _br(v: float) -> str:
    return D._fmt(v)


def issnet(bruto, pis, cofins, inss, irrf, csll, iss, retido="Sim", numero="14159", aliq="5,00",
           cnpj="00.801.512/0001-57") -> str:
    liq = round(bruto - pis - cofins - inss - irrf - csll - iss, 2)
    return f"""Prefeitura Municipal de Duque de Caxias - RJ
Agile Corp Serviços Especializados Ltda
Inscrição Municipal 7731748 - CPF/CNPJ {cnpj}
Natureza da Operação
Tributação fora do município
Número da Nota Fiscal
{numero}
Consulte a autenticidade deste documento acessando o site: https://www.issnetonline.com.br/duquedecaxias/online
Imposto Sobre Serviços de Qualquer Natureza-ISSQN
Atividade do Município
Alíquota
Item da LC116/2003
Cód. Nacional Atividade Econômica
710 - 07.10 - Limpeza
{aliq}
710
8129000
Valor Total dos Serviços
Desconto Incondicionado
Deduções Base Cálculo
Base de Cálculo
Total do ISSQN
ISSQN Retido
Desconto Condicionado
R$ {_br(bruto)}
R$ 0,00
R$ 0,00  R$ {_br(bruto)}
R$ 0,00  {retido}
R$ 0,00
Retenções de Impostos
PIS
COFINS
INSS
IRRF
CSLL
Outras Retenções
ISSQN
R$ {_br(pis)}
R$ {_br(cofins)}
R$ {_br(inss)}
R$ {_br(irrf)}
R$ {_br(csll)}
R$ 0,00
R$ {_br(iss)}
Valor Líquido da Nota Fiscal
R$ {_br(liq)}
"""


def carioca(bruto, iss, retido=True, numero="00000785", cnpj="28.470.707/0001-S0", liquido=True) -> str:
    rodape = ("- O ISS desta NFS-e será RETIDO pelo Tomador de Serviço que deverá recolher através de DARM, gerado "
              "pelo sistema de NFS-e.\n" if retido else "- Data de vencimento do ISS desta NFS-e: 03/10/2024.\n")
    liq = f"- Valor Líquido a Pagar: R$ {_br(round(bruto - iss, 2))}\n" if retido and liquido else ""
    return f"""Número da Nota

PREFEITURA DA CIDADE DO RIO DE JANEIRO {numero}
NOTA FISCAL DE SERVIÇOS ELETRÔNICA - NFS-e Código de Verificação
- NOTA CARIOCA - 7TUNG-BKPV
PRESTADOR DE SERVIÇOS
CPF/CNPJ: {cnpj} Inscrição Municipal: 1.298,689-6
TOMADOR DE SERVIÇOS
CPF/CNPJ: 10.834.118/0001-79
VALOR DA NOTA = R$ {_br(bruto)}

Deduções (R$) Desconto Incond. (R$) |Base de Cálculo (R$) | Alíquota (%) Valor do I3S (R$) Crédito p/ IPTU (R$)
0,00 0,00 {_br(bruto)} 5,00% {_br(iss)} 0,00

OUTRAS INFORMAÇÕES
{rodape}- Esta NFS-e não gera crédito para abatimento no IPTU.
{liq}"""


def futurize(bruto, iss_ret, numero="210/2025") -> str:
    iss = round(bruto * 0.05, 2)
    return f"""PREFEITURA MUNICIPAL DE MATIAS BARBOSA
Nº da Nota
{numero}
TRIBUTAÇÃO FORA DO MUNICÍPIO
CNPJ: 28.470.707/0001-80
VALOR TOTAL DE SERVIÇOS = R$ {_br(bruto)}
PIS (R$)
COFINS (R$)
INSS (R$)
IR (R$)
CSLL (R$)
SEST SENAT (R$)
Outras Retenções (R$)
0,00
0,00
0,00
0,00
0,00
0,00
0,00
Deduções (R$)
Desc. Incond + Cond(R$)
Base de Cálculo (R$)
Alíquota (%)
Valor do ISS (R$)
ISS Retido (R$)
ISS Devido (R$)
Valor Líquido (R$)
0,00
0,00
{_br(bruto)}
5,00
{_br(iss)}
{_br(iss_ret)}
0,00
{_br(round(bruto - iss_ret, 2))}
"""


def danfse(bruto, iss, irrf, cp, retido=True, cnpj="42.270.181/0001-16") -> str:
    liq = round(bruto - (iss if retido else 0) - irrf - cp, 2)
    return f"""DANFSe v1.0
Documento Auxiliar da NFS-e
Número da NFS-e
13
Prestador do Serviço
CNPJ / CPF / NIF
{cnpj}
Valor do Serviço
R$ {_br(bruto)}
BC ISSQN
R$ {_br(bruto)}
Alíquota Aplicada
5,00%
Retenção do ISSQN
{"Retido pelo Tomador" if retido else "Não Retido"}
ISSQN Apurado
R$ {_br(iss)}
TRIBUTAÇÃO FEDERAL
IRRF
R$ {_br(irrf)}
CP Retido
R$ {_br(cp)}
PIS/COFINS/CSLL Retidos
-
Valor Líquido da NFS-e
R$ {_br(liq)}
"""


def ob(valor, credor="00801512000157", nl="2024NL00089", numero="2024OB02290", nome="FORNECEDOR", ug="180100"):
    return {"numero_ob": numero, "ug_emitente": ug, "data_emissao": "29/02/2024", "nl": nl, "credor": credor,
            "nome_credor": nome, "valor": valor, "exercicio": 2024, "processo": "SEI-1"}


AGILE = dict(bruto=3293120.16, pis=21405.28, cofins=98793.60, inss=362243.22, irrf=158069.77, csll=32931.20,
             iss=164656.01)


def _avaliar(texto, obs, obs_nl=None):
    nfs = D.extrair_nfs(texto)
    for n in nfs:
        n["documento"] = "x"
    return D.avaliar_processo("SEI-1", nfs, obs, obs_nl)


# ─────────────────────────── controle positivo ───────────────────────────


def test_controle_positivo_agile_ob_igual_bruto_menos_inss_irrf():
    """AGILE × SEEDUC, SEI-030029/016163/2023: OB 2024OB02290 = 3.293.120,16 − 362.243,22 − 158.069,77."""
    r = _avaliar(issnet(**AGILE), [ob(2772807.17)])
    assert len(r) == 1 and r[0]["classe"] == "ISS_NAO_RETIDO" and r[0]["estado"] == "VERIFICADO"
    assert r[0]["iss_nao_retido"] == 164656.01 and sorted(r[0]["subconjunto_federal"]) == ["INSS", "IRRF"]
    assert r[0]["nfs"][0]["numero"] == "14159" and r[0]["obs"][0]["numero_ob"] == "2024OB02290"


def test_controle_positivo_idesi_nota_carioca_ob_igual_bruto():
    """IDESI × FSERJ, SEI-080002/013337/2024: NF 785 manda reter R$ 44.307,94; OB 2024OB21011 = bruto."""
    r = _avaliar(carioca(886158.80, 44307.94), [ob(886158.80, credor="28470707000180", nl="2024NL09310")])
    assert r[0]["classe"] == "ISS_NAO_RETIDO" and r[0]["estado"] == "VERIFICADO" and r[0]["iss_nao_retido"] == 44307.94
    assert r[0]["subconjunto_federal"] == []


def test_controle_positivo_idesi_matias_barbosa_iss_retido_5pct():
    r = _avaliar(futurize(1340090.93, 67004.55), [ob(1340090.93, credor="28470707000180")])
    assert r[0]["classe"] == "ISS_NAO_RETIDO" and r[0]["iss_nao_retido"] == 67004.55


def test_controle_positivo_danfse_nacional():
    r = _avaliar(danfse(390601.51, 19530.08, 18748.87, 6444.92), [ob(390601.51 - 18748.87 - 6444.92, credor="42270181000116")])
    assert r[0]["classe"] == "ISS_NAO_RETIDO" and r[0]["iss_nao_retido"] == 19530.08


# ─────────────────────────── controle negativo (hipóteses inocentes) ───────────────────────────


def test_controle_negativo_idesi_ago_set_2024_prestador_recolhe():
    """Mesmo fornecedor, regime trocado: 'Data de vencimento do ISS' = o prestador recolhe; OB = bruto é correto."""
    r = _avaliar(carioca(681234.34, 34061.71, retido=False), [ob(681234.34, credor="28470707000180")])
    assert [x["classe"] for x in r] == ["FORA_DO_DOMINIO"] and r[0]["iss_nao_retido"] == 0.0


def test_controle_negativo_iss_retido_corretamente():
    r = _avaliar(issnet(**AGILE), [ob(round(2772807.17 - 164656.01, 2))])
    assert r[0]["classe"] == "RETIDO" and r[0]["iss_nao_retido"] == 0.0


def test_controle_negativo_pis_cofins_csll_nao_retidos_pelo_estado_nao_viram_iss():
    """Tomador estadual não retém PIS/COFINS/CSLL: OB = bruto − INSS − IRRF − ISS é o pagamento correto."""
    liq_estado = round(AGILE["bruto"] - AGILE["inss"] - AGILE["irrf"] - AGILE["iss"], 2)
    assert _avaliar(issnet(**AGILE), [ob(liq_estado)])[0]["classe"] == "RETIDO"
    # e o Estado que retém TUDO (federais + ISS) também está correto
    liq_nf = round(AGILE["bruto"] - sum(v for k, v in AGILE.items() if k != "bruto"), 2)
    assert _avaliar(issnet(**AGILE), [ob(liq_nf)])[0]["classe"] == "RETIDO"


def test_controle_negativo_retencao_em_ob_separada_ao_municipio_fica_pendente():
    obs = [ob(886158.80 - 44307.94 + 44307.94, credor="28470707000180", nl="2024NL09310"),
           ob(44307.94, credor="42498733000148", nome="MUNICIPIO DO RIO DE JANEIRO", numero="2024OB21012")]
    r = [x for x in _avaliar(carioca(886158.80, 44307.94), obs) if x["credor"] == "28470707000180"]
    assert r[0]["classe"] == "ISS_NAO_RETIDO" and r[0]["estado"] == "PENDENTE"
    s = D.resumir(r)
    assert s["totais"]["iss_nao_retido_verificado"] == 0 and s["totais"]["processos_pendentes"] == 1


def test_controle_negativo_ob_a_terceiro_na_mesma_nl_fora_do_processo_fica_pendente():
    o = ob(886158.80, credor="28470707000180", nl="2024NL09310", ug="294200")
    ter = {("2024NL09310", "294200"): [ob(44307.94, credor="29468055000102", nl="2024NL09310", numero="2024OB9",
                                          nome="FUNDO MUNICIPAL", ug="294200")]}
    r = _avaliar(carioca(886158.80, 44307.94), [o], ter)
    assert r[0]["estado"] == "PENDENTE"


def test_controle_negativo_arredondamento_de_centavos():
    """Diferença de centavos não é ISS: OB 3 centavos abaixo do líquido correto continua RETIDO."""
    certo = round(AGILE["bruto"] - AGILE["inss"] - AGILE["irrf"] - AGILE["iss"], 2)
    assert _avaliar(issnet(**AGILE), [ob(certo - 0.03)])[0]["classe"] == "RETIDO"
    # e uma OB que não fecha com hipótese nenhuma (glosa, parcial) é INDISPONÍVEL, nunca ISS
    r = _avaliar(issnet(**AGILE), [ob(certo - 1500.00)])
    assert r[0]["classe"] == "INDISPONIVEL" and r[0]["iss_nao_retido"] == 0.0


def test_ambiguo_quando_a_conta_fecha_com_e_sem_o_iss():
    """IRRF = ISS: OB = bruto − INSS − IRRF fecha também como bruto − INSS − ISS → INDISPONÍVEL."""
    v = dict(AGILE, irrf=AGILE["iss"])
    r = _avaliar(issnet(**v), [ob(round(v["bruto"] - v["inss"] - v["irrf"], 2))])
    assert r[0]["classe"] == "INDISPONIVEL" and "ambíguo" in r[0]["motivo"]


def test_sem_ob_paga_e_indisponivel_nao_zero():
    nfs = D.extrair_nfs(issnet(**AGILE))
    d = D.decidir(nfs, [], [])
    assert d["classe"] == "INDISPONIVEL" and d["estado"] == "INDISPONÍVEL"


def test_nf_que_nao_fecha_a_propria_conta_nao_e_lida():
    """OCR que troca um dígito do INSS: a NF não fecha (líquido ≠ bruto − retenções) e fica fora."""
    t = issnet(**AGILE).replace("R$ 362.243,22", "R$ 362.248,22")
    assert D.extrair_nfs(t) == []
    assert D.nf_menciona_iss_retido(t)


def test_iss_que_nao_e_base_vezes_aliquota_nao_e_lido():
    assert D.extrair_nfs(carioca(886158.80, 44370.94)) == []


def test_nf_de_outro_prestador_nao_casa_com_a_ob():
    r = _avaliar(issnet(**AGILE), [ob(2772807.17, credor="11222333000144")])
    assert r == []


def test_duas_nfs_no_processo_pagas_em_nls_separadas():
    t = issnet(**AGILE) + "\n" + issnet(**dict(AGILE, bruto=1000000.00, pis=6500.0, cofins=30000.0, inss=110000.0,
                                               irrf=48000.0, csll=10000.0, iss=50000.0), numero="14160")
    obs = [ob(2772807.17, nl="2024NL00089"), ob(1000000.0 - 110000.0 - 48000.0 - 50000.0, nl="2024NL00090",
                                                 numero="2024OB02300")]
    r = sorted(_avaliar(t, obs), key=lambda x: x["nfs"][0]["numero"])
    assert [x["classe"] for x in r] == ["ISS_NAO_RETIDO", "RETIDO"]


def test_controle_de_grupo_conta_os_demais_fornecedores_da_ug():
    base = {"ug": "180100", "estado": "VERIFICADO", "bruto": 100.0, "iss": 5.0, "nome_credor": "X"}
    regs = [dict(base, processo="P1", credor="A", classe="ISS_NAO_RETIDO"),
            dict(base, processo="P2", credor="B", classe="RETIDO"),
            dict(base, processo="P3", credor="C", classe="RETIDO")]
    linha = next(x for x in D.resumir(regs)["por_fornecedor"] if x["credor"] == "A")
    assert linha["controle_ug"] == {"fornecedores_decididos": 2, "fornecedores_com_nao_retido": 0,
                                    "processos_nao_retido": 0, "processos_retido": 2, "taxa_nao_retido": 0.0}


# ─────────────────────────── controles no acervo real (fonte primária) ───────────────────────────

ACERVO = Path(__file__).resolve().parents[1] / "data" / "sei_arquivo"
_DB = Path(__file__).resolve().parents[1] / "data" / "compliance.db"
real = pytest.mark.skipif(not (ACERVO / "030029_016163_2023").exists() or not _DB.exists(),
                          reason="acervo SEI/SIAFE local ausente")


def _real(sei):
    return D.varrer(so=sei)["registros"]


@real
@pytest.mark.parametrize("sei,credor,iss", [
    ("SEI-030029/016163/2023", "00801512000157", 164656.01),   # AGILE, NFS-e 14159, OB 2024OB02290
    ("SEI-080002/013337/2024", "28470707000180", 44307.94),    # IDESI, NF Carioca 785, OB 2024OB21011
    ("SEI-080002/015714/2025", "28470707000180", 67004.55),    # IDESI, NF Matias Barbosa 210/2025
])
def test_controle_positivo_real(sei, credor, iss):
    r = [x for x in _real(sei) if x["credor"] == credor and x["classe"] == "ISS_NAO_RETIDO"]
    assert r and r[0]["estado"] == "VERIFICADO" and r[0]["iss_nao_retido"] == iss


@real
def test_controle_negativo_real_idesi_ago_2024():
    r = _real("SEI-080002/019041/2024")
    assert r and all(x["classe"] != "ISS_NAO_RETIDO" for x in r)


# ─────────────────────────── recolhimento comprovado nos autos (falso positivo medido em 18/11/2026) ───────────────────────────


def test_controle_negativo_guia_de_iss_paga_pelo_prestador_rebaixa_a_pendente():
    """Construverde, SEI-070001/000948/2025: 'IMPOSTO ISS PAG ANTECIPADO REF NF 4732' — o prestador recolheu."""
    provas = D.provas_de_recolhimento([
        ("texto/119_nota_fiscal_nf_atesto_fiscais_e_guia_de.txt", "Nota Fiscal - NF Atesto Fiscais e Guia de ISS",
         "PAGAMENTO DE BOLETO\nIMPOSTO ISS PAG ANTECIPADO REF NF 4732")])
    assert provas
    r = D.avaliar_processo("SEI-1", D.extrair_nfs(carioca(886158.80, 44307.94)),
                           [ob(886158.80, credor="28470707000180")], None, provas)
    assert r[0]["classe"] == "ISS_NAO_RETIDO" and r[0]["estado"] == "PENDENTE" and r[0]["provas_recolhimento"]
    assert D.resumir(r)["totais"]["iss_nao_retido_verificado"] == 0


@pytest.mark.parametrize("arq,tit,txt", [
    ("texto/010_guia_de_iss_e_comp_pagto_15_a_17_medi_o.txt", "Guia de ISS e Comp Pagto", ""),
    ("texto/057_anexo.txt", "Anexo", "DOCUMENTO DE ARRECADAÇÃO MUNICIPAL\nISS"),
    ("texto/007_pd.txt", "Programação de Desembolso - PD 2024PD00999 ISS", ""),
])
def test_guia_darm_ou_pd_de_iss_contam_como_prova(arq, tit, txt):
    assert D.provas_de_recolhimento([(arq, tit, txt)])


def test_checklist_que_pede_comprovante_de_iss_nao_e_prova():
    """E-mail de faturamento da SEEDUC (AGILE): o item 9 PEDE a guia; pedir não é provar."""
    txt = "9. Guia e comprovante de pagamento de ISS de  Nota  Fiscal  (documentação relativa ao mês anterior"
    assert D.provas_de_recolhimento([("texto/026_e_mail_faturamento_65524348.txt", "E-mail Faturamento", txt)]) == []
    # e a PD de retenção de INSS (federal) não é prova de ISS
    assert D.provas_de_recolhimento([("texto/005_programacao_de_desembolso_pd_2024pd00534_inss.txt",
                                      "Programação de Desembolso - PD 2024PD00534 INSS",
                                      "Tipo de Retenção\nINSS SERVIÇOS DE TERCEIROS")]) == []


def test_mesma_nf_em_dois_processos_soma_uma_vez():
    base = {"ug": "180100", "estado": "VERIFICADO", "bruto": 100.0, "iss": 5.0, "nome_credor": "X", "credor": "A",
            "classe": "ISS_NAO_RETIDO", "nfs": [{"numero": "1", "bruto": 100.0}]}
    t = D.resumir([dict(base, processo="P1"), dict(base, processo="P2")])["totais"]
    assert t["iss_nao_retido_verificado"] == 5.0


# ─────────────── NF quitada por OB de NL diferentes (Scalle × EMOP, SEI-330003/002626/2024) ───────────────

def _nf_scalle() -> dict:
    return {"formato": "mage", "numero": "1002000", "bruto": 9705421.03, "iss": 145581.32, "aliquota": 1.5,
            "iss_retido_tomador": True, "liquido_nf": None, "_digitos": "",
            "componentes": {"PIS": 63085.24, "COFINS": 291162.63, "IRRF": 116465.05, "INSS": 533798.16,
                            "CSLL": 97054.21}}


def _ob(n, nl, v):
    return {"numero_ob": n, "nl": nl, "valor": v, "ug_emitente": "1", "credor": "X", "nome_credor": "X",
            "data_emissao": "01/12/2024"}


# 8.603.855,74 = bruto − federais (sem ISS), pago em 3 OB de 3 NL; 2024OB03306 é de OUTRA medição
_OBS_SCALLE = [_ob("2024OB03897", "2024NL1", 3000000.00), _ob("2024OB03898", "2024NL2", 3000000.00),
               _ob("2024OB03899", "2024NL3", 2603855.74)]


def test_nf_paga_em_ob_de_nl_diferentes_fecha_por_subconjunto():
    r = D._casar([_nf_scalle()], _OBS_SCALLE + [_ob("2024OB03306", "2024NL9", 3636723.87)], [])
    assert r[0]["classe"] == "ISS_NAO_RETIDO" and r[0]["iss"] == 145581.32
    assert {o["numero_ob"] for o in r[0]["obs"]} == {"2024OB03897", "2024OB03898", "2024OB03899"}


def test_ob_de_outra_medicao_nao_completa_a_nf():
    # sem uma das parcelas, a OB de outra medição não pode "tapar o buraco"
    r = D._casar([_nf_scalle()], _OBS_SCALLE[:2] + [_ob("2024OB03306", "2024NL9", 3636723.87)], [])
    assert r[0]["classe"] == "INDISPONIVEL" and not r[0]["obs"]


# ─────────────────────────── GovBR: o valor vem antes do rótulo (31/12/2026) ───────────────────────────

def govbr(bruto, iss, liq, base=None):
    v = [_br(x) for x in (bruto if base is None else base, iss, 0.0, 0.0, bruto, liq)]
    rot = ["Base Cálculo ISSQN Retido", "Valor do ISSQN Retido", "Valor Total do ISSQN", "Valor Dedução/Descontos",
           "Valor Total da NFS-e", "Valor Líquido da NFS-e"]
    return "202500000000552\nNúmero da NFS-e\n0,00\nValor do ISSQN Próprio\n" + "\n".join(f"{a}\n{b}" for a, b in zip(v, rot))


def test_govbr_iss_retido_na_nota_e_ob_pelo_bruto():
    """SEI-180005/000917/2025: NFS-e 552, OB 2025OB00343 pelo bruto."""
    n, = D.extrair_nfs(govbr(2148000.0, 107400.0, 2014824.0))
    assert (n["formato"], n["bruto"], n["iss"], n["aliquota"], n["iss_retido_tomador"]) == ("govbr", 2148000.0, 107400.0, 5.0, True)
    assert n["componentes"] == {"retencoes_federais_nf": 25776.0}


def test_govbr_negativos_sem_retencao_e_conta_que_nao_fecha():
    assert D.extrair_nfs(govbr(2148000.0, 0.0, 2148000.0, base=0.0)) == []
    assert D.extrair_nfs(govbr(2148000.0, 107400.0, 2148000.0)) == [], "líquido maior que bruto − ISS"


NACIONAL_V1 = """DANFSe v1.0
Documento Auxiliar da NFS-e
CNPJ / CPF / NIF
11.111.111/0001-91
TRIBUTAÇÃO MUNICIPAL
Valor do Serviço
R$ 159.046,75
BC ISSQN
R$ 159.046,75
Alíquota Aplicada
5,00%
Retenção do ISSQN
Retido pelo Tomador
ISSQN Apurado
R$ 7.952,34
TRIBUTAÇÃO FEDERAL
IRRF
R$ 1.908,56
Contribuição Previdenciária - Retida
R$ 8.747,57
Contribuições Sociais - Retidas
-
PIS - Débito Apuração Própria
R$ 1.033,80
VALOR TOTAL DA NFS-E
Valor do Serviço
R$ 159.046,75
ISSQN Retido
R$ 7.952,34
Total das Retenções Federais
R$ 10.656,13
Valor Líquido da NFS-e
R$ 140.438,28
TOTAIS APROXIMADOS DOS TRIBUTOS
"""
# v2 lida por OCR: rótulos numa linha, valores embaralhados
NACIONAL_V2_OCR = """TRIBUTAÇÃO MUNICIPAL (ISSQN)
BC ISSQN Retido pelo Tomador R$ 30.272,06
R$ 605.441,21 5,00 %
TRIBUTAÇÃO FEDERAL (EXCETO CBS)
VALOR TOTAL DA NFS-E
R$ 605.441,21
VALOR LÍQUIDO DA NFS-e Total do IBS/CBS VALOR LÍQUIDO DA NFS-e + IBS/CBS
Total das Retenções (ISSQN / Federais) R$ 5.751,69 R$ 544.594,37
R$ 60.846,84 R$ 544.594,37
INFORMAÇÕES COMPLEMENTARES
"""
ISSNET_NOVO = """IDENTIFICAÇÃO DO PRESTADOR
CNPJ/CPF/NIF: 11.111.111/0001-91
IMPOSTO SOBRE SERVIÇO DE QUALQUER NATUREZA - ISSQN
Tipo de Retenção: Retido pelo Tomador   Valor Dedução: R$0,00
Base de Cálculo: R$2.939,90
Alíquota: 5%
Vl. ISSQN: R$147,00
TRIBUTAÇÃO NACIONAL
Total de Retenção
Valor Total do CBS
Valor Total do IBS
Valor Total Líquido
Valor Total da Nota Fiscal - IBS/CBS
R$147,00
R$25,14
R$2,79
R$2.792,90
R$2.792,90
INFORMAÇÕES COMPLEMENTARES
"""


def test_nfse_nacional_e_issnet_novo_sao_lidas_pela_conta():
    """31/12/2026: 3.686 notas com ISS retido sem leitura; 140001/086007/2025 pagou R$ 2.939,90 com R$ 147,00 retidos na nota."""
    def ler(t):
        return [(n["formato"], n["bruto"], n["iss"], n["liquido_nf"], n["componentes"], n["iss_retido_tomador"]) for n in D.extrair_nfs(t)]
    assert ler(NACIONAL_V1) == [("nacional", 159046.75, 7952.34, 140438.28, {"IRRF": 1908.56, "INSS": 8747.57}, True)]
    assert ler(NACIONAL_V2_OCR) == [("nacional", 605441.21, 30272.06, 544594.37, {"retencoes_federais_nf": 30574.78}, True)]
    assert ler(ISSNET_NOVO) == [("nacional", 2939.90, 147.0, 2792.90, {}, True)]
    assert len(ler(NACIONAL_V1 + NACIONAL_V2_OCR)) == 2


def test_nfse_nacional_que_nao_fecha_ou_nao_retem_nao_e_lida():
    assert D._nacional(NACIONAL_V1.replace("Retido pelo Tomador", "Não Retido")) == []
    assert D._nacional(NACIONAL_V1.replace("R$ 140.438,28", "R$ 140.438,82")) == []       # dígito trocado pelo OCR
    assert D._nacional(NACIONAL_V1.replace("7.952,34", "7.925,34")) == []                 # errado num lugar só, o outro confirma


CAXIAS = """Número da
Nota Fiscal
15249
CPF/CNPJ 11.111.111/0001-91
Vl. Total dos Serviços
Desconto Incondicionado
Deduções Base Cálculo
Base de Cálculo
Total do ISSQN
ISSQN Retido
Desconto Condicionado
R$ 1.228.220,51
R$ 0,00
R$ 0,00
R$ 1.228.220,51
R$ 0,00 Sim
R$ 0,00
PIS
COFINS
INSS
IRRF
CSLL
Outras Retenções Vl. ISSQN Retido
Vl. Líquido da NotaFiscal
R$ 7.983,43 R$ 36.846,62 R$ 135.104,26 R$ 58.954,58 R$ 12.282,21
R$ 0,00 R$ 61.411,03
R$ 915.638,38
"""


def test_nota_de_caxias_e_variacoes_da_nacional():
    n, = D.extrair_nfs(CAXIAS)
    assert (n["formato"], n["numero"], n["bruto"], n["iss"], n["liquido_nf"], n["iss_retido_tomador"]) == ("issnet2", "15249", 1228220.51, 61411.03, 915638.38, True)
    assert D.extrair_nfs(CAXIAS.replace("915.638,38", "915.683,38")) == []
    ponto = NACIONAL_V1.replace("5,00%", "5.00%")
    depois = NACIONAL_V1.replace("5,00%", "% 5,00")
    ir_na_descricao = NACIONAL_V1.replace("TRIBUTAÇÃO MUNICIPAL\n", "TRIBUTAÇÃO MUNICIPAL\nIR R$ 7.634,24 (4,8%)\n")
    colunas = NACIONAL_V1.replace("Retenção do ISSQN\nRetido pelo Tomador\nISSQN Apurado\nR$ 7.952,34\n", "").replace("IRRF\n", "Retido pelo Tomador\nIRRF\n", 1)
    for t in (ponto, depois, ir_na_descricao, colunas):
        assert [(n["iss"], n["liquido_nf"]) for n in D.extrair_nfs(t)] == [(7952.34, 140438.28)]


def test_nota_cancelada_ou_substituida_nao_conta(tmp_path):
    import json
    (tmp_path / "texto").mkdir()
    docs = []
    for i, (titulo, texto) in enumerate((("Nota Fiscal - NF 06 - CANCELADA (1)", NACIONAL_V1), ("Nota Fiscal - NF 118 substituida (2)", NACIONAL_V1),
                                         ("Nota Fiscal - NF 7 (3)", "CANCELADA\n" + NACIONAL_V1), ("Nota Fiscal - NF 119 substitui a cancelada (4)", ISSNET_NOVO))):
        (tmp_path / "texto" / f"{i}.txt").write_text(texto, encoding="utf-8")
        docs.append({"i": i, "titulo": titulo, "texto": f"texto/{i}.txt"})
    (tmp_path / "manifest.json").write_text(json.dumps({"docs": docs}), encoding="utf-8")
    nfs, _, _ = D.ler_nfs_do_processo(tmp_path)
    assert [n["bruto"] for n in nfs] == [2939.90]


# ── leitor por rótulos (1º/01/2027): municípios sem leitor próprio. Trechos reais, sem nome de pessoa nem de empresa ──
NFEI_CAXIAS = ("NOTA FISCAL ELETRÔNICA INTELIGENTE-NFeI®\nNúmero da nota\n1834\nVALOR R$13.855,68\nVl. Serviços (R$):\n13.855,68\nRETENÇÕES FEDERAIS\nPIS (R$):\nCOFINS (R$):\n"
               "INSS (R$):\nIR (R$):\nCSLL (R$):\nOUTRAS RETENÇÕES (R$):\n0,00\n0,00\n1.524,12\n0,00\n0,00\n0,00\nISS (R$):\n692,78\nDeduções (R$):\nISS Retido (R$):\n0,00\n0,00\n"
               "Desconto Condicionado (R$):\nDesconto Incondicionado (R$):\n0,00\n0,00\nBase de Cálculo (R$):\nValor Líquido (R$):\nAlíquota(%):\nValor total da nota (R$):\n"
               "5,00\n13.855,68\n12.331,56\n13.855,68\n")                                                             # SEI-040002/000490/2026, doc 126968601
GESTAOISS = ("RETENÇÕES FEDERAIS\nPIS (R$)\n0,00\nCOFINS (R$)\n0,00\nINSS (R$)\n0,00\nIR (R$)\n889,92\nCSLL (R$)\n0,00\nOutras Retenções (R$)\n0,00\nVALORES\nValor dos Serviços (R$)\n"
             "Deduções (R$)\nDesconto Incondicionado (R$)\nBase de Cálculo (R$)\nAlíquota (%)\n18.540,00\n0,00\n0,00\n18.540,00\n4,00\nISS (R$)\nISS Retido (R$)\n"
             "Desconto Condicionado (R$)\nValor Líquido (R$)\nValor Total da Nota (R$)\n741,60\n*****\n0,00\n17.650,08\n18.540,00\n")    # SEI-070001/000702/2025
VISUALIZADOR = ("Identificação da NFS-e\nChave de acesso\n330\nValor do Serviço\nR$\n60.808,30\nBase de Cálculo\nR$\n60.808,30\nAlíquota\n5,00\n%\nValor do ISSQN\nR$\n3.040,42\n"
                "Retenção\n2 - Retido pelo Tomador\nTributação Federal\nPIS - Alíquota\n0,00\n%\nPIS - Valor do imposto\nR$\n395,25\nCOFINS - Alíquota\n0,00\n%\nCOFINS - Valor do imposto\n"
                "R$\n1.824,25\nValor Retido IRRF\nR$\n2.918,80\nValor Retido CSLL\nR$\n608,08\nValor Retido CP\nR$\n6.688,91\n")               # SEI-030001/032232/2026, doc 130121675
NACIONAL_V2 = ("Retenção do ISSQN\nRetido pelo Tomador\nBC ISSQN\nR$ 7.309,20\nAlíquota Aplicada\n2,00%\nISSQN Apurado\nR$ 146,18\nIRRF\nR$ -\nContribuição Previdenciária - Retida\nR$ -\n"
               "PIS - Débito Apuração Própria\nR$ 120,60\nVALOR DA OPERAÇÃO / SERVIÇO\nR$ 7.309,20\nTotal das Retenções (ISSQN / Federais )\nR$ -\n"
               "VALOR LÍQUIDO DA NFS-e\nR$ 7.163,02\n")                                                                                     # SEI-040002/004264/2026, doc 148035480
GISS = ("NOTA FISCAL ELETRÔNICA DE SERVIÇOS\nRetenção de\nIRRF de 1,2% (R$ 245,59)\nPIS (R$)\nR$ 0,00\nCSLL (R$)\nR$ 0,00\nCOFINS (R$)\nR$ 0,00\nIR (R$)\nR$ 245,59\nINSS (R$)\nR$ 0,00\n"
        "Valor do Serviço (R$)\nR$ 20.465,82\n(-) Retenções Federais\nR$ 245,59\n(-) ISSQN Retido\nR$ 0,00\n(=) Valor Líquido (R$)\nR$ 20.220,23\nBase de Cálculo\nR$ 20.465,82\n"
        "(x) Alíquota (%)\n2,00\n(-) ISSQN Retido\n() Sim (X) Não\n(=) Valor do ISSQN (R$)\nR$ 409,32\n")                                      # SEI-030001/011369/2026, doc 130208186


def test_rotulos_nota_sem_retencao_de_iss():
    for texto, bruto, liq, comps in ((NFEI_CAXIAS, 13855.68, 12331.56, {"INSS": 1524.12}), (GESTAOISS, 18540.0, 17650.08, {"IRRF": 889.92}), (GISS, 20465.82, 20220.23, {"IRRF": 245.59})):
        (n,) = D.extrair_nfs(texto)
        assert (n["formato"], n["bruto"], n["liquido_nf"], n["iss_retido_tomador"], n["componentes"]) == ("rotulos", bruto, liq, False, comps)


def test_rotulos_nota_com_iss_retido():
    (v,), (n,) = D.extrair_nfs(VISUALIZADOR), D.extrair_nfs(NACIONAL_V2)
    assert (v["bruto"], v["iss"], v["aliquota"], v["iss_retido_tomador"], v["liquido_nf"]) == (60808.30, 3040.42, 5.0, True, None)
    assert v["componentes"] == {"IRRF": 2918.80, "CSLL": 608.08, "INSS": 6688.91}                                    # o PIS e a COFINS são os próprios da empresa
    assert (n["bruto"], n["iss"], n["liquido_nf"], n["iss_retido_tomador"], n["componentes"]) == (7309.20, 146.18, 7163.02, True, {})


def test_rotulos_nao_le_o_que_nao_fecha_nem_o_que_se_contradiz():
    assert D.extrair_nfs(NACIONAL_V2.replace("7.163,02", "7.100,00")) == []                                         # líquido impresso não fecha
    assert D.extrair_nfs(NACIONAL_V2.replace("146,18", "164,18")) == []                                             # base × alíquota não dá o ISS
    assert D.extrair_nfs(NFEI_CAXIAS.replace("Número da nota", "O ISS desta NFS-e será RETIDO pelo Tomador\nNúmero da nota")) == []
    assert [n["bruto"] for n in D.extrair_nfs(VISUALIZADOR + VISUALIZADOR.replace("60.808,30", "10.000,00").replace("3.040,42", "500,00"))] == [60808.30, 10000.0]


def test_rotulos_valor_colado_base_reduzida_e_pergunta_do_formulario():
    colado = NACIONAL_V2.replace("IRRF\nR$ -\nContribuição Previdenciária - Retida\nR$ -", "IRRF\nR$ 100,00\nTotal Deduções/Reduções\nContribuição Previdenciária - Retida\nR$ 50,00").replace("7.163,02", "7.013,02")
    assert D.extrair_nfs(colado)[0]["componentes"] == {"INSS": 50.0, "IRRF": 100.0}                                # SEI-020001/000646/2026, documento 133 da árvore
    reduzida = NACIONAL_V2.replace("SERVIÇO\nR$ 7.309,20", "SERVIÇO\nR$ 14.618,40").replace("7.163,02", "14.472,22")
    assert D.extrair_nfs(reduzida)[0]["bruto"] == 14618.40                                                         # o material sai da base do ISS
    pergunta = NFEI_CAXIAS.replace("Número da nota", "imposto retido pelo tomador?\nNão\nNúmero da nota")           # Paracambi, SEI-020001/000958/2025
    assert D.extrair_nfs(pergunta)[0]["iss_retido_tomador"] is False


def test_mesma_nota_em_duas_vias_conta_uma_vez(tmp_path):
    """SEI-030001/032232/2026: a nota do portal (com número) e a do visualizador (sem número) são a mesma; duas numeradas de igual valor são duas."""
    import json
    (tmp_path / "texto").mkdir()
    numerada = NACIONAL_V2.replace("Retenção do ISSQN", "Número da NFS-e 77\nRetenção do ISSQN", 1)
    for ordem, esperado in (((numerada, NACIONAL_V2), 1), ((NACIONAL_V2, numerada), 1), ((numerada, numerada.replace("77", "78")), 2)):
        docs = []
        for i, texto in enumerate(ordem):
            (tmp_path / "texto" / f"{i}.txt").write_text(texto, encoding="utf-8")
            docs.append({"i": i, "titulo": f"Nota Fiscal - NF ({i})", "texto": f"texto/{i}.txt"})
        (tmp_path / "manifest.json").write_text(json.dumps({"docs": docs}), encoding="utf-8")
        assert len(D.ler_nfs_do_processo(tmp_path)[0]) == esperado


_GESTAOISS_COLADA = """RETENÇÕES FEDERAIS PIS (R$) COFINS (R$) INSS (R$) IR (R$) CSLL (R$) Outras Retenções (R$) 0,00 0,00 0,00 0,00 0,00 0,00
VALORES Valor dosServiços(R$) Deduções (R$) Desc. Cond. (R$) Desc. Incond. (R$) B.C. do ISS (R$) Aliquota ISS (%) ISS (R$) ISS Retido (R$)
1.070.416,71 0,00 0,00 0,00 1.070.416,71 3,00 32.112,50 *****
B.C. do IBS/CBS (R$) Aliquota IBS/CBS (%) Redução IBS/CBS (%) IBS (R$) CBS (R$) Valor Líquido (R$) Valor Total (R$)
1.038.304,21 0,10/0,90 60,00/60,00 415,32 3.737,90 1.070.416,71 1.070.416,71"""


@pytest.mark.parametrize("rotulo", ["Valor dosServiços(R$)", "Valor do's Serviços (R$)", "Va1or d0s Serviç0s (R$)"])
def test_rotulo_estragado_pelo_ocr_nao_empurra_o_iss_para_iss_retido(rotulo):
    """SEI-080002/018535/2026 (135938671) e 012906/2026 (136203529): «ISS Retido *****» e líquido igual ao bruto; não houve retenção."""
    from compliance_agent.detector_iss_retido import extrair_nfs
    assert not any(n["iss_retido_tomador"] for n in extrair_nfs(_GESTAOISS_COLADA.replace("Valor dosServiços(R$)", rotulo)))


def test_valor_de_outro_texto_depois_da_fila_nao_derruba_a_leitura():
    """SEI-050001/000337/2026, documento 139: o «Trib. aprox.» vem depois da fila e não é coluna dela."""
    nota = """VALORES Valor dos Serviços (R$) ISS (R$) ISS Retido (R$) Valor Líquido (R$) Valor Total da Nota (R$)
160.000,00 ***** ***** 160.000,00 160.000,00 OUTRAS INFORMAÇÕES Trib. aprox. R$ 21.520,00 Federal e R$ 3.568,00 Municipal."""
    assert [(n["bruto"], n["iss_retido_tomador"]) for n in D.extrair_nfs(nota)] == [(160000.0, False)]


def test_aviso_de_pis_cofins_nao_retidos_nao_apaga_o_iss_retido():
    """Itaguaí, 020001/000646/2026: «PIS/COFINS/CSLL: Não Retidos» era lido como do ISS e a nota saía sem leitura. O OCR ainda troca o ponto de milhar."""
    nota = ("VALOR TOTAL DA NOTA = R$ 387.585,24\nBase de Cálculo (R$) Alíquota (%) Valor do ISS (R$)\n0,00 387.585,24 5,00% 19,379,26 0,00\n"
            "- Retenção PIS/COFINS/CSLL: Não Retidos\n- O ISS desta NFS-e será RETIDO pelo Tomador de Serviço\n")
    n, = D.extrair_nfs(nota)
    assert (n["bruto"], n["iss"], n["iss_retido_tomador"]) == (387585.24, 19379.26, True)
    recolhe = D.extrair_nfs(nota.replace("será RETIDO pelo Tomador de Serviço", "tem data de vencimento do ISS em 10/04/2026"))
    assert not any(x["iss_retido_tomador"] for x in recolhe)


def test_issnet_lido_por_ocr_com_coluna_a_menos_fecha_pela_conta():
    """Duque de Caxias, 020001/003177/2024 (sete retenções, uma some) e 030002/000327/2025 (ISS de 2%)."""
    topo = "Vl. Total dos Serviços | Deduções Base Cálculo Total do ISSQN ISSQN Retido Desconto Condicionado\nR$ {b} R$ 0,00 R$ 0,00 R$ {b} {s} R$ 0,00\nPIS COFINS INSS IRRF CsiL Outras Retenções Vi ISSQN Retido [VI Liquido da Nota Fiscal\n"
    a = topo.format(b="895.410,80", s="Sim") + "R$ 0,00 R$ 19.699,04 | R$ 42.979,72 R$ 0,00 | R$ 44.770,54 R$ 787.961,50"
    n, = D.extrair_nfs(a)
    assert (n["bruto"], n["iss"], n["liquido_nf"], n["iss_retido_tomador"]) == (895410.80, 44770.54, 787961.50, True)
    b = topo.format(b="87.789,40", s="Sim") + "R$ 0,00 R$ 0,00 R$0,00 | R$0,00 | R$0,00 me 0,00 | R$ 1.755,79\nR$ 86.033,61"
    assert D.extrair_nfs(b)[0]["iss"] == 1755.79
    assert not any(x["iss_retido_tomador"] for x in D.extrair_nfs(a.replace("Sim", "Não")))
    assert not [x for x in D.extrair_nfs(a.replace("787.961,50", "787.961,90")) if x["formato"] == "issnet_ocr"]      # não fecha: não se usa


def test_nota_que_diz_nao_retido_nao_conta_como_falta_de_leitura():
    """Cabo Frio, 020001/002717/2025: «ISSQN Retido pelo Tomador: NÃO» contava como nota retida sem leitor."""
    assert not D.nf_menciona_iss_retido("ISSQN Retido pelo Tomador: NÃO\nSituação: Tributada")
    assert D.nf_menciona_iss_retido("Retenção\n2 - Retido pelo Tomador")


def test_reserva_le_a_nota_que_afirma_a_retencao_e_fecha_pela_conta():
    """Nota do Rio lida por OCR, construção com base de 50% (070001/000536/2026), e Cabo Frio «SIM» (020001/002725/2025)."""
    rio = ("Município de Incidência do ISSQN\nR$ 1.598.848,92 . - R$ 799.424,46\nBASE DE CÁLCULO DO ISS DE 50% \nR$ 799.424,46 5,00% Retido pelo Tomador ,\nISSQN Apurado\nR$ 39.971,22\n"
           "IRRF\nR$ 19.186,19\nDescrição Contrib. Sociais - Retidas\n0 - PIS/COFINS/CSLL Não Retidos\nValor Líquido da NFS-e\nR$ 1.539.691,51\n")
    n, = D.extrair_nfs(rio)
    assert (n["bruto"], n["iss"], n["liquido_nf"], n["iss_retido_tomador"]) == (1598848.92, 39971.22, 1539691.51, True)
    assert D._pela_conta(rio.replace("1.539.691,51", "1.539.000,00")) == []
    cabo = "ISSQN Retido pelo Tomador: SIM\nBase Cálculo ISS\n510.804,23\nValor do ISSQN\n25.540,21\n"
    assert D.extrair_nfs(cabo)[0]["iss"] == 25540.21 and D.extrair_nfs(cabo.replace("SIM", "NÃO")) == []


def test_reserva_corrige_um_algarismo_do_iss_pela_base_e_so_um():
    """Itaguaí, 020001/001020/2025: 1.024.286,75 × 5% = 51.214,33 e o OCR leu 51.214,38."""
    nota = "VALOR TOTAL DA NOTA = R$ 1.024.286,75\nValor do ISS (R$)\n0,00 1.024.286,75 5,00% 51.214,38 0,00\n- O ISS desta NFS-e será RETIDO pelo Tomador de Serviço\n"
    assert [(n["bruto"], n["iss"]) for n in D.extrair_nfs(nota)] == [(1024286.75, 51214.33)]
    assert D._pela_conta(nota.replace("51.214,38", "51.299,38")) == []
