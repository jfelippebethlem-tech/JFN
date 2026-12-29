# -*- coding: utf-8 -*-
"""Bolsas científicas ligadas à UERJ, à UENF e à UEZO em fontes PÚBLICAS, ao lado do salário da folha do Estado (dono, 29/12/2026).

O SIAFE paga bolsa a «credor genérico» (ver `bolsas_universidades`), então quantidade e modalidade vêm de quem publica: CAPES (mestrado,
doutorado, pós-doutorado), DataUERJ (iniciação, por quem financia), Relatório de Gestão da UENF (cotas CNPq), tabela de valores da FAPERJ
e Portal da Transparência federal (só para contar docente que recebeu do CNPq). Cada fonte é independente: a que falha mantém o último
dado, sai marcada «erro» e a rodada termina com código 1. Nome e CPF só ficam na memória; o que se grava são contagens e somas.
Bolsa federal (CAPES, CNPq) NÃO é gasto do Estado do Rio."""
from __future__ import annotations

import csv
import io
import json
import re
import statistics
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from compliance_agent.collectors.arquivos import abrir_banco, dir_dados, gravar_atomico
from compliance_agent.pcrj.nomes import normalizar

ARQUIVO = "bolsas_cientificas.json"
VERSAO_LEITOR = "leitor:1"              # entra na assinatura da CAPES: mudou o leitor, relê o arquivo igual
TETO_MENSAL = 30_000.0                  # nenhuma bolsa chega perto; acima disso o separador decimal foi lido errado
AGENTE = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
_UERJ, _UENF = "FUNDACAO UNIVERSIDADE DO ESTADO RJ", "UNIVERSIDADE EST DO NORTE FLUMINENSE DARCY RIBEIRO"
UNIVERSIDADES = {_UERJ: "UERJ", _UENF: "UENF"}
INSTITUICOES = ("UERJ", "UENF", "UEZO")
FEDERAL, ESTADUAL = "federal", "estadual"
NOTA_ESFERA = {FEDERAL: "Recurso federal: não é gasto do Estado do Rio.", ESTADUAL: "Recurso do Estado do Rio."}
_DOCENTE = re.compile(r"^PROFESSOR")
_TECNICO = re.compile(r"^(T[ÉE]CNICO UNIVERSIT|AUXILIAR T[ÉE]CNICO|PROFISSIONAL DE N[ÍI]VEL)")

CAPES_API = "https://dadosabertos.capes.gov.br/api/3/action/package_search?rows=50&q=bolsistas+diretoria+programas+bolsas"
_CAPES_PACOTE = re.compile(r"^(\d{4})-a-\d{4}-bolsistas-dos-programas-da-diretoria-de-programas-e-bolsas-no-pais-dpb$")
CNPQ_URL = "https://portaldatransparencia.gov.br/download-de-dados/despesas-favorecidos/{}"
UERJ_API = "https://www.uerj.br/wp-json/wp/v2/media?search=datauerj&per_page=100&media_type=application"
UENF_API = "https://uenf.br/posgraduacao/wp-json/wp/v2/media?search=Relatorio-de-gestao&per_page=50"
FAPERJ_URL = "https://faperj.br/rp/downloads/Valores_de_bolsas_auxilio_instalacao.pdf"

INDISPONIVEL = [
    {"o_que": "Bolsas e auxílios do CNPq por instituição e modalidade (inclui produtividade e auxílio à pesquisa)",
     "tentado": "29/12/2026: dadosabertos.cnpq.br derruba a conexão (curl e leitor de página); dados.gov.br pede chave (401); "
                "o Portal da Transparência federal traz o pagamento à pessoa, sem instituição nem modalidade."},
    {"o_que": "Valor pago nas bolsas de iniciação científica, por instituição",
     "tentado": "DataUERJ e o relatório da UENF dão quantidade, não valor; o SIAFE paga em lote a credor genérico."},
    {"o_que": "Bolsas da FAPERJ por instituição",
     "tentado": "A FAPERJ publica a tabela de valores e listas nominais por edital (só concessões novas), sem total por instituição."},
    {"o_que": "Bolsas da FAETEC", "tentado": "Nenhuma fonte pública com total por modalidade foi encontrada."},
]


def _pedir(url: str, metodo: str = "GET"):
    return urllib.request.urlopen(urllib.request.Request(url, method=metodo, headers={"User-Agent": AGENTE}), timeout=300)


class Rede:
    """A porta para fora, trocável no teste."""

    def json(self, url: str):
        with _pedir(url) as r:
            return json.load(r)

    def marca(self, url: str) -> str:
        with _pedir(url, "HEAD") as r:
            return r.headers.get("Last-Modified") or f"{r.headers.get('Content-Length')} bytes"

    def baixar(self, url: str, destino: Path) -> None:
        with _pedir(url) as r, open(destino, "wb") as f:
            while bloco := r.read(1 << 20):
                f.write(bloco)


def _texto_pdf(pdf: Path) -> str:
    r = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise OSError(f"pdftotext falhou: {r.stderr.strip()[:200]}")
    return r.stdout


def _linha(instituicao, ano, modalidade, financiador, esfera, quantidade, unidade, bolsas_mes=None, valor=None) -> dict:
    return {"instituicao": instituicao, "ano": ano, "modalidade": modalidade, "financiador": financiador, "esfera": esfera,
            "quantidade": quantidade, "unidade": unidade, "bolsas_mes": bolsas_mes, "valor_pago": valor,
            "valor_medio_mensal": round(valor / bolsas_mes, 2) if valor is not None and bolsas_mes else None}


# ── CAPES ─────────────────────────────────────────────────────────────────────────────────────────

def _cpf6(mascara: str) -> str:
    d = re.sub(r"\D", "", mascara or "")
    return d if len(d) == 6 else ""


def reais(texto: str) -> float:
    """A CAPES troca o separador de um ano para outro: «26.400,00» (2022), «41600.00» (2023 e 2024), «3100,00» (2025)."""
    t = (texto or "").strip()
    if not t:
        return 0.0
    if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d{1,2}|\d+(,\d{1,2})?", t):
        return float(t.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d+\.\d{1,2}", t):
        return float(t)
    raise ValueError(f"valor em formato desconhecido: {t[:30]!r}")


def _nivel(texto: str) -> str:
    t = texto.strip().upper()
    if "DOUTORA" in t and "PÓS" in t:
        return "Pós-doutorado"                      # «Estágio pós-doutoral» em 2022
    if "INICIAÇÃO" in t and "EXTENS" in t:
        return "Iniciação à extensão"
    return t.capitalize()


def novo_acumulado() -> dict:
    return {"soma": defaultdict(lambda: [set(), 0, 0.0]), "docentes": defaultdict(set)}


def ler_capes(linhas, docentes: set[tuple[str, str]], acumulado: dict) -> None:
    """Um arquivo nacional de bolsistas para dentro do acumulado (um ano pode vir em mais de um arquivo).

    Até 2022 só há a instituição de ESTUDO; de 2023 em diante usa-se a de ORIGEM (a que detém a bolsa)."""
    leitor = csv.DictReader(linhas, delimiter=";")
    campos = set(leitor.fieldnames or ())
    lado = "ORIGEM" if "SG_IES_ORIGEM" in campos else "ESTUDO"
    falta = {"AN_REFERENCIA", "NM_BOLSISTA", "NR_DOCUMENTO", f"SG_IES_{lado}", f"SG_UF_IES_{lado}", "DS_NIVEL", "QT_BOLSA_ANO",
             "VL_BOLSA_ANO"} - campos
    if falta:
        raise ValueError(f"CAPES mudou as colunas: faltam {sorted(falta)}")
    for r in leitor:
        pessoa, ano = (_cpf6(r["NR_DOCUMENTO"]), normalizar(r["NM_BOLSISTA"])), int(r["AN_REFERENCIA"])
        achados = acumulado["docentes"][ano]            # o ano entra mesmo sem nenhum docente: zero medido
        if pessoa in docentes:
            achados.add(pessoa)
        if r[f"SG_UF_IES_{lado}"] != "RJ" or r[f"SG_IES_{lado}"] not in INSTITUICOES:
            continue
        s = acumulado["soma"][(r[f"SG_IES_{lado}"], ano, _nivel(r["DS_NIVEL"]), lado.lower())]
        s[0].add(pessoa)
        s[1] += int(r["QT_BOLSA_ANO"] or 0)
        s[2] += reais(r["VL_BOLSA_ANO"])


def resumir_capes(acumulado: dict) -> tuple[list[dict], dict[str, int]]:
    if caro := [k for k, (_, m, v) in acumulado["soma"].items() if m and v / m > TETO_MENSAL]:
        raise ValueError(f"média mensal acima de R$ {TETO_MENSAL:.0f}: leitura de valor errada em {caro[:3]}")
    linhas = [{**_linha(i, a, n, "CAPES", FEDERAL, len(p), "bolsistas", m, round(v, 2)), "instituicao_pela": lado}
              for (i, a, n, lado), (p, m, v) in sorted(acumulado["soma"].items())]
    return linhas, {str(a): len(p) for a, p in sorted(acumulado["docentes"].items())}


def ler_arquivo_capes(arquivo: Path, docentes: set, acumulado: dict) -> None:
    """A CAPES publica uns anos em UTF-8 e outros em Latin-1: a codificação é decidida no arquivo inteiro, antes de somar."""
    codificacao = "utf-8-sig"
    try:
        with open(arquivo, encoding=codificacao) as fh:
            while fh.read(1 << 20):
                pass
    except UnicodeDecodeError:
        codificacao = "latin-1"
    with open(arquivo, encoding=codificacao, newline="") as fh:
        ler_capes(fh, docentes, acumulado)


def fonte_capes(rede, pasta: Path, anterior: dict, docentes: dict) -> dict:
    pacotes = [(int(m[1]), p) for p in rede.json(CAPES_API)["result"]["results"] if (m := _CAPES_PACOTE.match(p["name"]))]
    if not pacotes:
        raise ValueError("o catálogo da CAPES não traz o conjunto de bolsistas da DPB")
    recursos = sorted((r for r in max(pacotes, key=lambda x: x[0])[1]["resources"] if r["format"].upper() == "CSV"),
                      key=lambda r: r["url"])
    # «docentes» entra na assinatura: folha nova refaz o cruzamento mesmo com o arquivo igual
    todos = set().union(*docentes.values()) if docentes else set()
    assinatura = [f"{r['url']}|{r.get('last_modified') or r.get('created')}" for r in recursos] + [f"folha:{max(docentes, default='')}", VERSAO_LEITOR]
    if anterior.get("assinatura") == assinatura:
        return anterior
    acumulado = novo_acumulado()
    for r in recursos:
        destino = pasta / "capes.csv"
        rede.baixar(r["url"], destino)
        ler_arquivo_capes(destino, todos, acumulado)
        destino.unlink()
    linhas, cruzados = resumir_capes(acumulado)
    if not linhas:
        raise ValueError("nenhuma linha de UERJ, UENF ou UEZO nos arquivos da CAPES")
    return {"assinatura": assinatura, "linhas": linhas, "docentes_bolsistas_por_ano": cruzados,
            "atualizado_na_origem": max(str(r.get("last_modified") or r.get("created"))[:10] for r in recursos)}


# ── Portal da Transparência: CNPq × docentes ──────────────────────────────────────────────────────

def pagos_pelo_cnpq(linhas, docentes: set) -> set:
    leitor = csv.DictReader(linhas, delimiter=";")
    falta = {"Código Favorecido", "Nome Favorecido", "Nome Órgão", "Valor Recebido"} - set(leitor.fieldnames or ())
    if falta:
        raise ValueError(f"o Portal mudou as colunas: faltam {sorted(falta)}")
    out = set()
    for r in leitor:
        if not r["Nome Órgão"].startswith("Conselho Nacional de Desenvolvimento") or not r["Código Favorecido"].startswith("***"):
            continue
        pessoa = (_cpf6(r["Código Favorecido"]), normalizar(r["Nome Favorecido"]))
        if pessoa in docentes and float(r["Valor Recebido"].replace(".", "").replace(",", ".") or 0) > 0:
            out.add(pessoa)
    return out


def fonte_cnpq(rede, pasta: Path, anterior: dict, docentes: dict) -> dict:
    """`docentes` = {(competência, universidade): {(cpf6, nome)}}. Cada mês da folha é cruzado com o mesmo mês no Portal."""
    meses = {}
    for comp in sorted({c for c, _ in docentes}):
        url = CNPQ_URL.format(comp.replace("-", ""))
        try:
            meses[comp] = (url, rede.marca(url))
        except OSError:                             # mês que o Portal ainda não publicou
            continue
    if not meses:
        raise ValueError("o Portal não publicou nenhum dos meses que a folha tem")
    assinatura = [f"{c}|{m}" for c, (_, m) in sorted(meses.items())]
    if anterior.get("assinatura") == assinatura:
        return anterior
    por_mes, uniao, base = [], defaultdict(set), defaultdict(set)
    for comp, (url, _) in sorted(meses.items()):
        destino = pasta / "cnpq.zip"
        rede.baixar(url, destino)
        do_mes = {u: p for (c, u), p in docentes.items() if c == comp}
        with zipfile.ZipFile(destino) as z, z.open(z.namelist()[0]) as bruto:
            achados = pagos_pelo_cnpq(io.TextIOWrapper(bruto, encoding="latin-1", newline=""), set().union(*do_mes.values()))
        destino.unlink()
        for u, pessoas in sorted(do_mes.items()):
            uniao[u] |= pessoas & achados
            base[u] |= pessoas
            por_mes.append({"instituicao": u, "competencia": comp, "docentes_na_folha": len(pessoas),
                            "receberam_do_cnpq": len(pessoas & achados)})
    return {"assinatura": assinatura, "atualizado_na_origem": max(meses), "por_mes": por_mes,
            "no_periodo": [{"instituicao": u, "docentes_na_folha": len(base[u]), "receberam_do_cnpq": len(uniao[u]),
                            "meses": sorted(meses)} for u in sorted(base)]}


# ── DataUERJ, UENF, FAPERJ ────────────────────────────────────────────────────────────────────────

_COLUNAS_IC = (("Iniciação científica", "UERJ", ESTADUAL), ("Iniciação científica", "CNPq (PIBIC)", FEDERAL),
               ("Iniciação científica", "CNPq (PIBIC ações afirmativas)", FEDERAL),
               ("Iniciação científica no ensino médio", "CNPq (PIBIC-EM)", FEDERAL),
               ("Iniciação tecnológica", "CNPq (PIBITI)", FEDERAL), ("Iniciação científica júnior", "UERJ", ESTADUAL))


def ler_datauerj(texto: str) -> list[dict]:
    """Quadro «Bolsas de iniciação: concessão», linha da UERJ inteira. Vazio se o quadro mudou de desenho ou a soma não fecha."""
    for bloco in re.split(r"BOLSAS DE INICIAÇÃO: CONCESSÃO", texto)[1:]:
        cabeca = re.search(r"UERJ - (20\d\d)(.*?)\n[ \t]*UERJ((?:[ \t]+[\d.]+){7})[ \t]*\n", bloco[:12000], re.S)
        if not cabeca or not re.search(r"I\.C\. \(PIBIC\).*PIBIC-AF.*PIBIC-EM.*PIBITI.*I\.C\. Jr", cabeca[2], re.S):
            continue
        n = [int(x.replace(".", "")) for x in cabeca[3].split()]
        if sum(n[:6]) == n[6]:
            return [_linha("UERJ", int(cabeca[1]), m, f, e, q, "bolsas") for (m, f, e), q in zip(_COLUNAS_IC, n)]
    return []


def ler_uenf(texto: str) -> list[dict]:
    """Cotas CNPq aprovadas, como escritas no Relatório de Gestão da pró-reitoria."""
    t = re.sub(r"\s+", " ", texto)
    if not (ano := re.search(r"Relatório de [Gg]estão[^.]{0,80}?\b(20\d\d)\b", t) or re.search(r"[Aa]o longo de (20\d\d)", t)):
        return []
    out = []
    for regra, modalidade, programa in (
            (r"Aprovação de (\d+) \([^)]*\) bolsas de IC\b", "Iniciação científica", "CNPq (PIBIC)"),
            (r"PIBIC-Af\).{0,300}?concedido um total de (\d+) \(", "Iniciação científica", "CNPq (PIBIC ações afirmativas)"),
            (r"Aprovação de (\d+) \([^)]*\) bolsas de IT\b", "Iniciação tecnológica", "CNPq (PIBITI)")):
        if m := re.search(regra, t):
            out.append(_linha("UENF", int(ano[1]), modalidade, programa, FEDERAL, int(m[1]), "cotas aprovadas"))
    return out


def ler_faperj(texto: str) -> dict[str, float]:
    return {re.sub(r"\s+", " ", m[1]).strip(): float(m[2].replace(".", "").replace(",", "."))
            for m in re.finditer(r"^\s*(\S.*?)\s+R\$\s*([\d.]+,\d{2})\s*$", texto, re.M)}


def _pdfs(rede, pasta: Path, anterior: dict, itens: list[tuple[str, str]], ler) -> dict:
    """Lista [(url, marca na origem)]: lê cada PDF e junta; o mesmo ano em duas edições conta uma vez."""
    assinatura = [f"{u}|{m}" for u, m in itens]
    if itens and anterior.get("assinatura") == assinatura:
        return anterior
    linhas = {}
    for url, _ in itens:
        destino = pasta / "doc.pdf"
        rede.baixar(url, destino)
        for x in ler(_texto_pdf(destino)):
            linhas[(x["instituicao"], x["ano"], x["modalidade"], x["financiador"])] = x
        destino.unlink()
    if not linhas:
        raise ValueError(f"{len(itens)} documento(s) e nenhum quadro reconhecido")
    return {"assinatura": assinatura, "linhas": [linhas[k] for k in sorted(linhas)],
            "atualizado_na_origem": max(m for _, m in itens)[:10]}


def _midias(rede, api: str, nome: str) -> list[tuple[str, str]]:
    return sorted((m["source_url"], m.get("modified") or m.get("date") or "") for m in rede.json(api)
                  if re.search(nome, m["source_url"].rsplit("/", 1)[-1], re.I) and m["source_url"].lower().endswith(".pdf"))


def fonte_datauerj(rede, pasta, anterior, _):
    return _pdfs(rede, pasta, anterior, _midias(rede, UERJ_API, r"data_?uerj"), ler_datauerj)


def fonte_uenf(rede, pasta, anterior, _):
    return _pdfs(rede, pasta, anterior, _midias(rede, UENF_API, r"gest[aã]o.*proppg"), ler_uenf)


def fonte_faperj(rede, pasta, anterior, _):
    marca = rede.marca(FAPERJ_URL)
    if anterior.get("assinatura") == [marca]:
        return anterior
    destino = pasta / "faperj.pdf"
    rede.baixar(FAPERJ_URL, destino)
    valores = ler_faperj(_texto_pdf(destino))
    destino.unlink()
    if "Iniciação Científica" not in valores:
        raise ValueError("a tabela da FAPERJ não traz «Iniciação Científica»")
    return {"assinatura": [marca], "valores": valores, "atualizado_na_origem": marca}


FONTES = {
    "capes": (fonte_capes, "CAPES, dados abertos: bolsistas da Diretoria de Programas e Bolsas no País", "https://dadosabertos.capes.gov.br"),
    "cnpq_portal": (fonte_cnpq, "Portal da Transparência federal: recebimentos por favorecido (CNPq)", CNPQ_URL.format("")),
    "datauerj": (fonte_datauerj, "UERJ, Anuário DataUERJ: bolsas de iniciação", "https://www.uerj.br"),
    "uenf": (fonte_uenf, "UENF, Relatório de Gestão da pró-reitoria de pesquisa: cotas CNPq", "https://uenf.br/posgraduacao"),
    "faperj": (fonte_faperj, "FAPERJ, tabela de valores de bolsas", FAPERJ_URL),
}


# ── folha do Estado ───────────────────────────────────────────────────────────────────────────────

def competencias_fechadas(con, hoje: date | None = None) -> list[str]:
    """Competências com pelo menos 90% das linhas da maior, anteriores ao mês corrente (o mês em curso ainda muda)."""
    n = dict(con.execute("SELECT competencia, count(*) FROM registros_folha WHERE fonte='gesperj_estado' AND orgao_nome IN (?,?) GROUP BY 1",
                         (_UERJ, _UENF)))
    mes = (hoje or date.today()).strftime("%Y-%m")
    return sorted(c for c, k in n.items() if c < mes and k >= 0.9 * max(n.values()))


def docentes_da_folha(con, hoje: date | None = None) -> dict:
    """{(competência, universidade): {(cpf6, nome)}} — fica na memória."""
    out = defaultdict(set)
    for comp in competencias_fechadas(con, hoje):
        for cpf, nome, orgao, cargo in con.execute(
                "SELECT cpf, nome, orgao_nome, cargo FROM registros_folha WHERE fonte='gesperj_estado' AND competencia=? "
                "AND orgao_nome IN (?,?)", (comp, _UERJ, _UENF)):
            if _DOCENTE.match(cargo or "") and _cpf6(cpf):
                out[(comp, UNIVERSIDADES[orgao])].add((_cpf6(cpf), normalizar(nome)))
    return dict(out)


def salarios(con, hoje: date | None = None) -> list[dict]:
    """Mediana e média do salário bruto por VÍNCULO na última competência fechada."""
    if not (comps := competencias_fechadas(con, hoje)):
        return []
    por = defaultdict(list)
    for orgao, cargo, bruto in con.execute(
            "SELECT orgao_nome, cargo, remuneracao_bruta FROM registros_folha WHERE fonte='gesperj_estado' AND competencia=? "
            "AND orgao_nome IN (?,?) AND remuneracao_bruta > 0", (comps[-1], _UERJ, _UENF)):
        if categoria := "docente" if _DOCENTE.match(cargo or "") else "técnico" if _TECNICO.match(cargo or "") else None:
            por[(UNIVERSIDADES[orgao], categoria)].append(bruto)
    return [{"instituicao": i, "categoria": c, "competencia": comps[-1], "vinculos": len(v), "mediana": round(statistics.median(v), 2),
             "media": round(statistics.fmean(v), 2), "fonte": "folha do Estado (GESPERJ), salário bruto"}
            for (i, c), v in sorted(por.items())]


def comparar(sal: list[dict], linhas: list[dict], valores: dict) -> list[dict]:
    """Salário × valor mensal da bolsa. Iniciação: tabela FAPERJ (estadual). Mestrado e doutorado: média paga pela CAPES (federal),
    na instituição, no ano mais recente."""
    out = []
    for s in sal:
        bolsas = []
        if v := valores.get("Iniciação Científica"):
            bolsas.append(("Iniciação científica", v, ESTADUAL, "tabela de valores da FAPERJ"))
        for nivel in ("Mestrado", "Doutorado"):
            proprias = [x for x in linhas if x["instituicao"] == s["instituicao"] and x["modalidade"] == nivel
                        and x["financiador"] == "CAPES" and x["valor_medio_mensal"]]
            if proprias:
                x = max(proprias, key=lambda y: y["ano"])
                bolsas.append((nivel, x["valor_medio_mensal"], FEDERAL, f"CAPES, média paga por bolsa-mês em {x['ano']}"))
        out += [{**s, "bolsa": m, "bolsa_mensal": v, "esfera_da_bolsa": e, "fonte_da_bolsa": f, "nota": NOTA_ESFERA[e],
                 "salario_mediano_em_bolsas": round(s["mediana"] / v, 1)} for m, v, e, f in bolsas]
    return out


# ── coleta e saída ────────────────────────────────────────────────────────────────────────────────

def _ler_estado() -> dict:
    arq = dir_dados() / ARQUIVO
    return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}


def montar(con=None, hoje: date | None = None) -> dict:
    """Bloco `bolsas_cientificas` do painel: o que foi coletado, mais o salário da folha, lido agora."""
    estado = _ler_estado()
    if not estado:
        return {"disponivel": False, "motivo": "a coleta de bolsas científicas ainda não rodou"}
    fechar, con = con is None, con or abrir_banco()
    try:
        sal = salarios(con, hoje)
    finally:
        if fechar:
            con.close()
    f = estado["fontes"]
    linhas = [{**x, "fonte": k, "nota": NOTA_ESFERA[x["esfera"]]} for k, d in f.items() for x in d.get("linhas", ())]
    valores = f.get("faperj", {}).get("valores", {})
    return {"disponivel": True, "gerado_em": estado["gerado_em"],
            "fontes": [{"id": k, "nome": FONTES[k][1], "endereco": FONTES[k][2], "situacao": d.get("situacao"), "erro": d.get("erro"),
                        "atualizado_na_origem": d.get("atualizado_na_origem"), "conferido_em": d.get("conferido_em")} for k, d in f.items()],
            "bolsas": linhas, "valores_faperj": valores, "salarios": sal, "comparacao": comparar(sal, linhas, valores),
            "docentes_com_recurso_federal": {
                "cnpq": {k: f.get("cnpq_portal", {}).get(k, []) for k in ("no_periodo", "por_mes")},
                "capes_bolsistas_por_ano": f.get("capes", {}).get("docentes_bolsistas_por_ano", {}),
                "como_se_confirma": "Nome e os seis dígitos do CPF que a folha e a fonte federal mostram. Contagem, sem identificar ninguém.",
                "ressalva": "Não é irregularidade: docente pode receber bolsa ou auxílio federal. O recurso do CNPq inclui bolsa, auxílio "
                            "e outros pagamentos, sem distinção na fonte. Recurso federal não é gasto do Estado. A contagem da CAPES "
                            "compara o ano da bolsa com a folha atual, não o mesmo mês."},
            "indisponivel": INDISPONIVEL}


def gravar_tabela(con, fontes: dict) -> int:
    """A tabela dá ao sensor de ingestão a idade de cada fonte (`coletado_em` = última conferência na origem que deu certo)."""
    con.execute("CREATE TABLE IF NOT EXISTS bolsas_cientificas (fonte TEXT, instituicao TEXT, ano INTEGER, modalidade TEXT, "
                "financiador TEXT, esfera TEXT, quantidade INTEGER, unidade TEXT, bolsas_mes INTEGER, valor_pago REAL, "
                "atualizado_na_origem TEXT, coletado_em TEXT, PRIMARY KEY (fonte, instituicao, ano, modalidade, financiador))")
    n = 0
    for fonte, d in fontes.items():
        if d.get("situacao") == "erro" or not d.get("linhas"):
            continue                                    # fica o dado anterior, com a data antiga
        con.execute("DELETE FROM bolsas_cientificas WHERE fonte=?", (fonte,))
        for x in d["linhas"]:
            con.execute("INSERT INTO bolsas_cientificas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (fonte, x["instituicao"], x["ano"], x["modalidade"], x["financiador"], x["esfera"], x["quantidade"], x["unidade"],
                         x["bolsas_mes"], x["valor_pago"], d["atualizado_na_origem"], d["conferido_em"]))
            n += 1
    con.commit()
    return n


def coletar(rede=None, leitura=None, escrita=None, hoje: date | None = None) -> dict:
    rede = rede or Rede()
    leitura, escrita = leitura or abrir_banco(), escrita or abrir_banco()
    docentes = docentes_da_folha(leitura, hoje)
    por_comp = defaultdict(set)
    for (comp, _), pessoas in docentes.items():
        por_comp[comp] |= pessoas
    anterior, fontes, novas, erros = _ler_estado().get("fontes", {}), {}, 0, []
    dir_dados().mkdir(parents=True, exist_ok=True)
    for nome, (ler, _, _) in FONTES.items():
        velho = anterior.get(nome, {})
        with tempfile.TemporaryDirectory(prefix="bolsas_", dir=dir_dados()) as pasta:
            try:
                d = ler(rede, Path(pasta), velho, dict(por_comp) if nome == "capes" else docentes)
                mudou = d.get("assinatura") != velho.get("assinatura")
                novas += mudou
                fontes[nome] = {**d, "situacao": "dado novo" if mudou else "sem novidade", "erro": None,
                                "conferido_em": datetime.now().isoformat(timespec="seconds")}
            except Exception as e:  # noqa: BLE001 — uma fonte fora não derruba as outras; sai no estado e no código de saída
                fontes[nome] = {**velho, "situacao": "erro", "erro": f"{type(e).__name__}: {e}"[:300]}
                erros.append(nome)
    linhas = gravar_tabela(escrita, fontes)
    gravar_atomico(dir_dados() / ARQUIVO, json.dumps({"gerado_em": datetime.now().isoformat(timespec="seconds"), "fontes": fontes},
                                                     ensure_ascii=False))
    painel = dir_dados() / "bolsas_universidades.json"
    if painel.exists():
        d = json.loads(painel.read_text(encoding="utf-8"))
        d["bolsas_cientificas"] = montar(leitura, hoje)
        gravar_atomico(painel, json.dumps(d, ensure_ascii=False))
    return {"conferidas": len(FONTES) - len(erros), "fontes": len(FONTES), "novas": novas, "linhas": linhas,
            "erros": {n: fontes[n]["erro"] for n in erros}}


def main() -> int:
    r = coletar()
    print(f"bolsas_cientificas: conferidas {r['conferidas']} de {r['fontes']} fontes na origem; novas: {r['novas']}; linhas: {r['linhas']}")
    for nome, erro in r["erros"].items():
        print(f"bolsas_cientificas: {nome} falhou: {erro}", file=sys.stderr)
    return 1 if r["erros"] else 0


if __name__ == "__main__":
    sys.exit(main())
