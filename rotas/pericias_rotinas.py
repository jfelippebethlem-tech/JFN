# -*- coding: utf-8 -*-
"""Rotas das ROTINAS AUTOMÁTICAS que alimentam o painel (13/11/2026):

  /api/pericia_contabil   — resumo diário da perícia contábil de todos os contratos (Estado › Perícia contábil)
  /api/cge_confronto      — confronto semanal CGE × JFN (Estado › CGE × JFN)
  /api/detectores_achados — achados dos detectores em `achados.db` (`achado_detector`), por detector

Só leitura. Os dois primeiros leem o JSON que a rotina grava (relido a cada chamada — a rotina pode regravá-lo a
qualquer hora); arquivo ausente = "rotina ainda não rodou" (≠ zero). CPF mascarado em tudo que sai.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from compliance_agent.cpf_cnpj import mascarar_payload

router = APIRouter()

_RAIZ = Path(__file__).resolve().parents[1]
# detectores com cron próprio e o horário (para dizer "ainda não rodou" em vez de "zero achados")
DETECTORES_AGENDADOS = {
    "P7": "domingo 06:20 — p7_direta_de_risco (contratação direta de risco, painel de NE da CGE)",
    "EST-VALOR-EXCEDIDO": "domingo 06:50 — est_valor_contratual (OB acima do valor contratado)",
    "EST-ADITIVO-TETO": "domingo 06:50 — est_valor_contratual (aditivo acima do teto legal)",
    "EMG-RECONTRATADA": "domingo 07:35 — emergencia_e_prazo (mesma empresa recontratada por emergência)",
    "EMG-ESPEROU": "domingo 07:35 — emergencia_e_prazo (contrato emergencial 90 dias ou mais depois do ano de abertura)",
    "EDITAL-PRAZO": "domingo 07:35 — emergencia_e_prazo (edital com menos dias úteis do que a lei pede)",
}


def _data() -> Path:
    from compliance_agent.rotina_base import DATA
    return DATA


def _ler_rotina(nome: str, rotina: str, horario: str) -> JSONResponse:
    p = _data() / nome
    if not p.exists():
        return JSONResponse({"ok": True, "estado": "sem_execucao", "rotina": rotina, "horario": horario,
                             "mensagem": f"A rotina ainda não gravou {nome} — não é zero, é ausência de execução."})
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return JSONResponse({"ok": False, "estado": "erro", "erro": f"{type(exc).__name__}: {exc}"}, status_code=500)
    d = mascarar_payload(d)
    d.update(ok=True, rotina=rotina, horario=horario,
             arquivo_mtime=time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime)))
    d.setdefault("estado", "ok")
    return JSONResponse(d)


@router.get("/api/pericia_contabil")
def api_pericia_contabil():
    """Placar por esfera, maiores "a maior", duplicidades (mesma NL, mesmo valor) e motivos dos indeterminados."""
    return _ler_rotina("pericia_contabil_resumo.json", "python -m compliance_agent.pericia_contabil_rotina",
                       "diária, madrugada")


@router.get("/api/pericia/integrais")
def api_pericia_integrais(limite: int = 5000):
    """Perícias integrais por processo: os laudos do motor atual (PG) + a rodada vigente da tabela antiga (VERIFICADO =
    Opus; NÃO JULGADO = proposta na fila). Processo nas duas fica com o laudo do motor."""
    from compliance_agent.pericia_integral_painel import listar
    from rotas.investigacao import _cache_calc
    lim = max(1, min(int(limite or 5000), 20000))
    # 11/12/2026 (auditoria do painel): 22 s com o cache frio. Um cálculo por chave, guardado em disco e servido
    # enquanto recalcula; TTL 10 min (a rodada de perícia muda por hora, não por segundo). Falha não vai ao cache.
    try:
        return JSONResponse(_cache_calc(f"pericia_integrais:v6:{lim}", 600, lambda: _com_laudos(_so_ok(listar(lim)))))
    except _ListaFalhou as exc:
        return JSONResponse(exc.args[0], status_code=503)


class _ListaFalhou(Exception):
    """listar() respondeu sem ok: vai ao painel como 503 e NÃO entra no cache."""


def _com_laudos(r: dict) -> dict:
    """Junta os laudos do motor. PG fora: a lista antiga sai e a falta é dita (`motor`), nunca escondida."""
    import psycopg
    from compliance_agent import laudos_painel
    try:
        novos, vazios, unica = laudos_painel.listar(), laudos_painel.sem_leitura(), laudos_painel.listar_unica()
        certame = laudos_painel.listar_certame()
    except (psycopg.Error, OSError, RuntimeError) as exc:
        return {**r, "motor": f"INDISPONÍVEL: {type(exc).__name__}"}
    tem = {x["processo"] for x in novos}
    antigos = [x for x in r["itens"] if x["processo"] not in tem]
    tem |= {x["processo"] for x in antigos}
    unica = [x for x in unica if x["processo"] not in tem]        # hipótese não cobre perícia, nem a antiga
    tem |= {x["processo"] for x in unica}
    certame = [x for x in certame if x["processo"] not in tem]
    itens = novos + antigos + unica + certame
    itens.sort(key=lambda x: (-(x["grau_max"] if x["grau_max"] is not None else -1), -(x.get("nota_leitura") or 0), -(x["valor_pago"] or 0)))
    return {**r, "itens": itens, "total": len(novos) + len(antigos), "laudos_motor": len(novos), "leitura_unica": len(unica), "leitura_certame": len(certame), "sem_leitura": vazios, "motor": "VERIFICADO",
            "verificados": sum(x["estado"] in ("VERIFICADO", "LAUDO · CONFERIDO") for x in itens),
            "rebaixados": sum(x["estado"] == laudos_painel.REBAIXADO for x in itens),
            "fonte": "laudos do motor (PostgreSQL) + perícias até 28/11/2026 (compliance.db)"}


def _so_ok(r: dict) -> dict:
    if not r.get("ok"):
        raise _ListaFalhou(r)
    return r


@router.get("/api/pericia/reincidencia")
def api_pericia_reincidencia(cnpj: str = ""):
    """O mesmo ponto apontado em vários processos do mesmo fornecedor, acima do acaso (só código). `cnpj` filtra uma empresa.
    PG fora = 503."""
    import psycopg
    from compliance_agent import reincidencia
    from rotas.investigacao import _cache_calc, _noutro_processo
    try:
        r = _cache_calc("pericia_reincidencia:v2", 3600, lambda: _noutro_processo(reincidencia.listar))
        r = reincidencia.do_fornecedor(cnpj, r) if cnpj.strip() else r
        return JSONResponse({**r, "texto": reincidencia.em_texto(r)})
    except (psycopg.Error, sqlite3.Error, OSError, RuntimeError) as exc:
        return JSONResponse({"ok": False, "erro": f"INDISPONÍVEL: {type(exc).__name__}"}, status_code=503)


@router.get("/api/pericia/ilicitos")
def api_pericia_ilicitos(cnpj: str = "", processo: str = ""):
    """Quadro de provas: achado grave → hipótese legal → o que está nos autos, o que é sinal e o que falta (só código). PG fora = 503."""
    import psycopg
    from compliance_agent import quadro_ilicito
    from rotas.investigacao import _cache_calc, _noutro_processo
    try:   # 26 s a frio (23/12/2026): fora do processo do painel e mantido quente pelo tools/prewarm_painel.sh
        r = quadro_ilicito.filtrar(_cache_calc("pericia_ilicitos:v3", 3600, lambda: _noutro_processo(quadro_ilicito.listar)), cnpj, processo)
        return JSONResponse({**r, "texto": quadro_ilicito.em_texto(r)})
    except ValueError as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=400)
    except (psycopg.Error, sqlite3.Error, OSError, RuntimeError) as exc:
        return JSONResponse({"ok": False, "erro": f"INDISPONÍVEL: {type(exc).__name__}"}, status_code=503)


@router.get("/api/pericia/integral")
def api_pericia_integral(processo: str = ""):
    """Uma perícia integral: os 10 eixos da rodada vigente (achados com citação literal) + histórico de rodadas."""
    from compliance_agent.pericia_integral_painel import detalhe
    import psycopg
    from compliance_agent import laudos_painel
    from compliance_agent.aplicacao.estagios.pericia_ficha import sinais_e10
    from compliance_agent.cpf_cnpj import mascarar_payload
    processo, falha = processo.strip()[:80], None
    try:
        r = laudos_painel.detalhe(processo) if processo else None
        if r:      # achado de detector posterior ao laudo aparece na ficha sem refazer a perícia (24/12/2026)
            r["sinais_detectores"] = mascarar_payload(sinais_e10(processo))
    except (psycopg.Error, OSError, RuntimeError) as exc:
        r, falha = None, type(exc).__name__
    if r and str(r.get("origem") or "").startswith("leitura_") and (antiga := detalhe(processo)).get("ok"):
        # hipótese não cobre perícia: a antiga fica e a leitura entra como mais um eixo
        r = {**antiga, "eixos": [*(antiga.get("eixos") or []), *r["eixos"]], "sinais_detectores": r.get("sinais_detectores")}
    if r is None:
        r = detalhe(processo)
        if falha:
            r["motor"] = f"laudo do motor INDISPONÍVEL agora ({falha})"
    return JSONResponse(r, status_code=200 if r.get("ok") else (400 if "informe" in r.get("erro", "") else 404))


@router.get("/api/cge_confronto")
def api_cge_confronto():
    """Recall do JFN contra as contratações auditadas pela CGE (por processo) + histórico semanal."""
    return _ler_rotina("cge_confronto.json", "python -m compliance_agent.cge_confronto", "semanal")


def _achados_db() -> Path:
    return Path(os.environ.get("JFN_DB_ACHADOS") or _RAIZ / "data" / "achados.db")


def resumir_achados(linhas: list[tuple], *, top: int = 40) -> dict:
    """Agrupa as linhas de `achado_detector` por detector. Função pura (testada com dados sintéticos).
    linha = (ug, detector, processo, escopo, score, status, motivo, explicacao_inocente, valores, evidencia, gerado_em)"""
    por: dict[str, dict] = {}
    itens: dict[str, list] = defaultdict(list)
    for ug, det, proc, esc, score, st, mot, ino, val, evid, ger in linhas:
        a = por.setdefault(det, {"detector": det, "status": Counter(), "ultimo": None, "ugs": set()})
        a["status"][st or "?"] += 1
        a["ultimo"] = max(a["ultimo"] or "", ger or "") or None
        if st == "confirmado":
            a["ugs"].add(ug)
            try:
                v = json.loads(val) if val else {}
            except ValueError:
                v = {}
            itens[det].append({"ug": ug, "processo": proc, "escopo": esc, "score": score, "motivo": (mot or "")[:400],
                               "explicacao_inocente": (ino or "")[:300], "gerado_em": ger,
                               "valores": {k: v[k] for k in list(v)[:12]} if isinstance(v, dict) else {},
                               "evidencia": (evid or "")[:300]})
    out = []
    for det, a in por.items():
        conf = sorted(itens[det], key=lambda x: -(x["score"] or 0))
        out.append({"detector": det, "n_confirmado": a["status"].get("confirmado", 0),
                    "n_total": sum(a["status"].values()), "por_status": dict(a["status"]), "ultimo": a["ultimo"],
                    "n_ugs": len(a["ugs"]), "agenda": DETECTORES_AGENDADOS.get(det), "itens": conf[:top]})
    for det, ag in DETECTORES_AGENDADOS.items():
        if det not in por:
            out.append({"detector": det, "n_confirmado": None, "n_total": 0, "por_status": {}, "ultimo": None, "n_ugs": 0,
                        "agenda": ag, "itens": [], "sem_execucao": True})
    out.sort(key=lambda x: (x["detector"] not in DETECTORES_AGENDADOS, -(x["n_confirmado"] or 0), x["detector"]))
    return mascarar_payload({"detectores": out, "n_confirmados": sum(x["n_confirmado"] or 0 for x in out)})


@router.get("/api/detectores_achados")
def api_detectores_achados():
    """Achados de TODOS os detectores gravados em `achados.db`; os semanais (P7, EST-*) aparecem mesmo sem linha
    ("ainda não rodou" — não é zero)."""
    p = _achados_db()
    if not p.exists():
        return JSONResponse({"ok": False, "estado": "indisponivel", "erro": f"{p.name} ausente — INDISPONÍVEL, não zero"})
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=20)
        try:
            linhas = con.execute("SELECT ug, detector, processo, escopo, score, status, motivo, explicacao_inocente, "
                                 "valores, evidencia, gerado_em FROM achado_detector").fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        return JSONResponse({"ok": False, "estado": "indisponivel", "erro": f"{type(exc).__name__}: {exc}"},
                            status_code=500)
    r = resumir_achados(linhas)
    r.update(ok=True, estado="ok", fonte=f"achados.db · achado_detector ({len(linhas)} linhas)",
             ressalva="Achado confirmado de detector é indício para leitura humana, não acusação.")
    return JSONResponse(r)
