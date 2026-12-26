# -*- coding: utf-8 -*-
"""Quanto do que foi PAGO o motor consegue ler — o número que limita todos os outros.

Por que existe. O painel mostra achados, fila do fiscal e cobertura da perícia, e nenhum deles
diz o mais básico: sobre que fração do dinheiro a casa consegue afirmar alguma coisa. Medido em
2026-08-04, o quadro era este e só existia para quem rodasse ferramenta de linha de comando:

    38.955 processos com OB paga NUNCA foram tocados     R$ 13,86 bi
       234 arquivados sem captura utilizável              (94 sem teor · 86 parciais · 54 sem docs)
     1.941 arquivados e íntegros                          ← a base de tudo que o motor afirma

Um painel que mostra 51 processos EXTREMO sem dizer que eles saem de 1.941 lidos, num universo de
40 mil pagos, deixa a impressão contrária à verdade. INDISPONÍVEL ≠ 0, e ponto cego medido é
melhor que ponto cego calado.

HONESTIDADE: a contagem de "nunca tocados" vem do SIAFE (`ob_orcamentaria_siafe`, status
Contabilizado — OB é pagamento, empenho não), que é a fonte canônica da casa. Folha, previdência
e encargo entram SEPARADOS: não são alvo da fiscalização de contratação, e somá-los ao ponto cego
inflaria o problema com dinheiro que ninguém pretende auditar por este caminho.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parent.parent.parent
_DB = _REPO / "data" / "compliance.db"
_ACERVO = _REPO / "data" / "sei_arquivo"


def _estado_do_acervo(base: Path) -> dict[str, int]:
    """Quantos processos arquivados estão íntegros, parciais, sem teor ou sem índice.

    Lê o manifesto UMA vez por processo. A versão anterior chamava `docs_com_conteudo` e depois
    `captura_integra`, que reabre e reparseia o mesmo JSON — três leituras por processo, 30
    segundos no acervo inteiro. O `J()` do painel aborta em 30s: a promessa rejeitava e a aba
    INTEIRA deixava de renderizar, sem erro no console. Cartão que mata a aba é pior que cartão
    nenhum. (2026-08-04)
    """
    from compliance_agent.sei import acervo_texto

    fora = {"integro": 0, "parcial": 0, "sem_teor": 0, "sem_docs": 0, "teto_de_coleta": 0}
    if not base.is_dir():
        return fora
    for p in base.iterdir():
        if not p.is_dir() or p.name.startswith("_"):
            continue
        mf = p / "manifest.json"
        if not mf.exists():
            continue
        try:
            man = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        docs = [d for d in (man.get("docs") or []) if isinstance(d, dict)]
        if not docs:
            fora["sem_docs"] += 1
            continue
        # mesmo critério do `manifesto_norm.captura_integra` — 60% dos declarados com teor —
        # mas sem reabrir o manifesto: os caminhos já estão em mãos.
        # TETO DE COLETA: o painel dizia 1.941 íntegros enquanto o motor recusava 176 deles.
        # Arquivo montado do CACHE do sweep parado em EXATAMENTE 40 documentos é corte, não
        # processo completo — medido em 2026-08-05: dos 1.902 arquivos vindos do cache, 176 param
        # em 40 e ZERO passa disso; o cache do SEI-170002/000732/2022 registra árvore de 783
        # documentos contra 40 lidos. É a mesma régua de `manifesto_norm.captura_integra`, e a
        # razão de estar duplicada aqui é a de sempre neste arquivo: uma leitura por processo, ou
        # a aba inteira do painel deixa de renderizar.
        if len(docs) == 40 and "CACHE do sweep" in str(man.get("aviso") or ""):
            fora["teto_de_coleta"] += 1
            continue
        com = sum(1 for d in docs
                  if d.get("texto") and acervo_texto.tem_conteudo(p / str(d["texto"])))
        if com == 0:
            fora["sem_teor"] += 1
        elif com >= max(1, int(len(docs) * 0.6)):
            fora["integro"] += 1
        else:
            fora["parcial"] += 1
        # A bandeira `captura_vazia`/`captura_completa` do manifesto NÃO entra aqui de propósito:
        # o disco é que diz o estado da captura, e bandeira desmentida pelo disco é dado velho —
        # a mesma doutrina que `manifesto_norm.captura_integra` aplica desde 2026-08-04.
    return fora


def _resposta_do_sei() -> tuple[dict[str, str], str]:
    """({16 dígitos: 'aberto' | 'restrito'}, início da janela) do que o SEI respondeu ao E2. Levanta se o PG não responde."""
    from compliance_agent.evidencias import dsn_vigente
    from compliance_agent.fluxo import schema
    from tools.sei_inventario_captura import leitura_nativa
    pg = schema.conectar_leitura(dsn_vigente())
    try:
        return leitura_nativa(pg), str(pg.execute("SELECT min(lida_em) FROM public.arvore_leitura").fetchone()[0] or "")
    finally:
        pg.close()


def _restricao_por_unidade(caminho: Path, base: Path) -> dict[str, Any]:
    """Quanto do que a casa TENTOU ler o SEI recusou por nível de acesso — e em que unidade.

    "Nunca tocado" e "tentado e barrado" são cegueiras diferentes, e só a segunda é um limite INSTITUCIONAL.

    26/12/2026: só conta a recusa LITERAL do SEI ao E2 («Unidade atual não possui acesso…»), o mesmo critério de
    `tools/sei_inventario_captura.marca_de_sigilo`. Até aqui valia o registro antigo (`data/sei_restritos.json`), que marcava
    RESTRITO quando a árvore não abria em duas leituras: de 2.421 marcas confirmadas e recentes, 55 têm recusa do SEI, 253 têm
    árvore lida e 2.113 não têm prova. Marca sem recusa não é acesso negado: sai em `a_reconferir`.
    PG fora do ar = INDISPONÍVEL, nunca o número antigo no lugar.
    """
    fora: dict[str, Any] = {"disponivel": False}
    try:
        nativa, desde = _resposta_do_sei()
    except Exception as exc:  # noqa: BLE001 — sem o PG não se afirma restrição nenhuma
        return {**fora, "motivo": f"a leitura do SEI (E2) não respondeu: {type(exc).__name__}"}
    if not nativa:
        return fora
    try:
        reg = json.loads((base.parent / "sei_restritos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        reg = {}
    marcas = {re.sub(r"\D", "", str(e.get("numero") or "")) for e in (reg.values() if isinstance(reg, dict) else ())
              if isinstance(e, dict) and e.get("status") in ("RESTRITO", "RESTRITO?")} - {""}

    nomes: dict[str, str] = {}
    valores: dict[str, float] = {}
    try:
        con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
        try:
            from compliance_agent.ugs import nome_canonico
            conta: dict[str, dict[str, int]] = {}
            # Só o NOME da unidade vem do espelho TFE (metadado: o rótulo mais frequente por prefixo SEI), pela tabela da casa:
            # a OB traz a secretaria-mãe.
            for pre, ug, nome, n in con.execute(
                    "SELECT substr(numero_sei, 5, 6), ug_codigo, ug_nome, COUNT(*) FROM ordens_bancarias "
                    "WHERE numero_sei LIKE 'SEI-%' GROUP BY 1, 2, 3"):
                if pre and (nome := nome_canonico(ug, nome or "")):
                    d = conta.setdefault(str(pre), {})
                    d[nome] = d.get(nome, 0) + int(n or 0)
            nomes = {k: max(v, key=lambda x: v[x]) for k, v in conta.items()}
            # O VALOR PAGO por prefixo é OB PAGA do SIAFE (régua `_ob_paga`) — até 24/11/2026 somava o espelho TFE.
            from compliance_agent.cruzamentos_intel import _ob_paga
            for pre, v in con.execute(
                    f"SELECT substr(processo, 5, 6), COALESCE(SUM(valor), 0) FROM ob_orcamentaria_siafe "
                    f"WHERE {_ob_paga(con)} AND processo LIKE 'SEI-%' GROUP BY 1"):
                if pre:
                    valores[str(pre)] = float(v or 0)
        finally:
            con.close()
    except sqlite3.Error:
        # a mesma consulta traz nome e valor: perdendo-a, perdem-se os dois. Zerar `valores`
        # explicitamente evita ordenar por um rateio pela metade.
        nomes, valores = {}, {}

    por: dict[str, dict[str, int]] = {}
    total = restritos = 0
    for proc, resposta in nativa.items():
        d = por.setdefault(proc[:6], {"lidos": 0, "restritos": 0})
        d["lidos"] += 1
        total += 1
        if resposta == "restrito":
            d["restritos"] += 1
            restritos += 1
    # PERCENTUAL SEM DINHEIRO ENGANA. Medido em 2026-08-04: a unidade que lidera a restrição
    # (040014, 93%) tem 40 processos somando R$ 0,9 mi, enquanto a Fundação Saúde, com 50%,
    # responde por R$ 10,41 bi. Ordenar por percentual poria a primeira no topo do cartão como se
    # fosse o maior ponto cego — e ela é o menor. Ordena-se pelo VALOR barrado.
    unidades = [
        {"ug": ug, "nome": nomes.get(ug, ""), "lidos": d["lidos"], "restritos": d["restritos"],
         "pct": round(100 * d["restritos"] / d["lidos"], 0),
         "valor_pago": round(valores.get(ug, 0.0), 2),
         "valor_sob_restricao": round(valores.get(ug, 0.0) * d["restritos"] / d["lidos"], 2)}
        for ug, d in por.items() if d["lidos"] >= 20 and d["restritos"]
    ]
    unidades.sort(key=lambda u: u["valor_sob_restricao"], reverse=True)
    # A JANELA IMPORTA: a conta é do que o E2 leu desde `desde`, não da experiência inteira da casa.
    return {"disponivel": True, "processos_tentados": total, "restritos": restritos,
            "desde": desde[:10], "a_reconferir": len(marcas - set(nativa)),
            "pct": round(100 * restritos / total, 1) if total else None,
            "por_unidade": unidades[:8],
            "nota_valor": ("`valor_sob_restricao` é RATEIO PROPORCIONAL: o valor pago da unidade "
                           "multiplicado pela fração de processos que o SEI recusou. "
                           "Supõe que o processo barrado vale a média da unidade, o que não se "
                           "sabe — serve para ordenar o ponto cego por relevância, nunca para "
                           "ser citado como quantia."),
            }


def medir(*, db: str | Path | None = None, acervo: Path | None = None) -> dict[str, Any]:
    """Cobertura de captura: o que o motor lê, o que não lê, e quanto dinheiro há de cada lado."""
    caminho = Path(db or os.environ.get("JFN_DB") or _DB)
    base = Path(acervo or _ACERVO)
    if not caminho.exists():
        return {"ok": False, "indisponivel": True, "motivo": "compliance.db ausente"}

    estado = _estado_do_acervo(base)
    con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    try:
        tem = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                          "AND name='ob_orcamentaria_siafe'").fetchone()
        if not tem:
            # A porta fechada é fato independente da fonte de pagamento: sem o SIAFE não se diz
            # QUANTO dinheiro está fora do alcance, mas continua-se dizendo QUANTOS processos a
            # casa tentou ler e não conseguiu. Esconder o limite de acesso por falta de outra
            # tabela seria calar duas coisas por causa de uma.
            return {"ok": True, "indisponivel": True, "acervo": estado,
                    "restricao": _restricao_por_unidade(caminho, base),
                    "motivo": ("`ob_orcamentaria_siafe` ausente — sem a fonte canônica de "
                               "pagamento não se afirma quanto do dinheiro está fora do alcance")}
        # universo: processos SEI com OB paga (régua `_ob_paga`); o resto é empenho/cancelado
        from compliance_agent.cruzamentos_intel import _ob_paga
        universo, pago = con.execute(
            "SELECT COUNT(DISTINCT processo), ROUND(COALESCE(SUM(valor), 0), 2) "
            "FROM ob_orcamentaria_siafe "
            f"WHERE processo LIKE 'SEI-%/%/20%' AND {_ob_paga(con)}").fetchone()
    finally:
        con.close()

    arquivados = sum(estado.values())
    return {
        "ok": True, "indisponivel": False,
        "acervo": estado,
        "restricao": _restricao_por_unidade(caminho, base),
        "arquivados": arquivados,
        "processos_com_ob_paga": universo,
        "nunca_tocados": max(0, (universo or 0) - arquivados),
        "valor_pago_universo": pago,
        "pct_arquivado": round(100 * arquivados / universo, 1) if universo else None,
        "pct_utilizavel": round(100 * estado["integro"] / universo, 1) if universo else None,
        "nota": ("Sobre 'nunca tocados' a casa não afirma NADA — não é ausência de irregularidade, "
                 "é ausência de leitura. Os parciais e sem teor voltam à fila do sweep pelo "
                 "critério do `captura_integra` (ver tools/sei_sweep._arquivo_incompleto)."),
    }
