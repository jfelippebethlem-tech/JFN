# -*- coding: utf-8 -*-
"""Leitura comum da composição de custo por posto (modelo da IN SEGES 5/2017) nos termos de ajuste de contas, com a prova de que o preço composto é o preço pago.

ARMADILHA: os autos juntam composições de empresas que não prestaram o serviço, copiadas de outros processos como pesquisa de preços. Nome e CNPJ no papel não bastam. Aqui o posto só conta
quando o preço unitário dele, no centavo, está na MEDIÇÃO (planilha de medição, relatório analítico, relação do efetivo, faturamento) do mesmo
processo, e a folha traz o CNPJ ou o nome de quem recebeu a ordem bancária ou não tem título de pesquisa. Planilha comparativa da Administração não serve de prova: ela põe as três cotações
em colunas iguais. Sem medição legível ou sem ordem bancária, cala.

LÊ: planilha em que rótulo, percentual e valor saem na mesma linha, e a folha de pagamento analítica da Senior e da Nasajon (`noturno_pago`). NÃO LÊ: texto em que os valores saem longe dos rótulos (Galileu, APPA, Nova Rodovia, parte da Eco Rio) e folha escaneada.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

TIT_TAC = re.compile(r"ajuste de contas|indeniza|reconhecimento de d[íi]vida", re.I)
TIT_FOLHA = re.compile(r"planilha|proposta|custo|forma[çc][ãa]o de pre|composi|faturamento|pesquisa|cota[çc]|tabela|anexo", re.I)
TIT_PESQUISA = re.compile(r"pesquisa|cota[çc]|comparativ|estimativ|mapa", re.I)
TIT_MEDICAO = re.compile(r"medi[çc][ãa]o|anal[íi]tic|efetivo|faturamento|atestad", re.I)
NUM = r"(?:\d{1,3}(?:[.,]\d{3})+[.,]\d{2}|\d+[.,]\d{2})(?![\d%])"
_SEP = r"[\s|]*(?:-?R\$)?[\s|]*"
_SALARIO = re.compile(r"sal[áa]rio[ -]*base\s*(?:100(?:[.,]00)? ?%)?" + _SEP + "(" + NUM + ")", re.I)
_PRECO = re.compile(r"(?:pre[çc]o total|valor total|valor mensal) por empregado:?" + _SEP + "(" + NUM + ")", re.I)
_LINHA = re.compile(r"(?<![\d.,])(\d{1,4})(?:[.,]0+)?" + _SEP + "(" + NUM + r")(?: ?R\$)?" + _SEP + "(" + NUM + ")")
_VALOR = re.compile(r"(?<![\d.,])(" + NUM + r"|\d{4,6}[.,]\d(?![\d%]))")          # a planilha exportada escreve 11019.9
_PESSOA = re.compile(r"(?<![\d.,])\d{9,11}(?![\d.,])|\d{3}\.\d{3}\.\d{3}-\d{2}")
MINIMO = 1_000.0          # preço de um posto; abaixo disso a igualdade no centavo pode ser acaso


def plano(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "")


def num(s: str) -> float:
    """«7.392,60», «7,392.60», «13399,01»."""
    i = max(s.rfind("."), s.rfind(","))
    return float(re.sub(r"[.,]", "", s[:i]) + "." + s[i + 1:])


def valor(rotulo: str, texto: str) -> float:
    """Valor em reais na linha do rótulo (regex), com ou sem percentual antes; 0 se vazio (o traço do campo em branco não deixa passar ao número seguinte)."""
    m = re.search(rf"(?:{rotulo})" + r"[\s|]*(?:-?[\s|]*\(?\d{1,2}(?:[.,]\d{1,4})? ?%\)?(?: ?\([^)\d]{1,12}\))?)?" + _SEP + "(" + NUM + ")", texto, re.I)
    return num(m[1]) if m else 0.0


def postos(texto: str, medicao: dict[float, int]) -> list[dict]:
    """[{nome, cabeca, corpo, m1, salario, preco, quantidade}] dos quadros cujo preço está na medição. `cabeca` = o que vem antes do salário-base (função e escala); `m1` = módulo 1. O preço é o do
    rótulo «por empregado»; se o texto separou o rótulo do valor, o maior número do quadro que a medição paga. O mesmo preço conta uma vez. Função pura."""
    t, out, fim = plano(texto), {}, 0
    ms = list(_SALARIO.finditer(t))
    for m, seguinte in zip(ms, [*ms[1:], None]):
        limite = min(seguinte.start() if seguinte else len(t), m.start() + 9000)
        cabeca, corpo, salario = t[max(fim, m.start() - 420):m.start()], t[m.start():limite], num(m[1])
        p = _PRECO.search(corpo)
        pagos = [num(p[1])] if p else [v for x in _VALOR.finditer(corpo) if 1.8 * salario <= (v := num(x[1])) <= 6 * salario]
        fim = m.start() + p.end() if p else m.end()
        preco = max((v for v in pagos if v in medicao), default=0.0)
        if salario >= MINIMO * 0.9 and preco >= MINIMO:
            i = re.search(r"13 ?º|13 \(d[ée]cimo|m[óo]dulo 2|TOTAL DO M", corpo, re.I)
            out.setdefault(preco, {"nome": nome(cabeca), "cabeca": cabeca, "corpo": corpo, "m1": corpo[:i.start() if i else 600], "salario": salario, "preco": preco, "quantidade": medicao[preco]})
    return list(out.values())


def nome(cabeca: str) -> str:
    """Função do posto no alto do quadro; vazio se não achou."""
    m = (re.search(r"caracter[íi]sticas distintas\) ?(.{4,70}?) ?\b2 (?:Classif|Sal[áa]rio)", cabeca, re.I)
         or re.search(r"([A-ZÀ-Ú][A-ZÀ-Ú0-9 /().-]{4,60}?) ?(?:\d{1,2} )?(?:Dados para composi|1 Sal[áa]rio Normativo)", cabeca)
         or re.search(r"Ocupa[çc][õo]es ([A-ZÀ-Ú][A-ZÀ-Ú .-]{6,60}?) Adicional", cabeca))
    return re.sub(r"^.*\d{4} +", "", m[1]).strip() if m else ""


def medidos(texto: str) -> dict[float, int]:
    """{unitário: quantidade de postos} da medição. Linha «quantidade × unitário = total» dá a quantidade; em medição por empregado contam-se os
    documentos diferentes na linha do unitário (a tabela de preços no alto da folha não os tem, e a lista repetida não conta duas vezes). Sem isso vale um posto: piso."""
    t, linhas = plano(texto), {}
    for m in _LINHA.finditer(t):
        q, u, tot = int(m[1]), num(m[2]), num(m[3])
        if q > 1 and u >= MINIMO and abs(q * u - tot) <= 0.011 * q:
            linhas[u] = linhas.get(u, 0) + q
    pessoas: dict[float, set] = {}
    marcas = [(m.start(), m[0]) for m in _PESSOA.finditer(t)]
    i, atual = 0, None
    for m in _VALOR.finditer(t):
        while i < len(marcas) and marcas[i][0] < m.start():
            atual, i = marcas[i], i + 1
        if (u := num(m[1])) >= MINIMO:
            quem = pessoas.setdefault(u, set())
            if atual and m.start() - atual[0] < 260:
                quem.add(atual[1])
    return {u: linhas.get(u) or max(len(q), 1) for u, q in pessoas.items()}


def da_contratada(texto: str, titulo: str, credores: list[tuple[str, str]]) -> bool:
    """A folha é de quem recebeu: traz o CNPJ (raiz) ou o nome do credor da OB; sem nenhum dos dois, só se o título não é de pesquisa e a folha não traz CNPJ de outra empresa."""
    raizes = {re.sub(r"\D", "", c)[:8] for c in re.findall(r"\d{2}[.,]\d{3}\.\d{3}/\d{4}-\d{2}", texto)}
    if raizes & {re.sub(r"\D", "", c)[:8] for c, _ in credores}:
        return True
    t = C.norm(texto)
    if any(len(n := " ".join(C.norm(nome).split()[:3])) > 8 and n in t for _, nome in credores):
        return True
    return not raizes and not TIT_PESQUISA.search(titulo)


_DINHEIRO = r"(?<![\d.,])((?:\d{1,3}(?:\.\d{3})+|\d{1,3}),\d{2})"
_DESCONTO = (r"(?:INSS|Imposto de Renda|Vale Transporte|Vale refei[çc][ãa]o|Desconto de Vale Alimenta[çc][ãa]o|Desconto de Vale Transporte|Faltas|Atrasos|DSR sobre Faltas|Pens[ãa]o \w+|"
             r"Empr[ée]stimo[^\d]{0,40}|Mensalidade[^\d]{0,40})")


def _rubrica(nome_: str, bloco: str) -> tuple[float, float]:
    """(valor, horas ou referência) da rubrica na folha Nasajon, em que o texto sai como «valor referência [desconto valor referência] rubrica»."""
    m = re.search(_DINHEIRO + r"(?: (\d{1,3}(?:[:,]\d+)?))? (?:" + _DESCONTO + " " + _DINHEIRO + r"(?: [\d.,:]+)? )?(?:" + nome_ + ")", bloco, re.I)
    return (num(m[1]), float(re.split("[:,]", m[2])[0]) if m[2] else 0.0) if m else (0.0, 0.0)


def noturno_pago(folha: str) -> dict[float, list[dict]]:
    """{salário-base: [{horas, noturno, insalubre}]} dos empregados com adicional noturno na folha analítica; `noturno` inclui o reflexo no repouso (DSR) e a «Hora Extra Normal», que pode ser a hora noturna reduzida. Lê a da Senior (rubricas 1950 e 1951) e a
    da Nasajon. Linha em que horas × salário não dão de 20% a 50% do valor da hora sai: o texto trocou as colunas. Função pura."""
    t, out = plano(folha), {}
    brutos = []
    for b in t.split("Colaborador:")[1:]:
        s = re.search(_DINHEIRO + " Sal[áa]rio Base", b)
        v = {c: re.search(rf"(?<![\d.,]){c} 01( \d{{4}} 0\d)? " + _DINHEIRO + " " + _DINHEIRO + "(?: " + _DINHEIRO + ")?", b) for c in ("1950", "1951")}
        if s and v["1950"]:
            n, i = ((num(m[4] if m[1] and m[4] else m[3]) if m else 0.0) for m in (v["1950"], v["1951"]))
            brutos.append((num(s[1]), num(v["1950"][2]), n, 0.0, i))
    ini = 0
    for m in re.finditer(r"Sal\.Contr\.: ?" + _DINHEIRO, t):
        b, ini = t[max(ini, m.start() - 1500):m.start()], m.end()
        n, h = _rubrica("Adicional Noturno", b)
        if n:
            brutos.append((num(m[1]), h, n, _rubrica(r"DSR(?! sobre)", b)[0] + _rubrica("Hora Extra Normal", b)[0], _rubrica("Insalubridade(?: a maior)?", b)[0]))
    for sal, h, n, reflexo, i in brutos:
        if h and 0.2 * sal / 220 * 0.95 <= n / h <= 0.5 * 1.4 * sal / 120:
            out.setdefault(sal, []).append({"horas": h, "noturno": round(n + reflexo, 2), "insalubre": i})
    return out
