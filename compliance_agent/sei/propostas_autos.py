# -*- coding: utf-8 -*-
"""Propostas e cotações DENTRO dos autos novos (texto do E4/E5) → comparação por código, sem IA.

Dono, 23/12/2026: «é comum conluio de empresas fazerem documentos muito semelhantes, com escritas e erros semelhantes e
percentuais fixos de diferença nas planilhas […] acho que isso pode se tornar determinístico, não?»

O motor de comparação já existia (`sei/conluio_propostas`, detector J9) e não recebia estes documentos: o extrator lê o
acervo antigo (`data/sei_arquivo`). E a pesquisa de preços costuma vir como UM PDF de milhares de páginas com várias
propostas dentro, que a perícia lê em fatias — nunca duas propostas lado a lado. Aqui:
  1. `separar`: cada página vai à peça de origem pelo RODAPÉ do SEI («Proposta - ECO RIO (124364455) SEI … / pg. 498»);
  2. `postos`: planilha de custo de mão de obra → {posto, escala, salário, valor por empregado}; os demais itens vêm do
     extrator da casa (`tools.propostas_sei_extrair.extrair_linhas`: só entra a linha cuja conta fecha);
  3. `comparar`: J9 (percentual fixo, reta de preços, preço igual, trecho literal) + `valores_em_comum`.

RÉGUA MEDIDA (080002/031709/2025, 5 concorrentes, 220–235 postos cada): concorrentes têm 2–11% dos valores quebrados em
comum; duas versões da MESMA planilha, 99–100%. Trecho que também está no edital/modelo do órgão, ou em 3+ empresas, não
conta: é o formulário que o órgão manda preencher. Indício a verificar, nunca acusação."""
from __future__ import annotations

import collections
import itertools
import os
import re
import unicodedata

from compliance_agent.sei import conluio_propostas as CP

# A PEÇA comparada é a do fornecedor; «Pesquisa de Preços» só serve de embrulho (o PDF que traz as propostas dentro).
RX_TITULO = re.compile(r"PROPOSTA|COTAC|^(?:ANEXO )?ORCAMENTO|PLANILHA DE (?:CUSTO|PRE|FORM)")
RX_EMBRULHO = re.compile(r"PESQUISA DE PRE")
# Varredura de 23/12/2026 (49 processos, 16 com «trechos iguais», quase todos falsos): telas do SIGA, contratos e
# checklists do próprio órgão, pedido de cotação, declaração-modelo, ato da licitação que cita proposta.
RX_TITULO_FORA = re.compile(r"PROPOSTA ORCAMENTARIA|PROGRAMACAO|DESPACHO|SOLICITA|MODELO|MINUTA|E-?MAIL|MAPA|PNCP|BANCO DE PRE|"
                            r"PAINEL|SIGA\b|SITE|SITIO|CHECK|RELATORIO|DECLARACAO|DILIGENCIA|LICITACAO|JULGAMENTO|ANALISE|"
                            r"CONTRATO|\bATAS?\b|OFICIO|PEDIDO|CONVOCA|HABILITA|PARECER|NOTA TECNICA|DEMANDA|TERMO|ADITIVO|"
                            r"PUBLICA|CIENCIA|RESPOSTA|EXTRATO|AVISO|RESUMO|COMPARATIV")
RX_DO_ORGAO = re.compile(r"EDITAL|TERMO DE REFERENCIA|MODELO|MINUTA|PLANILHA|E-?MAIL|SOLICITA|PEDIDO|ESTUDO|PROJETO BASICO")
RX_RODAPE = re.compile(r"([^\n]{4,110}?)\s*\((\d{7,10})\)\s*SEI\s+(?:SEI-?\s*)?([\d/.\-]+)\s*/\s*pg\.\s*(\d+)")
MIN_VALORES = 40              # valores quebrados distintos por proposta para a comparação valer
COPIA_MIN = 0.40              # fração do menor conjunto em comum (concorrentes medidos: ≤ 0,11)
MIN_ITENS_PCT = 5             # itens casados para falar em percentual fixo
COBERTURA_PCT = 1 / 3         # da menor lista: percentual fixo em 6 de 250 itens era a tabela oficial (330002/005946/2024)
CV_PCT = 0.01                 # dispersão da razão: com 0,02, diferenças de −5% a −8% saíam «fixas» (100005/008369/2023)
ITENS_MAX = 250               # por empresa: o casamento por semelhança é n × m (070002/015401/2022 passava de 60 s)
CHARS_MAX = 300_000           # da peça: a tabela de preços vem no começo, atestados e certidões depois
REGRA = "R_PROPOSTAS_GEMEAS"


def nz(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()


def eh_proposta(titulo: str) -> bool:
    t = nz(titulo).strip()
    return bool(RX_TITULO.search(t)) and not RX_TITULO_FORA.search(t)


def interessa(titulo: str) -> bool:
    """O documento que pode SER proposta ou TRAZER propostas dentro."""
    return eh_proposta(titulo) or bool(RX_EMBRULHO.search(nz(titulo)))


RX_CLIENTE = re.compile(r"(?im)\bcliente\b|\bdestinat[aá]ri[oa]\b|^\s*para:?\s*$|\bfunda[cç][aã]o\b")
RX_EMPRESA = re.compile(r"\b(?:LTDA|EIRELI|EPP|S[./]?A\.?|ME)\b")


def _cnpjs(texto: str) -> dict[str, list[bool]]:
    """{cnpj: [é o do CLIENTE nesta menção?]} — a linha do número ou as 3 acima falam do órgão comprador, e nenhuma
    delas é o nome de uma empresa."""
    from tools.propostas_sei_extrair import _CNPJ, _PUBLICO_TXT, cnpj_valido
    linhas, r = texto.split("\n"), collections.defaultdict(list)
    for i, ln in enumerate(linhas):
        for m in _CNPJ.finditer(ln):
            c = "".join(m.groups())
            if not cnpj_valido(c):
                continue
            cliente = False
            for volta in (ln, *reversed(linhas[max(0, i - 3):i])):
                if RX_EMPRESA.search(volta):
                    break
                if _PUBLICO_TXT.search(volta) or RX_CLIENTE.search(volta):
                    cliente = True
                    break
            r[c].append(cliente)
    return r


def cnpj_do_fornecedor(texto: str, compradores: frozenset[str] | set[str] = frozenset()) -> str | None:
    """O CNPJ de quem ASSINA a proposta; o do órgão comprador nunca serve (23/12/2026: a Fundação Saúde e a Secretaria
    de Saúde entraram como «empresa» e uma fornecedora saiu comparada com ela mesma). `compradores` = raízes de ente
    público ou já vistas como cliente noutra peça do processo. Na dúvida, None."""
    from tools.propostas_sei_extrair import _PUBLICO_TXT, fornecedor_do_documento
    vistos = _cnpjs(texto)
    fora = {c[:8] for c, m in vistos.items() if all(m)} | set(compradores)
    cnpj, motivo = fornecedor_do_documento(texto)
    if cnpj and cnpj[:8] not in fora:
        return cnpj
    n = collections.Counter({c: len(m) for c, m in vistos.items() if c[:8] not in fora})
    if not n:
        return None
    if len({c[:8] for c in n}) == 1:
        return n.most_common(1)[0][0]
    c, k = n.most_common(1)[0]
    if k >= 3 and k >= .6 * sum(n.values()):
        return c
    # o cliente pode vir DEPOIS do número («31.930.852/0001-01 / Fantasia: FIPERJ / Cliente: FUNDACAO …»)
    linhas = texto.split("\n")
    so = set()
    for c in n:
        i = next((i for i, ln in enumerate(linhas) if c[:8] in re.sub(r"\D", "", ln)), None)
        volta = "\n".join(linhas[i:i + 5]) if i is not None else ""
        if not (_PUBLICO_TXT.search(volta) or RX_CLIENTE.search(volta)):
            so.add(c[:8])
    return next(c for c in n if c[:8] in so) if len(so) == 1 else None


def numero(s: str) -> float | None:
    """Um número de dinheiro/percentual escrito à brasileira ou à americana (as planilhas trazem os dois)."""
    s = re.sub(r"[R$\s]", "", s)
    if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d{1,4}|\d+,\d{1,4}", s):
        return float(s.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(,\d{3})*\.\d{1,4}|\d+\.\d{1,4}", s):
        return float(s.replace(",", ""))
    return None


def separar(doc_id: str, titulo: str, paginas: list[str]) -> list[dict]:
    """[{titulo, id, paginas:{nº: texto}}] — as peças que o rodapé do SEI identifica; sem rodapé, o documento inteiro."""
    pecas: dict[tuple[str, str], dict[int, str]] = {}
    sem = 0
    for t in paginas:
        ms = [m for x in t.split("\n") if "pg." in x for m in RX_RODAPE.findall(x)]
        if not ms:
            sem += 1
            continue
        nome, num_doc, _proc, pg = ms[-1]
        pecas.setdefault((nome.strip(), num_doc), {})[int(pg)] = t
    if not pecas or sem > len(paginas) / 2:
        return [{"titulo": titulo, "id": doc_id, "paginas": dict(enumerate(paginas, 1))}]
    return [{"titulo": n, "id": f"sei:{i}", "paginas": p} for (n, i), p in pecas.items()]


def empresa(titulo: str) -> str:
    """O nome que o título dá à proposta, sem o tipo da peça e sem «retificada»/versão."""
    t = re.sub(r"\(\d{6,}\)", " ", nz(titulo))
    t = re.sub(r"\b(PROPOSTA|COMERCIAL|DE PRECOS?|COTACAO|ORCAMENTO|PLANILHA|DE CUSTOS?|RETIFICAD[AO]|ATUALIZAD[AO]|"
               r"ANEXO|EMPRESA|PESQUISA|LTDA|EIRELI|ME|EPP|S/?A|V(?:ERSAO)?\s*\d+|[IVX]+|\d+)\b", " ", t)
    return re.sub(r"[^A-Z ]+|\s+", " ", t).strip()


_RX_NAO_NOME = re.compile(r"\d{2}/\d{2}/|^\W*$|SALARIO|DADOS|DATA DE|MUNIC|RIO DE JAN|ANO DO|NUMERO DE|IDENTIF|POSTO|CUSTO|"
                          r"MODULO|CLASSIF|PROCESSO|LICITA|ANEXO|PLANILHA|DISCRIM|CARGA HOR|PROPOSTA")


def postos(paginas: dict[int, str]) -> list[dict]:
    """Os postos da planilha de custo de mão de obra: {descricao, valor_unitario, salario, pg}. Um posto abre na página do
    salário normativo e fecha na do «valor total por empregado» (a linha depois da do Módulo 6)."""
    out, atual = [], None
    for pg in sorted(paginas):
        ls = [x.strip() for x in paginas[pg].split("\n") if x.strip()]
        ns = [nz(x) for x in ls]
        t = "\n".join(ns)
        if re.search(r"SALARIO\s+NORMATIVO", t):
            nome = next((n for n, x in zip(ns[:14], ls[:14]) if len(n) > 4 and numero(x) is None
                         and not _RX_NAO_NOME.search(n)), "")
            i = next((i for i, n in enumerate(ns) if n.startswith("POSTO DE TRABALHO")), None)
            escala = ns[i + 1][:24] if i is not None and i + 1 < len(ns) else ""
            j = next((i for i, n in enumerate(ns) if "SALARIO NORMATIVO" in n), len(ns))
            sal = next((v for x in ls[j + 1:j + 4] if (v := numero(x)) and v > 500), None)
            atual = {"descricao": f"{nome} {escala}".strip(), "salario": sal, "pg": pg} if nome else None
        if atual and "MODULO 6" in t and "EMPREGADO" in t:
            for j in (j for j in reversed(range(len(ns))) if "MODULO 6" in ns[j]):
                v = [n for x in ls[j + 1:j + 6] if (n := numero(x))]
                if len(v) >= 2 and v[1] > v[0]:
                    out.append(atual | {"valor_unitario": v[1]})
                    atual = None
                    break
    return out


def itens(paginas: dict[int, str]) -> list[dict]:
    ps = postos(paginas)
    if len(ps) >= 3:
        return ps
    from tools.propostas_sei_extrair import extrair_linhas
    return [{"descricao": x["descricao"], "valor_unitario": x["valor_unitario"]}
            for x in extrair_linhas("\n".join(paginas[p] for p in sorted(paginas))[:CHARS_MAX])["linhas"]]


def valores(paginas: dict[int, str]) -> set[float]:
    """Valores QUEBRADOS (centavos fora de 00 e 50) ≥ 10: os que dois concorrentes não acertam por acaso."""
    out = set()
    for t in paginas.values():
        for x in re.split(r"\n|\||\s{2,}|\s(?=R\$)", t):
            v = numero(x)
            if v is not None and v >= 10 and round(v * 100) % 100 not in (0, 50):
                out.add(round(v, 2))
    return out


def em_reais(paginas: dict[int, str]) -> set[float]:
    """Os valores escritos com «R$» ao lado ou na linha de cima. 180005/000100/2026: 25 dos 41 números iguais eram as
    METRAGENS que o próprio órgão mandou às duas empresas."""
    return {round(v, 2) for t in paginas.values() for m in re.finditer(r"R\$\s*([\d.,]+\d)", t)
            if (v := numero(m.group(1))) is not None}


def valores_em_comum(a: set[float], b: set[float], comuns_a_todos: set[float] = frozenset()) -> dict | None:
    """Fração do menor conjunto que se repete no outro, fora o que 3+ empresas trazem (salário de convenção, tabela)."""
    a, b = a - comuns_a_todos, b - comuns_a_todos
    menor = min(len(a), len(b))
    if menor < MIN_VALORES:
        return None
    c = a & b
    if len(c) / menor < COPIA_MIN:
        return None
    return {"em_comum": len(c), "de": menor, "fracao": round(len(c) / menor, 3), "exemplos": sorted(c)[-8:]}


# Texto que se repete sem cópia entre concorrentes: lei, certidão, consulta em portal, declaração exigida, e-mail do órgão.
_RX_CHAVAO = re.compile(
    r"\b(?:lei|leis|decreto|artigo|art|inciso|codigo penal|certid\w*|certific\w*|fgts|clt|consolidacao|debitos?|tribut\w*|"
    r"portal|consulta|autentic\w*|validade|tribunal|ministerio|justica|receita federal|fazenda|junta comercial|sicaf|"
    r"cnpj|cpf|inscri[ct]\w*|declar\w*|sob as penas|contrato|contratad[ao]|contratante|edital|termo de referencia|"
    r"pregao|licita\w*|licitante|proponente|solicit\w*|prezad\w*|gentileza|e mail|email|gov br|org br|telefone|"
    r"sindicato|convencao coletiva|acordo coletivo|administracao publica|orgao|secretaria|estado do rio)\b")


_RX_NUMERO = re.compile(r"\b(?:ORCAMENTO|PROPOSTA(?: COMERCIAL| DE PRECOS?)?|COTACAO)\s*N\s?[O.:]{0,2}\s*:?\s*([\dA-Z][\dA-Z ./_-]{3,30})")
_RX_DIA = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d\d)\b")


def numeros(texto: str) -> dict[str, str]:
    """{número reduzido a letras e algarismos: como está escrito} do cabeçalho «ORÇAMENTO Nº …». Curto ou só o ano não identifica: «01/2026»
    qualquer empresa tem. 1º/01/2027, SEI-150011/000087/2026: «Nº 01 -19 – FEVREIRO 2026» em duas empresas, com o mesmo erro de grafia."""
    t, out = re.sub(r"[‐-―]", "-", texto or ""), {}
    for m in _RX_NUMERO.finditer(re.sub(r"\s+", " ", nz(t.replace("º", "o").replace("°", "o")))):
        bruto = re.split(r" (?:RAZAO|DATA|CLIENTE|CNPJ|SERVICOS?|EMPRESA|VALIDADE|PAGINA|PARA|PROCESSO|REF)\b", m[1])[0].strip(" .-/")
        k = re.sub(r"[^\dA-Z]", "", bruto)
        if sum(c.isdigit() for c in k) >= 5 and not re.fullmatch(r"0*\d{1,2}20\d\d", k):
            out[k] = bruto
    return out


def _dias(texto: str) -> set[tuple[int, int, int]]:
    return {(int(a), int(m), int(d)) for d, m, a in _RX_DIA.findall(texto)}


def mesmo_numero(x: str, y: str, texto_do_orgao: str = "") -> dict | None:
    """O mesmo número de orçamento E uma data em comum nas duas peças; número que o órgão também escreve é o do pedido dele."""
    a, b = numeros(x), numeros(y)
    orgao = re.sub(r"[^\dA-Z]", "", nz(texto_do_orgao)) if set(a) & set(b) else ""
    iguais = [k for k in a if k in b and k not in orgao]
    dias = _dias(x) & _dias(y)
    return {"numero": a[iguais[0]], "data": "{2:02d}/{1:02d}/{0}".format(*max(dias))} if iguais and dias else None


def _frases(texto: str) -> set[str]:
    return {f for p in CP._paragrafos(texto, 12) if not _RX_CHAVAO.search(f := CP._n(p))}


MIN_ERROS, PARTE_ERROS = 2, 1 / 3


def _uma_letra(w: str, v: str) -> bool:
    """`w` é `v` com uma letra a mais, a menos, trocada ou invertida. Flexão (as duas últimas letras) e inicial não contam."""
    i = len(os.path.commonprefix([w, v]))
    a, b = w[i:], v[i:]
    return i > 0 and min(len(a), len(b)) > 2 and (a[1:] == b[1:] or a[1:] == b or a == b[1:] or a[:2] == b[1::-1] and a[2:] == b[2:])


def _palavras(texto: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", nz(texto))


def erros_sobre_o_orgao(texto: str, orgao: list[str]) -> dict[str, tuple[str, str]]:
    """{palavra errada: (a que o órgão escreveu no mesmo lugar da frase, trecho)}. O dicionário é o papel do próprio processo: mesmas duas palavras antes ou
    depois, uma letra de diferença, e a forma errada em nenhum papel do órgão."""
    vizinhas: dict[tuple, set[str]] = collections.defaultdict(set)
    for a, b, c in zip(orgao, orgao[1:], orgao[2:]):
        vizinhas[a, b, 1].add(c)
        vizinhas[b, c, 0].add(a)
    dele, t, out = set(orgao), _palavras(texto), {}
    for i, w in enumerate(t):
        if len(w) < 6 or w in dele or not w.isalpha():
            continue
        antes, depois = t[max(0, i - 2):i], t[i + 1:i + 3]
        for v in vizinhas.get((*antes, 1), set()) | vizinhas.get((*depois, 0), set()):
            if _uma_letra(w, v):
                out[w] = (v, " ".join((*antes, w, *depois)))
    return out


def mesmos_erros(x: str, y: str, orgao: str, terceiras: list[str]) -> dict | None:
    """Erros de digitação iguais nas duas peças, em frase que o órgão escreveu certo, e em nenhuma terceira empresa. Leitura ruim de imagem dá muitos erros e
    poucos em comum; cópia repete quase todos. Erro que já está no papel do órgão não conta: a descrição do item vem dele."""
    dele = _palavras(orgao)
    ex, ey = erros_sobre_o_orgao(x, dele), erros_sobre_o_orgao(y, dele)
    de = min(len(ex), len(ey))
    de_fora = {w for t in terceiras for w in _palavras(t)} if set(ex) & set(ey) else set()
    erros = [{"errado": w, "certo": ex[w][0], "trecho": ex[w][1]} for w in sorted(set(ex) & set(ey) - de_fora)]
    return {"erros": erros, "de": de} if len(erros) >= max(MIN_ERROS, PARTE_ERROS * de) else None


MIN_COLADAS = 5


def coladas_sobre_o_orgao(texto: str, orgao: list[str]) -> set[str]:
    """Duas palavras que o órgão escreveu separadas e a proposta traz juntas («completacom», «segundopc»)."""
    dele, pares = set(orgao), {a + b for a, b in zip(orgao, orgao[1:]) if a.isalpha() and b.isalpha() and min(len(a), len(b)) >= 2}
    return {w for w in _palavras(texto) if len(w) >= 7 and w in pares and w not in dele}


def mesmas_coladas(x: str, y: str, orgao: str) -> dict | None:
    """As mesmas palavras coladas nas duas peças, que o papel do órgão não tem. A junção nasce ao copiar de um arquivo para outro, no fim de cada linha: quem copia
    do arquivo já colado herda todas. Caso: 080005/000631/2022, três cotações que formaram R$ 70.516.666,66. Aqui a terceira empresa não desmente: o arquivo comum
    pode ter servido às três. Inocente não excluída: outra versão do termo de referência, mandada por e-mail com a junção pronta."""
    dele = _palavras(orgao)
    ex, ey = coladas_sobre_o_orgao(x, dele), coladas_sobre_o_orgao(y, dele)
    de, iguais = min(len(ex), len(ey)), sorted(ex & ey, key=lambda w: (-len(w), w))
    return {"coladas": iguais, "de": de} if len(iguais) >= max(MIN_COLADAS, de / 2) else None


# 1º/01/2027, primeira passada no acervo inteiro (1.696 processos, 50 achados): 27 eram dois laboratórios que cotam pela tabela SUS (080002/028381/2026).
# Preço de tabela oficial é igual nas duas por ofício. Outros 7 eram planilha com o preço dado, em que se disputa só o desconto:
# mesmo total de R$ 6.902.193,12, um com 1% e o outro com 20% (080002/004811/2026). Desconto linear sobre a EMOP dá diferença fixa entre quaisquer duas (270042/001138/2021).
_RX_TABELA = re.compile(r"\b0[2-8]\.?\d{2}\.?\d{2}\.?\d{3}-?\d\b|\b\d{2}\.\d{3}\.\d{4}-[\dA-Z]\b")       # código SIGTAP; código EMOP
_RX_TABELA_NOME = re.compile(r"\bSIGTAP\b|TABELA (?:DO )?SUS|SIA/SUS|\bEMOP\b|\bSINAPI\b|\bSCO-?RIO\b"
                             r"|PORCENTAGEM DO DESCONTO|PERCENTUAL DE DESCONTO (?:OFERTADO|SOBRE)|MAIOR DESCONTO|DESCONTO (?:LINEAR )?SOBRE A TABELA")
# posto de trabalho sai do mesmo piso salarial vezes os encargos de cada empresa: a diferença quase fixa pode ser da conta (080002/031568/2026, 46 postos
# a -14,72%); o sinal fica marcado e quem dá o grau decide
_RX_POSTO = re.compile(r"\bPISO SALARIAL\b|\bSALARIO\b|\bPLANTONISTA\b|\bPL \d{2} ?[XH]|\bDIARISTA\b|ENCARGOS SOCIAIS|\b12 ?X ?36\b")
_RX_LOTE = re.compile(r"\bLOTE\s*(?:N\S*\s*)?0*(\d+)")


def tabela_oficial(texto: str) -> bool:
    """O preço da lista é dado (SUS, EMOP, SINAPI, planilha do órgão com desconto): cita a tabela pelo nome, disputa no desconto ou traz 5 códigos dela."""
    return bool(_RX_TABELA_NOME.search(nz(texto))) or len(set(_RX_TABELA.findall(texto))) >= 5


_GENERICAS = frozenset("PROPOSTA PROPOSTAS COMERCIAL PRECO PRECOS TECNICA ANEXO DOCUMENTO DOCUMENTOS ORCAMENTO COTACAO PESQUISA FORNECEDOR EMPRESA AJUSTADA "
                       "DE DO DA DOS DAS E".split())


def _nome_da_peca(titulo: str) -> tuple:
    """O título sem número, sem «parte n/m» e sem «retificada»; vazio quando só sobra palavra genérica («Proposta (123)»)."""
    w = tuple(re.findall(r"[A-Z]+", re.sub(r"\bPARTE\b.*|\bRET(?:IFICAD[AO])?\b.*|\(\d*\)?", " ", titulo)))
    return w if set(w) - _GENERICAS else ()


def nao_disputam(a: dict, b: dict) -> str:
    """Por que as duas peças não são de concorrentes: lotes diferentes ou a mesma empresa em duas partes, com CNPJ lido errado numa delas
    (Urbanacon 1/2 e 2/2, 490001/001075/2024; New Life, 080001/000059/2024). Vazio = disputam."""
    ta, tb = nz(a["peca"]["titulo"]), nz(b["peca"]["titulo"])
    la, lb = _RX_LOTE.search(ta), _RX_LOTE.search(tb)
    if la and lb and la[1] != lb[1]:
        return "lotes diferentes"
    ra, rb = _nome_da_peca(ta), _nome_da_peca(tb)
    if ra and ra == rb:
        return "a mesma peça em partes ou refeita"
    for x, tx, y in ((a, ta, b), (b, tb, a)):           # as cotações recebidas, juntas num anexo, contêm a própria proposta (270042/000257/2023)
        if re.search(r"COTACOES|PROPOSTAS RECEBIDAS|PESQUISA DE PRECOS$", tx) and y["peca"].get("cnpj") and y["peca"]["cnpj"][:8] in {c[:8] for c in _cnpjs(x["texto"])}:
            return "a compilação contém a outra"
    for w in set(re.findall(r"[A-Z]{4,}", ta)) & set(re.findall(r"[A-Z]{4,}", tb)):
        rx = re.compile(rf"\b{w}\b[A-Z0-9 .&-]{{0,60}}\b(?:LTDA|EIRELI|EPP|S[./]?A|ME)\b")
        if all(rx.search(re.sub(r"\s+", " ", nz(d["texto"]))) for d in (a, b)):
            return "a mesma empresa"
    return ""


def _casados(a: list[dict], b: list[dict]) -> tuple[list[dict], list[dict]]:
    """Os itens que são o MESMO nas duas, já numerados (o casamento por semelhança roda uma vez, não uma por medida).
    Vazio com menos de 5 preços distintos de cada lado: um preço só repetido em 12 lotes regionais (030029/010224/2021)
    dá razão constante por aritmética, não por cópia."""
    ps = CP._pares(a, b)
    if min(len({round(x, 2) for x, _ in ps}), len({round(y, 2) for _, y in ps})) < MIN_ITENS_PCT:
        return [], []
    return tuple([{"descricao": f"item {n}", "valor_unitario": p[k]} for n, p in enumerate(ps)] for k in (0, 1))


def _num(doc_id: str) -> int:
    return int(re.sub(r"\D", "", str(doc_id)) or 0)


def _primeira(versoes: list[dict]) -> dict:
    """A primeira versão com preços; sem nenhuma, a de mais páginas. A refeita depois de conhecer o preço do rival é
    legítima: em 330018/001076/2021 a comissão mandou à empresa de pequeno porte o preço da primeira colocada (empate
    ficto, LC 123) e a proposta nova repetiu 121 de 128 preços."""
    com_preco = [p for p in versoes if len(valores(p["paginas"])) >= MIN_VALORES // 2] if len(versoes) > 1 else []
    return min(com_preco, key=lambda p: _num(p["id"])) if com_preco else max(versoes, key=lambda p: len(p["paginas"]))


def comparar(pecas: list[dict], texto_do_orgao: str = "", referencias: list[tuple[int, set[float]]] | None = None) -> dict:
    """`pecas` = [{titulo, id, paginas, cnpj?}] de UM processo. Junta versões da mesma empresa (fica a PRIMEIRA) e
    compara as empresas duas a duas. {empresas, indicios:[{tipo, a, b, …}], versoes}.
    `referencias` = [(nº do documento, valores)] do edital/termo de referência: o preço que o órgão já tinha publicado
    quando a proposta mais nova do par chegou não prova cópia entre elas (080002/010092/2024: 164 dos 222 valores iguais
    estavam no termo de referência). O documento POSTERIOR às duas não desconta: ele é que pode ter vindo delas."""
    por: dict[str, list[dict]] = collections.defaultdict(list)
    for p in pecas:
        k = (p.get("cnpj") or "")[:8] or empresa(p["titulo"])
        if k:
            por[k].append(p)
    grupos = {k: _primeira(v) for k, v in por.items()}
    versoes = {k: [p["titulo"] for p in v] for k, v in por.items() if len(v) > 1}
    if len(grupos) < 2:                          # sem par não há comparação: nem extrai
        return {"empresas": {k: {"titulo": p["titulo"], "id": p["id"], "paginas": len(p["paginas"])}
                             for k, p in grupos.items()}, "versoes": versoes, "indicios": []}
    dados = {}
    for k, p in grupos.items():
        txt = "\n".join(p["paginas"][n] for n in sorted(p["paginas"]))
        dados[k] = {"peca": p, "texto": txt, "itens": itens(p["paginas"])[:ITENS_MAX], "valores": valores(p["paginas"]), "reais": em_reais(p["paginas"]),
                    "frases": _frases(txt), "cnpjs": {c[:8] for c in _cnpjs(txt)}}
    cont_v = collections.Counter(v for d in dados.values() for v in d["valores"])
    cont_f = collections.Counter(f for d in dados.values() for f in d["frases"])
    do_orgao = _frases(texto_do_orgao)
    v3, f3 = {v for v, n in cont_v.items() if n >= 3}, {f for f, n in cont_f.items() if n >= 3}
    ind = []
    for a, b in itertools.combinations(sorted(dados), 2):
        x, y = dados[a], dados[b]
        if a in y["cnpjs"] and b in x["cnpjs"]:      # cada peça traz as duas: são pacotes com as MESMAS cotações dentro
            continue
        if nao_disputam(x, y):
            continue
        tabelado = tabela_oficial(x["texto"]) and tabela_oficial(y["texto"])
        postos = all(len(_RX_POSTO.findall(nz(d["texto"]))) >= 5 for d in (x, y))
        base = {"a": x["peca"]["titulo"], "b": y["peca"]["titulo"], "doc_a": x["peca"]["id"], "doc_b": y["peca"]["id"]}
        ate = max(_num(base["doc_a"]), _num(base["doc_b"]))
        ref = set().union(*(v for n, v in referencias or () if n < ate))
        ia, ib = _casados(*([i for i in d["itens"] if round(i.get("valor_unitario") or 0, 2) not in ref] for d in (x, y)))
        for tipo, r in (("markup_uniforme", CP.markup_uniforme(ia, ib, MIN_ITENS_PCT, CV_PCT)),
                        ("markup_linear", CP.markup_linear(ia, ib, MIN_ITENS_PCT)),
                        ("precos_identicos", CP.precos_identicos(ia, ib, MIN_ITENS_PCT)),
                        ("valores_em_comum", valores_em_comum(x["valores"], y["valores"], v3 | ref))):
            if tabelado:
                break
            if r and tipo.startswith("markup") and r["n_itens"] < COBERTURA_PCT * min(len(x["itens"]), len(y["itens"])):
                continue
            if r and tipo == "valores_em_comum":
                comuns = (x["valores"] & y["valores"]) - v3 - ref
                usam_reais = min(len(x["reais"]), len(y["reais"])) >= 3        # planilha de posto não escreve «R$»
                if usam_reais and len(comuns & (x["reais"] | y["reais"])) < .25 * len(comuns):
                    continue
            if r and not (tipo == "markup_linear" and any(i["tipo"] == "markup_uniforme" and i["doc_a"] == base["doc_a"]
                                                          and i["doc_b"] == base["doc_b"] for i in ind)):
                ind.append({"tipo": tipo, **base, **r, **({"postos": True} if postos else {})})
        if (n := mesmo_numero(x["texto"], y["texto"], texto_do_orgao)) and sum(re.sub(r"[^\dA-Z]", "", n["numero"]) in numeros(d["texto"]) for d in dados.values()) == 2:
            ind.append({"tipo": "mesmo_numero", **base, **n})
        if not any(tabela_oficial(d["texto"]) for d in (x, y)) and (
                n := mesmos_erros(x["texto"], y["texto"], texto_do_orgao, [d["texto"] for k, d in dados.items() if k not in (a, b)])):
            ind.append({"tipo": "mesmos_erros", **base, **n})
        if n := mesmas_coladas(x["texto"], y["texto"], texto_do_orgao):
            ind.append({"tipo": "mesmas_coladas", **base, **n})
        fr = sorted((x["frases"] & y["frases"]) - do_orgao - f3, key=len, reverse=True)
        # Trecho igual SOZINHO não é indício: na varredura de 23/12/2026 os 85 eram convenção coletiva, resolução da
        # Anvisa, planilha-modelo e frase pronta de proposta. Só entra como apoio de um sinal de preço do mesmo par.
        if len(fr) >= 3 and any((i["doc_a"], i["doc_b"]) == (base["doc_a"], base["doc_b"]) for i in ind):
            ind.append({"tipo": "frases_identicas", **base, "n_trechos": len(fr), "trechos": [f[:300] for f in fr[:5]],
                        "obs": "o modelo do órgão pode não estar nos autos: conferir antes de concluir"})
    # quem repete os números de duas ou mais que não se repetem entre si é o MAPA que o órgão montou com elas
    num = [i for i in ind if i["tipo"] in ("valores_em_comum", "precos_identicos")]
    viz: dict[str, set[str]] = collections.defaultdict(set)
    for i in num:
        viz[i["doc_a"]].add(i["doc_b"])
        viz[i["doc_b"]].add(i["doc_a"])
    mapas = {d for d, v in viz.items() if len(v) > 1 and any(b not in viz[a] for a, b in itertools.combinations(v, 2))}
    ind = [i for i in ind if not {i["doc_a"], i["doc_b"]} & mapas]
    return {"empresas": {k: {"titulo": d["peca"]["titulo"], "id": d["peca"]["id"], "paginas": len(d["peca"]["paginas"]),
                             "itens": len(d["itens"]), "valores": len(d["valores"])} for k, d in dados.items()},
            "versoes": versoes, "indicios": ind}


def do_processo(documentos: list[tuple[str, str, str]], publicos: frozenset[str] | set[str] = frozenset()) -> dict:
    """`comparar` sobre os textos já lidos de um processo: [(doc_id, título, texto)], páginas separadas por `\\f`.
    Só entra proposta de empresa IDENTIFICADA por CNPJ: pelo título, «Proposta» e «Proposta - Evento X» viravam duas
    concorrentes sendo a mesma. O que fica sem CNPJ é contado em `sem_empresa`. `publicos` = raízes de ente público."""
    candidatas, orgao, referencias = [], [], []
    for doc_id, titulo, texto in documentos:
        if not interessa(titulo):
            if RX_DO_ORGAO.search(nz(titulo)):
                orgao.append(texto)
            if re.search(r"EDITAL|TERMO DE REFERENCIA|MODELO|PROJETO BASICO|ESTUDO", nz(titulo)):
                referencias.append((_num(doc_id), valores(dict(enumerate(texto.split("\f"))))))
            continue
        for p in separar(doc_id, titulo, texto.split("\f")):
            if eh_proposta(p["titulo"]):
                candidatas.append((p, "\n".join(p["paginas"][n] for n in sorted(p["paginas"]))))
    # quem aparece como cliente em pelo menos tantas peças quanto fora desse papel é o comprador do processo
    papel: collections.Counter = collections.Counter()
    for _, txt in candidatas:
        for raiz, cliente in {(c[:8], all(m)) for c, m in _cnpjs(txt).items()}:
            papel[raiz] += 1 if cliente else -1
    compradores = set(publicos) | {r for r, saldo in papel.items() if saldo > 0}
    pecas, sem = [], 0
    for p, txt in candidatas:
        if cnpj := cnpj_do_fornecedor(txt, compradores):
            pecas.append(p | {"cnpj": cnpj})
        else:
            sem += 1
    r = comparar(pecas, "\n".join(orgao), referencias) if len(pecas) > 1 else {"empresas": {}, "versoes": {}, "indicios": []}
    return r | {"sem_empresa": sem}


_DIZ = {
    "mesmos_erros": lambda i: (f"os mesmos {len(i['erros'])} erros de digitação nas duas, de {i['de']} na que tem menos, em frases que o órgão escreveu certo: " + ", ".join(
        f"«{e['errado']}» por {e['certo']}" for e in i["erros"][:5])),
    "mesmas_coladas": lambda i: (f"as mesmas {len(i['coladas'])} palavras coladas nas duas, de {i['de']} na que tem menos, que o órgão escreveu separadas: " + ", ".join(
        f"«{w.lower()}»" for w in i["coladas"][:5])),
    "mesmo_numero": lambda i: f"o mesmo número de orçamento («{i['numero']}») e a mesma data ({i['data']}) nas duas",
    "markup_uniforme": lambda i: f"{i['n_itens']} itens com a mesma diferença de {i['pct']:+.2f}% entre as duas listas",
    "markup_linear": lambda i: f"os preços de uma lista são os da outra multiplicados por um fator constante ({i.get('n_itens')} itens)",
    "precos_identicos": lambda i: f"preços unitários iguais ou quase iguais em {i.get('n_itens')} itens",
    "valores_em_comum": lambda i: f"{i['em_comum']} de {i['de']} valores com centavos quebrados se repetem nas duas",
    "frases_identicas": lambda i: f"{i['n_trechos']} trechos longos iguais palavra por palavra, ex.: «{i['trechos'][0][:160]}»",
}


def regra(documentos: list[tuple[str, str, str]], publicos: frozenset[str] | set[str] = frozenset()) -> list:
    """[ResultadoRegra] para a perícia — vazio quando não há o que apontar: premissa sem conteúdo gasta cota em todo
    laudo. Falha da conta vira «não avaliável» declarado, nunca silêncio nem perícia parada."""
    from compliance_agent import pericia_regras as PR
    fonte = "comparação por código das propostas dos autos (sei/propostas_autos)"
    try:
        ind = do_processo(documentos, publicos)["indicios"]
    except Exception as e:  # noqa: BLE001 — a perícia segue; o estado fica gravado no laudo
        return [PR.ResultadoRegra(REGRA, ("S5",), PR.INDISPONIVEL, None, False,
                                  f"a comparação das propostas falhou ({type(e).__name__})", fonte)]
    if not ind:
        return []
    pares: dict[tuple, list[dict]] = collections.defaultdict(list)
    for i in ind:
        pares[(i["doc_a"], i["doc_b"])].append(i)
    maiores = sorted(pares.values(), key=len, reverse=True)
    linhas = [f"{v[0]['a']} ({v[0]['doc_a']}) × {v[0]['b']} ({v[0]['doc_b']}): " + "; ".join(_DIZ[i["tipo"]](i) for i in v)
              for v in maiores[:5]]
    if len(maiores) > 5:
        linhas.append(f"e mais {len(maiores) - 5} par(es)")
    return [PR.ResultadoRegra(
        REGRA, ("S5",), PR.PENDENTE, True, True,
        "propostas de empresas diferentes com semelhança incomum — " + " | ".join(linhas)
        + ". Confirmar nos documentos e afastar modelo do órgão, tabela oficial e mesmo grupo econômico", fonte,
        tuple({"doc_id": d, "citacao": ""} for k in pares for d in k))]
