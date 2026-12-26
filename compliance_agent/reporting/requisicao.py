# -*- coding: utf-8 -*-
"""requisicao — minuta de requisição de informação, por órgão, pronta para o gabinete assinar.

POR QUE ESTE MÓDULO EXISTE. A varredura produz a lista dos processos sob **restrição de acesso** (o
marcador de cadeado, validado por correlação — 22,42% dos caches sem documentos contra 0,02% dos
caches com documentos, mil vezes de diferença). Lista em banco não abre processo; ofício abre.

O QUE A MINUTA É, E O QUE ELA NÃO É:

  · É um PEDIDO. Requisição de informação não acusa, não qualifica conduta e não antecipa
    juízo — vigora a presunção de legitimidade dos atos administrativos. Há teste travando a
    ausência de qualquer palavra de juízo no texto gerado.
  · Pede a íntegra dos processos restritos **com o fundamento legal da restrição**, porque
    restringir acesso é ato administrativo e ato administrativo se motiva.

FUNDAMENTO: art. 5º, XXXIII da Constituição (direito de acesso), Lei 12.527/2011 (LAI) art. 7º
e art. 24 §1º (prazo), Lei 14.133/2021 art. 169 §3º II (dever de prestar informação ao controle)
e a competência fiscalizatória do art. 70 e 71 c/c art. 75 da Constituição.
"""
from __future__ import annotations

import logging
import sqlite3
from collections import Counter, defaultdict
from datetime import date

from compliance_agent.reporting.intel_base import so_digitos

# Nenhuma palavra de juízo entra no texto. A lista existe para o teste poder travá-la.
PALAVRAS_VEDADAS = ("irregular", "ilegal", "fraude", "improbidade", "desvio", "superfatur",
                    "dolo", "má-fé", "crime", "culpado", "responsabiliza")

_FUNDAMENTO = (
    "art. 5º, XXXIII, da Constituição da República; art. 7º e art. 24, § 1º, da Lei "
    "12.527/2011; art. 169, § 3º, II, da Lei 14.133/2021; e art. 70 e 71, c/c art. 75, da "
    "Constituição da República"
)

# Órgão = os 6 primeiros dígitos do número SEI. É a granularidade em que o ofício é endereçado.
# Conferido em 26/12/2026 contra `contratos_siga.unidade` e a UG das OBs de cada prefixo: 8 dos 11 nomes
# anteriores eram de OUTRO órgão (UERJ saía como Administração Penitenciária; Saúde, como Obras).
_NOMES_ORGAO = {
    "030001": "Secretaria de Estado de Educação",
    "040009": "Secretaria de Estado de Fazenda",
    "070002": "Instituto Estadual do Ambiente (INEA)",
    "080001": "Secretaria de Estado de Saúde",
    "080002": "Fundação Saúde do Estado do Rio de Janeiro",
    "210001": "Secretaria de Estado de Polícia Penal",
    "260006": "Universidade do Estado do Rio de Janeiro (UERJ)",
    "260007": "Universidade do Estado do Rio de Janeiro (UERJ)",
    "270006": "Secretaria de Estado de Defesa Civil (Corpo de Bombeiros)",
    "420001": "Secretaria de Estado de Governo",
    "490001": "Secretaria de Estado de Habitação de Interesse Social",
}


# Fundo não recebe ofício: conta pelo órgão que o gere (sigla no SIGA → nome da secretaria).
_GESTOR_DO_FUNDO = {
    "FUNESBOM": "Secretaria de Estado de Defesa Civil (Corpo de Bombeiros)",
    "SEDEC": "Secretaria de Estado de Defesa Civil (Corpo de Bombeiros)",
    "FES": "Secretaria de Estado de Saúde", "SES": "Secretaria de Estado de Saúde",
    "FUNESPOM": "Secretaria de Estado de Polícia Militar", "SEPM": "Secretaria de Estado de Polícia Militar",
    "FUNPERJ": "Procuradoria Geral do Estado", "PGE": "Procuradoria Geral do Estado",
    "FAF": "Secretaria de Estado de Fazenda", "SEFAZ": "Secretaria de Estado de Fazenda",
    "FACI": "Controladoria Geral do Estado", "CGE": "Controladoria Geral do Estado",
    "RIOPREVIDÊNCIA": "Fundo Único de Previdência Social do Estado (Rioprevidência)",
}


def _orgao(numero_sei: str) -> str:
    d = so_digitos(numero_sei)
    return d[:6] if len(d) >= 6 else ""


def nome_orgao(codigo: str) -> str:
    """Nome quando conhecido; o código quando não. Nunca inventa denominação de órgão."""
    return _NOMES_ORGAO.get(codigo, f"Unidade {codigo}")


def nomes_do_siga(con: sqlite3.Connection, *, minimo: int = 10, parte: float = 0.9) -> dict[str, str]:
    """{prefixo do processo: unidade}, só onde uma unidade responde por 90% dos contratos do prefixo no SIGA.

    Abaixo disso o prefixo é partilhado (150016: DETRAN 73%, PRODERJ 20%) e o ofício sairia para o órgão errado.
    Fundo conta pelo órgão que o gere (`_GESTOR_DO_FUNDO`); fundo sem gestor conhecido fica com o código."""
    cont: dict[str, Counter] = defaultdict(Counter)
    try:
        for proc, unidade in con.execute("SELECT processo, unidade FROM contratos_siga WHERE COALESCE(unidade,'') <> ''"):
            if len(so_digitos(proc)) >= 16:
                nome = unidade.strip()
                cont[_orgao(proc)][_GESTOR_DO_FUNDO.get(nome.split(" - ")[0].strip().upper(), nome)] += 1
    except sqlite3.OperationalError:
        return {}
    out = {}
    for cod, c in cont.items():
        nome, n = c.most_common(1)[0]
        if sum(c.values()) >= minimo and n / sum(c.values()) >= parte \
                and ("FUNDO" not in nome.upper() or nome in _GESTOR_DO_FUNDO.values()):
            out[cod] = nome
    return out


def _pagos(con: sqlite3.Connection, processos: list[str]) -> dict[str, float | None]:
    """OB paga por processo; sem a tabela do SIAFE, vazio (não apurado, que não é zero)."""
    from compliance_agent.llm.conferencia_risco import ob_paga_por_processo
    try:
        return ob_paga_por_processo(con, processos)
    except sqlite3.OperationalError:
        return {}


def _contratados(con: sqlite3.Connection) -> dict[str, float]:
    """{dígitos do processo: maior contrato do SIGA}. O maior, não a soma: o mesmo contrato é registrado mais de uma vez."""
    out: dict[str, float] = {}
    try:
        for proc, valor in con.execute("SELECT processo, CAST(valor_contrato AS REAL) FROM contratos_siga"):
            k = so_digitos(proc)
            if len(k) >= 16:
                out[k] = max(out.get(k, 0.0), valor or 0.0)
    except sqlite3.OperationalError:
        return {}
    return out


def minutas(con: sqlite3.Connection, *, limite_por_orgao: int = 60) -> list[dict]:
    """Uma minuta por órgão, com os processos restritos, os de maior valor (contrato ou OB paga) primeiro.

    Até 26/12/2026 a lista era cortada em 60 por ordem de número: dos 526 da Fundação Saúde saíam os 60 mais antigos.
    O contrato conta porque a OB costuma sair no processo da medição: o 330003/000613/2026 (R$ 48,6 mi) não tem OB própria.

    A fila de captura (`sei_fila_captura`) saiu daqui em 26/12/2026: são processos que a casa ainda não foi buscar,
    e a peça os declarava "não localizados na consulta pública"."""
    por_orgao: dict[str, dict] = {}

    def _slot(cod: str) -> dict:
        return por_orgao.setdefault(cod, {"orgao": cod, "nome": nome_orgao(cod),
                                          "restritos": []})

    try:
        for r in con.execute(
            "SELECT numero_sei, n_docs_restritos, n_docs FROM sei_sigilo "
            "WHERE COALESCE(cadeado,0) = 1 ORDER BY numero_sei"
        ):
            cod = _orgao(r[0])
            if cod:
                _slot(cod)["restritos"].append(
                    {"numero": r[0], "n_docs_restritos": r[1], "n_docs": r[2]})
    except sqlite3.OperationalError:
        logging.getLogger(__name__).debug("requisicao.py:94: exceção ignorada (era except-pass mudo)", exc_info=True)

    pagos = _pagos(con, [p["numero"] for m in por_orgao.values() for p in m["restritos"]])
    siga, contratos = nomes_do_siga(con), _contratados(con)
    saida = []
    for m in por_orgao.values():
        if m["orgao"] not in _NOMES_ORGAO:
            m["nome"] = siga.get(m["orgao"], m["nome"])
        for p in m["restritos"]:
            p["pago"], p["contrato"] = pagos.get(p["numero"]), contratos.get(so_digitos(p["numero"]))
        m["restritos"].sort(key=lambda p: (-max(p["pago"] or 0, p["contrato"] or 0), p["numero"]))
        m["pago"] = sum(p["pago"] or 0 for p in m["restritos"])
        m["n_restritos"] = len(m["restritos"])          # o total, antes do corte da lista
        m["restritos"] = m["restritos"][:limite_por_orgao]
        if m["n_restritos"]:
            saida.append(m)
    return sorted(saida, key=lambda x: (-x["pago"], -x["n_restritos"]))


def _brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _contagem(listados: int, total: int) -> str:
    """'(12)' quando a lista está inteira; '(60 de 214)' quando foi cortada — nunca o corte como total."""
    return f"({total})" if listados >= total else f"({listados} de {total})"


def markdown(minuta: dict, *, data: str | None = None) -> str:
    """A minuta em Markdown, no padrão de entregável da casa."""
    hoje = data or date.today().strftime("%d/%m/%Y")
    L = [
        f"# Requisição de Informação — {minuta['nome']}",
        "",
        f"**Unidade:** {minuta['nome']} (código {minuta['orgao']})  ",
        f"**Data:** {hoje}  ",
        "**Assunto:** Solicitação de acesso à íntegra de processos administrativos",
        "",
        "---",
        "",
        "## 1. Fundamento",
        "",
        f"A presente solicitação tem fundamento no {_FUNDAMENTO}.",
        "",
        "## 2. Do pedido",
        "",
        "Solicita-se a essa unidade, no prazo legal:",
        "",
    ]

    if minuta["restritos"]:
        L += [
            "A íntegra dos processos administrativos relacionados no **Anexo I**, que "
            "se apresentam com acesso restrito na consulta pública, **acompanhada da indicação "
            "do fundamento legal da restrição** de cada um, com menção ao dispositivo e ao ato "
            "que a determinou.",
            "",
        ]
    L += [
        "## 3. Observações",
        "",
        "A presente solicitação tem caráter exclusivamente informativo e instrutório. Não "
        "veicula juízo sobre os atos praticados, aos quais se aplica a presunção de "
        "legitimidade, nem antecipa conclusão de qualquer natureza.",
        "",
    ]

    if minuta["restritos"]:
        L += ["---", "", f"## Anexo I — Processos com acesso restrito "
              f"{_contagem(len(minuta['restritos']), minuta['n_restritos'])}", "",
              "| # | Processo | Contrato no SIGA (R$) | Pago em Ordem Bancária (R$) |", "|---:|---|---:|---:|"]
        for i, p in enumerate(minuta["restritos"], 1):
            L.append(f"| {i} | {p['numero']} | {_brl(p['contrato']) if p.get('contrato') else '—'} | "
                     f"{_brl(p['pago']) if p.get('pago') else '—'} |")
        L += ["", "Contratos conforme o SIGA e pagamentos conforme o SIAFE-Rio. O traço indica que não foi localizado "
              "contrato ou Ordem Bancária paga com o número do processo; o pagamento pode constar de outro processo.", ""]

    return "\n".join(L)


_CSS_PECA = """body{font-family:Georgia,serif;font-size:10.5pt;line-height:1.45;color:#222}
h1{font-size:17pt;color:#1f4e79;border-bottom:2px solid #1f4e79;padding-bottom:6px}h2{font-size:12.5pt;color:#1f4e79;margin-top:18px}
hr{border:0;border-top:1px solid #ccc;margin:14px 0}
table{border-collapse:collapse;width:100%;font-size:8.5pt;line-height:1.3}thead{display:table-header-group}tr{page-break-inside:avoid}
th{background:#1f4e79;color:#fff;text-align:left}th,td{padding:4px 6px;border-bottom:1px solid #ddd;vertical-align:top}
.num{text-align:right;white-space:nowrap}"""


def html(md: str) -> str:
    """HTML da peça para o PDF. O `render_html` do relatório de fornecedor não lê markdown: o ofício saía em branco."""
    from compliance_agent.reporting.consolidado import _md_to_html
    return (f"<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'><style>{_CSS_PECA}</style></head>"
            f"<body>{_md_to_html(md)}</body></html>")
