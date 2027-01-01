"""Dados REAIS do site novo (jfn-site) — 27/11/2026. Cada número sai com fonte, recorte e estado
(VERIFICADO | INDISPONIVEL), regra 9 do CLAUDE.md: nada no painel sem proveniência.

Recortes (decididos pela medida de 27/11, não por suposição):
  • "pago" = OB paga do SIAFE pela regra única `cruzamentos_intel._ob_paga`;
  • "a fornecedores" = credor com CNPJ (14 dígitos). Credor genérico "CG…" (folha, tributos, consignações; R$ 245 bi)
    e credor = UG (transferências internas; R$ 43 bi) NÃO são fornecedores e ficam fora;
  • a data do SIAFE é TEXTO DD/MM/AAAA — convertida antes de comparar.
Empenho e liquidação por contrato: NE/NL ainda não coletadas → INDISPONIVEL (o site mostra assim, nunca zero).
Uso: python -m tools.site_dados <saida.json>"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from compliance_agent import ugs
from compliance_agent.credor_generico import raizes_publicas
from compliance_agent.entidades_gov import eh_nao_fornecedor
from compliance_agent.cruzamentos_intel import _ob_paga
from compliance_agent.reporting.intel_base import moeda

CNPJ = "length(replace(replace(replace(credor,'.',''),'/',''),'-','')) = 14"
DATA_ISO = "substr(data_emissao,7,4)||'-'||substr(data_emissao,4,2)||'-'||substr(data_emissao,1,2)"
FONTE_OB = "SIAFE-Rio · Ordem Bancária paga (regra _ob_paga)"


def _n(valor, fonte: str, recorte: str, estado: str = "VERIFICADO") -> dict:
    return {"valor": valor, "fonte": fonte, "recorte": recorte, "estado": estado}


def _sem_acento(t: str) -> str:
    import unicodedata
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().upper()).strip()


# grafias do SIAFE que não trazem o nome do município por extenso (medidas 27/11/2026)
APELIDO_MUN = {"RJ": "RIO DE JANEIRO", "CIDADE DO RJ": "RIO DE JANEIRO", "PMVR": "VOLTA REDONDA", "RIO DE JAN": "RIO DE JANEIRO",
               "ARMACAO DE BUZIOS": "ARMACAO DOS BUZIOS", "VARRE SAI": "VARRE-SAI", "CARABEPUS": "CARAPEBUS"}
# abreviações do SIAFE expandidas ANTES de casar (só prefixos de nome; município de outro estado continua sem casar)
_ABREV = ((r"^S\.\s*", "SAO "), (r"^STO\.\s*", "SANTO "), (r"^STA\.\s*", "SANTA "), (r"^COM\.\s*", "COMENDADOR "),
          (r"^ARMAC\.\s*", "ARMACAO "))


def _expandir(k: str) -> str:
    for pad, rep in _ABREV:
        k = re.sub(pad, rep, k)
    return APELIDO_MUN.get(k, k)
_RE_MUN = re.compile(r"(?:FUNDO\s+MUN(?:ICIPAL|\.)?\s+DE\s+SAUDE|PREFEITURA\s+MUNICIPAL|MUNICIPIO)\s+(?:DE\s+|DA\s+|DO\s+|DOS\s+)?(?:CIDADE\s+DO\s+)?(.+)")


def transferencias(con, paga: str, publicos: set, ibge: list[dict]) -> dict:
    """Para onde vai o dinheiro que NÃO é pagamento a fornecedor: entes públicos (CNPJ), unidades do próprio Estado
    (credor = UG) e credores genéricos (CG…: folha, previdência, encargos). Repasses a município casados com o IBGE;
    o que não casar vai LISTADO (nunca some)."""
    d = "replace(replace(replace(credor,'.',''),'/',''),'-','')"
    def top(sql, args=()):
        return [{"nome": (nm or "").strip(), "valor": round(v, 2)} for nm, v in con.execute(sql, args)]
    entes = [(c, nm, v) for c, nm, v in con.execute(
        f"SELECT credor, max(nome_credor), sum(valor) FROM ob_orcamentaria_siafe WHERE {paga} AND {CNPJ} GROUP BY credor")
        if re.sub(r"\D", "", c or "")[:8] in publicos or eh_nao_fornecedor(nm or "")]
    por_nome = {_sem_acento(m["nome"]): m for m in ibge}
    mun, sem_casar = {}, {}
    for _, nm, v in entes:
        m = _RE_MUN.search(_sem_acento(nm))
        if not m:
            continue
        k = re.sub(r"\s+(PMVR|SMS|FMS|-).*$", "", m.group(1)).strip(" .-")
        k = _expandir(k)
        if k in por_nome:
            x = mun.setdefault(k, {**por_nome[k], "valor": 0.0}); x["valor"] = round(x["valor"] + v, 2)
        else:
            sem_casar[k] = round(sem_casar.get(k, 0) + v, 2)
    unidades = top(f"SELECT max(nome_credor), sum(valor) s FROM ob_orcamentaria_siafe WHERE {paga} AND length({d})=6 GROUP BY credor ORDER BY s DESC LIMIT 10")
    genericos = top(f"SELECT upper(trim(nome_credor)) nm, sum(valor) s FROM ob_orcamentaria_siafe WHERE {paga} AND {d} GLOB 'CG*' GROUP BY nm ORDER BY s DESC LIMIT 10")
    tot_u = con.execute(f"SELECT sum(valor) FROM ob_orcamentaria_siafe WHERE {paga} AND length({d})=6").fetchone()[0] or 0
    tot_g = con.execute(f"SELECT sum(valor) FROM ob_orcamentaria_siafe WHERE {paga} AND {d} GLOB 'CG*'").fetchone()[0] or 0
    entes_top = sorted(({"nome": (nm or "").strip(), "valor": round(v, 2)} for _, nm, v in entes), key=lambda x: -x["valor"])[:12]
    return {
        "entes_publicos": {**_n(round(sum(v for *_, v in entes), 2), FONTE_OB, "credores com CNPJ que são entes públicos (repasses)"), "maiores": entes_top},
        "unidades_do_estado": {**_n(round(tot_u, 2), FONTE_OB, "credor = UG do próprio Estado (circula dentro do Estado)"), "maiores": unidades},
        "credores_genericos": {**_n(round(tot_g, 2), FONTE_OB, "credor genérico CG… (folha, previdência, encargos)"), "maiores": genericos},
        "por_municipio": sorted(mun.values(), key=lambda x: -x["valor"]),
        "municipios_sem_casar": sem_casar,
        "ressalvas": ["2016–2020 com cobertura parcial (coleta do SIAFE 1): comparação entre anos só a partir de 2021",
                      "«Ministério da Fazenda» é o CNPJ 00.394.460/0108-80 (Receita Federal): TRIBUTO pago por DARF, não repasse a "
                      "município — confirmado em amostra (SEI-030001/036633/2026: Auto de Infração RFB 10872.720148/2019-77, "
                      "R$ 8.833.111,94); os recolhimentos mensais restantes seguem a confirmar por amostra maior"],
    }


# trilha da despesa (27/11/2026): empenhado e liquidado LÍQUIDOS (original + reforço − anulação − estorno, só
# documento Contabilizado — o "Anulado"/"Excluído" é o próprio documento desfeito) e o PAGO pela OB (regra única).
_LIQUIDO = ("round(sum(CASE WHEN tipo_alt IN ('Anulação','Estorno') THEN -valor ELSE valor END), 2) FROM {t} "
            "WHERE ug_emitente = ? AND exercicio = ? AND status = 'Contabilizado'")


def trilha(con, paga: str, ug: str) -> dict:
    """Empenhado → liquidado → pago da UG no exercício MAIS RECENTE com empenho coletado (a coleta de NE/NL cobre poucas
    UGs). Sem cobertura: INDISPONÍVEL (≠ 0). A ordem empenhado ≥ liquidado ≥ pago é conferida; violada, nada é
    publicado como dado (vira INDISPONÍVEL com o motivo)."""
    fonte_ne, fonte_nl = "SIAFE-Rio · Nota de Empenho", "SIAFE-Rio · Nota de Liquidação"
    try:
        ex = con.execute("SELECT max(exercicio) FROM ne_siafe WHERE ug_emitente = ?", (ug,)).fetchone()[0]
    except sqlite3.OperationalError:               # tabela da coleta NE/NL ausente nesta base: INDISPONÍVEL
        ex = None
    if ex is None:
        return {"empenhado": _n(None, fonte_ne, f"UG {ug}", "INDISPONIVEL"),
                "liquidado": _n(None, fonte_nl, f"UG {ug}", "INDISPONIVEL"),
                "nota": f"NE e NL da UG {ug} ainda não coletadas; o pago (OB) existe"}
    emp = con.execute("SELECT " + _LIQUIDO.format(t="ne_siafe"), (ug, ex)).fetchone()[0] or 0.0
    liq = con.execute("SELECT " + _LIQUIDO.format(t="nl_siafe"), (ug, ex)).fetchone()[0] or 0.0
    pago, n_ob = con.execute(f"SELECT round(sum(valor), 2), count(*) FROM ob_orcamentaria_siafe WHERE {paga} AND "
                             "ug_pagadora = ? AND exercicio = ?", (ug, ex)).fetchone()
    pago = pago or 0.0
    recorte = f"UG {ug}, exercício {ex} (empenho e liquidação líquidos de anulação)"
    if not (emp >= liq >= pago > 0):
        motivo = f"ordem empenhado ≥ liquidado ≥ pago violada ({emp} / {liq} / {pago}) — coleta a conferir"
        return {"empenhado": _n(None, fonte_ne, recorte, "INDISPONIVEL"), "liquidado": _n(None, fonte_nl, recorte,
                "INDISPONIVEL"), "nota": motivo}
    return {"ug": ug, "exercicio": ex,
            "empenhado": _n(emp, fonte_ne, recorte), "liquidado": _n(liq, fonte_nl, recorte),
            "pago": _n(pago, FONTE_OB, f"UG {ug}, exercício {ex} · {n_ob} OB"),
            "nota": "empenhado e liquidado da coleta SIAFE por UG (cobertura a conferir com o total oficial do órgão)"}


FONTE_MOTOR = "Motor de fluxo do JFN (PostgreSQL fluxo.jobs / fluxo.nos)"


def estagios_da_esteira(estagios: dict, rotina_estagio: dict, linhas) -> list[dict]:
    """A esteira E1–E18 com os números do motor, um registro por estágio, na ordem E1…E18 (29/11/2026, site v2).
    `linhas` = (tipo do job, feitos em 24 h, na fila/reservado, em quarentena) agrupadas por tipo. O job conta no
    estágio cujo `tipo` é o dele; rotina legada (`legado:<nome>`) conta no estágio declarado dela no fluxo.yaml.
    `expandir:*` (desdobramento interno) e tipo desconhecido ficam fora — nunca chutados para um estágio."""
    por_tipo = {e.tipo: eid for eid, e in estagios.items()}
    soma = {eid: [0, 0, 0] for eid in estagios}
    for tipo, feitos, fila, quar in linhas:
        eid = por_tipo.get(tipo)
        if eid is None and tipo.startswith("legado:"):
            eid = rotina_estagio.get(tipo.split(":", 1)[1])
        if eid not in soma:
            continue
        for k, v in enumerate((feitos, fila, quar)):
            soma[eid][k] += int(v or 0)
    ordem = sorted(estagios, key=lambda e: int(e[1:]))
    return [{"id": eid, "nome": estagios[eid].nome, "feitos_24h": soma[eid][0], "fila": soma[eid][1],
             "quarentena": soma[eid][2]} for eid in ordem]


def _ate_300(motivos: list[str]) -> str:
    """Motivos inteiros até 300 caracteres: cortar no meio da frase deixava «142 evento(s) descartado(s) n» na tela."""
    out: list[str] = []
    for m in motivos:
        if out and len("; ".join([*out, m])) > 300:
            return "; ".join(out) + f"; e mais {len(motivos) - len(out)} motivo(s)"
        out.append(m)
    return "; ".join(out)


def sistema() -> dict:
    """Números VIVOS do motor (27/11/2026): jobs concluídos em 24 h, quarentena aberta, fila do OCR, a saúde honesta
    do planejador e os nós vivos. Sem PG (DSN ausente/erro): INDISPONÍVEL — nunca zero."""
    try:
        import psycopg

        from compliance_agent.fluxo import fila, grafo, planejador
        con = fila.conectar()
    except (ImportError, OSError, RuntimeError, psycopg.Error) as e:
        motivo = f"motor inacessível ({type(e).__name__})"
        return {k: _n(None, FONTE_MOTOR, motivo, "INDISPONIVEL") for k in ("jobs_24h", "quarentena", "fila_ocr")} | {
            "saude": _n(None, FONTE_MOTOR, motivo, "INDISPONIVEL"), "nos": [], "estagios": []}
    try:
        # uma contagem por índice: numa consulta só, o banco varria 2,7 mi de linhas (3 ao mesmo tempo paravam o disco da VM-2, 25/12/2026)
        feitos_tipo = con.execute("SELECT tipo, count(*) FROM jobs WHERE estado = 'feito' AND concluido_em > now() - interval '24 hours' "
                                  "GROUP BY tipo").fetchall()
        feitos = sum(n for _, n in feitos_tipo)
        # restrito no SEI é resultado declarado (vai a ofício), não falha: 3.682 deles escondiam 154 falhas (23/12/2026)
        fora, quar = con.execute("SELECT count(*) FILTER (WHERE erro_resumo LIKE '[fora_de_alcance]%%'), count(*) FILTER (WHERE "
                                 "erro_resumo IS NULL OR erro_resumo NOT LIKE '[fora_de_alcance]%%') FROM jobs WHERE estado = 'quarentena'").fetchone()
        ocr = con.execute("SELECT count(*) FROM jobs WHERE tipo = 'ocr' AND estado IN ('fila', 'reservado')").fetchone()[0]
        g = grafo.carregar()
        sd = planejador.saude(con, tuple(g.nos), g.grafo_planejador(), g.terminais(), g.dividas())
        nos = [r[0] for r in con.execute("SELECT no FROM nos WHERE heartbeat_em > now() - interval '5 minutes' ORDER BY no")]
        por_tipo = [(t, n, 0, 0) for t, n in feitos_tipo]
        por_tipo += [(t, 0, n, 0) for t, n in con.execute(
            "SELECT tipo, count(*) FROM jobs WHERE estado IN ('fila', 'reservado') GROUP BY tipo")]
        por_tipo += [(t, 0, 0, n) for t, n in con.execute(
            "SELECT tipo, count(*) FROM jobs WHERE estado = 'quarentena' AND (erro_resumo IS NULL OR erro_resumo NOT LIKE "
            "'[fora_de_alcance]%%') GROUP BY tipo")]
        esteira = estagios_da_esteira(g.estagios, {n: r.estagio for n, r in g.rotinas.items()}, por_tipo)
    finally:
        con.close()
    return {"jobs_24h": _n(feitos, FONTE_MOTOR, "trabalhos concluídos e conferidos nas últimas 24 h"),
            "quarentena": _n(quar, FONTE_MOTOR, f"trabalhos que falharam e esperam conserto. À parte: {fora:,} processos que o SEI não libera ao nosso acesso".replace(",", ".")),
            "fila_ocr": _n(ocr, FONTE_MOTOR, "páginas/documentos na fila do OCR (GPU do it-campo)"),
            "saude": _n(sd.get("estado"), FONTE_MOTOR, _ate_300(sd.get("motivos") or [])), "nos": nos, "cota_segura": len(sd.get("cota_segura") or []),
            "estagios": esteira, "estagios_recorte": "por estágio: feitos em 24 h, na fila (inclui reservado) e em "
            "quarentena; rotina legada conta no estágio declarado no fluxo.yaml"}


_FALA = [(re.compile(rx, re.I), txt) for rx, txt in (
    (r"^ESTACIONADA", "Guardado: revisão de laudo que já existe; perícia nova passa na frente"),
    (r"sem cota|SemCota|acima do ritmo|espera a assinatura", "Espera a vez da cota de IA; o que já foi lido fica salvo"),
    (r"está lendo os mesmos documentos", "Outro trabalho está lendo os mesmos documentos; vai aproveitar a leitura"),
    (r"^esperando texto", "Espera o texto dos documentos ficar pronto e conferido"),
    (r"morto pelo governador", "A máquina ficou sem memória no meio"),
    (r"passou do próprio teto", "O trabalho precisou de mais memória do que o limite dele"),
    (r"lease vencido|SIGTERM|supervisor parado", "A máquina parou no meio (reinício ou queda)"),
    (r"rsync|Broken pipe", "A cópia do arquivo entre as máquinas falhou"),
    (r"binário não está no disco|nenhuma cópia com o sha certo", "O arquivo original não foi achado em nenhuma máquina"),
    (r"closed or encrypted|PDF com senha", "PDF com senha"),
    (r"arquivo do Office.*sem texto", "Arquivo do Office sem texto legível"),
    (r"Traceback|FalhaTransitoria|^rc=\S*\s*$|FutureWarning|un_module_as_main", "O programa deu erro; o registro completo está no log"),
    (r"inativa: dono", "Rotina desligada por ordem do dono"),
    (r"árvore vazia", "O SEI abriu o processo sem mostrar nenhum documento"))]


def motivo_curto(erro: str | None) -> str:
    """O motivo sem o que muda de um trabalho para outro (número, sha, caminho): iguais se somam, e nenhum dado do processo sai."""
    t = re.sub(r"^(triagem_quarentena \w+: |\[\w+\] )+", "", (erro or "sem motivo registrado").strip().split("\n")[0])
    if fala := next((f for rx, f in _FALA if rx.search(t)), None):
        return fala
    t = re.sub(r"\{.*|\S*/\S*|\b[0-9a-f]{12,}\b", " ", t)
    t = re.sub(r"[\d.,:|#-]*\d[\d.,:|#-]*", " ", t)
    return re.sub(r"\s+", " ", t).strip(" :;,—-()")[:140] or "sem motivo registrado"


def detalhe_estagio(eid: str) -> dict:
    """O que há por trás do número de um estágio (24/12/2026, dono: tocar tem de dar «informações mais e mais detalhadas»):
    o que cada máquina faz agora, quanto demora, do que a fila espera e por que falhou. Só SQL; sem PG = INDISPONÍVEL."""
    try:
        import psycopg

        from compliance_agent.fluxo import fila, grafo
        g = grafo.carregar()
        if eid not in g.estagios:
            return {"erro": "estágio desconhecido"}
        con = fila.conectar()
    except (ImportError, OSError, RuntimeError, psycopg.Error) as e:
        return {"erro": f"motor inacessível ({type(e).__name__})"}
    tipos = [g.estagios[eid].tipo, *(f"legado:{n}" for n, r in g.rotinas.items() if r.estagio == eid)]
    try:
        agora = con.execute("SELECT dono, count(*), extract(epoch FROM now() - min(iniciado_em))::int FROM jobs WHERE tipo = ANY(%s) "
                            "AND estado = 'reservado' GROUP BY 1 ORDER BY 2 DESC", (tipos,)).fetchall()
        feitos = con.execute("SELECT count(*), percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM concluido_em - iniciado_em)), "
                             "max(concluido_em) FROM jobs WHERE tipo = ANY(%s) AND estado = 'feito' AND concluido_em > now() - interval "
                             "'1 hour'", (tipos,)).fetchone()
        grupos = con.execute("SELECT estado, left(erro_resumo, 300), count(*) FROM jobs WHERE tipo = ANY(%s) AND (estado = 'quarentena' OR "
                             "(estado = 'fila' AND erro_resumo IS NOT NULL AND disponivel_em > now())) GROUP BY 1, 2", (tipos,)).fetchall()
    finally:
        con.close()
    soma: dict[str, Counter] = {"fila": Counter(), "quarentena": Counter(), "restrito": Counter()}
    for estado, erro, n in grupos:
        soma["restrito" if (erro or "").startswith("[fora_de_alcance]") else estado][motivo_curto(erro)] += n
    lista = lambda k: [{"motivo": m, "n": n} for m, n in soma[k].most_common(8)]                        # noqa: E731
    return {"id": eid, "nome": g.estagios[eid].nome, "agora": [{"no": d, "n": n, "ha_s": s} for d, n, s in agora],
            "ultima_hora": feitos[0], "mediana_s": round(float(feitos[1]), 1) if feitos[1] is not None else None,
            "ultimo": feitos[2].isoformat() if feitos[2] else None, "espera": lista("fila"), "falhas": lista("quarentena"),
            "fora_do_alcance": sum(soma["restrito"].values()), "fonte": FONTE_MOTOR}


_FEITOS_SEMPRE: dict = {"ate": None, "por_tipo": Counter()}              # soma guardada no processo: a conta inteira lê 2,7 mi de linhas (8 s)


def _feitos_desde_o_inicio(con) -> Counter:
    """Trabalhos concluídos por tipo desde que o motor nasceu (26/11/2026). A 1ª chamada conta tudo; as outras, só o que entrou depois."""
    ate = con.execute("SELECT now() - interval '2 minutes'").fetchone()[0]             # quem fecha agora ainda pode gravar com hora anterior
    desde = _FEITOS_SEMPRE["ate"]
    linhas = con.execute("SELECT tipo, count(*) FROM jobs WHERE estado = 'feito' AND concluido_em <= %s AND concluido_em > "
                         "coalesce(%s::timestamptz, '-infinity') GROUP BY tipo", (ate, desde)).fetchall()
    soma = Counter(_FEITOS_SEMPRE["por_tipo"])
    soma.update(dict(linhas))
    _FEITOS_SEMPRE.update(ate=ate, por_tipo=soma)
    return soma


def prazo_do_motor(feitos_24h: int, esperando: int, trabalhando: bool, so_ia: bool, ia_fechada: bool) -> tuple[str, float | None]:
    """(prazo, dias para zerar no ritmo das últimas 24 h). `esperando` = só o que já podia ter sido feito (o agendado para depois não atrasa).
    em_dia: a espera cabe em um dia de trabalho. atrasado: não cabe. pausado: trabalho de IA com a cota fechada por ordem do dono."""
    if not esperando:
        return "em_dia", 0.0
    if not feitos_24h:
        return ("pausado" if so_ia and ia_fechada and not trabalhando else "atrasado"), None
    dias = esperando / feitos_24h
    return ("em_dia" if dias <= 1 else "atrasado"), round(dias, 1)


def motores() -> dict:
    """Quem trabalha agora, quem está em dia, quem está atrasado, e quantas tarefas existem, foram feitas e faltam, por estágio (dono
    31/12/2026). total = feitas + faltam; faltam = na fila + em execução + falhas a consertar. Só SQL; sem PG = INDISPONÍVEL, nunca zero."""
    try:
        import psycopg

        from compliance_agent.fluxo import fila, grafo
        g = grafo.carregar()
        con = fila.conectar()
    except (ImportError, OSError, RuntimeError, psycopg.Error) as e:
        return {"erro": f"motor inacessível ({type(e).__name__})", "motores": []}
    try:
        sempre = _feitos_desde_o_inicio(con)
        recentes = {t: (d, q) for t, d, q in con.execute(
            "SELECT tipo, count(*), count(*) FILTER (WHERE concluido_em > now() - interval '15 minutes') FROM jobs WHERE estado = 'feito' "
            "AND concluido_em > now() - interval '24 hours' GROUP BY tipo")}
        espera = {t: (n, d, r) for t, n, d, r in con.execute(
            "SELECT tipo, count(*), count(*) FILTER (WHERE estado = 'fila' AND disponivel_em <= now()), count(*) FILTER (WHERE estado = "
            "'reservado') FROM jobs WHERE estado IN ('fila', 'reservado') GROUP BY tipo")}
        falhas = dict(con.execute("SELECT tipo, count(*) FROM jobs WHERE estado = 'quarentena' AND (erro_resumo IS NULL OR erro_resumo NOT "
                                  "LIKE '[fora_de_alcance]%%') GROUP BY tipo").fetchall())
        fechada = con.execute("SELECT EXISTS (SELECT 1 FROM interruptores WHERE chave = 'sem_assinatura' AND no IS NULL AND valor = '1')"
                              ).fetchone()[0]
        de_ia = {t for t, (_, d, _r) in espera.items() if d and t not in recentes and con.execute(
            "SELECT 'llm' = ANY(recursos) FROM jobs WHERE estado = 'fila' AND tipo = %s AND disponivel_em <= now() LIMIT 1", (t,)).fetchone() == (True,)}
    finally:
        con.close()
    tipos = {eid: [e.tipo] for eid, e in g.estagios.items()}
    for nome, r in g.rotinas.items():
        if r.estagio in tipos:
            tipos[r.estagio].append(f"legado:{nome}")
    out = []
    for eid in sorted(tipos, key=lambda e: int(e[1:])):
        ts = tipos[eid]
        feitas, f24, f15 = sum(sempre[t] for t in ts), sum(recentes.get(t, (0, 0))[0] for t in ts), sum(recentes.get(t, (0, 0))[1] for t in ts)
        fila_, vencidas, agora = (sum(espera.get(t, (0, 0, 0))[k] for t in ts) for k in range(3))
        quebradas = sum(falhas.get(t, 0) for t in ts)
        com_espera = [t for t in ts if espera.get(t, (0, 0, 0))[1]]
        trabalhando = bool(agora or f15)
        prazo, dias = prazo_do_motor(f24, vencidas, trabalhando, ts[0] in de_ia or bool(com_espera) and all(t in de_ia for t in com_espera), fechada)
        out.append({"id": eid, "nome": g.estagios[eid].nome, "feitas": feitas, "faltam": fila_ + quebradas, "total": feitas + fila_ + quebradas,
                    "falhas": quebradas, "feitos_24h": f24, "agora": agora, "trabalhando": trabalhando, "prazo": prazo, "dias": dias})
    soma = {k: sum(m[k] for m in out) for k in ("feitas", "faltam", "total", "falhas", "feitos_24h")}
    return {"motores": out, "geral": soma, "fonte": FONTE_MOTOR,
            "recorte": "tarefas dos 18 motores desde 26/11/2026, quando o sistema atual começou. Trabalhando = com tarefa em execução ou concluída "
                       "nos últimos 15 minutos. Em dia = o que espera cabe em um dia, no ritmo das últimas 24 horas. Entram tarefas novas todo dia, "
                       "então a porcentagem pode descer"}


def evolucao_motores(horas: int = 168) -> dict:
    """Evolução dos motores por hora (dono 19/12/2026: «coloque no painel a evolucao dos motores e medicao das filas
    deles»): por estágio nativo, jobs concluídos por hora (`fluxo.jobs`) e tamanho da fila (a série que o sensor E18
    já grava a cada ~3 min, `metricas` fila.idade_s.por_tipo, rótulo `jobs`; média das leituras da hora). Hora sem
    leitura da fila = None (INDISPONÍVEL, nunca zero): o sensor guarda só os 50 tipos mais antigos por leitura.
    Só SQL — nenhuma IA, nenhuma cota. Sem PG = INDISPONÍVEL."""
    try:
        import psycopg

        from compliance_agent.fluxo import fila, grafo
        con = fila.conectar()
    except (ImportError, OSError, RuntimeError, psycopg.Error) as e:
        return {"erro": f"motor inacessível ({type(e).__name__})", "estagios": []}
    try:
        g = grafo.carregar()
        feitos = con.execute(
            "SELECT tipo, floor(extract(epoch FROM now() - concluido_em) / 3600)::int, count(*) FROM jobs "
            "WHERE estado = 'feito' AND concluido_em > now() - make_interval(hours => %s) GROUP BY 1, 2", (horas,)).fetchall()
        filas = con.execute(
            "SELECT rotulos->>'tipo', floor(extract(epoch FROM now() - quando) / 3600)::int, "
            "round(avg((rotulos->>'jobs')::int)) FROM metricas WHERE nome = 'fila.idade_s.por_tipo' "
            "AND quando > now() - make_interval(hours => %s) AND rotulos->>'estado_job' = 'fila' GROUP BY 1, 2",
            (horas,)).fetchall()
    finally:
        con.close()
    serie = lambda: [None] * horas                                   # noqa: E731 — índice 0 = hora mais antiga
    f, q = {}, {}
    for tipo, idade_h, n in feitos:
        if 0 <= idade_h < horas:
            f.setdefault(tipo, [0] * horas)[horas - 1 - idade_h] = int(n)
    for tipo, idade_h, n in filas:
        if 0 <= idade_h < horas:
            q.setdefault(tipo, serie())[horas - 1 - idade_h] = int(n)
    out = []
    for eid in sorted(g.estagios, key=lambda e: int(e[1:])):
        tipo = g.estagios[eid].tipo
        if tipo not in f and tipo not in q:
            continue
        out.append({"id": eid, "nome": g.estagios[eid].nome, "tipo": tipo,
                    "feitos_h": f.get(tipo, [0] * horas), "fila": q.get(tipo, serie())})
    return {"horas": horas, "estagios": out, "fonte": FONTE_MOTOR + " + fluxo.metricas (sensor E18)",
            "recorte": f"últimas {horas} h, uma barra por hora (a última está em curso); fila = média das leituras "
                       "da hora; só estágios nativos (rotina legada fora)"}


# raízes de CNPJ do próprio Estado do RJ (42.498.600) e do Município do Rio (42.498.733): ente público, nunca empresa
RAIZ_GOV_RJ = {"42498600", "42498733"}
_CPF = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")


def _frontmatter(arq: Path) -> dict:
    t = arq.read_text(encoding="utf-8", errors="ignore")
    m = re.match(r"---\n(.*?)\n---", t, re.S)
    out = {}
    for linha in (m[1].splitlines() if m else []):
        k = re.match(r"([a-z_]+):\s*(.*)", linha)
        if k:
            out[k[1]] = k[2].strip().strip('"')
    return out


_CPF_NOTA = re.compile(r"(?<![\d./-])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![\d/-])")   # não come nº de processo/contrato


def _motivo_da_nota(corpo: str) -> str:
    """Motivo quando a nota não o declara na severidade nem no resumo (19/12/2026: 10 de 24 casos saíam «não declarado»):
    a linha **Conclusão**, o título que diz o achado, ou a primeira linha de fato (sem aviso, tabela ou cabeçalho)."""
    m = re.search(r"\*\*Conclus[aã]o:?\*\*:?\s*(.+)", corpo)
    if m:
        return re.sub(r"\*\*|`", "", m[1]).strip()
    t = re.search(r"^# (.+)$", corpo, re.M)
    if t and not re.match(r"(Caso|Parecer|Dossi[eê])\b", t[1].strip(), re.I):
        return t[1].strip()
    for ln in corpo.splitlines():
        ln = ln.strip().lstrip("> -").strip()
        if ln and not ln.startswith(("#", "|")) and not re.search(r"ind[ií]cio\s*(≠|não é|, não)", ln, re.I):
            return re.sub(r"\*\*|`", "", ln)
    return ""


def _corpo_publico(arq: Path, teto: int = 9000) -> str:
    """A nota do caso inteira para a ficha do site (dono 19/12/2026: «quero apertar no nome e ver tudo do caso»):
    o corpo sem o frontmatter, wikilinks em texto, CPF omitido; o bloco gerado do cérebro fica (é dado do sistema)."""
    t = arq.read_text(encoding="utf-8", errors="ignore")
    t = re.sub(r"\A---\n.*?\n---\n", "", t, flags=re.S)
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]+)\]\]", lambda m: m[1].split("/")[-1].replace("-", " "), t)
    t = re.sub(r"\n{3,}", "\n\n", _CPF_NOTA.sub("[CPF omitido]", t)).strip()
    return t if len(t) <= teto else t[:teto].rsplit("\n", 1)[0] + "\n\n[…] nota completa no acervo do JFN"


def casos_publicos(con, paga: str, vault: Path, limite: int = 40) -> list[dict]:
    """Casos ABERTOS 🔴/🟡 do acervo para o site público (dono 28/11: «pode colocar nome das empresas»).
    Nome da empresa = o do credor no SIAFE (fonte oficial) e, sem OB, o da nota. O valor é a OB PAGA do SIAFE da UG
    do caso ao CNPJ do caso (regra _ob_paga) — nunca o valor declarado na nota. Sem OB = INDISPONIVEL, nunca 0.
    CPF é removido do motivo. Rótulo de indício fica no site (indício ≠ acusação)."""
    publicos = raizes_publicas(con)
    out = []
    for arq in sorted(vault.glob("*.md")):
        p = _frontmatter(arq)
        grau, cnpj = p.get("grau", ""), re.sub(r"\D", "", p.get("cnpj", ""))
        if p.get("status") != "aberto" or grau not in ("🔴", "🟡") or p.get("esfera") == "federal":
            continue                                   # escopo do dono: só RJ (Estado e Prefeitura do Rio)
        if len(cnpj) != 14 or cnpj[:8] in publicos or cnpj[:8] in RAIZ_GOV_RJ or eh_nao_fornecedor(p.get("entidade") or ""):
            # parecer de contrato: o `cnpj` da nota é o do ÓRGÃO; a empresa está na linha «Fornecedor» do corpo
            corpo = arq.read_text(encoding="utf-8", errors="ignore")
            f = re.search(r"\*\*Fornecedor\*\*\s*\|\s*([^|\n]+)", corpo)
            if not f:
                continue
            p["fornecedor"] = f[1].strip()
            cnpj = re.sub(r"\D", "", (re.search(r"\(([\d./-]{14,18})\)", f[1]) or [None, ""])[1])
            o = re.search(r"\*\*Órgão\*\*\s*\|\s*([^|\n]+)", corpo)
            p["orgao"] = p.get("orgao") or (o[1].strip() if o else "")
            p["entidade"] = ""
            if cnpj[:8] in publicos or cnpj[:8] in RAIZ_GOV_RJ:
                continue
        if len(cnpj) != 14:
            cnpj = ""
        ug = re.sub(r"\D", "", p.get("ug", ""))
        cnpj_fmt = f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}" if cnpj else ""
        nome = v = a0 = a1 = None
        if cnpj and p.get("esfera") != "municipal-rio":    # SIAFE é do Estado; Prefeitura não tem OB nesta base
            por_ug = " AND ug_pagadora = ?" if ug else ""
            nome, v, _, a0, a1 = con.execute(
                f"SELECT max(nome_credor), sum(valor), count(*), min(exercicio), max(exercicio) FROM ob_orcamentaria_siafe "
                f"WHERE {paga} AND replace(replace(replace(credor,'.',''),'/',''),'-','') = ?{por_ug}",
                (cnpj, ug) if ug else (cnpj,)).fetchone()
        sev = p.get("severidade", "")
        motivo = re.search(r"\((.*)\)", sev)
        nota = _corpo_publico(arq)
        motivo = (motivo[1] if motivo else p.get("resumo", "")) or _motivo_da_nota(nota)   # 19/12: severidade sem «(…)»
        nome_nota = re.sub(r"\s*[(×].*", "", p.get("entidade") or p.get("fornecedor") or "")
        out.append({
            "empresa": (nome or nome_nota or "").strip() or cnpj_fmt, "cnpj": cnpj_fmt,
            "orgao": p.get("orgao", ""), "ug": ug, "grau": grau, "estado": p.get("estado") or "PENDENTE",
            "motivo": _CPF.sub("[CPF omitido]", motivo)[:220],
            "nota_md": nota,
            "pago": _n(round(v, 2), FONTE_OB, f"OB paga da UG {ug or 'qualquer'} ao CNPJ, {a0}–{a1}") if v
            else _n(None, FONTE_OB, "sem OB paga na base (Prefeitura do Rio não está no SIAFE do Estado)" if p.get("esfera") == "municipal-rio" else "sem OB paga na base para este par UG × CNPJ", "INDISPONIVEL"),
            "atualizado": p.get("data", ""),
        })
    out.sort(key=lambda c: (c["grau"] != "🔴", -(c["pago"]["valor"] or 0)))
    return out[:limite]


def orgaos_por_recorte(con, paga: str, eh_fornecedor, ano_fim: int, n_orgaos: int = 8, n_forn: int = 24) -> dict:
    """Seletor do site (dono, 29/11/2026: «todo recorte tem que vir por data ou por governo»): os `n_orgaos` órgãos
    que mais pagaram a fornecedores de 2021 em diante, cada um por GOVERNO (só os que têm OB do SIAFE) e por
    EXERCÍCIO. Órgão = UG EMITENTE (quem gastou; a pagadora 999900 centraliza R$ 114 bi de outros órgãos). Cada
    recorte traz o total pago a fornecedores e os `n_forn` maiores — a «metade do dinheiro» se calcula na tela."""
    from compliance_agent import recorte as R
    recortes = []
    for g in R.governos():
        jan = R.janela(governo=g["id"])
        if jan is None:
            continue
        cob = R.cobertura("ob", *jan)
        if cob["estado"] == "INDISPONIVEL" or (cob.get("coberto_de") or jan[0]) < "2021-01-01":
            de = max(jan[0], "2021-01-01")           # antes de 2021 o SIAFE é parcial: o site não mostra metade de mentira
            if de > jan[1]:
                continue
            nota = f"só de {de[8:10]}/{de[5:7]}/{de[:4]} em diante (antes, a base do SIAFE é parcial)" if de != jan[0] else ""
        else:
            de, nota = jan[0], ""
        recortes.append({"id": g["id"], "rotulo": f"governo {g['rotulo']}", "de": de, "ate": jan[1], "nota": nota})
    for ano in range(2021, ano_fim + 1):
        recortes.append({"id": str(ano), "rotulo": str(ano), "de": f"{ano}-01-01", "ate": f"{ano}-12-31", "nota": ""})
    tops = [u for u, _ in con.execute(f"SELECT ug_emitente, sum(valor) v FROM ob_orcamentaria_siafe WHERE {paga} AND {CNPJ} "
                                      "AND exercicio >= 2021 GROUP BY ug_emitente ORDER BY v DESC LIMIT ?", (n_orgaos * 3,))]
    # tira o que não é órgão-comprador (nome que já é fornecedor público etc.) e fica com os n maiores
    nomes = {u: ugs.nome_canonico(u, f"UG {u}") for u in tops}
    tops = [u for u in tops if not nomes[u].startswith("UG ")][:n_orgaos]
    # UMA varredura (era uma por recorte: 5 min na VM-1): soma por órgão × credor × exercício × governo
    gov = [r for r in recortes if not r["id"].isdigit()]
    caso_gov = "CASE " + " ".join("WHEN data_emissao_iso BETWEEN ? AND ? THEN ?" for _ in gov) + " END"
    marca = ",".join("?" * len(tops))
    args = [x for r in gov for x in (r["de"], r["ate"], r["id"])] + list(tops)
    soma: dict = {}
    nomes_c: dict = {}
    from compliance_agent.achados import nao_fornecedores
    linhas = con.execute(
        f"SELECT ug_emitente, credor, max(nome_credor), exercicio, {caso_gov} g, sum(valor), count(*) FROM ob_orcamentaria_siafe "
        f"WHERE {paga} AND {CNPJ} AND ug_emitente IN ({marca}) AND exercicio >= 2021 GROUP BY ug_emitente, credor, exercicio, g", args).fetchall()
    fora = nao_fornecedores(con, [r[1] for r in linhas])          # por CNPJ, qualquer grafia do nome
    for u, c, nm, ex, g, v, k in linhas:
        if not eh_fornecedor(c, nm) or re.sub(r"\D", "", c or "") in fora:
            continue
        nomes_c[c] = (nm or "").strip()
        for rid in (str(ex), g):
            if rid:
                x = soma.setdefault((u, rid, c), [0.0, 0])
                x[0] += v or 0; x[1] += k
    dados = {}
    for r in recortes:
        for u in tops:
            fs = sorted(({"cnpj": c, "nome": nomes_c[c], "valor": round(v, 2), "obs": k}
                         for (uu, rid, c), (v, k) in soma.items() if uu == u and rid == r["id"]), key=lambda x: -x["valor"])
            tot = round(sum(x["valor"] for x in fs), 2)
            rec = f"UG {u} (emitente), {r['rotulo']} ({r['de'][8:10]}/{r['de'][5:7]}/{r['de'][:4]} a {r['ate'][8:10]}/{r['ate'][5:7]}/{r['ate'][:4]}), credores com CNPJ"
            dados[f"{u}|{r['id']}"] = {"ug": u, "nome": nomes[u], "recorte": r["id"], "recorte_rotulo": r["rotulo"],
                                       "exercicio": r["rotulo"], "nota_recorte": r["nota"], "n_fornecedores": len(fs),
                                       "pago_fornecedores": _n(tot, FONTE_OB, rec) if fs else _n(None, FONTE_OB, rec, "INDISPONIVEL"),
                                       "fornecedores": fs[:n_forn],
                                       "nota": "altura do prédio = OB paga no recorte; indício não é marcado aqui (ver Casos)"}
    return {"orgaos": [{"ug": u, "nome": nomes[u]} for u in tops], "recortes": recortes, "dados": dados}


def gerar(con: sqlite3.Connection, vault: Path) -> dict:
    paga = _ob_paga(con)
    # ente público NÃO é fornecedor (regra da casa): nome (entidades_gov.eh_nao_fornecedor — fundos, prefeituras, AAE,
    # tributos) OU natureza jurídica 1xxx da Receita, pela raiz do CNPJ. 27/11: sem isso o «maior fornecedor» do Fundo
    # Estadual de Saúde eram FUNDOS MUNICIPAIS DE SAÚDE (repasse a município).
    publicos = raizes_publicas(con)
    def eh_fornecedor(credor, nome):
        return re.sub(r"\D", "", credor or "")[:8] not in publicos and not eh_nao_fornecedor(nome or "")
    por_credor = con.execute(f"SELECT credor, max(nome_credor), sum(valor), count(*), min(exercicio), max(exercicio) "
                             f"FROM ob_orcamentaria_siafe WHERE {paga} AND {CNPJ} GROUP BY credor").fetchall()
    forn_all = [r for r in por_credor if eh_fornecedor(r[0], r[1])]
    tot = round(sum(r[2] for r in forn_all), 2); n = sum(r[3] for r in forn_all); nforn = len(forn_all)
    excl = round(sum(r[2] for r in por_credor) - tot, 2)
    ano_ini = min(r[4] for r in forn_all); ano_fim = max(r[5] for r in forn_all)
    ultima = con.execute(f"SELECT max({DATA_ISO}) FROM ob_orcamentaria_siafe WHERE {paga} AND data_emissao GLOB '[0-3][0-9]/[01][0-9]/[12][0-9][0-9][0-9]'").fetchone()[0]
    recorte = f"credores com CNPJ que não são entes públicos, exercícios {ano_ini}–{ano_fim}"
    n_base = con.execute(f"SELECT count(*) FROM ob_orcamentaria_siafe WHERE {paga}").fetchone()[0]
    n_ultimo = con.execute(f"SELECT count(*) FROM ob_orcamentaria_siafe WHERE {paga} AND {DATA_ISO} = ?", (ultima,)).fetchone()[0]

    # órgão em destaque: a UG que mais pagou a FORNECEDORES no exercício mais recente
    por_ug = {}
    linhas = con.execute(f"SELECT ug_pagadora, credor, max(nome_credor), sum(valor), count(*) FROM ob_orcamentaria_siafe "
                         f"WHERE {paga} AND {CNPJ} AND exercicio = ? GROUP BY ug_pagadora, credor", (ano_fim,)).fetchall()
    for u, c, nm, v, k in linhas:
        if eh_fornecedor(c, nm):
            por_ug.setdefault(u, []).append({"cnpj": c, "nome": (nm or "").strip(), "valor": round(v, 2), "obs": k})
    ug = max(por_ug, key=lambda u: sum(x["valor"] for x in por_ug[u]))
    ug_total = sum(x["valor"] for x in por_ug[ug])
    forn = sorted(por_ug[ug], key=lambda x: -x["valor"])[:24]
    seletor = orgaos_por_recorte(con, paga, eh_fornecedor, ano_fim)
    casos = sorted(vault.glob("*.md"))
    ibge = json.loads((Path(__file__).resolve().parent.parent / "config" / "ibge_municipios_rj.json").read_text())["municipios"]
    for m in ibge:
        m["chave"] = _sem_acento(m["nome"])
    ibge_idx = [{**m, "nome": m["nome"]} for m in ibge]
    trans = transferencias(con, paga, publicos, [{**m, "nome": m["chave"], "nome_oficial": m["nome"]} for m in ibge_idx])
    return {
        "transferencias": trans,
        "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inicio": {
            "pago_fornecedores": _n(tot, FONTE_OB, recorte),
            "ordens_bancarias": _n(n, FONTE_OB, recorte),
            "fornecedores": _n(nforn, FONTE_OB, recorte + " · CNPJs distintos"),
            "fora_por_ser_ente_publico": _n(excl, FONTE_OB, "OB a credores com CNPJ que são entes públicos (repasses), excluídas do total"),
            "casos_no_acervo": _n(len(casos), "Acervo de casos do JFN (vault/casos)", "todos os dossiês, abertos e fechados"),
            "siafe_ultima_ob": _n(ultima, FONTE_OB, "data de emissão mais recente na base"),
            "ob_pagas_na_base": _n(n_base, FONTE_OB, "todas as OB pagas, qualquer credor"),
            "ob_no_ultimo_dia": _n(n_ultimo, FONTE_OB, "OB pagas emitidas na data mais recente da base"),
        },
        # o órgão de abertura: o maior do seletor no exercício mais recente (mesma régua do seletor: UG emitente)
        "orgao": seletor["dados"].get(f"{seletor['orgaos'][0]['ug']}|{ano_fim}") if seletor["orgaos"] else {
            "ug": ug, "nome": ugs.nome_canonico(ug, ug), "exercicio": ano_fim,
            "pago_fornecedores": _n(round(ug_total, 2), FONTE_OB, f"UG {ug}, exercício {ano_fim}, credores com CNPJ"),
            "fornecedores": forn,
            "nota": "altura do prédio = OB paga no exercício; indício não é marcado aqui (ver Casos)",
        },
        "orgaos_recortes": seletor,
        "dinheiro": trilha(con, paga, ug),
        "casos": casos_publicos(con, paga, vault),
        "sistema": sistema(),
    }


def so_motor(destinos: list[Path]) -> int:
    """Troca só o bloco «sistema» nos dados que já estão no ar. 23/12/2026: a abertura do Sistema mostrava números de horas
    atrás, porque o arquivo inteiro (10 min, SIAFE) só se refaz quando entra pagamento novo. Motor fora do ar: não toca."""
    bloco = sistema()
    if bloco["jobs_24h"]["valor"] is None:
        print(f"site_dados motor: não atualizado — {bloco['jobs_24h']['recorte']}", file=sys.stderr)
        return 1
    n = 0
    for alvo in destinos:
        if not alvo.is_file():
            continue
        d = json.loads(alvo.read_text(encoding="utf-8")) | {"sistema": bloco}
        tmp = alvo.with_suffix(".json.motor")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(alvo)
        n += 1
    print(f"site_dados motor: ok — {n} arquivo(s), {bloco['quarentena']['valor']} falha(s) a consertar")
    return 0 if n else 1


def main(argv: list[str]) -> int:
    site = Path(os.environ.get("JFN_SITE_DIR") or Path.home() / "jfn-site")   # topologia fora do yaml (repo público)
    padrao = [site / "public" / "dados.json", site / "dist" / "dados.json",
              site / "dist-painel" / "dados.json"]                      # 29/11: painel interno /painel (build base=/painel/)
    if argv[1:] == ["--so-motor"]:
        return so_motor(padrao)
    con = sqlite3.connect("file:data/compliance.db?mode=ro", uri=True, timeout=60)
    d = gerar(con, Path.home() / "vault" / "casos")
    texto = json.dumps(d, ensure_ascii=False, indent=1)
    destinos = argv[1:] or padrao
    gravados = []
    for destino in destinos:                     # 27/11: fonte (public/) e o que está no ar (dist/), troca atômica
        alvo = Path(destino).expanduser()
        if not alvo.parent.is_dir():
            print(f"site_dados: destino sem pasta, pulado: {alvo}", file=sys.stderr)
            continue
        tmp = alvo.with_suffix(".json.tmp")
        tmp.write_text(texto, encoding="utf-8")
        tmp.replace(alvo)
        gravados.append(str(alvo))
    if not gravados:
        print("site_dados: nenhum destino gravado", file=sys.stderr)
        return 1
    # espelhos (site no ar em outra máquina): «host:caminho» por linha em ~/.config/jfn/site_espelhos — topologia fora
    # do repo público. Espelho que falha = rotina falha (o site público velho nunca passa calado como «ok»).
    arq_esp = Path(os.environ.get("JFN_SITE_ESPELHOS") or Path.home() / ".config" / "jfn" / "site_espelhos")
    espelhos = [x.strip() for x in arq_esp.read_text().splitlines() if x.strip() and not x.startswith("#")] \
        if arq_esp.is_file() else []
    for esp in espelhos:
        try:
            subprocess.run(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", gravados[0], esp + ".tmp"],
                           check=True, timeout=120)
            host, caminho = esp.split(":", 1)
            subprocess.run(["ssh", "-o", "BatchMode=yes", host, "mv", caminho + ".tmp", caminho], check=True, timeout=60)
        except (subprocess.SubprocessError, OSError, ValueError) as e:
            print(f"site_dados: espelho FALHOU {esp}: {e}", file=sys.stderr)
            return 1
        gravados.append(esp)
    Path("data/site_dados_marca.json").write_text(json.dumps({"gerado_em": d["gerado_em"], "destinos": gravados}))
    i = d["inicio"]
    print(f"site_dados: ok — pago a fornecedores R$ {moeda(i['pago_fornecedores']['valor'])} ({i['pago_fornecedores']['recorte']}); "
          f"órgão {d['orgao']['nome']} com {len(d['orgao']['fornecedores'])} fornecedores; última OB {i['siafe_ultima_ob']['valor']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
