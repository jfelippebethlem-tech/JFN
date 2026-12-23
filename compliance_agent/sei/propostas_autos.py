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
RX_RODAPE = re.compile(r"([^\n]{4,110}?)\s*\((\d{7,10})\)\s*SEI\s+(?:SEI-?\s*)?([\d/.\-]+)\s*/\s*pg\.\s*(\d+)")
MIN_VALORES = 40              # valores quebrados distintos por proposta para a comparação valer
COPIA_MIN = 0.40              # fração do menor conjunto em comum (concorrentes medidos: ≤ 0,11)
MIN_ITENS_PCT = 5             # itens casados para falar em percentual fixo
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


def cnpj_do_fornecedor(texto: str) -> str | None:
    """O CNPJ privado do cabeçalho; ambíguo (certidões, atestados), o que domina o texto (6 em cada 10 menções)."""
    from tools.propostas_sei_extrair import _CNPJ, _PUBLICO_TXT, cnpj_valido, fornecedor_do_documento
    cnpj, motivo = fornecedor_do_documento(texto)
    if cnpj or motivo != "ambiguo":
        return cnpj
    n: collections.Counter = collections.Counter()
    for m in _CNPJ.finditer(texto):
        c = "".join(m.groups())
        linha = texto[texto.rfind("\n", 0, m.start()) + 1:m.end()]
        if cnpj_valido(c) and not _PUBLICO_TXT.search(linha):
            n[c] += 1
    if not n:
        return None
    c, k = n.most_common(1)[0]
    if k >= 3 and k >= .6 * sum(n.values()):
        return c
    # A proposta também traz o CNPJ do CLIENTE (o órgão): «Para … FUNDACAO … 31.930.852/0001-01». Só um pode sobrar.
    linhas, donos = texto.split("\n"), {}
    for i, ln in enumerate(linhas):
        for m in _CNPJ.finditer(ln):
            c = "".join(m.groups())
            if cnpj_valido(c):
                volta = "\n".join(linhas[max(0, i - 3):i + 5])
                donos[c[:8]] = (c, donos.get(c[:8], (c, False))[1] or bool(_PUBLICO_TXT.search(volta) or RX_CLIENTE.search(volta)))
    so = [c for c, cliente in donos.values() if not cliente]
    return so[0] if len(so) == 1 else None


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


def _frases(texto: str) -> set[str]:
    return {f for p in CP._paragrafos(texto, 12) if not _RX_CHAVAO.search(f := CP._n(p))}


def _casados(a: list[dict], b: list[dict]) -> tuple[list[dict], list[dict]]:
    """Os itens que são o MESMO nas duas, já numerados (o casamento por semelhança roda uma vez, não uma por medida).
    Vazio com menos de 5 preços distintos de cada lado: um preço só repetido em 12 lotes regionais (030029/010224/2021)
    dá razão constante por aritmética, não por cópia."""
    ps = CP._pares(a, b)
    if min(len({round(x, 2) for x, _ in ps}), len({round(y, 2) for _, y in ps})) < MIN_ITENS_PCT:
        return [], []
    return tuple([{"descricao": f"item {n}", "valor_unitario": p[k]} for n, p in enumerate(ps)] for k in (0, 1))


def comparar(pecas: list[dict], texto_do_orgao: str = "") -> dict:
    """`pecas` = [{titulo, id, paginas, cnpj?}] de UM processo. Junta versões da mesma empresa (fica a de mais páginas) e
    compara as empresas duas a duas. {empresas, indicios:[{tipo, a, b, …}], versoes}."""
    por: dict[str, list[dict]] = collections.defaultdict(list)
    for p in pecas:
        k = (p.get("cnpj") or "")[:8] or empresa(p["titulo"])
        if k:
            por[k].append(p)
    grupos = {k: max(v, key=lambda p: len(p["paginas"])) for k, v in por.items()}
    versoes = {k: [p["titulo"] for p in v] for k, v in por.items() if len(v) > 1}
    if len(grupos) < 2:                          # sem par não há comparação: nem extrai
        return {"empresas": {k: {"titulo": p["titulo"], "id": p["id"], "paginas": len(p["paginas"])}
                             for k, p in grupos.items()}, "versoes": versoes, "indicios": []}
    dados = {}
    for k, p in grupos.items():
        txt = "\n".join(p["paginas"][n] for n in sorted(p["paginas"]))
        dados[k] = {"peca": p, "itens": itens(p["paginas"])[:ITENS_MAX], "valores": valores(p["paginas"]), "texto": txt,
                    "frases": _frases(txt)}
    cont_v = collections.Counter(v for d in dados.values() for v in d["valores"])
    cont_f = collections.Counter(f for d in dados.values() for f in d["frases"])
    do_orgao = _frases(texto_do_orgao)
    v3, f3 = {v for v, n in cont_v.items() if n >= 3}, {f for f, n in cont_f.items() if n >= 3}
    ind = []
    for a, b in itertools.combinations(sorted(dados), 2):
        x, y = dados[a], dados[b]
        base = {"a": x["peca"]["titulo"], "b": y["peca"]["titulo"], "doc_a": x["peca"]["id"], "doc_b": y["peca"]["id"]}
        ia, ib = _casados(x["itens"], y["itens"])
        for tipo, r in (("markup_uniforme", CP.markup_uniforme(ia, ib, MIN_ITENS_PCT)),
                        ("markup_linear", CP.markup_linear(ia, ib, MIN_ITENS_PCT)),
                        ("precos_identicos", CP.precos_identicos(ia, ib, MIN_ITENS_PCT)),
                        ("valores_em_comum", valores_em_comum(x["valores"], y["valores"], v3))):
            if r and not (tipo == "markup_linear" and any(i["tipo"] == "markup_uniforme" and i["doc_a"] == base["doc_a"]
                                                          and i["doc_b"] == base["doc_b"] for i in ind)):
                ind.append({"tipo": tipo, **base, **r})
        fr = sorted((x["frases"] & y["frases"]) - do_orgao - f3, key=len, reverse=True)
        if len(fr) >= 3:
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


def do_processo(documentos: list[tuple[str, str, str]]) -> dict:
    """`comparar` sobre os textos já lidos de um processo: [(doc_id, título, texto)], páginas separadas por `\\f`.
    Só entra proposta de empresa IDENTIFICADA por CNPJ: pelo título, «Proposta» e «Proposta - Evento X» viravam duas
    concorrentes sendo a mesma. O que fica sem CNPJ é contado em `sem_empresa`."""
    pecas, orgao, sem = [], [], 0
    for doc_id, titulo, texto in documentos:
        if not interessa(titulo):
            if re.search(r"EDITAL|TERMO DE REFERENCIA|MODELO|MINUTA|PLANILHA|E-?MAIL|SOLICITA|PEDIDO|ESTUDO", nz(titulo)):
                orgao.append(texto)
            continue
        for p in separar(doc_id, titulo, texto.split("\f")):
            if not eh_proposta(p["titulo"]):
                continue
            cnpj = cnpj_do_fornecedor("\n".join(p["paginas"][n] for n in sorted(p["paginas"])))
            if cnpj:
                pecas.append(p | {"cnpj": cnpj})
            else:
                sem += 1
    r = comparar(pecas, "\n".join(orgao)) if len(pecas) > 1 else {"empresas": {}, "versoes": {}, "indicios": []}
    return r | {"sem_empresa": sem}


_DIZ = {
    "markup_uniforme": lambda i: f"{i['n_itens']} itens com a mesma diferença de {i['pct']:+.2f}% entre as duas listas",
    "markup_linear": lambda i: f"os preços de uma lista são os da outra multiplicados por um fator constante ({i.get('n_itens')} itens)",
    "precos_identicos": lambda i: f"preços unitários iguais ou quase iguais em {i.get('n_itens')} itens",
    "valores_em_comum": lambda i: f"{i['em_comum']} de {i['de']} valores com centavos quebrados se repetem nas duas",
    "frases_identicas": lambda i: f"{i['n_trechos']} trechos longos iguais palavra por palavra, ex.: «{i['trechos'][0][:160]}»",
}


def regra(documentos: list[tuple[str, str, str]]) -> list:
    """[ResultadoRegra] para a perícia — vazio quando não há o que apontar: premissa sem conteúdo gasta cota em todo
    laudo. Falha da conta vira «não avaliável» declarado, nunca silêncio nem perícia parada."""
    from compliance_agent import pericia_regras as PR
    fonte = "comparação por código das propostas dos autos (sei/propostas_autos)"
    try:
        ind = do_processo(documentos)["indicios"]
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
