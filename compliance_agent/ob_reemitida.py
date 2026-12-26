# -*- coding: utf-8 -*-
"""ob_reemitida — OB "Enviado ao Banco" que o SIAFE REEMITIU e pagou: a primeira não é pagamento.

Decisão de 19/11/2026 (o dono delegou: "você que tem que decidir"). "Enviado ao Banco" segue contando como pago
(a OB está Contabilizada e saiu do Tesouro), EXCETO quando há, em até 10 dias depois, uma OB do MESMO credor, UG,
valor, processo e competência já confirmada ('Processado e Pago' / 'Enviado Manualmente'): é a reemissão da mesma despesa e
somar as duas conta em dobro. Medido em 19/11/2026: 123 OB · R$ 19.653.969,33 com o mesmo processo (608 · R$ 67,44 mi sem exigir o processo) de 33.920 'Enviado ao Banco',
R$ 5,33 bi); ex.: UG 070100, 2021OB01446 R$ 17.461.575,28 em 29/12/2021 → 2021OB01486 em 30/12/2021, mesmo processo.

26/12/2026, duas falhas consertadas:
- `processo` está vazio em toda OB de 2016 a 2023 (630 mil Contabilizadas); exigir processo igual calou a regra e a tabela
  caiu de 123 para 51 OB, com o próprio exemplo acima de volta à soma. Sem processo nos dois lados vale a mesma competência.
- 1ª 'Processado e Pago' com guia de devolução (GD) e 2ª igual de regularização ('OB já encaminhada ao banco' ou 'Paga
  por ofício'): é a mesma despesa. Mesma competência, ou até 10 dias quando o valor só aparece nesse par.

26/12/2026, 2ª volta: SEM guia de devolução a regra derrubava pagamento legítimo (25 das 34 OB). Sem guia e sem regularização,
só é reemissão quando nada indica outra despesa:
- competência igual (ALAG, 2026OB01302 de novembro × 01380 de dezembro: dois meses do mesmo contrato) e mesma NL, se houver;
- credor identificado: «CG…» é credor genérico do SIAFE (prêmio, bolsa, peritos), com vários beneficiários de mesmo valor;
- só esse par na janela: Viva Rio, 2021OB00871, 00896, 00899 e 00942, R$ 959.720,24 cada, são quatro UPAs (histórico do TFE).

No MESMO DIA (26/12/2026): só com guia na 1ª e mesma NL e processo (Mapfre, 2024OB13345 → 13362, R$ 11.697.335,99). Guia parcial não basta.
Guia ainda não coletada (os 10 pares da base, R$ 13.523.486,49) basta se a NL só tem essas duas OB iguais: não se paga a mesma NL cheia duas vezes;
a competência pode ter sido corrigida na 2ª (2025OB00329 → 00361). Sem guia são parcelas: UG 296100, 25/03/2024, um mês por OB, e o TFE publica todas cheias.

A tabela `ob_reemitida` (ob, ug) é lida por `cruzamentos_intel._ob_paga` (NOT EXISTS) — sem a tabela, regra antiga.
CLI: python -m compliance_agent.ob_reemitida  (recalcula; derivado `ob_reemitida` da propagação, depois da coleta)
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
JANELA_DIAS = 10
_PAGA_CONFIRMADA = ("Processado e Pago", "Enviado Manualmente")
_CREDOR_GENERICO = "CG"
_REGULARIZACAO = ("OB já encaminhada ao banco", "Paga por ofício")


def _dia(data: str | None) -> date | None:
    try:
        return date(int(data[6:10]), int(data[3:5]), int(data[:2]))
    except (TypeError, ValueError):
        return None


def _mesma_despesa_sem_guia(a: dict, p: dict, obs: list[dict], janela: int) -> bool:
    """Sem guia nem regularização: mesma competência e NL, credor identificado e nenhuma outra OB igual na janela."""
    def chave(o: dict) -> tuple:
        return o["processo"], o["competencia"]
    if not a["competencia"] or chave(a) != chave(p) or (a["nl"] and p["nl"] and a["nl"] != p["nl"]):
        return False
    iguais = [o for o in obs if o["dia"] and abs((o["dia"] - a["dia"]).days) <= janela and chave(o) == chave(a)
              and o["status_envio"] != "Erro no Pagamento"]
    return len(iguais) == 2 and not str(a["credor"]).startswith(_CREDOR_GENERICO)


def _e_reemissao(a: dict, p: dict, obs: list[dict], janela: int) -> bool:
    """`p` é a reemissão de `a`? `obs` = todas as OB do mesmo credor, UG e valor."""
    if p["numero_ob"] == a["numero_ob"] or not (a["dia"] and p["dia"]):
        return False
    dias = (p["dia"] - a["dia"]).days
    mesma_comp = bool(a["competencia"]) and a["competencia"] == p["competencia"]
    regularizada = p["tipo_regularizacao"] in _REGULARIZACAO
    if a["devolvida"]:           # 1ª com guia de devolução: só a regularização a substitui, no mesmo exercício
        unico = sum(o["numero_ob"][:4] == a["numero_ob"][:4] for o in obs) == 2
        return (regularizada and dias >= 0 and a["numero_ob"][:4] == p["numero_ob"][:4]
                and (mesma_comp or (unico and dias <= janela)))
    if dias == 0 and a["gd"] and a.get("voltou_inteira") is not False and not p["gd"] and a["nl"] and a["nl"] == p["nl"]:     # devolvida e refeita
        so_o_par = sum(o["nl"] == a["nl"] and o["status_envio"] != "Erro no Pagamento" for o in obs) == 2
        return a["processo"] == p["processo"] and a["numero_ob"] < p["numero_ob"] and (a.get("voltou_inteira") or so_o_par)
    if not (0 < dias <= janela or (dias == 0 and regularizada)):
        return False
    if not (a["gd"] or regularizada):
        return _mesma_despesa_sem_guia(a, p, obs, janela)
    if a["processo"] or p["processo"]:
        return dias > 0 and a["processo"] == p["processo"]
    return mesma_comp            # 2016–2023: a base não tem processo em nenhuma OB


def calcular(con: sqlite3.Connection, janela: int = JANELA_DIAS) -> list[tuple[str, str, float]]:
    """[(numero_ob, ug, valor)] das OB substituídas por outra que pagou a mesma despesa; cada paga substitui uma só."""
    from compliance_agent.siafe_gd import devolvido_por_ob
    cols = {r[1] for r in con.execute("PRAGMA table_info(ob_orcamentaria_siafe)")}
    c = {k: f"COALESCE({k},'')" if k in cols else "''" for k in ("processo", "competencia", "gd", "tipo_regularizacao", "nl")}
    base = (f"SELECT numero_ob, ug_emitente, credor, valor, data_emissao, status_envio, {c['processo']} processo, "
            f"{c['competencia']} competencia, {c['gd']} gd, {c['tipo_regularizacao']} tipo_regularizacao, {c['nl']} nl "
            "FROM ob_orcamentaria_siafe WHERE status='Contabilizado' AND valor>0 AND COALESCE(numero_ob,'')<>''")
    primeira = (f"(status_envio='Enviado ao Banco' OR (status_envio='Processado e Pago' AND {c['gd']}<>'' "
                f"AND {c['tipo_regularizacao']}=''))")
    con.execute("DROP TABLE IF EXISTS temp._prim")
    con.execute(f"CREATE TEMP TABLE _prim AS {base} AND {primeira}")
    con.execute("CREATE INDEX temp._iprim ON _prim(credor, ug_emitente, valor)")
    cur = con.execute(f"{base} AND EXISTS (SELECT 1 FROM temp._prim x WHERE x.credor=ob_orcamentaria_siafe.credor "
                      "AND x.ug_emitente=ob_orcamentaria_siafe.ug_emitente AND x.valor=ob_orcamentaria_siafe.valor)")
    nomes = [d[0] for d in cur.description]
    devolvido = devolvido_por_ob(con)
    grupos: dict[tuple, dict[str, dict]] = {}
    for linha in cur:
        o = dict(zip(nomes, linha))
        o["dia"] = _dia(o["data_emissao"])
        volta = devolvido.get((o["numero_ob"], str(o["ug_emitente"])))
        o["voltou_inteira"] = None if volta is None else volta >= o["valor"] - 0.01          # None = guia não coletada
        o["devolvida"] = bool(o["status_envio"] == "Processado e Pago" and o["gd"] and not o["tipo_regularizacao"])
        grupos.setdefault((o["credor"], o["ug_emitente"], o["valor"]), {})[o["numero_ob"]] = o
    fora = []
    for (_, ug, valor), obs in grupos.items():
        ordem = sorted(obs.values(), key=lambda o: (o["dia"] or date.min, o["numero_ob"]))
        pagas = [o for o in ordem if o["status_envio"] in _PAGA_CONFIRMADA and not o["devolvida"]]
        for a in ordem:
            if not (a["devolvida"] or a["status_envio"] == "Enviado ao Banco"):
                continue
            cand = [p for p in pagas if _e_reemissao(a, p, ordem, janela)]
            if cand:
                pagas.remove(cand[0])
                fora.append((a["numero_ob"], ug, valor))
    return fora


def devolvidas_por_inteiro(con: sqlite3.Connection) -> tuple[list[tuple[str, str, float]], list[tuple[str, str, float]]]:
    """'Enviado ao Banco' com guia de devolução: (voltou por inteiro, guia sem o valor na base ou só parcial).
    A primeira lista não é pagamento (UERJ, 2026OB02746 e 2026OB02021); a segunda segue contando e é declarada."""
    from compliance_agent.siafe_gd import devolvido_por_ob
    if "gd" not in {r[1] for r in con.execute("PRAGMA table_info(ob_orcamentaria_siafe)")}:
        return [], []
    devolvido = devolvido_por_ob(con)
    inteiras, abertas = [], []
    for ob, ug, valor in con.execute(
            "SELECT numero_ob, ug_emitente, valor FROM ob_orcamentaria_siafe WHERE status='Contabilizado' AND valor>0 "
            "AND status_envio='Enviado ao Banco' AND COALESCE(gd,'')<>'' AND COALESCE(numero_ob,'')<>''"):
        (inteiras if devolvido.get((ob, ug), 0) >= valor - 0.005 else abertas).append((ob, ug, valor))
    return inteiras, abertas


def nl_paga_duas_vezes(con: sqlite3.Connection) -> list[dict]:
    """DESLIGADA: só lista, ninguém tira da conta (26/12/2026). Duas OB iguais (credor, UG, exercício, valor), sem guia, que
    são as únicas da mesma NL. «Soma das OB acima do valor da NL» sozinho não serve: de 102 pares, 100 eram NL por estimativa
    ou mensal (folha, benefícios, água), que cresce depois da coleta. Situação:
    - `nl_paga_duas_vezes`: a NL vale UMA das OB e a competência é a mesma;
    - `a_conferir`: a 1ª está 'Enviado ao Banco' e o valor da NL não está na base, ou a competência difere."""
    pares = con.execute(
        "SELECT nl, ug_emitente, exercicio, valor, MIN(numero_ob), MAX(numero_ob), COUNT(DISTINCT COALESCE(competencia,'')), "
        "SUM(status_envio='Enviado ao Banco'), MAX(ug_liquidante) FROM ob_orcamentaria_siafe "
        "WHERE status='Contabilizado' AND COALESCE(nl,'')<>'' AND valor>0 AND COALESCE(status_envio,'')<>'Erro no Pagamento' "
        "GROUP BY nl, ug_emitente, exercicio HAVING COUNT(*)=2 AND COUNT(DISTINCT credor)=1 AND MIN(valor)=MAX(valor) "
        "AND SUM(COALESCE(gd,'')<>'')=0 AND SUM(COALESCE(tipo_regularizacao,'') IN (?,?,'Pagamento Complementar'))=0",
        _REGULARIZACAO).fetchall()
    saida = []
    for nl, ug, ano, valor, ob1, ob2, competencias, no_banco, ug_liq in pares:
        r = con.execute("SELECT valor FROM nl_siafe WHERE numero=? AND ug_emitente IN (?,?) AND status='Contabilizado' "
                        "ORDER BY ug_emitente<>? LIMIT 1", (nl, ug, ug_liq, ug)).fetchone()
        if r and abs(r[0] - valor) > 0.005:
            continue                                  # a NL comporta as duas: parcelas
        if r and competencias == 1:
            situacao, motivo = "nl_paga_duas_vezes", "a NL vale uma só das duas OB"
        elif no_banco:
            situacao, motivo = "a_conferir", ("competência diferente nas duas OB" if r else "valor da NL não está na base")
        else:
            continue
        saida.append({"nl": nl, "ug": ug, "exercicio": ano, "valor": valor, "obs": [ob1, ob2], "situacao": situacao,
                      "motivo": motivo})
    return saida


def gravar(db: Path | None = None) -> dict:
    db = db or Path(os.environ.get("JFN_DATA_DIR") or RAIZ / "data") / "compliance.db"
    con = sqlite3.connect(str(db), timeout=120)
    try:
        linhas = calcular(con)
        fora = {(ob, ug) for ob, ug, _ in linhas}
        inteiras, abertas = devolvidas_por_inteiro(con)
        linhas += [x for x in inteiras if x[:2] not in fora]
        abertas = [x for x in abertas if x[:2] not in fora]
        with con:
            con.execute("CREATE TABLE IF NOT EXISTS ob_reemitida (ob TEXT NOT NULL, ug TEXT NOT NULL, valor REAL, "
                        "PRIMARY KEY (ob, ug)) WITHOUT ROWID")
            con.execute("DELETE FROM ob_reemitida")
            con.executemany("INSERT OR IGNORE INTO ob_reemitida VALUES (?,?,?)", linhas)
        return {"ok": True, "n": len(linhas), "valor": round(sum(v for _, _, v in linhas), 2),
                # 'Enviado ao Banco' com guia e sem 2ª OB: contam como pagas, valor devolvido INDISPONÍVEL
                "guia_sem_valor_n": len(abertas), "guia_sem_valor": round(sum(v for _, _, v in abertas), 2)}
    finally:
        con.close()


if __name__ == "__main__":
    r = gravar(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print(json.dumps(r, ensure_ascii=False))
    out = RAIZ / "data" / "ob_reemitida.json"
    out.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
