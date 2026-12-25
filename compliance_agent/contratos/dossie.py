# -*- coding: utf-8 -*-
"""Dossiê compartilhado do contrato — o BARRAMENTO anti-monólito.

Junta num único dict, com proveniência por campo, tudo que os pensamentos
precisam: o contrato, os aditivos (PNCP termos), os pagamentos (pcrj_despesa),
os itens/preços (PNCP) e os sinais do fornecedor (emenda/sanção/rede). Cada
"cabeça" lê daqui e escreve seus achados; nenhuma refaz coleta.
"""
from __future__ import annotations

import re
import sqlite3

import asyncio

from compliance_agent.esfera_orgao import RAIZ_MUNICIPIO_RIO


def tem_tabela(con, nome: str) -> bool:
    return bool(con.execute("select 1 from sqlite_master where type='table' and name=?",
                            (nome,)).fetchone())


def sinais_fornecedor(con, doc: str, com_rede: bool) -> list[str]:
    sinais = []
    if not doc:
        return sinais
    # A VIGÊNCIA VIAJA COM O SINAL. "fornecedor sancionado (CEIS)" é atemporal, e o dossiê é sobre
    # um contrato que TEM data: sem o período, quem lê não distingue a sanção que já valia à época
    # daquela que começou anos depois. Medido em 2026-08-10 no detector irmão das emendas: 87,9%
    # dos casamentos favorecido×sanção eram de sanção POSTERIOR ao ato.
    if tem_tabela(con, "sancoes_federais"):
        _s = con.execute("select cadastro, data_inicio, data_fim from sancoes_federais "
                         "where cpf_cnpj=? order by data_inicio desc limit 1", (doc,)).fetchone()
        if _s:
            _ini = str(_s[1] or "")[:10] or "início n/d"
            _fim = str(_s[2] or "")[:10] or "sem fim declarado"
            sinais.append(f"fornecedor sancionado ({_s[0] or 'CEIS'}, {_ini} a {_fim} — "
                          "conferir se vigia na data do contrato)")
    if tem_tabela(con, "emenda_favorecidos") and con.execute(
            "select 1 from emenda_favorecidos where documento_favorecido=? limit 1", (doc,)).fetchone():
        sinais.append("favorecido de emenda federal")
    if com_rede and tem_tabela(con, "rede_socios_fornecedores"):
        try:
            if con.execute("select 1 from rede_socios_fornecedores where raiz=? limit 1",
                           (doc[:8],)).fetchone():
                sinais.append("sócio liga ≥2 fornecedores (rede)")
        except sqlite3.Error:
            pass
    return sinais


def _itens_default(numero_compra: str) -> list[dict]:
    from compliance_agent.collectors import pncp
    return asyncio.run(pncp.buscar_itens(numero_compra))


def _itens_da_compra(numero_compra: str | None, itens_fn) -> tuple[list[dict], str]:
    """(itens, proveniência) da COMPRA que originou o contrato. 25/12/2026: ia o número do contrato, e o de software saía
    com os itens de uma compra de vale-transporte. Sem compra de origem ou sem resposta, INDISPONÍVEL dito."""
    from compliance_agent.collectors.pncp import PncpIndisponivel
    if not numero_compra:
        return [], "INDISPONÍVEL: o contrato não traz a compra de origem"
    try:
        return itens_fn(numero_compra), f"PNCP itens da compra {numero_compra}"
    except (PncpIndisponivel, ValueError) as exc:
        return [], f"INDISPONÍVEL: {exc}"


def montar_dossie(con, numero_controle_pncp: str, com_rede: bool = True, itens_fn=None) -> dict:
    """Retorna o dossiê {contrato, aditivos, pagamentos, itens, sinais_fornecedor, proveniencia}."""
    itens_fn = itens_fn or _itens_default
    c = con.execute(
        """select numero_controle_pncp, ano, orgao_cnpj, orgao_nome, fornecedor_documento,
                  fornecedor_nome, tipo, objeto, valor_inicial, valor_global, data_assinatura,
                  vigencia_ini, vigencia_fim, num_aditivos, numero_compra
           from pcrj_contratos where numero_controle_pncp=?""", (numero_controle_pncp,)).fetchone()
    contrato = dict(c) if c else {"numero_controle_pncp": numero_controle_pncp}
    aditivos = [dict(r) for r in con.execute(
        """select sequencial_termo, numero_termo, objeto, valor_acrescido, valor_global,
                  prazo_aditado_dias, vigencia_fim, qualif_acrescimo, qualif_vigencia, fundamento_legal
           from contrato_aditivo where numero_controle_pncp=? order by sequencial_termo""",
        (numero_controle_pncp,)).fetchall()]
    doc = contrato.get("fornecedor_documento")
    # pcrj_despesa é a despesa da PREFEITURA DO RIO por credor (todas, não só deste contrato). Contrato de outro
    # contratante (Fiocruz, União, Estado) não tem pagamento ali: somar o CNPJ lá dava "Pago (OB)" de outra esfera e
    # outro período (19/11/2026: R$ 98,1 mi num contrato federal da Fiocruz). Outro contratante → INDISPONÍVEL.
    orgao = re.sub(r"\D", "", str(contrato.get("orgao_cnpj") or ""))
    if orgao and not orgao.startswith(RAIZ_MUNICIPIO_RIO):
        doc_pag = None
    else:
        doc_pag = doc
    pag = con.execute(
        """select coalesce(sum(empenhado),0), coalesce(sum(liquidado),0), coalesce(sum(pago),0)
           from pcrj_despesa where credor_documento=?""", (doc_pag,)).fetchone() if doc_pag else None
    pagamentos = ({"empenhado": pag[0], "liquidado": pag[1], "pago": pag[2],
                   "escopo": "despesa da Prefeitura do Rio ao CNPJ (todas, não só deste contrato)"} if pag else
                  {"indisponivel": "contratante fora da Prefeitura do Rio: pagamento não está no ContasRio"} if doc else {})
    itens, prov_itens = _itens_da_compra(contrato.get("numero_compra"), itens_fn)
    return {
        "contrato": contrato,
        "aditivos": aditivos,
        "pagamentos": pagamentos,
        "itens": itens,
        "sinais_fornecedor": sinais_fornecedor(con, doc, com_rede),
        "proveniencia": {
            "contrato": "pcrj_contratos (PNCP)", "aditivos": "PNCP termos api/pncp/v1",
            "pagamentos": "pcrj_despesa (ContasRio)", "itens": prov_itens,
            "sinais_fornecedor": "CEIS/emendas/rede local"},
    }
