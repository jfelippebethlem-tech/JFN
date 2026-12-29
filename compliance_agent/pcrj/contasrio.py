# -*- coding: utf-8 -*-
"""Despesa por credor da PCRJ — arquivos abertos do Rio Transparente (CGM).

DESCOBERTA (2026-07-10): o portal novo (transparencia.prefeitura.rio) é vitrine;
o app ContasRio (contasrio.rio.rj.gov.br) é Vaadin 8 = server-side, NÃO scrapear.
Os dados abertos reais vivem no ASP legado:
  https://riotransparente.rio.rj.gov.br/web/index.asp?cmd=dadosAbertos
  → arquivos https://riotransparente.rio.rj.gov.br/arquivos/Open_Data_<Família>_<ANO>.csv
Famílias: Empenhos (favorecido + emp/liq/pago + modalidade + fundamentação),
Doc_Pago, Desp, Contratos, Favorecidos, Rec — **2008 a 2023**. Encoding latin-1; separador ';'; valores pt-BR.

2024 EM DIANTE (achado em 28/12/2026): a família mudou de nome e de página. Está em contasrio.rio.rj.gov.br/ContasRio/#!Dados Abertos,
com os arquivos no mesmo servidor: Open_Data_EMP_<ANO>.csv (empenho a empenho, com credor, processo e pago), LIQ, RPN e RPP; UTF-8 e
outras colunas. Até aqui este módulo dizia «sem arquivo aberto» porque só lia a página antiga. Conferido na fonte: a soma do EMP de 2025
e de 2026 bate ao centavo com a do Open_Data_Desp do mesmo ano nas três fases.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import httpx
import requests

from compliance_agent.adaptadores import rede_segura

from compliance_agent.emendas.coletor import parse_brl

BASE = "https://riotransparente.rio.rj.gov.br"
_PAG_DADOS_ABERTOS = f"{BASE}/web/index.asp?cmd=dadosAbertos"
PRIMEIRO_ANO_EMP = 2024      # daqui em diante a despesa por credor sai como Open_Data_EMP_<ANO>.csv
_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) JFN-fiscalizacao/1.0"}
_TIMEOUT = 120

_REPO = Path(__file__).resolve().parent.parent.parent
DIR_ARQUIVOS = _REPO / "data" / "contasrio"


def descobrir_arquivos() -> dict:
    """Inventário dos CSVs anuais publicados (exclui recortes Covid, redundantes)."""
    try:
        r = httpx.get(_PAG_DADOS_ABERTOS, headers=_UA, timeout=60)
        r.raise_for_status()
        html = r.content.decode("latin-1", errors="replace")
    except httpx.HTTPError as e:
        return {"verificado": False, "arquivos": [], "motivo": f"riotransparente: {e}"}
    arquivos = []
    for m in re.finditer(r'href="([^"]*arquivos/Open_Data_([A-Za-z_]+?)_(\d{4})\.csv)"', html):
        url, familia, ano = m.group(1), m.group(2), int(m.group(3))
        if "covid" in familia.lower():
            continue
        if not url.startswith("http"):
            url = f"{BASE}/{url.lstrip('/')}"
        arquivos.append({"familia": familia, "ano": ano, "url": url})
    arquivos.sort(key=lambda a: (a["familia"], a["ano"]))
    return {"verificado": True, "arquivos": arquivos, "motivo": None}


def baixar(url: str, destino: Path) -> Path:
    """Download em streaming (arquivos de ~50 MB; nada em memória)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".part")
    # `url` vem de href da página de dados abertos (dado externo): cliente seguro anti-SSRF (O0.4)
    rede_segura.obter_para_arquivo(url, "contasrio", tmp, headers=_UA, timeout=_TIMEOUT)
    tmp.replace(destino)
    return destino


_TIPOS_EXTERNOS = {"PESSOA JURIDICA", "PESSOA FISICA"}


def _e_credor_externo(row: dict) -> bool:
    """PESSOA JURIDICA/FISICA = credor externo; ORGAO/MATRICULA = interno.

    Valores reais do arquivo (2023): ORGAO, PESSOA JURIDICA, PESSOA FISICA,
    MATRICULA (servidor — lente da folha, não desta tabela)."""
    return (row.get("Tipo de favorecido") or "").strip().upper() in _TIPOS_EXTERNOS


_TIPO_EMP = {"PJ": "PESSOA JURIDICA", "PF": "PESSOA FISICA"}


def _do_emp(row: dict) -> dict:
    """Linha do Open_Data_EMP (2024+) com os nomes de coluna do Open_Data_Empenhos. Lá o valor vem partido entre líquido e retido, e o
    que está «a pagar» já foi liquidado: pago = líquido + retido; liquidado = pago + a pagar."""
    v = {k: parse_brl(row.get(k)) for k in ("Valor_Liquido_Pago", "Valor_Retido_Pago", "Valor_Liquido_Liquidado_a_Pagar",
                                            "Valor_Retido_Liquidado_a_Pagar")}
    pago = v["Valor_Liquido_Pago"] + v["Valor_Retido_Pago"]
    tipo = (row.get("Tipo_Favorecido") or "").strip()
    return {"Exercício do empenho": row.get("Exercicio"), "Descrição do órgão executor": row.get("Descricao_Orgao_Unidade_Gestora"),
            "Tipo de favorecido": _TIPO_EMP.get(tipo, tipo), "Código do favorecido": row.get("Codigo_Favorecido"),
            "Favorecido": row.get("Descricao_Favorecido"), "Natureza da despesa": row.get("Codigo_Natureza_Despesa"),
            "Fonte de recursos": row.get("Codigo_Fonte_Recurso"), "Valor empenhado": parse_brl(row.get("Valor_Atualizado")),
            "Valor pago": pago,
            "Valor liquidado": pago + v["Valor_Liquido_Liquidado_a_Pagar"] + v["Valor_Retido_Liquidado_a_Pagar"]}


def _normaliza_doc(row: dict) -> str:
    """O arquivo TIRA zeros à esquerda do documento → repõe (CNPJ 14, CPF 11)
    e mascara CPF (LGPD)."""
    d = re.sub(r"\D", "", row.get("Código do favorecido") or "")
    tipo = (row.get("Tipo de favorecido") or "").strip().upper()
    if tipo == "PESSOA JURIDICA":
        d = d.zfill(14)
        return d
    d = d.zfill(11)
    return f"***{d[3:9]}**"


def carregar_empenhos_csv(con, caminho: Path | str, arquivo_origem: str) -> int:
    """Agrega Open_Data_Empenhos (até 2023) ou Open_Data_EMP (2024+) por (exercício, órgão, credor, natureza, fonte)
    e faz upsert em pcrj_despesa. Retorna nº de linhas agregadas gravadas.

    POR QUE agregar: a tabela pcrj_despesa é a lente credor×órgão da perícia;
    o grão empenho-a-empenho (datas, modalidade, fundamentação) fica no arquivo
    em data/contasrio/ para drill-down sob demanda (camada 2).
    """
    ag: dict[tuple, list] = {}
    # o arquivo da CGM é latin-1; amostras/testes podem estar em utf-8 —
    # utf-8 estrito primeiro (falha rápido no latin-1 real), depois latin-1
    with open(caminho, "rb") as fb:
        amostra = fb.read(1 << 20)
    try:
        amostra.decode("utf-8")
        enc = "utf-8-sig"
    except UnicodeDecodeError:
        enc = "latin-1"
    with open(caminho, encoding=enc, newline="") as fh:
        rd = csv.DictReader(fh, delimiter=";")
        rd.fieldnames = [c.strip() for c in rd.fieldnames or []]
        novo = "Codigo_Favorecido" in rd.fieldnames
        for row in rd:
            if novo:
                row = _do_emp(row)
            if not _e_credor_externo(row):
                continue
            chave = (
                int((row.get("Exercício do empenho") or "0").strip() or 0),
                (row.get("Descrição do órgão executor") or "").strip(),
                _normaliza_doc(row),
                (row.get("Natureza da despesa") or "").strip(),
                (row.get("Fonte de recursos") or "").strip(),
            )
            # o nome fica FORA da chave: a tabela não o tem na sua, e duas grafias do mesmo documento se sobrescreviam (2023: R$ 23.534,43)
            v = ag.setdefault(chave, [0.0, 0.0, 0.0, (row.get("Favorecido") or "").strip()])
            v[0] += parse_brl(row.get("Valor empenhado"))
            v[1] += parse_brl(row.get("Valor liquidado"))
            v[2] += parse_brl(row.get("Valor pago"))
    if not ag:
        raise ValueError(f"{arquivo_origem}: nenhum credor lido (formato mudou?); a base fica como estava")
    n = 0
    # o arquivo é a foto do ano: linha que saiu dele (credor ou fonte corrigidos) não pode continuar somando
    con.execute("UPDATE pcrj_despesa SET empenhado=0, liquidado=0, pago=0 WHERE arquivo_origem=?", (arquivo_origem,))
    for (exercicio, orgao, doc, natureza, fonte), (emp, liq, pago, nome) in ag.items():
        con.execute(
            """INSERT INTO pcrj_despesa
                 (exercicio, orgao, credor_documento, credor_nome, natureza,
                  fonte_recurso, empenhado, liquidado, pago, arquivo_origem)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(exercicio, orgao, credor_documento, natureza, fonte_recurso, arquivo_origem)
               DO UPDATE SET credor_nome=excluded.credor_nome, empenhado=excluded.empenhado,
                 liquidado=excluded.liquidado, pago=excluded.pago,
                 coletado_em=datetime('now')""",
            (exercicio, orgao, doc, nome, natureza, fonte, emp, liq, pago, arquivo_origem))
        n += 1
    con.commit()
    return n


# ── Família `Desp`: por dotação, 2024+ ─────────────────────────────────────────────────────────
# Medido em 2026-09-02: `Empenhos`, `Favorecidos`, `Contratos` e `Doc_Pago` param em 2023 (404
# para 2024+; o por credor segue em `EMP`, ver o topo). `Desp` responde 200 para 2024, 2025 e 2026 — e NÃO está listada na página de
# dados abertos para esses anos; só se acha testando o padrão de URL.
#
# LIMITE que decide o que dá para perguntar: `Desp` NÃO tem credor. É despesa agregada por
# dotação (órgão, unidade, função, natureza, fonte). Serve para execução por ÓRGÃO/natureza;
# NÃO serve para o elo contrato×execução por credor — esse vem de `Empenhos` (até 2023) e `EMP` (2024+).
#
# Traz as três fases separadas (Empenhada / Liquidada / Paga), então a distinção que importa
# — empenho ≠ liquidação ≠ pagamento — está preservada no dado, não colapsada num "valor".
DDL_DESP_DOTACAO = """
CREATE TABLE IF NOT EXISTS pcrj_despesa_dotacao (
    exercicio        INTEGER,
    orgao            VARCHAR,
    orgao_nome       VARCHAR,
    unidade          VARCHAR,
    unidade_nome     VARCHAR,
    funcao           VARCHAR,
    subfuncao        VARCHAR,
    programa         VARCHAR,
    acao             VARCHAR,
    fonte_recurso    VARCHAR,
    natureza         VARCHAR,
    natureza_nome    VARCHAR,
    modalidade       VARCHAR,
    elemento         VARCHAR,
    dotacao_inicial   DOUBLE,
    dotacao_atualizada DOUBLE,
    empenhado        DOUBLE,
    liquidado        DOUBLE,
    pago             DOUBLE,
    pagamento_rp     DOUBLE,
    arquivo_origem   VARCHAR,
    coletado_em      TIMESTAMP DEFAULT (datetime('now')),
    PRIMARY KEY (exercicio, orgao, unidade, natureza, fonte_recurso, acao, arquivo_origem)
)
"""


def carregar_desp_csv(con, caminho: Path | str, arquivo_origem: str) -> int:
    """Carrega Open_Data_Desp_<ANO>.csv em pcrj_despesa_dotacao. Devolve nº de linhas gravadas.

    Agrega pela PK (várias linhas do CSV caem na mesma dotação quando diferem só em item
    patrimonial). Somar as fases separadamente preserva empenho ≠ liquidação ≠ pago.
    """
    con.execute(DDL_DESP_DOTACAO)
    with open(caminho, "rb") as fb:
        amostra = fb.read(1 << 20)
    try:
        amostra.decode("utf-8")
        enc = "utf-8-sig"
    except UnicodeDecodeError:
        enc = "latin-1"
    ag: dict[tuple, list] = {}
    with open(caminho, encoding=enc, newline="") as fh:
        for row in csv.DictReader(fh, delimiter=";"):
            g = lambda k: (row.get(k) or "").strip()  # noqa: E731
            chave = (int(g("Exercicio") or 0), g("Orgao"), g("Unidade_Orcamentaria"),
                     g("Codigo_Natureza_Despesa"), g("Fonte_Recurso"), g("Codigo_Acao"))
            v = ag.get(chave)
            if v is None:
                v = ag[chave] = [g("Descricao_Orgao"), g("Descricao_Unidade_Orcamentaria"),
                                 g("Codigo_Funcao"), g("Codigo_Subfuncao"), g("Codigo_Programa"),
                                 g("Descricao_Natureza Despesa"), g("Codigo_Modalidade_Aplicacao"),
                                 g("Codigo_Elemento"), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
            for i, col in enumerate(("Dotacao_Inicial", "Dotacao_Atualizada", "Despesa_Empenhada",
                                     "Despesa_Liquidada", "Despesa_Paga", "Pagamento_RP")):
                v[8 + i] += parse_brl(g(col))
    n = 0
    for (ex, org, uni, nat, fonte, acao), d in ag.items():
        con.execute(
            """INSERT OR REPLACE INTO pcrj_despesa_dotacao
               (exercicio, orgao, orgao_nome, unidade, unidade_nome, funcao, subfuncao,
                programa, acao, fonte_recurso, natureza, natureza_nome, modalidade, elemento,
                dotacao_inicial, dotacao_atualizada, empenhado, liquidado, pago, pagamento_rp,
                arquivo_origem)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ex, org, d[0], uni, d[1], d[2], d[3], d[4], acao, fonte, nat, d[5], d[6], d[7],
             d[8], d[9], d[10], d[11], d[12], d[13], arquivo_origem))
        n += 1
    con.commit()
    return n


def _data_iso(s: str | None) -> str | None:
    """'28/04/2022' → '2022-04-28' (os CSVs usam dd/mm/aaaa; PNCP usa ISO —
    normalizar aqui mantém pcrj_contratos homogêneo p/ os detectores)."""
    s = (s or "").strip()
    if not s or "/" not in s:
        return s or None
    d, m, a = (s.split("/") + ["", "", ""])[:3]
    return f"{a}-{m.zfill(2)}-{d.zfill(2)}" if a else None


def carregar_contratos_csv(con, caminho: Path | str, arquivo_origem: str) -> int:
    """Open_Data_Contratos → pcrj_contratos (chave sintética, fonte='contasrio').

    POR QUE chave sintética: o CSV não tem numeroControlePNCP; a PK natural é
    (ano, órgão, nº do instrumento). Prefixo 'contasrio:' evita colidir com as
    linhas vindas do PNCP (que preenchem 2024+)."""
    with open(caminho, "rb") as fb:
        amostra = fb.read(1 << 20)
    try:
        amostra.decode("utf-8")
        enc = "utf-8-sig"
    except UnicodeDecodeError:
        enc = "latin-1"
    n = 0
    with open(caminho, encoding=enc, newline="") as fh:
        for row in csv.DictReader(fh, delimiter=";" if ";" in amostra.decode(enc, "replace")[:200] else ","):
            ano = (row.get("Ano instrumento") or "").strip()
            nr = (row.get("Nr instrumento") or "").strip()
            orgao = (row.get("Órgão executor") or "").strip()  # é o CÓDIGO do órgão
            if not (ano and nr):
                continue
            doc = re.sub(r"\D", "", row.get("Código favorecido") or "")
            if len(doc) == 14:
                pass
            elif 0 < len(doc) < 14 and (row.get("Espécie") or ""):
                doc = doc.zfill(14) if len(doc) >= 8 else doc
            acrescimo = parse_brl(row.get("Valor do acréscimo ou redução"))
            reg = {
                "numero_controle_pncp": f"contasrio:{ano}:{orgao}:{nr}",
                "ano": int(ano) if ano.isdigit() else None,
                "orgao_cnpj": None,
                "orgao_nome": (row.get("Descrição do órgão executor") or "").strip(),
                "unidade": (row.get("Descrição da unidade orçamentária executora") or "").strip(),
                "fornecedor_documento": doc,
                "fornecedor_nome": (row.get("Favorecido") or "").strip(),
                "tipo": (row.get("Espécie") or "").strip(),
                "objeto": (row.get("Objeto") or "").strip(),
                "valor_inicial": parse_brl(row.get("Valor inicial do instrumento")),
                "valor_global": parse_brl(row.get("Valor atualizado do instrumento")),
                "data_assinatura": _data_iso(row.get("Data da assinatura")),
                "vigencia_ini": _data_iso(row.get("Data início previsto")),
                "vigencia_fim": _data_iso(row.get("Data fim previsto")),
                "num_aditivos": 1 if abs(acrescimo) > 0.005 else 0,
                "fonte": "contasrio",
            }
            cols = list(reg)
            sets = ",".join(f"{c}=excluded.{c}" for c in cols if c != "numero_controle_pncp")
            con.execute(
                f"INSERT INTO pcrj_contratos ({','.join(cols)}) "
                f"VALUES ({','.join(':' + c for c in cols)}) "
                f"ON CONFLICT(numero_controle_pncp) DO UPDATE SET {sets}", reg)
            n += 1
    con.commit()
    return n


_FAMILIAS = {"Empenhos": carregar_empenhos_csv, "Contratos": carregar_contratos_csv}


def coletar_exercicios(con, anos: list[int], familias: tuple[str, ...] = ("Empenhos",)) -> dict:
    """Baixa e carrega as famílias pedidas (Empenhos→pcrj_despesa, Contratos→
    pcrj_contratos) dos anos indicados. Streaming, 1 arquivo por vez (VM-safe)."""
    inv = descobrir_arquivos()
    if not inv["verificado"]:
        return inv
    resultado: dict = {}
    for fam in familias:
        disp = {a["ano"]: a for a in inv["arquivos"] if a["familia"] == fam}
        carregar = _FAMILIAS[fam]
        for ano in anos:
            chave = f"{fam}_{ano}"
            if fam == "Empenhos" and ano >= PRIMEIRO_ANO_EMP:
                nome = f"Open_Data_EMP_{ano}.csv"
                try:
                    baixar(f"{BASE}/arquivos/{nome}", DIR_ARQUIVOS / nome)
                except (requests.RequestException, OSError) as e:      # ano recém-virado: o arquivo ainda não saiu
                    resultado[chave] = f"INDISPONÍVEL ({type(e).__name__}: {str(e)[:120]})"
                    continue
                resultado[chave] = carregar(con, DIR_ARQUIVOS / nome, nome)
                continue
            if ano not in disp:
                resultado[chave] = "INDISPONÍVEL (sem arquivo aberto desta família)"
                continue
            destino = DIR_ARQUIVOS / f"Open_Data_{fam}_{ano}.csv"
            baixar(disp[ano]["url"], destino)
            resultado[chave] = carregar(con, destino, destino.name)
    return {"verificado": True, "resultado": resultado, "motivo": None}
