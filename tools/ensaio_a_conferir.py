# -*- coding: utf-8 -*-
"""Ensaio da liberação do OCR «a conferir» (interruptor `e8_a_conferir_coberto`): quais processos presos SÓ por número não
confirmado andariam, com quanto de OB paga, e se já têm laudo. SÓ LÊ: a porta é a do E8, com e sem o interruptor, neste
processo do sistema; nada vai à fila nem ao modelo.

    python -m tools.ensaio_a_conferir [--texto] [--limite N] [--csv ARQ]

`--texto` abre também os laterais do E5 e prova que todo número duvidoso tem lugar certo para cobrir (rodar no nó que os tem).
Liberar:  python -m compliance_agent.fluxo interruptor definir e8_a_conferir_coberto 1 --motivo "..."
Voltar:   python -m compliance_agent.fluxo interruptor limpar e8_a_conferir_coberto"""
from __future__ import annotations

import argparse
import csv
import json
import os

from compliance_agent.aplicacao.estagios import fatos as F
from compliance_agent.aplicacao.estagios import periciar as P
from compliance_agent.aplicacao.estagios.confirmar_ocr import REGRA
from compliance_agent.ob_processo import chave_processo

SQL_PRESOS = """
SELECT l.processo, l.pecas_nao_lidas FROM leituras l WHERE l.estagio = %s AND l.versao = %s AND l.leitura = %s"""


def so_a_conferir(pecas: list[dict]) -> list[str]:
    """Os documentos «a_conferir» se TODA pendência da porta é essa; [] se há outro motivo. Restrito e irrecuperável não prendem."""
    prende = [x for x in pecas if not str(x.get("motivo") or "").endswith(("INDISPONÍVEL, não ausência", "não é peça restrita",
                                                                            "INDISPONÍVEL, não ausência do ato"))]
    docs = [str(x["doc_id"]) for x in prende if "conferência 'a_conferir'" in str(x.get("motivo") or "")]
    return docs if docs and len(docs) == len(prende) else []


SQL_VIGENTES = """
SELECT c.processo, c.doc_id, c.fontes->>'regra', x.saida_sha, x.parametros FROM ocr_conferencia c JOIN LATERAL (
  SELECT t.saida_sha, t.parametros FROM versoes v JOIN transformacao t ON t.processo = v.processo AND t.doc_id = v.doc_id
    AND t.entrada_sha = v.sha256 AND t.tipo = 'ocr' WHERE v.processo = c.processo AND v.doc_id = c.doc_id AND v.hash_de = 'binario'
  ORDER BY v.vista_em DESC, t.criada_em DESC LIMIT 1) x ON x.saida_sha = c.texto_sha
WHERE c.estado = 'a_conferir' AND c.processo = ANY(%s)"""
NOVA_CHANCE = "espera nova conferência (regra antiga ou sem a 4ª leitura)"
MUDOU = "mudou desde a última tentativa (não é mais «a_conferir»)"


def ensaiar(con, cap, lau, pagos: dict, *, texto: bool = False, limite: int = 0) -> list[dict]:
    presos = con.execute(SQL_PRESOS, (F.ESTAGIO_NOME, F.versao_chave(), f"{F.FORA_DA_PORTA}: {F.PORTA_OCR}")).fetchall()
    alvo = {p: d for p, pc in presos if (d := so_a_conferir(pc if isinstance(pc, list) else json.loads(pc or "[]")))}
    ordem = sorted(alvo, key=lambda p: -pagos.get(chave_processo(p), (0.0, False))[0])[:limite or None]
    laudos = dict(lau.execute("SELECT processo, max(versao) FROM laudos_v2 WHERE processo = ANY(%s) AND laudo->>'grau_global' IS NOT NULL "
                              "GROUP BY 1", (ordem,)).fetchall())
    vig = {(p, d): (regra, {"saida_sha": sha, "parametros": par}) for p, d, regra, sha, par in cap.execute(SQL_VIGENTES, (ordem,)).fetchall()}
    out = []
    for proc in ordem:
        docs = [(d, *vig.get((proc, d), (None, None))) for d in alvo[proc]]
        r = {"processo": proc, "documentos": len(docs), "numeros": 0, "ob_paga": pagos.get(chave_processo(proc), (None, False))[0],
             "laudo_versao": laudos.get(proc)}
        if any(e5 is None for _d, _r, e5 in docs):
            r["porta"] = MUDOU
        elif any(regra != REGRA for _d, regra, _e in docs):
            r["porta"] = NOVA_CHANCE
        else:
            motivos = set()
            for d, _r, e5 in docs:
                ns = F.numeros_a_cobrir(cap, proc, d, e5["saida_sha"])
                motivos.add("decisão do E6 sem os números gravados" if not ns else F._texto_gravado(e5, "E5", ns)[1] if texto else "")
                r["numeros"] += sum(n[3] != "confirmado" for n in ns)
            r["porta"] = "; ".join(sorted(motivos - {""})) or ("abre" if texto else "abre (falta provar o texto)")
        out.append(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(prog="ensaio_a_conferir")
    ap.add_argument("--texto", action="store_true")
    ap.add_argument("--limite", type=int, default=0)
    ap.add_argument("--csv")
    a = ap.parse_args()
    os.environ[F.ENV_A_CONFERIR] = "1"            # só neste processo do sistema
    con, cap, lau = F.conectar(), F._conectar_captura({}), P.conectar()
    fonte = F.abrir_fonte()
    try:
        for c in (con, cap, lau):
            c.execute("SET default_transaction_read_only = on")
            c.execute("SET statement_timeout = '30s'")
        rs = ensaiar(con, cap, lau, F.ob_paga_por_processo(fonte), texto=a.texto, limite=a.limite)
    finally:
        fonte.close()
        cap.close()
        lau.close()
        con.close()
    if a.csv and rs:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rs for k in r)))
            w.writeheader()
            w.writerows(rs)
    por = {}
    for r in rs:
        x = por.setdefault(r["porta"], {"processos": 0, "documentos": 0, "numeros": 0, "ob_paga": 0.0, "sem_ob_no_siafe": 0, "com_laudo": 0})
        x["processos"] += 1
        x["documentos"] += r["documentos"]
        x["numeros"] += r["numeros"]
        x["ob_paga"] = round(x["ob_paga"] + (r["ob_paga"] or 0), 2)
        x["sem_ob_no_siafe"] += r["ob_paga"] is None
        x["com_laudo"] += r["laudo_versao"] is not None
    print(json.dumps({"ensaio": True, "por_porta": por}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
