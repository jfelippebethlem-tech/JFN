# -*- coding: utf-8 -*-
"""Refaz config/sei_numeracao_mensal.json: o primeiro número de documento do SEI-RJ em cada mês.

Mediana dos números dos atos assinados nos dias 1 a 4, numa amostra de processos. O mínimo do mês NÃO serve: um número
mal lido no título contamina a série inteira (27/12/2026: saltos de 10 milhões em 08/2022 e de 20 milhões em 06/2025).
Rodar onde está o acervo inteiro (réplica do it-campo): `python -m tools.sei_numeracao --processos 3500`.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import statistics
from collections import defaultdict

from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _pagamento_comum as C

SAIDA = C.RAIZ / "config" / "sei_numeracao_mensal.json"
ATO = re.compile(r"^(despacho|of[ií]cio|atest|termo|declara|nota t|parecer|formul)", re.I)
NUMERO = re.compile(r"\((\d{7,9})\)\s*$|\b(\d{7,9})\s*$")
MINIMO_DE_ATOS = 8


def tabela(atos: list[tuple[int, object]]) -> dict[str, int]:
    """{AAAA-MM: primeiro número} de [(número, data)]; ValueError se a série não crescer."""
    por_mes = defaultdict(list)
    for n, d in atos:
        if possivel(d) and d.day <= 4:
            por_mes[f"{d:%Y-%m}"].append(n)
    t = {m: int(statistics.median(v)) for m, v in sorted(por_mes.items()) if len(v) >= MINIMO_DE_ATOS}
    v = list(t.items())
    fora = [(a[0], b[0]) for a, b in zip(v, v[1:]) if b[1] <= a[1]]
    if fora:
        raise ValueError(f"numeração fora de ordem em {fora}: não gravo")
    return t


def atos_do_acervo(processos: int, semente: int = 7) -> list[tuple[int, object]]:
    pastas = C.pastas()
    random.Random(semente).shuffle(pastas)
    out = []
    for p in pastas[:processos]:
        man = C.manifesto(p) or {}
        for d in C.docs(man):
            titulo = str(d.get("titulo") or "")
            m = NUMERO.search(titulo)
            if m and ATO.search(titulo) and "nexo" not in titulo and int(d.get("chars") or 0) < 20000:
                if dia := C.data_do_atesto(C.ler(p, man, d)):
                    out.append((int(m[1] or m[2]), dia))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.sei_numeracao")
    ap.add_argument("--processos", type=int, default=3500)
    a = ap.parse_args()
    atos = atos_do_acervo(a.processos)
    atual = json.loads(SAIDA.read_text(encoding="utf-8"))
    atual["primeiro_numero"] = tabela(atos)
    atual["_medida"] = f"{len(atos)} atos de {a.processos} processos sorteados"
    SAIDA.write_text(json.dumps(atual, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"sei_numeracao: {len(atual['primeiro_numero'])} meses gravados")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
