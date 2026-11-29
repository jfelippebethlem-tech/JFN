"""E1 da trilha E (PLANO-MESTRE-20261129 §4a): MEDE o ciclo de vida dos processos periciados — VIVO, ENCERRANDO,
ENCERRADO, SEM VIGÊNCIA CONHECIDA — com as três fontes de `compliance_agent.ciclo_vida` (contrato do território,
vigência citada nos fatos do E8, última OB paga do SIAFE). Só leitura; não muda fila nem estado de nada.

Uso:  PYTHONPATH=. .venv/bin/python tools/ciclo_vida_medir.py [--limite N] [--json saida.json]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter
from datetime import date
from pathlib import Path

from compliance_agent import ciclo_vida as CV

RAIZ = Path(__file__).resolve().parents[1]
dig = lambda s: re.sub(r"\D", "", str(s or ""))  # noqa: E731


def _data_iso(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _data_br(s) -> date | None:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", str(s or ""))
    try:
        return date(int(m[3]), int(m[2]), int(m[1])) if m else None
    except ValueError:
        return None


def medir(limite: int | None = None, hoje: date | None = None) -> dict:
    hoje = hoje or date.today()
    con = sqlite3.connect(f"file:{RAIZ / 'data' / 'compliance.db'}?mode=ro", uri=True, timeout=60)
    procs = [p for (p,) in con.execute("SELECT DISTINCT processo FROM pericia_integral ORDER BY processo")]
    if limite:
        procs = procs[:limite]
    ter = sqlite3.connect(f"file:{RAIZ / 'data' / 'territorio.db'}?mode=ro", uri=True, timeout=60)
    contratos: dict[str, list] = {}
    for proc, status, vf in ter.execute("SELECT processo, status, vig_fim FROM territorio_contrato_estado WHERE processo IS NOT NULL"):
        contratos.setdefault(dig(proc), []).append((status, _data_iso(vf)))
    # fatos verificados do E8: vigências citadas e recebimento definitivo
    from compliance_agent.aplicacao.estagios import periciar as P
    fatos: dict[str, list[str]] = {}
    pg = P.E8.conectar(None)
    try:
        for proc, txt in pg.execute("SELECT processo, concat_ws(' ', valor, descricao, citacao) FROM fatos WHERE estado = %s "
                                    "AND (concat_ws(' ', valor, descricao, citacao) ~* 'vig[êe]ncia|prazo|prorrog|recebimento definitivo|encerramento' "
                                    "OR tipo = 'contrato')",
                                    (P.E8.VERIFICADO,)):
            fatos.setdefault(dig(proc), []).append(txt)
    finally:
        pg.close()
    # última OB paga por processo (mesma régua do E11)
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    obs = obs_por_processo(con, procs, autos=True, so_pagos=True)
    cont, fontes, itens = Counter(), Counter(), []
    for proc in procs:
        k = chave_processo(proc)
        ob = obs.get(k) if k else None
        ultima = max((d for d in (_data_br(x) for x in (ob or {}).get("datas") or []) if d), default=None)
        cs = contratos.get(dig(proc), [])
        txts = fatos.get(dig(proc), [])
        fins = [vf for _, vf in cs if vf] + [fim for t in txts for fim in CV.fins_do_texto(t)]
        e = CV.estado_processo(hoje=hoje, status_contratos=[s for s, _ in cs], fins_vigencia=fins, ultima_ob=ultima,
                               recebimento_definitivo=CV.tem_recebimento_definitivo(txts))
        cont[e.estado] += 1
        fontes.update(f for f, ok in (("território", bool(cs)), ("fatos E8", any(CV.fins_do_texto(t) for t in txts)),
                                       ("OB", ultima is not None)) if ok)
        itens.append({"processo": proc, "estado": e.estado, "motivo": e.motivo,
                      "fim_vigencia": e.fim_vigencia.isoformat() if e.fim_vigencia else None,
                      "ultima_ob": ultima.isoformat() if ultima else None})
    con.close(); ter.close()
    return {"hoje": hoje.isoformat(), "processos": len(procs), "por_estado": dict(cont.most_common()),
            "com_fonte": dict(fontes), "itens": itens}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limite", type=int)
    ap.add_argument("--json")
    a = ap.parse_args()
    r = medir(a.limite)
    print(f"processos periciados medidos: {r['processos']} (hoje {r['hoje']})")
    for k, v in r["por_estado"].items():
        print(f"  {k}: {v}")
    print("  processos com cada fonte:", r["com_fonte"])
    if a.json:
        Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
