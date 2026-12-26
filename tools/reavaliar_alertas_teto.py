"""Reavalia os alertas «Remuneração acima do teto» já gravados pela régua que lê o contracheque na fonte oficial (26/12/2026).

    python -m tools.reavaliar_alertas_teto              # ensaio: consulta a folha (1 por vez), guarda as verbas e conta; não grava alerta
    python -m tools.reavaliar_alertas_teto --aplicar    # grava, com cópia dos alertas antes
    python -m tools.reavaliar_alertas_teto --refazer    # régua mudou: refaz os já reavaliados com as verbas guardadas no alerta, sem consultar

Retomável: as verbas lidas ficam em data/teto_reavaliacao/verbas.jsonl e não são pedidas de novo. Idempotente: alerta com
`reavaliado_teto` nas evidências não volta. Só mexe em alerta «novo»: o que alguém já decidiu fica. Nada se apaga — o que cabe no teto vira
«descartado», com motivo e verbas, e o título ganha o mês: a regra pula título existente, e o antigo calaria um excesso futuro da pessoa.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import time

from compliance_agent.acima_do_teto import avaliar_com_contracheque, meses_vizinhos, teto_da_competencia, texto_alerta
from compliance_agent.collectors.arquivos import dir_dados, gravar_atomico
from compliance_agent.collectors.folha_estado import contracheque

PAUSA_S = 0.5
FALHAS_SEGUIDAS = 5            # fonte fora do ar: para, em vez de rotular todo mundo «a conferir»


_NOSSOS = ("Remuneração acima do teto — ", "Remuneração a conferir com o teto — ", "Remuneração dentro do teto em ")


def _vizinhos(con: sqlite3.Connection, nome: str, matricula: str | None, comp: str) -> list[float]:
    if not matricula:
        return []
    meses = meses_vizinhos(comp)
    return [r[0] for r in con.execute(
        f"SELECT max(remuneracao_bruta) FROM registros_folha WHERE nome = ? AND matricula = ? AND fonte = 'gesperj_estado' "
        f"AND competencia IN ({','.join('?' * len(meses))}) GROUP BY competencia", (nome, matricula, *meses))]


def pendentes(con: sqlite3.Connection, refazer: bool = False) -> list[dict]:
    con.row_factory = sqlite3.Row
    out = []
    filtro = ("(" + " OR ".join(f"titulo LIKE '{t}%'" for t in _NOSSOS) + ") AND status IN ('novo', 'descartado')" if refazer
              else "titulo LIKE 'Remuneração acima do teto — %' AND status = 'novo'")
    for a in con.execute(f"SELECT * FROM alertas WHERE {filtro} ORDER BY id").fetchall():
        ev = json.loads(a["evidencias"] or "{}")
        comp = re.search(r"em (\d{4}-\d{2})", a["descricao"] or "")
        if not comp or bool(ev.get("reavaliado_teto") and ev.get("contracheque")) != refazer:
            continue
        if a["status"] == "descartado" and not a["titulo"].startswith(_NOSSOS[2]):      # descartado por alguém, não por esta régua
            continue
        regs = con.execute("SELECT DISTINCT matricula, remuneracao_bruta FROM registros_folha WHERE nome = ? AND competencia = ? "
                           "AND fonte = 'gesperj_estado' AND abs(remuneracao_liquida - ?) < 0.01",
                           (ev.get("nome"), comp[1], ev.get("remuneracao") or 0)).fetchall()
        unico = len(regs) == 1                                # homônimo com o mesmo líquido: não dá para saber de quem é
        out.append({"alerta": dict(a), "ev": ev, "comp": comp[1], "matricula": regs[0][0] if unico else None,
                    "vizinhos": _vizinhos(con, ev.get("nome"), regs[0][0] if unico else None, comp[1]),
                    "bruto": regs[0][1] if unico else ev.get("remuneracao_bruta")})
    return out


def consultar(itens: list[dict], arq, busca, pausa: float) -> dict[int, list | None]:
    lidas = {}
    if arq.exists():
        for ln in arq.read_text(encoding="utf-8").splitlines():
            j = json.loads(ln)
            lidas[j["id"]] = j["folhas"]
    arq.parent.mkdir(parents=True, exist_ok=True)
    falhas = 0
    with arq.open("a", encoding="utf-8") as f:
        for i in itens:
            aid = i["alerta"]["id"]
            if aid in lidas or not i["matricula"]:
                continue
            ano, mes = map(int, i["comp"].split("-"))
            folhas = busca(ano, mes, i["matricula"], i["ev"]["nome"])
            falhas = 0 if folhas else falhas + 1
            if falhas >= FALHAS_SEGUIDAS:
                raise SystemExit(f"a folha não respondeu {falhas} vezes seguidas: rode de novo mais tarde (o que já foi lido está guardado)")
            if folhas:                                        # sem resposta não se guarda: a próxima passada tenta de novo
                lidas[aid] = folhas
                f.write(json.dumps({"id": aid, "folhas": folhas}, ensure_ascii=False) + "\n")
                f.flush()
            time.sleep(pausa)
    return lidas


def decidir(i: dict, folhas: list | None) -> dict:
    """As colunas novas do alerta."""
    ev, comp = i["ev"], i["comp"]
    cls = avaliar_com_contracheque(i["bruto"] or ev.get("remuneracao") or 0, folhas, teto_da_competencia(comp), i.get("vizinhos"))
    if folhas is None and not cls["acima"]:                   # sem as verbas não se descarta ninguém
        cls = {**cls, "status": "VERIFICAR", "acima": True}
    titulo, desc = texto_alerta(ev["nome"], ev.get("remuneracao") or 0, i["bruto"], comp, cls)
    dentro = not cls["acima"]
    if dentro:
        titulo = f"Remuneração dentro do teto em {comp} — {ev['nome']}"
        desc = desc.replace(" Indício a conferir, não acusação.", " Descartado: não há excesso.")
    ev = {**ev, "remuneracao_bruta": i["bruto"], "teto": cls["teto"], "excesso": cls["excesso_sobre_teto"], "status_teto": cls["status"],
          "contracheque": folhas, "reavaliado_teto": cls["motivo"]}
    return {"titulo": titulo[:300], "descricao": desc, "status": "descartado" if dentro else "novo", "situacao": cls["status"],
            "severidade": "baixa" if dentro or cls["status"] == "RRA_RETROATIVO_PROVAVEL" else "média",
            "evidencias": json.dumps(ev, ensure_ascii=False)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--banco", default=str(dir_dados() / "compliance.db"))
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--refazer", action="store_true")
    a = ap.parse_args(argv)
    con = sqlite3.connect(a.banco if a.aplicar else f"file:{a.banco}?mode=ro", uri=not a.aplicar, timeout=120)
    itens = pendentes(con, a.refazer)
    pasta = dir_dados() / "teto_reavaliacao"
    try:
        lidas = ({i["alerta"]["id"]: i["ev"]["contracheque"] for i in itens} if a.refazer
                 else consultar(itens, pasta / "verbas.jsonl", contracheque, PAUSA_S))
        # a fonte não respondeu por quem tem matrícula: fica como está e a próxima passada tenta de novo
        itens = [i for i in itens if lidas.get(i["alerta"]["id"]) or not i["matricula"]]
        novos = [(i, decidir(i, lidas.get(i["alerta"]["id"]))) for i in itens]
        if a.aplicar and novos:
            gravar_atomico(pasta / f"alertas_antes_{time.strftime('%Y%m%d-%H%M%S')}.json",
                           json.dumps([i["alerta"] for i in itens], ensure_ascii=False, default=str))
            with con:
                con.executemany("UPDATE alertas SET titulo = :titulo, descricao = :descricao, status = :status, severidade = :severidade, "
                                "evidencias = :evidencias WHERE id = :id AND status IN ('novo', 'descartado')", [{**n, "id": i["alerta"]["id"]} for i, n in novos])
    finally:
        con.close()
    antes = collections.Counter((i["alerta"]["severidade"], i["alerta"]["status"]) for i in itens)
    depois = collections.Counter((n["situacao"], "consultado" if i["alerta"]["id"] in lidas else "não consultado", n["severidade"],
                                  n["status"]) for i, n in novos)
    print("aplicado" if a.aplicar else "ensaio", len(itens), "alertas")
    print("antes:", dict(antes))
    for k, v in depois.most_common():
        print("depois:", v, k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
