# -*- coding: utf-8 -*-
"""O que a ordem bancária diz do tipo do processo quando SIGA, empenho e autos não trazem a modalidade (usado por `mapa_pericia_tipo`).

Uma classe por OB, na ordem: natureza da despesa da NE, código do credor, CNPJ, pessoa física, observação. O SIAFE dá código próprio ao credor genérico:
CG/CS = credor geral (folha, bolsa, contrato da dívida, firma estrangeira), PP/PR/RP/RF/BJ/PO = precatório, RPV e bloqueio judicial, 6 dígitos = unidade
gestora do Estado. Sem sinal claro, None: ninguém é classificado por palpite. Funções puras, sem IA; medido em 02/01/2027 (nota do mapa).
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from functools import lru_cache

FOLHA, REPASSE, DIARIA = "Folha, encargos e auxílios", "Convênio, parceria e repasse", "Diária"
BOLSA = "Bolsa, benefício e pagamento a pessoa física"
DIVIDA = "Dívida pública"
ORGAO = "Repasse e pagamento entre órgãos do Estado"
UNIDADE = "Adiantamento e verba de unidade"
TRIBUTO = "Tributo e contribuição"
SENTENCA = "Precatório, RPV e depósito judicial"
TARIFA = "Tarifa de água, luz, gás, telefone e banco"
TRANSPORTE = "Subsídio e concessão de transporte"
FORNECEDOR = "Fornecedor, modalidade não registrada"
# despesa sem contrato de fornecedor: não pede perícia de contrato
SEM_CONTRATO = (FOLHA, DIARIA, BOLSA, DIVIDA, ORGAO, UNIDADE, TRIBUTO, SENTENCA)
COMPRA = ("TAC", "Emergencial", "Adesão a ata", "Pregão", "Outras licitações", "Inexigibilidade", "Dispensa", FORNECEDOR)

# a modalidade que o órgão pagador escreveu na observação da OB
_MODALIDADE = tuple((nome, re.compile(rx)) for nome, rx in (
    ("TAC", r"AJUSTE DE CONTAS"),
    ("Emergencial", r"(?:CONTRAT\w*|DISPENSA|AQUISICAO)\W+(?:\w+\W+){0,3}EMERGENCIA"),
    ("Adesão a ata", r"ADESAO (?:A |AS |DA )?(?:ATA|ARP)\b"),
    ("Pregão", r"PREGAO|\bPE\W{0,3}(?:SRP\W*)?(?:N\W{0,3})?\d{1,4}/\d{2,4}"),
    ("Outras licitações", r"CONCORRENCIA (?:N|PUBLICA|ELETR|NACIONAL)|TOMADA DE PRECO"),
    ("Inexigibilidade", r"INEXIGIB|CREDENCIAMENTO"),
    ("Dispensa", r"DISPENSA (?:DE LICIT|ELETR|N[O. ])")))
_PARCERIA = re.compile(r"CONTRATO (?:DE )?GESTAO|TERMO DE (?:COLABORACAO|FOMENTO|PARCERIA)|CONVERJ|ALIMENTACAO ESCOLAR|PNAE|ORGANIZACAO SOCIAL|"
                       r"(?:CONFORME|TERMO DE|REFERENTE AO|DO) CONVENIO")
_CULTURA = re.compile(r"INCENTIVO (?:FINANCEIRO )?CULTURAL|\bPROPONENTES?\b")
_CEDIDO = re.compile(r"RESSARC.*(?:SERVIDOR|CESSAO|REMUNERACAO)")
_ESCOLA = re.compile(r"^A\.?A\.?E\b|APOIO A ESCOLA(?! TEC)|^CAIXA ESCOLAR|^ASSOC\w*\.? (?:DE |DO )?APOIO (?:A|AO|DO) (?:ESC|CE |CIEP|COL)")
_CREDOR_GERAL = tuple((nome, re.compile(rx)) for nome, rx in (
    (FORNECEDOR, r"\b(?:INC|LLC|LTDA?|LDA|GMBH|CORP|B\.?V|AG|AB|OY|S\.?P\.?A|S\.?A\.?S|S/A|S\.A)\.?$|^CONSORCIO"),
    (TRIBUTO, r"^ISS\b|DARJ|TAXA DE INCENDIO|^DARF|^IRRF|^ITBI|^IPTU"),
    (DIVIDA, r"\b(?:12|21)\.1\.\d|SUCA ?DP|SUPCODP|ALIENACAO DE ROYALTIES|FUTURAS DE ROYALTIES|PROPAG\b|BNDES|DIVIDA EXTERNA|CONTRATO DE FINANCIAMENTO"),
    (SENTENCA, r"SENT\. ?JUDIC|PRECATORIO|\bRPV\b|GRERJ|DEPOSITO JUDICIAL|TRIBUNAL REGIONAL DO TRABALHO"),
    (DIARIA, r"^DIARIAS?\b"),
    (BOLSA, r"\bBOLS(?:A|AS|ISTA|ISTAS)\b|^ESTAG|ESTAGIARI|RESIDENTE|RESIDENCIA|^ALUNO|ACADEMICOS|PATRULHEIRO|PESQUISADOR|\bSERVS? (?:DE |DP )?PF\b|PROF\.CONTR|"
            r"FIN\.ESTUD|EMP\.COLETIV|PRODOCENCIA|INCENTIVO A|DOCENCIA|FOMENTA|DE FOMENTO|CATEGORIA [A-Z]$|PREMIO|FLUXOS FLUMINENSES|SAMBA MORRER|BATE BOLAS|ARRAIA|"
            r"BLOCO NAS RUAS|FOLIA DE REIS|FEIRAS LITERARIAS|PRONATEC|PROGRAMA RECOMECAR|^ALUGUEIS PROVISORIO"),
    (TRANSPORTE, r"^ONIBUS INTERMUNICIPAIS|^PERMISSIONARIOS DAS VANS"),
    (FOLHA, r"FOLHA|INATIVOS|PENSIONISTA|PREVI BANERJ|AUXILIO.{0,2}(?:SAUDE|ALIMENT|LOCOMO|CRECHE|EDUCA|ADOCAO|MORADIA|TRANSPORTE|FUNERAL)|LICENCA|FERIAS|GRATIFICACAO|"
            r"^GRAT\.|PAGTOS?\. PROFESS"),
    (UNIDADE, r"^DRA\b|^237 6897|\bBPM\b|DPJM|^REDE FS|^HOSPITAL|^DIRETORIA")))
_JUDICIAL = {"PP", "PR", "RP", "RF", "BJ", "PO"}
_PREVIDENCIA = {"123400", "123422", "123425", "123499"}                         # unidades do Rioprevidência: contribuição patronal e aporte
_UG_PRECATORIO, _UG_PESQUISA = {"370300", "370301"}, {"404100", "406100"}        # encargos gerais: precatórios; FAPERJ e fundo que paga a outorga dela
_UNIAO = {"00394460", "29979036"}                                               # Receita/PGFN (DARF) e INSS
_BANCO = {"00000000", "00360305"}
_TRANSPORTE = {"09127934", "10324624", "62340220", "02735385", "33644865"}      # Riocard (Bilhete Único), MetrôRio, trens (PY13 e SuperVia), Barcas S/A
_MUNICIPAL = {"1244", "1031", "1066", "1180"}
_AGUA_LUZ_GAS = {"60444437", "42644220", "14863079", "33050071", "42310775", "02150336", "33938119", "32504706", "01280003", "42353180", "33352394", "19527639",
                 "42292007", "02013199", "02382073", "03119806", "17002138", "09195493", "01695370", "02150327", "39523638", "29053402", "19080515", "39754247",
                 "04867429", "30419220", "57768498", "37353051", "33249046"}
_PF = tuple((nome, re.compile(rx)) for nome, rx in (
    (UNIDADE, r"ADIANTAMENTO|SUPRIMENTO DE FUNDO|PRONTO PAGAMENTO|DESPESAS MIUDAS"),
    (SENTENCA, r"\bRPV\b|PRECATORIO|SENTENCA|(?:DECISAO|DEPOSITO|ACAO|MANDADO) JUDICIAL|HONORARIOS PERICIA"),
    (FOLHA, r"FERIAS|LICENCAS?.PREMIO|PECUNIA|AUXILIO.(?:FUNERAL|SAUDE|ALIMENT|CRECHE|EDUCA|TRANSP|LOCOMO)|RESCISAO|FOLHA|CRECHE|\bPENSAO\b|SEGURO POS MORTE|DEA PESSOAL|"
            r"(?:EX-?|AO |DO |A |DA )SERVIDORA?\b.{0,40}INATIV|VERBAS? (?:RESCIS|INDENIZ)"),
    (DIARIA, r"\bDIARIAS?\b"),
    (BOLSA, r"\bBOLSA|BOLSISTA|ESTAGI|OUTORGA|PESQUISA|\bEDITAL\b|PREMIACAO|FOMENTO"),
    (FORNECEDOR, r"LOCACAO (?:DE |DO )?(?:01 |UM )?IMOVE?L|ALUGUEL (?:DE |DO )?IMOVEL")))


@lru_cache(maxsize=200_000)
def _limpo(s: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", s.upper()) if not unicodedata.combining(c)).split())


def _primeiro(regras, texto: str) -> str | None:
    return next((nome for nome, rx in regras if rx.search(texto)), None)


def _da_natureza(n: str) -> str | None:
    if n[1] in "26" or n[4:] in ("71", "72", "73", "74", "75", "76", "77"):
        return DIVIDA
    if n[2:4] == "91":
        return FOLHA if n[1] == "1" else ORGAO
    if n[4:] == "91":
        return SENTENCA
    if n[4:] == "47":
        return TRIBUTO
    if n[4:] in ("18", "20", "31", "48"):
        return BOLSA
    return None


def classe_ob(credor: str, nome: str, natureza: str = "", observacao: str = "", ug: str = "", finalidade: str = "", vinculacao: str = "", valor: float = 0.0,
              juridica: str = "") -> str | None:
    """A classe de UMA ordem bancária, ou None. `juridica` = natureza jurídica do CNPJ na Receita."""
    nat = natureza if re.fullmatch(r"\d{6}", natureza or "") else ""
    cred, raiz, nm, obs, vinc = credor or "", (credor or "")[:8], _limpo(nome or ""), _limpo(observacao or ""), (vinculacao or "")[:3].strip()
    if nat and (c := _da_natureza(nat)):
        return c
    if cred[:2] in _JUDICIAL:
        return SENTENCA
    if cred[:2] in ("CG", "CS"):
        return _primeiro(_CREDOR_GERAL, nm)
    if len(cred) == 6:
        return FOLHA if cred in _PREVIDENCIA else ORGAO
    if len(cred) == 11:
        if ug in _UG_PRECATORIO:
            return SENTENCA
        if c := _primeiro(_PF, obs):
            return c
        if finalidade == "6":                       # diária e adiantamento; o adiantamento quase nunca é de menos de R$ 1.400,00
            return DIARIA if obs or valor <= 1400 else None
        if ug in _UG_PESQUISA:
            return BOLSA
        return {"84": FOLHA, "1": FOLHA, "01": FOLHA, "87": SENTENCA}.get(vinc)
    if len(cred) != 14:
        return None
    if raiz in _UNIAO or vinc == "93":
        return TRIBUTO
    if ug in _UG_PRECATORIO:
        return SENTENCA
    if raiz == "62162335":                          # Fundo de Equalização Federativa: contrapartida do refinanciamento com a União (Propag)
        return DIVIDA
    if nm.startswith("PASEP"):
        return TRIBUTO
    if raiz in _BANCO:
        return (SENTENCA if re.search(r"JUDICIA|PRECATORIO|\bRPV\b", obs) else TRIBUTO if "FGTS" in obs else
                TARIFA if re.search(r"(?:TARIFA|DESPESA)S? BANCARIA", obs) else None)
    if raiz in _TRANSPORTE:
        return TRANSPORTE
    if raiz in _AGUA_LUZ_GAS or vinc == "90":
        return TARIFA
    if juridica in ("1074", "1082"):                # tribunal: depósito e custas
        return SENTENCA
    if juridica[:1] == "1" and _CEDIDO.search(obs):  # servidor cedido por outro ente
        return FOLHA
    if juridica in ("1023", "1147", "1171"):        # órgão e fundação do Estado com CNPJ próprio (regional de ensino, quartel, escola técnica)
        return UNIDADE
    if juridica == "1112":                          # autarquia do Estado (junta comercial, por exemplo)
        return ORGAO
    if juridica in ("1333", "1120", "1155", "1210", "1317"):
        return REPASSE
    if juridica in _MUNICIPAL:
        return TRIBUTO if re.search(r"\bISS(?:QN)?\b|IPTU|\bTAXA\b|MULTA|JUROS|TRIBUT", obs) else None
    if _ESCOLA.search(nm) or _CULTURA.search(obs) or juridica[:1] in ("3", "") and _PARCERIA.search(obs) or nat[4:] in ("34", "85") and juridica[:1] == "3":
        return REPASSE
    if c := _primeiro(_MODALIDADE, obs):
        return c
    if juridica[:1] == "3" and not re.search(r"NOTA FISCAL|\bNFS?\b|\bNF-?S?E\b|FATURA|PRESTACAO DE SERVICO|AQUISICAO", obs):
        return None                                 # entidade sem fins lucrativos sem o instrumento: pode ser parceria ou serviço
    if juridica[:1] in ("1", "5"):
        return None
    return FORNECEDOR


def classe_do_processo(obs: list[tuple[str | None, float]]) -> str | None:
    """A classe que soma 90% do valor classificado, com ao menos metade do pago classificada. Encargo acompanha a folha, e guia a acompanha: entre as despesas sem
    contrato vence a maior. A modalidade dita em ao menos metade da compra fala pelo resto; duas modalidades ditas, nenhuma."""
    v, total = defaultdict(float), 0.0
    for c, x in obs:
        total += abs(x)
        if c:
            v[c] += abs(x)
    dito = sum(v.values())
    if not dito or dito < total / 2:
        return None
    maior = max(v, key=lambda c: v[c])
    if maior in COMPRA:
        compra = sum(v[c] for c in v if c in COMPRA)
        if compra < 0.9 * dito:
            return None
        mods = [c for c in v if c in COMPRA and c != FORNECEDOR]
        return mods[0] if len(mods) == 1 and v[mods[0]] >= compra / 2 else FORNECEDOR
    grupo = SEM_CONTRATO if maior in SEM_CONTRATO else (maior,)
    return maior if sum(v[c] for c in v if c in grupo) >= 0.9 * dito else None
