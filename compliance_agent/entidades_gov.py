"""
Classificador leve de "não-fornecedor": entidades que recebem OB mas NÃO são fornecedores de
contratação — transferências intra-governamentais, tributos e encargos (o Estado paga a si mesmo
ou à União: ISS/INSS/FGTS/encargos, repasses a Ministérios/Tesouro). Poluem os rankings de COMPRA
(anomalias, cartel/captura) porque são pagamentos obrigatórios, não licitação.

Módulo SEM dependências pesadas (só `re`) para ser importável por qualquer detector.
Usado por: compliance_agent/anomalias.py, compliance_agent/grafo_cartel.py.
"""
import re

# Leading \b evita falso-match no meio de palavra; sem \b final (prefixos como "previd" pegam "previdência").
_NAO_FORNECEDOR = re.compile(
    r"\b(estado do rio|munic[ií]pio d|prefeitura|minist[ée]rio|secretaria de estado|"
    r"tesouro|receita federal|fazenda nacional|procuradoria|inss\b|instituto nacional do seguro|"
    r"seguro social|fgts|pasep|\bpis\b|caixa econ[oô]mica|banco central|tribunal de|"
    r"c[âa]mara municipal|assembleia legislativa|defensoria|encargos gerais|"
    r"fundo (municipal|estadual|nacional)|fundo (de|da|do) sa[úu]de|previd[êe]ncia|"
    # UNIÃO só como ENTE: "da União", "União Federal", "UNIAO-ROYALTIES". `uni[ãa]o` solto (23/11/2026) varria
    # fornecedor privado — Uniao Norte Fluminense Eng. (R$ 201 mi em OB), União Química, União de Tecnologia.
    r"da\s+uni[ãa]o\b|uni[ãa]o\s+federal|^uni[ãa]o\s*[-–]|"
    # grafias do dado real: "Funco Municipal De Saude De Itaguai" (erro da própria fonte) e a sigla "Fms De ..."
    r"fun[cd]o\s+munic|^fms\s+d[eao]\b|"
    # FAMÍLIAS ACRESCENTADAS EM 2026-07-28, ao montar a fila de captura prioritária: os TRÊS
    # maiores pagamentos sem processo capturado não eram contratação nenhuma —
    #   R$ 1,42 bi  FUNDO DE EQUALIZACAO FEDERATIVA - FEF  (transferência constitucional)
    #   R$ 571 mi   RIOPREV/INATIVOS                       (previdência)
    #   R$ 276 mi   FOLHA DE PAGAMENTOS                    (pessoal)
    # Nenhum passa por licitação e nenhum tem fornecedor a fiscalizar; no topo de uma fila de
    # COMPRAS eles só gastam a atenção do analista e inflam qualquer número de manchete.
    # `folha de (pagamento|pessoal)` e não `folha` solto: "Construtora Folha Verde" é fornecedor.
    r"fundo (de )?(equaliza[cç][aã]o|participa[cç][aã]o)|riorev|rioprev|"
    r"folha de (pagamento|pessoal)|precat[óo]rio|senten[cç]as? judicia|"
    r"restitui[cç][aã]o de receita|inativos e pensionistas|\binativos\b|\bpensionistas\b|"
    # ABREVIAÇÕES — o dado real não escreve por extenso. Medido em 2026-07-28 na fila viva de
    # fracionamento: 617 credores, 20 escapando por isso. "Fundo Munic.de Saude/sus Munic.de
    # Resende" chegava ao analista como candidato a fracionamento de COMPRA.
    r"fundo\s+mun(?:ic)?\.?\s*(?:de|d[oa])?\s*sa[úu]de|pref\.?\s+munic|"
    r"diretoria\s+regional\s+administrativa|"
    # Associação de Apoio à Escola recebe TRANSFERÊNCIA para custeio da unidade escolar; não é
    # fornecedor de compra. `\baae\b` com fronteira para não pegar palavra que a contenha.
    r"associa[cç][aã]o\s+de\s+apoio\s+[àa]?\s*escola|\baae\b|"
    # 23/12/2026: previdência complementar dos servidores do Estado; o repasse a ela saía como «fornecedor que repete»
    r"\brj\s?prev\b)", re.I)


def eh_administracao_publica(natureza_cod) -> bool:
    """Natureza jurídica 1xxx da tabela da Receita (CONCLA) = ADMINISTRAÇÃO PÚBLICA (órgão, autarquia, fundação
    pública, fundo público, consórcio público, ente federativo). Fonte primária, independe da grafia do nome:
    medido 23/11/2026, 222 credores 1xxx (R$ 1,41 bi em OB) passavam pelo filtro por nome — Ipalerj, Defesa
    Civil, Funasa, UENF, FMS, consórcios intermunicipais. Estatal (201-1, 203-8) NÃO entra: é 2xxx."""
    return str(natureza_cod or "").strip().startswith("1")


# FORMA JURÍDICA DE EMPRESA no nome vence a palavra de ente (29/11/2026): `tesouro` solto varria «Tesouro Laser Copias
# E Comercio Ltda.», `\baae\b` varria «Aae - Metalpartes Produtos E Servicos Ltda», `previd` varria a Dataprev S.A.
# (estatal 2xxx é fornecedor, ver `eh_administracao_publica`) e a Mapfre Vida e Previdência S.A. Medido na OB paga:
# 5 credores, R$ 4,10 mi; nenhum ente nem AAE escolar tem forma de empresa. S.A. exige ponto ou barra: «Mem De Sa»
# (nome de escola) não é sociedade anônima.
_FORMA_EMPRESA = re.compile(r"\b(ltda|eireli|epp|sociedade\s+an[oô]nima)\b|\bs\s?[./]\s?a\b\.?", re.I)

# ENTIDADE PRIVADA SEM FIM LUCRATIVO também vence a palavra de ente (25/12/2026): «... do Estado do Rio», «... do Município
# de», «... da Defensoria» no fim do nome escondiam associação, federação e cooperativa das telas de fornecedor. Medido na
# OB paga, sem nenhum de natureza 1xxx: 23 credores, R$ 59.494.082,35, entre eles a Caixa de Assistência aos Membros da
# Defensoria (R$ 41,8 mi) e a Federação de Esporte Eletrônico (R$ 10,1 mi). A AAE (apoio à escola) segue fora: é transferência.
_ENTIDADE_PRIVADA = re.compile(
    r"\bassocia[cç]|^(federa[cç][aã]o|confedera[cç][aã]o|sindicato|cooperativa|desafio\s+jovem|conselho\s+de\s+ministros|catedral|"
    r"igreja|caixa\s+de\s+assist[eê]ncia\s+(aos|dos)\b|centro\s+de\s+integr\S*\s*emp|c[aâ]mara\s+de\s+com[eé]rcio|uni[aã]o\s+nacional\s+d)|\badvogados\b", re.I)
_APOIO_ESCOLA = re.compile(r"apoio\s+[àa]?\s*escola|\baae\b", re.I)


def forma_privada(nome: str) -> bool:
    """O próprio nome diz que é empresa ou entidade privada; a palavra de ente nele é endereço ou público atendido."""
    nome = nome or ""
    return bool(_FORMA_EMPRESA.search(nome) or _ENTIDADE_PRIVADA.search(nome)) and not _APOIO_ESCOLA.search(nome)


def eh_nao_fornecedor(nome: str) -> bool:
    """True se `nome` é uma entidade intra-governamental/tributo (não um fornecedor de compra)."""
    nome = nome or ""
    return bool(_NAO_FORNECEDOR.search(nome)) and not _FORMA_EMPRESA.search(nome) and not forma_privada(nome)
