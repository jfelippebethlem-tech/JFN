# -*- coding: utf-8 -*-
"""Amontoado logo abaixo do teto de dispensa, por UNIDADE GESTORA e exercício — medido nos pagamentos do SIAFE.

Ideia (dono, 05/12/2026: «algo mais criativo… faça tudo»). Numa unidade que compra sem fatiar, a quantidade de
pagamentos cai suavemente conforme o valor sobe; não há motivo para um degrau logo abaixo do teto legal. Quando há
MUITO mais pagamentos na faixa [90%, 100%) do teto do ano do que na faixa vizinha de baixo [80%, 90%), e vários
credores diferentes caem ali, a unidade está ajustando compras ao limite — o padrão que o art. 75, §1º (Lei 14.133) e
o art. 23, §5º (Lei 8.666) proíbem quando é o mesmo objeto. É o teste de «bunching» da literatura de finanças públicas
aplicado ao degrau da dispensa.

Complementa `cruzamentos_intel` (que olha o MESMO credor no mesmo mês): aqui a pergunta é sobre a UNIDADE, com
credores diferentes — o fatiamento entre fornecedores combinados, que o recorte por credor não vê.

Régua: `limites_dispensa.limite_dispensa(exercicio, "compras")` — já com 2021–2023 pela Lei 8.666 (✅ do dono,
05/12/2026). Sem isso o degrau de 2023 ficava no teto da 14.133 (3,25× maior) e o amontoado real da 8.666 sumia.

SINAL, nunca achado: OB é pagamento, não contratação. Hipóteses inocentes tratadas no código:
  · parcela fixa de contrato contínuo (o mesmo credor pago todo mês logo abaixo do teto) → conta CREDORES DISTINTOS
    na faixa, não pagamentos, e exige `min_credores`;
  · restos a pagar → fora (fila e exercício próprios);
  · OB devolvida, complementar ou sem número → fora (`cruzamentos_intel._ob_paga`);
  · pagamento a ente público → fora (credor com CNPJ de 14 dígitos e natureza privada não é verificável aqui; o
    filtro é o mesmo do recorte por credor: CNPJ e valor positivo);
  · amostra pequena → exige `min_na_faixa` pagamentos na faixa de cima;
  · VALOR TABELADO (prêmio, auxílio, fomento de valor fixo) → o MESMO valor exato pago a ≥ `min_tabelado` credores
    distintos na UG/exercício sai da contagem. Medido em 05/12/2026: a 1ª rodada pôs no topo a UG 156100/2026 com
    109 de 111 pagamentos de R$ 60.000,00 exatos (106 credores) e a 150100/2025 com 153 de 167 — programa de valor
    fixo, não fatiamento.
  · PARCELA MENSAL de contrato contínuo → credor pago na faixa de cima em ≥ `min_meses_parcela` meses distintos sai
    da UG/exercício. Triagem de 05/12/2026 nos 5 primeiros grupos: Oracle 12 × R$ 16.533,59 (116100/2021), CS Brasil
    Frotas 2 parcelas/mês (530100/2022), Simpress (locação de impressoras) dominavam a faixa. Lote no MESMO mês
    (Bio Service: 7 × R$ 16.300,00 em 20/12/2022) continua contando — é o padrão que interessa.
O teto usado é o de COMPRAS (o menor): pagamento de obra entre 90% e 100% do teto de compras não está perto do teto
de obras — por isso o sinal pede vários credores e não lê objeto. Quem confirma é a leitura das contratações.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from compliance_agent.cruzamentos_intel import _ob_paga
from compliance_agent.dominio.pagamento import TIPO_OB_RP
from compliance_agent.limites_dispensa import ato_normativo, limite_dispensa

DB = Path(__file__).resolve().parent.parent / "data" / "compliance.db"
FAIXA_BAIXA = (0.80, 0.90)
FAIXA_ALTA = (0.90, 1.00)


def _faixas_sql(con: sqlite3.Connection, anos: list[int]) -> str:
    """CASE por exercício com o teto do ano (a régua tem um valor por ano; montar aqui evita literal no SQL)."""
    partes = []
    for a in anos:
        t = limite_dispensa(a, "compras")
        partes.append(f"WHEN CAST(exercicio AS INTEGER) = {int(a)} THEN {t!r}")   # '2023.0'/' 2023' também casam
    return "CASE " + " ".join(partes) + " END"


def amontoado_por_ug(db_path: str | Path | None = None, *, min_na_faixa: int = 10, min_credores: int = 3,
                     razao_min: float = 2.0, limite: int = 200, min_tabelado: int = 5,
                     min_meses_parcela: int = 3) -> dict:
    con = sqlite3.connect(f"file:{db_path or DB}?mode=ro", uri=True, timeout=60)
    try:
        anos = [r[0] for r in con.execute(      # ob-qualquer-status: só lista os exercícios presentes (metadado)
            "SELECT DISTINCT CAST(exercicio AS INTEGER) FROM ob_orcamentaria_siafe WHERE exercicio IS NOT NULL")
            if r[0]]
        if not anos:
            return {"ok": True, "grupos": [], "n": 0}
        teto = _faixas_sql(con, anos)
        rp = ",".join("'" + t.replace("'", "''") + "'" for t in sorted(TIPO_OB_RP))
        cols = {r[1] for r in con.execute("PRAGMA table_info(ob_orcamentaria_siafe)")}
        nao_rp = f"AND COALESCE(tipo_ob,'') NOT IN ({rp})" if "tipo_ob" in cols else ""
        q = f"""
        WITH b AS (
          SELECT ug_emitente ug, CAST(exercicio AS INTEGER) exercicio, credor, valor, {teto} teto,
                 substr(data_emissao, 4, 7) mes
          FROM ob_orcamentaria_siafe
          WHERE {_ob_paga(con)} AND length(credor) = 14 AND valor > 0 {nao_rp}),
        tab AS (SELECT ug, exercicio, valor FROM b GROUP BY ug, exercicio, valor
                HAVING COUNT(DISTINCT credor) >= {int(min_tabelado)}),
        mensal AS (SELECT ug, exercicio, credor FROM b
                   WHERE valor >= {FAIXA_ALTA[0]}*teto AND valor < teto
                   GROUP BY ug, exercicio, credor HAVING COUNT(DISTINCT mes) >= {int(min_meses_parcela)})
        SELECT ug, exercicio, MAX(teto) teto,
               SUM(valor >= {FAIXA_BAIXA[0]}*teto AND valor < {FAIXA_BAIXA[1]}*teto) n_baixa,
               SUM(valor >= {FAIXA_ALTA[0]}*teto AND valor < {FAIXA_ALTA[1]}*teto) n_alta,
               COUNT(DISTINCT CASE WHEN valor >= {FAIXA_ALTA[0]}*teto AND valor < teto THEN credor END) credores_alta,
               COUNT(DISTINCT CASE WHEN valor >= {FAIXA_BAIXA[0]}*teto AND valor < {FAIXA_BAIXA[1]}*teto
                                   THEN credor END) credores_baixa,
               SUM(CASE WHEN valor >= {FAIXA_ALTA[0]}*teto AND valor < teto THEN valor ELSE 0 END) soma_alta
        FROM b WHERE teto IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM tab WHERE tab.ug = b.ug AND tab.exercicio = b.exercicio AND tab.valor = b.valor)
          AND NOT EXISTS (SELECT 1 FROM mensal x WHERE x.ug = b.ug AND x.exercicio = b.exercicio AND x.credor = b.credor)
        GROUP BY ug, exercicio
        HAVING n_alta >= ? AND credores_alta >= ?"""
        grupos = []
        for ug, ex, t, nb, na, ca, cb, soma in con.execute(q, (min_na_faixa, min_credores)):
            razao = round(na / max(nb, 1), 2)
            razao_cred = round(ca / max(cb, 1), 2)
            if razao < razao_min or razao_cred < razao_min:
                continue
            grupos.append({"ug": ug, "exercicio": ex, "teto": t, "ato": ato_normativo(ex),
                           "n_faixa_90_100": na, "n_faixa_80_90": nb, "razao": razao,
                           "credores_90_100": ca, "credores_80_90": cb, "razao_credores": razao_cred,
                           "soma_90_100": round(soma, 2)})
        grupos.sort(key=lambda g: (-g["razao_credores"], -g["n_faixa_90_100"]))
        return {"ok": True, "n": len(grupos), "grupos": grupos[:limite],
                "natureza": "SINAL por unidade gestora — agrega PAGAMENTO, não lê contratação",
                "criterio": (f"faixa [{FAIXA_ALTA[0]:.0%}, {FAIXA_ALTA[1]:.0%}) do teto de compras do exercício com "
                             f"≥ {min_na_faixa} pagamentos, ≥ {min_credores} credores e ≥ {razao_min}× a faixa "
                             f"[{FAIXA_BAIXA[0]:.0%}, {FAIXA_BAIXA[1]:.0%}) em pagamentos E em credores; valor exato pago a "
                             f"≥ {min_tabelado} credores (tabelado) fora; credor pago na faixa em ≥ {min_meses_parcela} "
                             f"meses distintos (parcela de contrato contínuo) fora"),
                "ressalva": ("Indício ≠ acusação. O fracionamento se prova no processo de contratação (mesmo objeto, "
                             "mesmo exercício). Teto de COMPRAS; 2021–2023 pela Lei 8.666 — se o edital adotou a "
                             "14.133, o teto do ano é outro e a UG sai da lista.")}
    finally:
        con.close()


if __name__ == "__main__":
    import json
    r = amontoado_por_ug()
    print(json.dumps({k: v for k, v in r.items() if k != "grupos"}, ensure_ascii=False))
    for g in r["grupos"][:25]:
        print(json.dumps(g, ensure_ascii=False))
