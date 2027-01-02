# -*- coding: utf-8 -*-
"""Cláusula × julgado (30/12/2026): cada regra tem um texto que acusa e um que não acusa; cada julgado confere na base do TCU."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from compliance_agent.editais import clausula_julgado as K

LEI = " Este edital segue a Lei 14.133/2021."
CASOS = {
    "rede_credenciada_na_habilitacao": (
        "Qualificação técnica. Comprovação de que a licitante possui rede credenciada de postos de combustíveis apta a atender a frota.",
        "Qualificação técnica. A comprovação da rede credenciada será exigida após a celebração do contrato."),
    "seguro_na_habilitacao": (
        "Qualificação técnica. Apólice de seguro de responsabilidade civil em geral, vigente, no valor mínimo de R$ 200.000,00.",
        "Qualificação técnica. A contratada apresentará apólice de seguro de responsabilidade civil na execução do contrato."),
    "laudo_na_habilitacao": (
        "Qualificação técnica. Apresentar certificado de conformidade ou laudo de ensaio emitido por laboratório acreditado pelo INMETRO.",
        "Qualificação técnica. O primeiro classificado deverá apresentar laudo emitido por laboratório acreditado pelo INMETRO."),
    "boas_praticas_de_fabricacao": (
        "Habilitação técnica. Certificado de Boas Práticas de Fabricação (obrigatório para fabricantes).",
        "Habilitação técnica. Não será exigida a apresentação de Certificado de Boas Práticas de Fabricação e Controle (CBPF)."),
    "registro_no_inpi": (
        "Contratação de sistema de gestão. Como condição de contratação o software deve ser registrado no INPI ou na ABES.",
        "Contratação de sistema de gestão. A contratada dará apoio ao registro do sistema no INPI pelo CONTRATANTE."),
    "tecnica_pesa_demais": (
        "Julgamento por técnica e preço, observada a proporção da proposta técnica de 70% (setenta por cento).",
        "Julgamento por técnica e preço. Serão desclassificadas as propostas técnicas que não obtiverem 70% dos pontos."),
    "consorcio_com_limite_de_empresas": (
        "O consórcio deverá estar limitado a 2 (duas) empresas.",
        "O consórcio deverá estar limitado a 2 (duas) empresas, o que se justifica pelo porte do objeto."),
    "placa_mae_do_fabricante": (
        "A placa mãe deve ser projetada e desenvolvida pelo mesmo fabricante do equipamento ofertado.",
        "A placa mãe deve ser do mesmo fabricante do equipamento ofertado ou projetada em regime de OEM."),
    "laudo_de_ergonomia": (
        "Aquisição de cadeiras. Apresentar laudo de ergonomia, para linha e modelo, conforme a NR-17.",
        "Aquisição de cadeiras. Apresentar laudo de ergonomia, para linha e modelo, conforme a NR-17, ou documento equivalente."),
    "visita_obrigatoria": (
        "Da licitação. A vistoria do local é obrigatória para os licitantes.",
        "Da licitação. A vistoria não é obrigatória. O licitante pode apresentar declaração de que conhece o local."),
    "visita_pelo_responsavel_tecnico": (
        "Habilitação do licitante. A visita deverá ser realizada pelo responsável técnico da empresa.",
        "Habilitação do licitante. A visita deverá ser realizada pelo responsável técnico ou outro preposto."),
    "quadro_permanente_na_proposta": (
        "A licitante deverá possuir em seu quadro permanente, na data prevista para entrega da proposta, engenheiro civil.",
        "A licitante deverá possuir em seu quadro permanente, na data da proposta, engenheiro. O vínculo se prova por outros instrumentos."),
    "certidao_de_protesto": ("Habilitação: certidão negativa de protesto de títulos.", "Habilitação: certidão negativa de falência."),
    "quitacao_no_conselho": (
        "Qualificação técnica: certidão de registro e quitação da licitante no CREA.",
        "A contratada apresentará quitação da ART no CREA durante a execução do contrato."),
    "quitacao_fiscal": (
        "Habilitação fiscal: certidão de quitação de tributos federais.", "Habilitação fiscal: certidão de regularidade com a Fazenda Federal."),
    "cadastro_previo": (
        "Somente poderão participar empresas inscritas no SICAF como cadastradas.",
        "A inscrição no SICAF não constitui condição de participação, nem é obrigatória."),
    "certificacao_iso": (
        "Qualificação técnica: certificado ISO 9001 da licitante.", "Qualificação técnica: atestado. O produto terá certificado ISO 9001."),
    "vinculo_com_fabricante": (
        "Habilitação: o licitante apresentará carta de credenciamento emitida pelo fabricante.",
        "O licitante vencedor apresentará carta de credenciamento emitida pelo fabricante."),
    "revenda_autorizada_da_marca": (
        "O licitante provisoriamente classificado em primeiro lugar deverá apresentar, na fase de habilitação, declaração emitida pela Microsoft que ateste que a empresa é revenda autorizada Microsoft.",
        "O licitante vencedor comprovará, na assinatura do contrato, que é revenda autorizada Microsoft."),
    "impugnacao_ate_o_expediente": (
        "A impugnação poderá ser realizada por forma eletrônica, até às 16 h, através do e-mail funcional.",
        "A impugnação poderá ser realizada por forma eletrônica, até às 23h59, através do e-mail funcional."),
    "atestado_so_de_orgao_publico": (
        "Habilitação: no mínimo 1 (um) atestado de capacidade técnica, fornecido por pessoa jurídica de direito público, para a qual já tenha prestado serviços.",
        "Habilitação: no mínimo 1 (um) atestado de capacidade técnica, fornecido por pessoa jurídica de direito público ou privado."),
    "multa_acima_do_teto": (
        "Na inexecução total, será devida multa compensatória no valor de 50% (cinquenta por cento) do valor do Contrato.",
        "Na inexecução total, multa compensatória de 30% do valor do Contrato; atraso, multa moratória de 0,33% sobre o valor total do contrato."),
    "cooperativa_barrada_pela_assinatura": (
        "Não será permitida a participação de Cooperativas, uma vez que os aditivos necessitariam, obrigatoriamente, da assinatura, e da consequente anuência de todos os cooperados.",
        "Não será permitida a participação de cooperativas, porque o serviço exige subordinação jurídica, pessoalidade e habitualidade."),
    "atestado_de_outro_objeto": (
        "Contratação de cortina de boca de cena. Habilitação: atestado de instalação de sistema de ar-condicionado em bem tombado.",
        "Contratação de empresa para instalação de ar-condicionado. Habilitação: atestado de instalação de sistema de ar-condicionado."),
    "licenca_de_medicamento_em_outra_compra": (
        "Aquisição de cadeira oftalmológica. Habilitação: Alvará Sanitário para a atividade de distribuição ou comercialização de medicamentos.",
        "Aquisição de medicamentos. Habilitação: Alvará Sanitário para a atividade de distribuição ou comercialização de medicamentos."),
    "declaracao_do_fabricante_na_qualificacao": (
        "Para fins de qualificação técnica: a) A CONTRATADA deverá apresentar declaração ou atestado do fabricante ou de seu representante, com "
        "firma reconhecida, comprovando a habilitação e capacidade da empresa em executar a venda e manutenções do objeto;",
        "Qualificação técnica: declaração do fabricante comprovando a capacidade de cobertura da rede satelital ofertada;"),
    "experiencia_sem_interrupcao": (
        "Qualificação técnica: o atestado deverá comprovar experiência de no mínimo 12 (doze) meses, ininterruptos, na execução dos serviços.",
        "Qualificação técnica: o atestado deverá comprovar experiência de no mínimo 12 (doze) meses, sem obrigatoriedade de serem ininterruptos."),
    "raio_maximo_do_deposito": (
        "A cozinha central da licitante deverá estar a um raio de distância máxima de 30 km do campus.",
        "Transporte do entulho do depósito, DMT com distância de 30 km."),
    "garantia_acima_do_teto": (
        "O vencedor comprovará a prestação de garantia no valor correspondente a 50% (cinquenta por cento) do valor total do contrato.",
        "O vencedor comprovará a prestação de garantia no valor correspondente a 5% (cinco por cento) do valor total do contrato."),
    "firma_reconhecida": (
        "Habilitação: procuração com firma reconhecida.", "Habilitação: a firma reconhecida só será pedida se houver dúvida sobre a assinatura."),
    "firma_no_modelo_de_declaracao": (
        "ENTIDADE (nome da entidade com assinatura do seu representante legal com firmas reconhecidas) CARIMBO DA PESSOA JURÍDICA",
        "ENTIDADE (nome da entidade com assinatura do seu representante legal) CARIMBO DA PESSOA JURÍDICA"),
    "recuperacao_judicial": (
        "Não poderão participar licitantes em recuperação judicial.",
        "Não poderão participar licitantes em recuperação judicial, salvo com plano homologado."),
    "certidao_negativa_de_recuperacao": (
        "Certidões negativas de falência e de recuperação judicial expedidas pelos distribuidores da sede.",
        "Certidões negativas de falência e de recuperação judicial. A empresa em recuperação judicial apresentará o plano homologado."),
    "propriedade_de_equipamento": (
        "Habilitação: comprovação de propriedade dos equipamentos.", "Habilitação: declaração de disponibilidade dos equipamentos."),
    "consorcio_vedado": (
        "Não será permitida a participação de consórcio.",
        "Não será permitida a participação de consórcio, tendo em vista a baixa complexidade do objeto."),
    "atestado_da_empresa_no_crea": (
        "Atestado em nome da licitante, devidamente registrado no CREA.", "Atestado do profissional, devidamente registrado no CREA."),
    "registro_no_cra": (
        "Vigilância armada. Habilitação: registro da licitante no Conselho Regional de Administração.",
        "Consultoria. Habilitação: registro da licitante no Conselho Regional de Administração."),
    "numero_minimo_de_atestados": ("Apresentar no mínimo 2 (dois) atestados de capacidade.", "Apresentar um ou mais atestados de capacidade."),
    "indice_de_rentabilidade": (
        "Qualificação econômica: índice de rentabilidade maior ou igual a 1,0.",
        "Qualificação econômica: o índice de rentabilidade ajuda a comparar empresas."),
    "cota_de_aprendizes": (
        "Habilitação: comprovação da cota de aprendizes.", "Habilitação: declaração de que não emprega menor, salvo na condição de aprendiz."),
    "somatorio_vedado": ("Não será admitido o somatório de atestados.", "Será admitido o somatório de atestados."),
    "atestado_com_nota_fiscal": (
        "Os atestados de capacidade técnica deverão vir acompanhados das notas fiscais.", "Em diligência, os atestados de capacidade técnica poderão ser acompanhados das notas fiscais."),
    "capital_integralizado": ("Habilitação: capital social integralizado de 10%.", "Habilitação: capital social mínimo de 10%."),
    "atestado_com_limite_de_tempo": (
        "Atestado de serviço prestado nos últimos 3 (três) anos. Lei 13.303, Lei 13.303.", "Atestado de serviço prestado a qualquer tempo. Lei 13.303, Lei 13.303."),
    "garantia_de_proposta_depois_dos_lances": (
        "Lei 14.133. Pregão no SIGA. Será exigida de todas as licitantes, após o encerramento da fase de lances, a prestação de garantia de proposta de 1%.",
        "Lei 14.133. Pregão no SIGA. A garantia de proposta será apresentada com a proposta. Após o encerramento da fase de lances, haverá negociação."),
    "vinculo_ja_existente": (
        "Habilitação técnica. As comprovações dos profissionais acima se darão através da apresentação de CTPS, contrato de serviços ou demonstração de "
        "participação no quadro social da empresa participante.",
        "Habilitação técnica. O vínculo será comprovado por CTPS, contrato social, contrato de prestação de serviços ou declaração de compromisso de disponibilidade."),
    "galpao_pronto_na_habilitacao": (
        "Em relação à sede ou filial da licitante onde serão executadas as atividades de logística, em virtude do pronto início dos serviços após a "
        "assinatura do contrato, o licitante deverá apresentar a seguinte documentação: licença sanitária.",
        "Habilitação do licitante. A contratada deverá apresentar o seguro do galpão onde serão executados os serviços."),
    "consorcio_registrado_em_cartorio": (
        "As empresas consorciadas apresentarão compromisso público ou particular de constituição do consórcio, subscrito por todas, registrado em "
        "cartório com data anterior a abertura da sessão pública.",
        "O licitante vencedor promoverá, antes da celebração do contrato, a constituição e o registro do consórcio, nos termos do compromisso de "
        "consórcio, registrado em cartório."),
    "consorcio_com_patrimonio_em_dobro": (
        "Lei 14.133/2021. Patrimônio líquido mínimo de 10% do valor estimado por lote para empresas individuais e, no mínimo, 20% para empresas sob "
        "regime de consórcio.",
        "Lei 14.133/2021. Haverá um acréscimo de 20% para o consórcio em relação ao valor exigido para os licitantes individuais."),
    "periferico_do_mesmo_fabricante": (
        "Dois monitores LED 23,8 polegadas do mesmo fabricante do computador, teclado USB.",
        "O teclado deverá ser da mesma marca do fabricante do computador, ou de outra marca desde que faça parte do portfólio."),
    "indices_em_cada_exercicio": (
        "Habilitação: liquidez superior a 1. Os indicadores fixados acima deverão ser atingidos em cada um dos dois últimos exercícios sociais, sob pena de inabilitação.",
        "Habilitação: balanço dos dois últimos exercícios sociais, com índices de liquidez iguais ou superiores a 1 no último exercício."),
    "certificado_so_acreditado_no_inmetro": (
        "Armário: apresentar certificado de conformidade com a ABNT NBR 13.961 emitido por certificadora acreditada pelo INMETRO.",
        "Armário: apresentar certificado de conformidade com a ABNT NBR 13.961 emitido por certificadora acreditada pelo INMETRO ou equivalente."),
    "escritorio_no_local": (
        "Habilitação: a licitante deve possuir escritório no município.", "A contratada deve possuir escritório no município."),
    "tempo_de_experiencia_do_profissional": (
        "Qualificação técnica: engenheiro com no mínimo 5 anos de experiência.", "Qualificação técnica: engenheiro com atestado de serviço semelhante."),
    "tempo_de_registro_no_conselho": (
        "Habilitação: registro no CREA há mais de 2 anos.", "Habilitação: registro no CREA em vigor."),
    "tres_anos_em_terceirizacao": (
        "Postos de trabalho. Comprovar experiência mínima de 3 (três) anos.",
        "Postos de trabalho. Comprovar experiência mínima de 3 (três) anos. A justificativa está no estudo técnico."),
    "pat_na_habilitacao": (
        "Habilitação: comprovante de inscrição no PAT.", "Habilitação: atestado. A contratada fará a inscrição no PAT."),
    "taxa_negativa_vedada": (
        "Gestão de frota. Não será admitida taxa de administração negativa.", "Gestão de frota. Será admitida taxa de administração negativa."),
    "amostra_de_todos": (
        "A amostra será entregue juntamente com a proposta.", "O licitante classificado em primeiro lugar entregará a amostra."),
    "subcontratacao_total": ("É permitida a subcontratação total do objeto.", "Não é permitida a subcontratação total do objeto."),
    "pregao_presencial": (
        "Licitação na modalidade pregão presencial.", "Licitação na modalidade pregão presencial. Justificativa: a forma eletrônica é inviável."),
    "idoneidade_financeira": ("Habilitação: atestado de idoneidade financeira.", "Habilitação: balanço patrimonial."),
    "retencao_por_irregularidade_fiscal": (
        "O pagamento ficará suspenso até a prova de regularidade fiscal.", "O pagamento não será retido por falta de regularidade fiscal."),
    "carona_sem_justificativa": (
        "Órgãos não participantes poderão aderir à ata.", "Órgãos não participantes poderão aderir à ata, com a justificativa do estudo técnico."),
    "certidao_do_contador": (
        "Habilitação: certidão de regularidade profissional do contador.", "Habilitação: balanço assinado por contador."),
    "debito_trabalhista_do_socio": (
        "Habilitação: CNDT da empresa e de seu sócio majoritário.", "Habilitação: CNDT da empresa."),
    "infracao_trabalhista": (
        "Habilitação: certidão negativa de infrações trabalhistas.", "Habilitação: certidão negativa de débitos trabalhistas."),
    "registro_cadastral_obrigatorio": (
        "Habilitação: apresentar certificado de registro cadastral.", "Habilitação: documentos, que o certificado de registro cadastral poderá substituir."),
    "qualidade_de_software": ("Habilitação técnica: certificado CMMI nível 3.", "A contratada seguirá práticas do CMMI."),
    "visita_coletiva": (
        "Os licitantes farão visita técnica coletiva no dia 10.", "Os licitantes agendarão a visita técnica em qualquer dia útil."),
    "distancia_da_oficina": (
        "Manutenção de veículos. A oficina ficará a uma distância máxima de 20 km.",
        "Manutenção de veículos. A oficina ficará a uma distância máxima de 20 km, tendo em vista o custo do deslocamento."),
    "so_vinculo_empregaticio": (
        "Qualificação técnica: comprovar vínculo empregatício do engenheiro.",
        "Qualificação técnica: comprovar vínculo empregatício do engenheiro. Vale também contrato de prestação de serviço."),
    "indice_contabil_fora_do_usual": (
        "Habilitação: índice de liquidez geral igual ou superior a 1,5.", "Habilitação: índice de liquidez geral igual ou superior a 1,0."),
    "assistencia_tecnica_local": (
        "Habilitação: declarar que possui assistência técnica no Rio de Janeiro.", "A contratada deve possuir assistência técnica no Rio de Janeiro."),
    "mais_de_um_conselho": (
        "Habilitação: registro da empresa no CREA e no CRA.", "Habilitação: registro da empresa no CREA ou no CAU."),
    "irpj_csll_no_bdi": (
        "Composição do BDI: IRPJ 1,20 %, CSLL 1,08 %.", "Composição do BDI: ISS 5,00 %. Retenção na fonte de IRPJ 1,20 %."),
    "inexequivel_sem_ouvir": (
        "Lei 14.133/2021. Será desclassificada a proposta com valor inferior a 75% do orçado.",
        "Lei 14.133/2021. Será desclassificada a proposta com valor inferior a 75% do orçado, se o licitante não demonstrar a exequibilidade."),
    "administracao_contratada": (
        "A contratada receberá taxa de administração de 10% sobre o custo dos serviços.",
        "Vale-alimentação: taxa de administração sobre a despesa com cartão."),
    "pagamento_antecipado_sem_garantia": (
        "O pagamento será antecipado em 30%.", "O pagamento será antecipado em 30%, contra seguro-garantia de igual valor."),
    "preco_irreajustavel_em_continuado": (
        "Serviço contínuo de limpeza. Os preços são fixos e irreajustáveis.",
        "Serviço contínuo de limpeza. Os preços são fixos e irreajustáveis por doze meses. Depois há reajuste pelo IPCA."),
    "indicacao_de_terceirizado": (
        "Mão de obra terceirizada. A empresa contratará os empregados indicados pela Secretaria.",
        "Mão de obra terceirizada. A empresa alocará os empregados no local indicado pela Secretaria."),
    "licenca_ambiental_na_habilitacao": (
        "Qualificação técnica. A empresa deverá comprovar possuir Licença Ambiental de Operação.",
        "Qualificação técnica. A empresa apresentará declaração de disponibilidade da Licença Ambiental de Operação."),
    "credenciamento_nos_bombeiros": (
        "Lei 14.133/2021. A licitante também deverá apresentar comprovação de estar credenciada no Corpo de Bombeiros.",
        "Lei 14.133/2021. Habilitação: o gerenciador desta ata de preços registrados é o Corpo de Bombeiros."),
    "epeat_sem_equivalente": (
        "Lei 14.133/2021. O equipamento terá certificação EPEAT Gold.", "Lei 14.133/2021. O equipamento terá certificação EPEAT ou equivalente."),
    "so_produto_nacional": (
        "Os produtos deverão ser de fabricação nacional.", "Haverá margem de preferência para produtos exclusivamente de fabricação nacional."),
    "alvara_na_habilitacao": (
        "Habilitação: alvará de localização e funcionamento.", "Habilitação: alvará de funcionamento da vigilância sanitária."),
    "copia_autenticada_em_cartorio": (
        "Habilitação: cópia dos documentos, autenticada em cartório.", "Habilitação: cópia autenticada em cartório ou por servidor da comissão."),
    "atestado_acima_da_metade": (
        "Atestado de fornecimento de no mínimo 60% do quantitativo.", "Atestado de fornecimento de no mínimo 50% do quantitativo."),
    "impugnacao_so_presencial": (
        "A impugnação será recebida somente no protocolo da sede.", "A impugnação será recebida somente no protocolo da sede ou por e-mail."),
    "cadastro_para_baixar_edital": (
        "A retirada do edital será feita mediante cadastro da empresa.", "A retirada do edital não depende de cadastro."),
    "suspensao_alem_do_ente": (
        "Não participam da licitação: empresas suspensas por qualquer órgão da Administração Pública.",
        "Fica fora da licitação a empresa suspensa por qualquer órgão do Estado do Rio de Janeiro."),
    "visto_no_conselho_local": (
        "Habilitação: registro no CREA, com visto do CREA-RJ.", "Habilitação: registro no CREA; o visto do CREA-RJ é para a assinatura do contrato."),
}


def _ids(texto):
    return [a["regra"] for a in K.cruzar(texto + LEI, ano=2027)]


def test_toda_regra_tem_caso():
    assert {r.id for r in K.REGRAS} == set(CASOS) and len(K.REGRAS) == len(CASOS)


@pytest.mark.parametrize("regra", list(CASOS))
def test_regra_acusa_e_nao_acusa(regra):
    acusa, livre = CASOS[regra]
    assert regra in _ids(acusa)
    assert regra not in _ids(livre)


def test_casos_lidos_no_acervo():
    """Trechos reais de 2025 e 2026 que a primeira versão perdeu ou acusou à toa."""
    assert "quadro_permanente_na_proposta" in _ids("O profissional que na data da licitação a empresa LICITANTE deva possuir em seu quadro permanente.")
    assert "quadro_permanente_na_proposta" in _ids("Possuir em seu quadro permanente, na data prevista para entrega da Proposta Técnica, jornalista. " + "X. " * 400
                                                   + "O contrato de prestação de serviço será assinado em dez dias.")
    assert "quitacao_no_conselho" in _ids("A empresa contratada deverá apresentar, na data prevista para a entrega da proposta, certidão de registro e quitação no CRN.")
    assert "visita_obrigatoria" not in _ids("As licitantes poderão realizar vistoria, de forma não obrigatória, para auxiliar a proposta.")
    assert "atestado_com_nota_fiscal" not in _ids("Documentos anexados no processo de pagamento, devidamente atestado e juntamente com os exigidos no contrato.")
    assert "consorcio_vedado" not in _ids("As consorciadas não poderão participar da licitação isoladamente, nem por mais de um consórcio.")
    r = K.cruzar("A visita ao local é condição básica obrigatória para os licitantes. " + "X. " * 90 + "A visita não é obrigatória, só recomendada." + LEI, ano=2026)
    assert [a["contraditorio"] for a in r if a["regra"] == "visita_obrigatoria"] == [True]


def test_edital_da_prefeitura_com_cnpj_do_estado():
    timbre = "PREFEITURA DA CIDADE DO RIO DE JANEIRO Secretaria Municipal de Conservação "
    assert K.da_prefeitura(timbre * 3) and not K.da_prefeitura("Certidão da Prefeitura da Cidade do Rio de Janeiro. Estado do Rio de Janeiro.")


def test_tempo_vale_o_julgado_aplicavel_mais_antigo():
    js = (K.Julgado("890/2007-Plenário", "2007-05-16"), K.Julgado("1064/2026-Plenário", "2026-04-29", "14.133"))
    def q(**k):
        r = K.no_tempo(js, **k)
        return r["quando"], r["julgado"] and r["julgado"].citacao
    assert q(ano=2025) == ("posterior_ao_julgado", "890/2007-Plenário")
    assert q(data="2007-05-15") == ("anterior_ao_julgado", "890/2007-Plenário")
    assert q(ano=2006) == ("anterior_ao_julgado", "890/2007-Plenário")
    assert q(ano=2007)[0] == "mesmo_ano"
    assert q()[0] == "sem_data"
    so_nova = js[1:]
    assert K.no_tempo(so_nova, ano=2027, lei="8.666") == {"quando": "sem_julgado_da_lei", "julgado": None}
    assert K.no_tempo(so_nova, data="2026-01-10", lei="14.133")["quando"] == "anterior_ao_julgado"


def test_ano_e_lei_saem_do_edital():
    assert K.ano_do_edital("42498600000171-1-001262/2026") == 2026 and K.ano_do_edital("") is None
    assert K.lei_do_edital("Lei 13.303/2016 e 13.303, cita a 14.133") == "13.303" and K.lei_do_edital("sem lei") == ""


def test_sumulas_do_tce_rj_conferem_com_o_portal_do_tribunal():
    base = Path(K.__file__).resolve().parent.parent / "knowledge" / "sumulas_tcerj.json"
    oficiais = {f"Súmula TCE-RJ {s['numero']}": s["sessao"] for s in json.loads(base.read_text(encoding="utf-8"))["sumulas"] if not s["cancelada"]}
    citadas = {j for r in K.REGRAS for j in r.julgados if "TCE-RJ" in j.citacao}
    assert len(citadas) >= 10 and all(oficiais[j.citacao] == j.data for j in citadas)


_LEI_LIDA_NO_PLANALTO = {                   # texto conferido em 30/12/2026; sancionada em 1º/4/2021
    "Lei 14.133/2021, art. 15, § 1º",       # «acréscimo de 10% a 30% sobre o valor exigido de licitante individual»
    "Lei 14.133/2021, art. 9º, I",          # «a) comprometam, restrinjam ou frustrem o caráter competitivo do processo licitatório»
    "Lei 14.133/2021, art. 156, § 3º",      # «nem superior a 30% (trinta por cento) do valor do contrato»
    "Lei 14.133/2021, art. 67, II",         # «capacidade operacional na execução de serviços similares» (texto da Câmara dos Deputados)
    "Lei 13.303/2016, art. 58, II",         # «restrita a parcelas do objeto técnica ou economicamente relevantes» (idem; sanção em 30/6/2016)
    "Lei 14.133/2021, art. 67, § 5º",       # «em períodos sucessivos ou não, por um prazo mínimo, que não poderá ser superior a 3 (três) anos» (idem)
    "Lei 14.133/2021, art. 98",             # «até 5% [...] majoração desse percentual para até 10%» (PDF da Câmara dos Deputados)
}


def test_cada_julgado_confere_na_base_oficial():
    base = Path(__file__).resolve().parent.parent / "data" / "tcu_juris.db"
    if not base.exists():
        base = Path.home() / "JFN" / "data" / "tcu_juris.db"
    if not base.exists():
        pytest.skip("tcu_juris.db só existe na VM-1")
    con = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
    for j in {j for r in K.REGRAS for j in r.julgados}:
        if j.citacao.startswith("Súmula TCE-RJ"):
            continue        # conferida em test_sumulas_do_tce_rj
        if j.citacao in _LEI_LIDA_NO_PLANALTO:
            continue
        if j.citacao.startswith("PGE-RJ"):
            continue        # orientação da PGE: texto e data lidos em SEI-080002/002365/2025 (docs. 137107649 e 138085588)
        if j.citacao.startswith("Súmula TCU"):
            assert con.execute("SELECT 1 FROM tcu_sumula WHERE numero = ? AND vigente = 'true'", (j.citacao.split()[-1],)).fetchone(), j
            continue
        numero, ano, orgao = re.fullmatch(r"(\d+)/(\d{4})-(Plenário|Primeira Câmara|Segunda Câmara)", j.citacao).groups()
        datas = {d for (d,) in con.execute("SELECT data_sessao FROM tcu_acordao_existencia WHERE numero = ? AND ano = ? AND colegiado = ?",
                                           (numero, ano, orgao))}
        assert "/".join(reversed(j.data.split("-"))) in datas, (j, datas)


@pytest.mark.parametrize("regra, trecho", [
    ("visto_no_conselho_local", "Habilitação: sediado em outro Estado, será necessário o visto do CREA-RJ/CAU-RJ apenas no momento da contratação."),
    ("visto_no_conselho_local", "Habilitação: registro no CREA, apresentando o Visto do Conselho Regional respectivo, conforme áreas prevista no Contrato."),
    ("visto_no_conselho_local", "Habilitação: registro no CREA (visto no CREA-RJ na contratação, se sediado em outro estado)."),
    ("suspensao_alem_do_ente", "Licitação de testes: a suspensão dos testes por qualquer motivo, e por qualquer órgão, será notificada."),
    ("infracao_trabalhista", "Habilitação: os interessados poderão optar por apresentar a certidão negativa de ilícitos trabalhistas em vez da declaração."),
    ("qualidade_de_software", "Qualificação técnica: quantitativos pelo consumo médio mensal (CMM)."),
    ("visita_coletiva", "O licitante levará o Atestado de Visita Técnica, para assinatura conjunta com o servidor."),
    ("so_vinculo_empregaticio", "Licitante: apresentará, no início dos serviços, a relação nominal e a comprovação do vínculo empregatício."),
    ("certidao_do_contador", "Habilitação: croquis e boletim de perfuração de tirantes ou DHP's, caso aplicável."),
    ("distancia_da_oficina", "Manutenção de veículos. Oficina de canteiro. Transporte para uma distância de 101 a 250km."),
])
def test_trechos_reais_da_terceira_leva_que_nao_acusam(regra, trecho):
    assert regra not in {a["regra"] for a in K.cruzar(trecho, ano=2027)}


def test_o_cabecalho_da_lista_diz_a_fase():
    lista = " 11.3.1.1. Alvará de Funcionamento válido no município; 11.3.1.2. Licença Sanitária."
    assert not _ids("11. Habilitação dos licitantes. 11.3.1. A licitante que se sagrar vencedora deverá apresentar para fins de assinatura de contrato:" + lista)
    assert "alvara_na_habilitacao" in _ids("11.3. Para fins de contratação, a vencedora assina a ata. 11.3.1. Documentos de habilitação:" + lista)


def test_pagamento_antecipado_e_proposta_barata_ignoram_o_que_nao_e_clausula():
    """Trechos reais de 30/12/2026: verba do empregado, modelo de mercado, título solto e nota técnica abaixo do mínimo."""
    for frase in ("O pagamento antecipado das verbas aos empregados é condição para o início dos deslocamentos.",
                  "Entre os modelos praticados pelo mercado destaca-se o pagamento anual antecipado da apólice.",
                  "46 antecipação de pagamento."):
        assert "pagamento_antecipado_sem_garantia" not in _ids(frase), frase
    assert "inexequivel_sem_ouvir" not in _ids(
        "Lei 14.133/2021. Serão desclassificadas as licitantes cuja Nota Técnica for inferior a 70 pontos, "
        "bem como as que obtiverem pontuação inferior a 50% do máximo.")


def test_pagamento_condicionado_a_regularidade_fiscal_e_a_contradicao():
    """Trecho real (103 editais em 30/12/2026): a regra só procurava «retido» e «suspenso», e dava zero falso."""
    clausula = "14.2 O pagamento fica condicionado que o proponente atenda todas as condições de habilitação no que diz respeito à regularidade Fiscal. "
    normal = "Havendo a efetiva execução do objeto, os pagamentos serão realizados normalmente, até que se decida pela rescisão."
    achado = {x["regra"]: x for x in K.cruzar(clausula, ano=2025)}["retencao_por_irregularidade_fiscal"]
    assert not achado["contraditorio"]
    achado = {x["regra"]: x for x in K.cruzar(clausula + normal, ano=2025)}["retencao_por_irregularidade_fiscal"]
    assert achado["contraditorio"]
    assert "retencao_por_irregularidade_fiscal" not in _ids(normal)


def test_paragrafo_de_paginas_so_a_vizinhanca_conta():
    """AgeRio 003152/2026: o item cita súmula e exercício muito adiante, na mesma «frase», e a cláusula sumia."""
    from compliance_agent.editais.clausula_julgado import cruzar
    clausula = "Habilitação técnica do licitante: comprovação de 12 meses de consultoria, nos últimos 5 (cinco) anos, mediante atestado"
    enche = ", item de texto corrido que nunca termina" * 60
    longe = f"{clausula}{enche}, conforme a Súmula 263 do TCU e o balanço do exercício"
    perto = f"{clausula}, conforme a Súmula 263 do TCU{enche}"
    ids = [{a["regra"] for a in cruzar(t, ano=2026)} for t in (longe, perto)]
    assert "atestado_com_limite_de_tempo" in ids[0] and "atestado_com_limite_de_tempo" not in ids[1]


def test_licenca_ambiental_na_habilitacao_dois_lados():
    from compliance_agent.editais.clausula_julgado import cruzar
    ini = "4.4. A aptidão técnico-operacional do licitante será demonstrada por atestado. "
    acusa = ini + "4.5. A empresa deverá comprovar possuir Licença Ambiental de Operação para fabricação de artefatos de cimento."      # DER 001753/2025
    salva = (ini + "Caso haja armazenamento temporário de resíduos, apresentar a licença de operação ambiental do local.",               # UERJ 001672/2025
             ini + "7.4.2 Apresentar licença ambiental, conforme Decreto Estadual nº 44.820.")                                           # 002095/2025
    tem = [any(a["regra"] == "licenca_ambiental_na_habilitacao" for a in cruzar(t, ano=2025)) for t in (acusa, *salva)]
    assert tem == [True, False, False]


def test_edital_da_prefeitura_sem_timbre_e_edital_do_estado_com_timbre():
    """003667/2026 (Prefeitura) não traz o timbre no texto; 001015/2026 (Estado) cita a Prefeitura e o SIGA."""
    assert K.da_prefeitura("Conforme o RGCAF e o CODESP. Decreto Rio nº 23.445/2003. Controladoria Geral do Município.")
    assert not K.da_prefeitura("Prefeitura da Cidade do Rio de Janeiro. " * 3 + "Pregão no SIGA. SEI-080002/002365/2025. " * 3)


def test_monitores_iguais_entre_si_nao_e_marca_do_computador():
    t = "Deverão ser entregues 02 (duas) unidades de monitores, do mesmo modelo, do mesmo fabricante, para cada computador;"
    assert not [a for a in K.cruzar(t, data="2026-05-01") if "periferico_do_mesmo_fabricante" in a.values()]


def test_atestado_de_outro_objeto_na_estatal_e_tema_repetido():
    """CEASA 001262/2026 pede brigadista para dedetizar e segue a Lei 13.303; tema que o edital repete é assunto dele."""
    pede = "Habilitação: atestado que comprove ter executado serviços por meio de equipe de brigadistas particulares. "
    lei = "Este edital segue a Lei 13.303/2016. "
    tem = [any(a["regra"] == "atestado_de_outro_objeto" for a in K.cruzar(t, ano=2026))
           for t in (lei + "Serviço de controle de vetores. " + pede, lei + pede + "Os brigadistas usarão uniforme. " * 5)]
    assert tem == [True, False]


def test_licenca_de_medicamento_poupa_quem_compra_medicamento_ou_aceita_insumos():
    """Bombeiros 000425/2025 chama de «saneantes» uma lista de MEDICAMENTO USO HUMANO; a SES escreve «medicamentos/insumos» para fralda."""
    pede = "Habilitação: Alvará Sanitário para produção, armazenamento, distribuição ou comercialização de medicamentos"
    tem = [any(a["regra"] == "licenca_de_medicamento_em_outra_compra" for a in K.cruzar(t, ano=2026))
           for t in ("Insumos de esterilização. " + pede + ".", "Aquisição de fraldas. " + pede + "/insumos.",
                     "Aquisição de saneantes. " + "Item: MEDICAMENTO USO HUMANO, solução. " * 13 + pede + ".")]
    assert tem == [True, False, False]


def test_garantia_acima_do_teto_poupa_antecipacao_grande_vulto_e_subcontratacao():
    for t in ("Além da garantia contratual, a contratada entregará uma garantia contratual complementar de 50% (cinquenta por cento) do valor total da contratação.",
              "Em grande vulto, o percentual de garantia poderá chegar a 30% do valor inicial do contrato.",
              "Da garantia: é permitida a subcontratação parcial, até o limite de 50% (cinquenta por cento) do valor total do Contrato."):
        assert not [a for a in K.cruzar(t, ano=2026) if a["regra"] == "garantia_acima_do_teto"], t


def test_garantia_de_50_no_tr_e_2_na_minuta_sai_como_contradicao():
    """Santa Cabrini, SEI-210002/001766/2024."""
    tr = "O vencedor comprovará a prestação de garantia no valor correspondente a 50% (cinquenta por cento) do valor total do contrato. "
    minuta = "10.1 O Contrato conta com garantia de execução, nos moldes do artigo 96 da Lei nº 14.133/2021, correspondente a 2% (dois por cento) de seu valor anual."
    sai = [next(a for a in K.cruzar(t, ano=2026) if a["regra"] == "garantia_acima_do_teto")["contraditorio"] for t in (tr, tr + minuta)]
    assert sai == [False, True]


def test_somatorio_vedado_le_somatoria_e_acervos():
    for t in ("Não serão admitidos atestados parciais ou de obras inacabadas ou ainda somatória de atestados para compor a área solicitada.",
              "Fica vedado o somatório de acervos técnicos individualizados para compor números de paradas."):
        assert [a for a in K.cruzar(t, ano=2026) if a["regra"] == "somatorio_vedado"], t
    assert not [a for a in K.cruzar("Será admitido o somatório de atestados.", ano=2026) if a["regra"] == "somatorio_vedado"]


def test_clausula_so_no_estudo_de_outra_licitacao_sai_marcada():
    """000213/2026: o estudo do Programa Sentinela cobre 7 licitações; a cadeira não é do pregão das câmeras."""
    from compliance_agent.editais.clausula_julgado import _fora_do_edital
    capa = "Edital de câmeras. Termo de Referência 122909351 SEI SEI-150001/008423/2025 / pg. 1 "
    cadeira = "Certificado de conformidade emitido por organismo acreditado pelo INMETRO."
    no_estudo = capa + cadeira + " Estudo Técnico Preliminar 102208790 SEI SEI-150001/006440/2025 / pg. 136 "
    assert _fora_do_edital(no_estudo, cadeira)
    assert _fora_do_edital(capa + cadeira + " Estudo Técnico Preliminar 102208790 SEI SEI-150001/008423/2025 / pg. 9 ", cadeira)
    assert not _fora_do_edital(no_estudo + cadeira + " Termo de Referência 122909351 SEI SEI-150001/008423/2025 / pg. 40 ", cadeira)
    assert not _fora_do_edital("Edital sem rodapé. " + cadeira, cadeira)
