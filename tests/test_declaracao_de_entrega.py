# -*- coding: utf-8 -*-
"""A prova de entrega mora no TEXTO, não no título — e o modo verbal decide qual é prova.

`fases.classificar` decide a fase pelo TÍTULO, e o título destes documentos não anuncia execução
nenhuma: "Ofício - NI 196/2024", "Correspondência Interna - NA 163", "Anexo ANS". Medido em
2026-08-05 sobre os **319 processos** com `F_EXECUCAO_SEM_EVIDENCIA` — o maior achado do acervo,
quase metade dos 667 — **69 (21,6%) trazem no TEXTO a afirmação de que o objeto foi entregue**.

O caminho errado estava à mão: uma primeira medida deu **93% de "atesto"** numa amostra de 60, e
quase todo esse 93% era *"ATESTO e CERTIFICO a regularidade da **liquidação da despesa**"* — o
servidor certificando o ATO financeiro, não que a coisa chegou. Tratar os dois como o mesmo
esvaziaria o maior achado do acervo com prova que não é prova.
"""
from __future__ import annotations

from compliance_agent.processo_360 import (_RX_ENTREGA_AFIRMADA as SIM,
                                           _RX_ENTREGA_NAO_AFIRMADA as NAO)


def _declara(texto: str) -> bool:
    m = SIM.search(texto)
    if not m:
        return False
    janela = texto[max(0, m.start() - 130):m.end() + 130]
    return not NAO.search(janela)


AFIRMAM = [
    # atesto de recebimento de bem, na unidade que recebeu
    "Atestamos o recebimento, em 04/2024, dos kit material escolar conforme quantidades e "
    "especificações contratadas.",
    # a PGE LENDO os autos: a NF atestada por dois servidores (art. 90, §3º, Lei Est. 287/79)
    "na Nota Fiscal nº 894 (101360976), assinada por dois servidores, em conformidade com a "
    "exigência do art. 90, §3º, da Lei Estadual nº 287/79, que confirma que o serviço foi "
    "prestado a contento.",
    "ATESTAMOS, que os serviços foram prestados a contento e cumpre informar que não foi "
    "identificada glosa no período.",
    "Considerando que os serviços foram prestados a contento, tendo sido analisada toda a "
    "documentação juntada aos autos.",
    # as formas da UERJ/HUPE, Ceasa e Fundação Saúde (26/12/2026: 962 processos críticos, estas frases sem leitura)
    "no valor de R$ 1.620,00 (mil seiscentos e vinte reais), com o recebimento devidamente atestado por dois "
    "servidores, referente à Nota de Empenho nº 2025NE01234",
    "Ao DRTC, Atestamos que os materiais constantes na NF 28320 foram recebidos em condições satisfatórias.",
    "encaminhamos a Nota Fiscal abaixo, devidamente atestada, referente a entrega realizada no HEMORIO para "
    "consumo da unidade.",
    "pagamento das Notas Fiscais presentes no anexo (101747965), devidamente atestadas, em favor da empresa "
    "referente aos serviços prestados para a manutenção",
    "Programação de pagamento referente a(s) NF(s) 4125, atestado por dois servidores, conforme processo SEI",
    # Degase, Ceasa e SES (26/12/2026, os 259 que ainda seguiam críticos)
    "DIVISÃO FINANCEIRA / COAFI / DEGASE Nota Fiscal atestada pelos Servidores F. de Carvalho e R. dos Santos.",
    "ATESTADO DE RECEBIMENTO DE MATERIAL Atestamos a nota fiscal Nº 1876 referente ao Licenciamento",
    "a Nota Fiscal nº 1876, emitida pela referida empresa, com a devida atestação visando análise",
    "Encaminho a Nota fiscal atestada, para liquidação de pagamento.",
    "ATESTO O FORNECIMENTO E/OU PRESTAÇÃO DE SERVIÇOS CONSTANTES DO PRESENTE DOCUMENTO.",
    "Em 09 de janeiro de 2026, foram recebidas 12 (doze) unidades de viaturas 4x4, objeto do Contrato nº 032/2025",
    "ATESTADO DE REALIZAÇÃO DOS SERVIÇOS Atestamos que os serviços do mês de Novembro de 2025",
    "Atestamos Para os devidos Fins Que os SERVIÇOS Prestados Foram Realizados Em Condições Satisfatórias",
    "pagamento do boleto nº 25/38287093 (95502347), devidamente atestado, em favor da empresa",
    "Retorno o presente processo, informando que a prestação de contas foi contabilizada nesta data",
    # UERJ, Seap, Fundação Saúde, Seiop e Cehab (26/12/2026, os 104 que restavam)
    "PROGRAMAÇÃO DE PAGAMENTO REFERENTE À NF. 24832, ATESTADO POR 2 SERVIDORES, CONFORME PROCESSO de aquisição",
    "Valor Líquido ATESTO AEXECUÇÃO DOS SERVIÇOS. 4.550.449,39 Outras Informações conforme medição nº21",
    "Documento Validade Indexador ATESTO DA NF 104720247 CND-RFB 31/12/2025",
    "Retorno processo após inclusão da invoice devidamente atestada, conforme anexo 120225924.",
    "material recebido nesta unidade em condições satisfatória e devidamente atestada por 02 (dois) servidores",
    "RELATÓRIO DE COMPROVAÇÃO DE EXECUÇÃO DE SERVIÇO Atestamos por meio da nota fiscal nº 42499",
    "VALOR MEDIDO: ACUMULADO: SALDO A REALIZAR: R$ 27.354,38 R$ 27.354,38 R$ 34.523.476,44",
    "DESCRIÇÃO DO SERVIÇO UNID QUANTIDADES 1 CONTRATADA 21°MED ACUMULADA SALDO",
    "À 04-DAF, Considerando o atesto emitido pela Equipe de Fiscalização na Nota Fiscal n.º 49",
    # Seas, UERJ, PCERJ e Seeduc (26/12/2026, os 90 que restavam)
    "Atestamos que o fornecimento de bens constantes na nota fiscal doc nº 129145535, referente ao Contrato n.º "
    "029/2025, firmado entre a Secretaria e a empresa W. S.A., CNPJ 30.376.144/0001-08, que tem como objeto aquisição "
    "de embarcações. que foram entregues conforme as especificações contidas no Termo de Referência",
    "SERVIÇOS/MAT PRESENTE FATURA Dea ln ra aa FORAM PRESTADOS SATISEAORIAMENTE",
    "constantes do documento foram prestados/entregue(s) em condições satisfat Data 14",
    "antas do presente doca foram prestados/entregue condições sa isfatõgas. Data",
    "após a manifestação dos Fiscais do Contrato, que atestaram (138586411) a regularidade da prestação do serviço",
    "Retorno o processo após devido ateste na Invoice, anexada no documento 140228443.",
    "informamos que o tombamento e incorporação dos bens foram concluídos",
    "OCORRÊNCIAS: Foi entregue 1 (uma) guarita em fibra de vidro",
    "servidores abaixo ( Gestor ) e ( Fiscal ) , ATESTAM, para os devidos fins, que a SEEDUC ocupa o imóvel situado à",
]

NAO_AFIRMAM = [
    "Solicitando providenciar o ateste da Invoice, por dois servidores, declarando que o material foi comprado",
    "20 CARIMBO DE ATESTO DO DANFE OU NF ELETRONICA? X 21 NOTAS FISCAIS DENTRO DA VIGENCIA",
    "DECLARO QUE RECEBI OS VOLUMES DESTE CONHECIMENTO EM PERFEITO ESTADO PELO QUE DOU POR CUMPRIDO",
    # instrução de como juntar papéis e atestado de habilitação: não dizem que a coisa chegou
    "Nota Fiscal ou documento equivalente atestada pelos fiscais, Certidões Negativas conforme Contrato",
    "Atestado de Capacidade Técnica emitido em favor da licitante",
    "O pagamento será feito mediante apresentação do atestado de realização dos serviços pelo fiscal",
    "a prestação de contas dos recursos vinculados aos projetos será feita ao fim da vigência",
    "Atesto ter recebido e conferido (quantidade e numeração) das etiquetas de tombamento",
    # atesto do ATO financeiro — 93% da primeira amostra, e não diz nada sobre a entrega
    "Em prosseguimento, face da análise precedida, ATESTO e CERTIFICO a regularidade da "
    "liquidação da despesa, em favor de Fundo Municipal de Saúde.",
    # a PGE PERGUNTANDO, logo antes de registrar a ausência
    "deve ser informado se o serviço foi prestado adequadamente, uma vez que, a despeito da "
    "ausência de cobertura contratual, houve execução.",
    # doutrina do TAC no Parecer 1994: descreve o que o atesto SERIA
    "atesto na nota fiscal e/ou fatura correspondente, por representante da Administração "
    "Pública, da(s) parcela(s) executada(s), reconhecendo que um determinado serviço foi "
    "prestado ou algum bem foi entregue, ainda que sem cobertura contratual válida.",
    # checklist: a exigência, não o cumprimento dela
    "atestação na nota fiscal e/ou fatura correspondente, por fiscal do contrato, da(s) "
    "parcela(s) executada(s), reconhecendo que o serviço foi prestado ou o bem foi entregue.",
    # item de checklist impresso: a pergunta, com as duas caixas ao lado
    "A primeira via da nota fiscal ou documento equivalente está devidamente atestada por dois servidores "
    "público; SIM ( X ) NÃO ( )",
    # cláusula de pagamento e texto padrão de TAC: condição e fórmula, não o ato de quem recebeu
    "O pagamento será efetuado em 30 dias, mediante apresentação da nota fiscal devidamente atestada por dois "
    "servidores.",
    "serviço prestado e comprovado através da apresentação das notas fiscais devidamente atestadas, referente "
    "ao período especificado no quadro abaixo",
    "O processo foi devolvido porque a nota fiscal não foi devidamente atestada por dois servidores.",
    # o atesto da Seas pela metade, o carimbo negado, a ocorrência em branco e a exigência de uso
    "Atestamos que o fornecimento de bens constantes na nota fiscal será pago em parcela única",
    "Os serviços não foram prestados em condições satisfatórias",
    "OCORRÊNCIAS: ____ Foi entregue notificação à contratada",
    "Solicito o tombamento e incorporação dos bens adquiridos",
    "Deverá o fiscal informar se a SEEDUC ocupa o imóvel locado",
    # vantajosidade "atestada" em planilha de preço não é recebimento
    "ratificamos a vantajosidade atestada na planilha comparativa de custos em anexo.",
]


def test_declaracao_de_entrega_afirmada_e_reconhecida():
    for texto in AFIRMAM:
        assert _declara(texto), f"deveria reconhecer a entrega: {texto[:70]}"


def test_atesto_do_ato_financeiro_e_norma_nao_valem_como_entrega():
    for texto in NAO_AFIRMAM:
        assert not _declara(texto), f"não afirma entrega, mas passou: {texto[:70]}"


def test_frase_de_norma_antes_nao_esconde_a_declaracao_depois(tmp_path, monkeypatch):
    """O mesmo documento traz a cláusula e, adiante, o atesto: vale o atesto."""
    from compliance_agent import processo_360 as P
    norma = "deve ser informado se o serviço foi prestado adequadamente. " + "x " * 200
    monkeypatch.setattr(P, "_texto_de", lambda pasta, d: norma + "Atestamos o recebimento dos kits em 04/2024.")
    achou = P._declaracao_de_entrega(tmp_path, [{"titulo": "Despacho 1"}])
    assert achou and "Atestamos o recebimento" in achou["trecho"]


def test_repasse_so_a_ente_publico_nao_e_servico_sem_atesto(tmp_path, monkeypatch):
    """Fundo a fundo não tem entrega a atestar; basta um credor privado para a regra voltar a cobrar."""
    import sqlite3

    from compliance_agent import processo_360 as P
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE ob_orcamentaria_siafe (processo TEXT, credor TEXT, numero_ob TEXT DEFAULT '2024OB1',
            status TEXT DEFAULT 'Contabilizado', status_envio TEXT DEFAULT 'Processado e Pago', gd TEXT);
        CREATE TABLE empresas_cadastro (cnpj_basico TEXT, natureza_cod TEXT);
        INSERT INTO empresas_cadastro VALUES ('11111111','1333'), ('22222222','2062');
        INSERT INTO ob_orcamentaria_siafe (processo, credor) VALUES
            ('SEI-080001/000001/2024','11111111000100'), ('SEI-080001/000002/2024','11111111000100'),
            ('SEI-080001/000002/2024','22222222000100');
    """)
    con.commit(); con.close()
    monkeypatch.setattr(P, "_DB", db)
    P._e_ente_publico.cache_clear()
    assert P._so_transferencia_publica("080001/000001/2024")
    assert P._so_transferencia_publica("SEI-080001/000001/2024")
    assert not P._so_transferencia_publica("080001/000002/2024")
    assert not P._so_transferencia_publica("080001/000003/2024")      # sem OB na base: nada se afirma
    P._e_ente_publico.cache_clear()


def test_peca_de_execucao_no_titulo_e_reconhecida_e_a_que_nao_prova_nao():
    from compliance_agent.processo_360 import _prova_no_titulo as p
    for t in ("Folha de Ponto Individual/Folha de Frequência (83239919)", "Relatório de Produção - CLÍNICA X (80385297)",
              "Anexo Guia de Recebimento INEA - N° 10/2025 (120512550)", "Comprovante de entrega (89860550)",
              "Nota Fiscal - NF e Acompanhamento de Fiscalização (89889684)", "Nota Fiscal - NF e Recebimento de Material (130843805)",
              "Nota Fiscal - NF Atestada (118039893)", "Anexo RELATÓRIO MENSAL DE EXECUÇÃO DO OBJETO (1)",
              "Relatório Físico-Financeiro (135532106)", "Anexo Atestado de Locação/Permissão Onerosa de Imóveis (132481126)",
              "Relatório de bens incorporados (1)", "Anexo Ficha Patrimonial (1)", "Comprovante de Incorporação (1)"):
        assert p([{"titulo": "Nota de Empenho"}, {"titulo": t}]) == t
    for t in ("Folha de Pagamento", "Guia de Recolhimento do FGTS", "Nota Patrimonial - Prestação de Contas",
              "Atestado de Capacidade Técnica", "Despacho de Encaminhamento de Processo 1", None,
              "Despacho de Autorização de Emissão e Execução - PD 1", "Anexo Modelo de Relatório de Execução do Objeto (1)",
              "Nota Fiscal - NF 41 (1)", "Nota Patrimonial - NP (1)", "Contrato Social - Incorporação da empresa (1)"):
        assert p([{"titulo": t}]) is None


def test_lista_de_conferencia_so_prova_com_o_sim_marcado(monkeypatch):
    """A Fundação Saúde responde à pergunta; em branco ou NÃO, a cobrança continua crítica."""
    from compliance_agent import processo_360
    monkeypatch.setattr(processo_360, "_texto_de", lambda pasta, d, teto=None: d["texto"])
    pergunta = ("02 A primeira via da Nota Fiscal ou documento equivalente está devidamente atestada por dois "
                "servidores público; ")
    prova = lambda resposta: processo_360._declaracao_de_entrega(None, [{"titulo": "Lista", "texto": pergunta + resposta}])
    assert prova("SIM ( X ) NÃO ( )")["ref"] == "Lista"
    assert prova("SIM ( ) NÃO ( X )") is None
    assert prova("SIM ( ) NÃO ( )") is None
