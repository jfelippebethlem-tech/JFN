# -*- coding: utf-8 -*-
"""Corpus de editais municipais: baixa texto do edital + itens → edital_documento.

POR QUE endpoint cru de itens: pncp.buscar_itens não traz materialOuServico (M/S),
que é o único classificador PREENCHIDO na PCRJ (CATMAT vem ~0%) e serve de
pré-partição barata no agrupamento. Degrada honesto: sem documento acessível →
documento_disponivel=0 (fica fora do peer-diff, não vira 'sem cláusula').
"""
from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from collections import Counter

import httpx

from compliance_agent.collectors import pncp
from compliance_agent.collectors.pncp import PNCP_BASE, _parse_id_pncp


def _material_predominante(itens: list[dict]) -> str | None:
    vals = [it.get("materialOuServico") for it in itens if it.get("materialOuServico")]
    return Counter(vals).most_common(1)[0][0] if vals else None


# 25/12/2026: lia os 5 primeiros arquivos na ordem do PNCP, até 80 mil letras. No pregão 42498600000171-1-000213/2026
# (R$ 2,04 bilhões, 24 arquivos) entravam declaração e termo de sigilo, e ficavam fora o Termo de Referência, as
# Especificações Técnicas e a Prova de Conceito, onde mora o direcionamento.
MAX_ARQUIVOS, MAX_CHARS = 14, 400_000
LIDO_INTEIRO_DESDE = "2026-12-25"
_PESO = ((9, r"declarac|minuta|modelo|formulario|cadastro|sigilo|confidencial|ata de registro"),
         (1, r"termo de referencia|projeto basico|\btr\b|errata|retifica|esclarecimento|impugna"),
         (2, r"especifica|prova de conceito|amostra"), (3, r"habilita|qualifica"), (0, r"edital|aviso"),
         (4, r"estudo tecnico|\betp\b|orcament|planilha|matriz de risco"))


def peso_do_arquivo(a: dict) -> int:
    """Ordem de leitura: edital, termo de referência, especificação e prova de conceito, habilitação; declaração por último."""
    t = unicodedata.normalize("NFKD", str(a.get("titulo") or "")).encode("ascii", "ignore").decode().lower().replace("_", " ")
    for peso, rx in _PESO:
        if re.search(rx, t):
            return peso
    return 0 if str(a.get("tipoDocumentoNome") or "") == "Edital" else 5


async def _itens_crus(id_pncp: str) -> list[dict]:
    pr = _parse_id_pncp(id_pncp)
    if not pr:
        return []
    cnpj, ano, seq = pr
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(f"{PNCP_BASE}/orgaos/{cnpj}/compras/{ano}/{seq}/itens",
                            headers={"User-Agent": "JFN-Compliance/2.0"})
            return r.json() if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError) as e:
        print(f"  itens PNCP {cnpj}/{ano}/{seq}: INDISPONÍVEL ({e})", flush=True)
        return []


async def coletar_um(con, numero_controle_pncp: str) -> dict:
    docs = await pncp.baixar_documentos(numero_controle_pncp, MAX_ARQUIVOS, MAX_CHARS, ordem=peso_do_arquivo, exigir=True)
    itens = await _itens_crus(numero_controle_pncp)
    texto = "\n".join(d.get("texto", "") for d in docs)
    disp = 1 if texto.strip() else 0
    if not disp and con.execute("update edital_documento set coletado_em=datetime('now') where numero_controle_pncp=? "
                                "and documento_disponivel=1", (numero_controle_pncp,)).rowcount:
        con.commit()                            # a releitura veio vazia: fica o texto que já havia
        return {"verificado": True, "documento_disponivel": 0, "n_chars": 0}
    lic = con.execute("select ano, orgao_cnpj, objeto, valor_estimado from pcrj_licitacoes "
                      "where numero_controle_pncp=?", (numero_controle_pncp,)).fetchone()
    con.execute(
        """INSERT INTO edital_documento (numero_controle_pncp, ano, orgao_cnpj, objeto,
              material_servico, valor_estimado, texto, itens_json, documento_disponivel)
           VALUES (?,?,?,?,?,?,?,?,?)
           ON CONFLICT(numero_controle_pncp) DO UPDATE SET texto=excluded.texto,
              itens_json=excluded.itens_json, documento_disponivel=excluded.documento_disponivel,
              material_servico=excluded.material_servico, coletado_em=datetime('now')""",
        (numero_controle_pncp, lic["ano"] if lic else None, lic["orgao_cnpj"] if lic else None,
         lic["objeto"] if lic else None, _material_predominante(itens),
         lic["valor_estimado"] if lic else None, texto[:400_000],
         json.dumps(itens, ensure_ascii=False)[:400_000], disp))
    con.commit()
    return {"verificado": True, "documento_disponivel": disp, "n_chars": len(texto)}


def pendentes(con, limite: int | None = None) -> list[str]:
    """Editais sem leitura ou lidos pela metade (antes de `LIDO_INTEIRO_DESDE`), do maior valor para o menor: só com
    DISPUTA (dispensa e inexigibilidade não têm edital a comparar) e só do RJ — a tabela `pcrj_licitacoes` guarda também Marinha, Exército e Fiocruz, fora do escopo.

    25/12/2026: 14.015 lidos até 11/07 e nenhuma rotina depois; de 2026 havia 8, e o índice de direcionamento parado."""
    from compliance_agent import esfera_orgao
    pend = [r[0] for r in con.execute(
        """select l.numero_controle_pncp from pcrj_licitacoes l
           left join edital_documento e on e.numero_controle_pncp = l.numero_controle_pncp
           where (e.numero_controle_pncp is null or e.coletado_em < ?) and l.objeto is not null
             and (l.modalidade like 'Preg%' or l.modalidade like 'Concorr%')
           order by coalesce(l.valor_estimado, 0) desc, l.numero_controle_pncp""",
        (LIDO_INTEIRO_DESDE,)).fetchall()]
    pend = [nc for nc in pend if esfera_orgao.no_rj(esfera_orgao.cnpj_do_controle_pncp(nc))]
    return pend[:limite] if limite else pend


async def coletar_corpus(con, limite: int | None = None, pausa: float = 0.4) -> dict:
    """Baixa o edital, extrai as cláusulas e recalcula o índice do certame, tudo por código (sem IA). O índice NÃO abre
    caso sozinho: pontuação alta é fila de leitura, não achado."""
    from compliance_agent.editais import clausulas, indice_certame
    pend, com_doc, falhas, n_claus, altos = pendentes(con, limite), 0, 0, 0, 0
    for nc in pend:
        try:
            r = await coletar_um(con, nc)
            com_doc += r["documento_disponivel"]
            if r["documento_disponivel"]:
                e = con.execute("select texto, valor_estimado from edital_documento where numero_controle_pncp=?", (nc,)).fetchone()
                n_claus += clausulas.gravar(con, nc, clausulas.extrair_clausulas(e["texto"], e["valor_estimado"]))
                # confiança 0 = nenhuma família com dado: gravar «BAIXO» seria chamar falta de dado de risco baixo
                if indice_certame.calcular(nc)["confianca"] > 0:
                    altos += indice_certame.calcular_e_persistir(nc, gravar_caso=False)["faixa"] in ("ALTO", "EXTREMO")
        except Exception as e:  # 1 edital ruim não derruba o corpus (INDISPONÍVEL ≠ 0)
            falhas += 1
            print(f"  edital {nc}: falhou ({e})", flush=True)
        await asyncio.sleep(pausa)
    return {"verificado": True, "processados": len(pend), "com_documento": com_doc, "clausulas": n_claus,
            "indice_alto": altos, "falhas": falhas, "faltam": len(pendentes(con))}
