"""TAC PAGO: quanto cada empresa recebeu por Termo de Ajuste de Contas (indenização, sem contrato), do Diário Oficial à OB (23/12/2026).

O extrato no Diário Oficial (`doerj_tac`) quase nunca traz CNPJ, e o valor publicado é promessa. O número do processo liga o extrato à
Ordem Bancária do SIAFE, que diz quem recebeu e quanto. Só conta o processo em que o pago BATE com o publicado (de 85%, porque há
retenção de tributo, a 102%): processo com valores diferentes pode misturar contrato regular e fica de fora, contado à parte.
Medido em 23/12: 7.273 de 8.472 batem.

Até 2023 a OB não traz o número do processo, e os TACs daqueles anos sumiam da conta (um deles de R$ 41,6 milhões). Para essas OBs o
elo é empresa + valor ao centavo + data (`_por_valor`): o valor publicado inteiro ou menos uma retenção usual, uma única OB possível.
Com proporções inventadas no lugar das retenções a regra liga perto de zero; se houver duas OBs possíveis, não liga.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import defaultdict
from datetime import date

MINIMO, MAXIMO = 0.85, 1.02
RETIDO = (1.0, 0.985, 0.952, 0.95, 0.89)      # inteiro; menos 1,5%, 4,8%, 5% e 11% de retenção na fonte
DIAS = (-15, 120)                             # da publicação à OB
_VAZIAS = {"LTDA", "EIRELI", "EPP", "SERVICOS", "COMERCIO", "EMPRESA"}


def _nome(s: str | None) -> tuple[str, ...]:
    """As duas primeiras palavras que distinguem a empresa."""
    t = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return tuple(w for w in re.findall(r"[A-Z0-9]{3,}", t) if w not in _VAZIAS)[:2]


def _por_valor(fonte: sqlite3.Connection, tacs: list[tuple[str, float, str]]) -> list[tuple[str, str, float, str]]:
    """[(cnpj, nome, pago, data do TAC)] dos TACs (fornecedor, valor, data) ligados a OB SEM número de processo. Cada OB vale uma vez."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    obs: dict[int, list] = defaultdict(list)
    for num, cred, nome, v, dt in fonte.execute(
            "SELECT numero_ob, credor, nome_credor, valor, data_emissao FROM ob_orcamentaria_siafe WHERE coalesce(processo, '') = '' "
            f"AND length(credor) = 14 AND coalesce(tipo_regularizacao, '') NOT LIKE '%egulariza%' AND {ob_paga_sql(fonte)}"):
        obs[round(v * 100)].append((num, cred, nome, v, date(int(dt[6:]), int(dt[3:5]), int(dt[:2]))))
    usadas: dict[tuple[str, str], tuple[str, str, float, str]] = {}
    for forn, valor, data in sorted(tacs, key=lambda x: x[2]):
        quem, pub = _nome(forn), date.fromisoformat(data[:10])
        if len(quem) < 2:
            continue
        ach = {(o[0], o[1]): o for q in RETIDO for c in (-1, 0, 1) for o in obs.get(round(valor * q * 100) + c, ())
               if DIAS[0] <= (o[4] - pub).days <= DIAS[1] and _nome(o[2]) == quem}
        if len(ach) == 1:
            (k, o), = ach.items()
            usadas.setdefault(k, (o[1], o[2], o[3], data))
    return list(usadas.values())


def por_empresa(fonte: sqlite3.Connection) -> dict:
    """{"empresas": {raiz do CNPJ: {nome, tacs, pago, meses, de, ate}}, "batem", "nao_batem"}. `meses` = meses de publicação distintos."""
    from compliance_agent.dominio import processo_id as PID
    from compliance_agent.reincidencia import credores
    pub: dict[str, tuple[float, str]] = {}
    linhas = []
    for proc, valor, data, forn in fonte.execute("SELECT processo, valor, data_doe, fornecedor FROM doerj_tac WHERE valor > 0"):
        k = PID.chave_processo(proc) if proc else None
        linhas.append((k, forn, float(valor), data))
        if k:
            v, d = pub.get(k, (0.0, data))
            pub[k] = max(v, float(valor)), min(d, data)         # republicação: um processo conta uma vez
    por: dict[str, list] = defaultdict(list)
    batem = fora = 0
    com_credor = credores(fonte, set(pub))
    for p, c in com_credor.items():
        v, data = pub[p]
        if MINIMO <= c["pago"] / v <= MAXIMO:
            batem += 1
            por[c["cnpj"][:8]].append((data, c["pago"], c["nome"]))
        else:
            fora += 1
    por_valor = _por_valor(fonte, [(f, v, d) for k, f, v, d in linhas if k not in com_credor])
    for cnpj, nome, pago, data in por_valor:
        por[cnpj[:8]].append((data, pago, nome))
    return {"batem": batem, "nao_batem": fora, "por_valor": len(por_valor), "empresas": {r: {
        "nome": xs[-1][2], "tacs": len(xs), "pago": round(sum(x[1] for x in xs), 2), "meses": len({x[0][:7] for x in xs}),
        "de": min(x[0] for x in xs), "ate": max(x[0] for x in xs), "serie": sorted((x[0], round(x[1], 2)) for x in xs)} for r, xs in por.items()}}


SINAIS = {"agente_publico_no_qsa": "Agente público entre os sócios", "previsto_no_pca": "Compra prevista no plano anual, sem licitação",
          "emergencia_siga": "Contratada quase só por emergência", "contrato_vencido_tac": "TAC começou ao fim do contrato",
          "socio_comum": "Sócio em comum com outra empresa paga por TAC"}


def _tem(fonte: sqlite3.Connection, tabela: str) -> bool:
    return bool(fonte.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (tabela,)).fetchone())


def _entradas(fonte: sqlite3.Connection, raiz: str) -> dict[str, str]:
    """{nome do sócio: data de entrada ISO} do cadastro da Receita."""
    if not _tem(fonte, "socios_receita"):
        return {}
    return {n: f"{d[:4]}-{d[4:6]}-{d[6:]}" for n, d in fonte.execute(
        "SELECT nome_norm, min(data_entrada) FROM socios_receita WHERE cnpj_basico = ? GROUP BY 1", (raiz,)) if d and len(d) == 8}


def sinais(fonte: sqlite3.Connection) -> dict[str, dict]:
    """{raiz do CNPJ: {sinal: detalhe}} de `tools/doerj_tac_favorecimento`. Agente público só entra com CPF conferido (por nome é
    homônimo) e diz quantos sócios há e desde quando: 1 entre 53 cooperados que entrou ontem não é o dono da empresa."""
    out: dict[str, dict] = defaultdict(dict)
    if not _tem(fonte, "doerj_tac_sinal"):
        return {}
    for cnpj, sinal, detalhe in fonte.execute("SELECT cnpj, sinal, detalhe FROM doerj_tac_sinal WHERE coalesce(cnpj, '') <> ''"):
        raiz = cnpj[:8]
        if sinal not in SINAIS or not detalhe:
            continue
        if sinal == "agente_publico_no_qsa":
            socios, xs = _entradas(fonte, raiz), []
            for x in detalhe.split(";"):
                if "CPF conferido" in x:
                    quem = x.split(" [")[0].strip()
                    desde = socios.get(quem.split(" — ")[0].strip())
                    xs.append((quem, desde))
            if not xs:
                continue
            n = len(socios)
            detalhe = "; ".join(q + (f", sócio desde {'/'.join(reversed(d.split('-')))}" if d else ", data de entrada não localizada") for q, d in xs)
            if n:
                detalhe += f" ({len(xs)} de {n} sócios)"
            out[raiz]["agente_desde"] = min((d for _, d in xs if d), default=None)
            out[raiz]["socios"] = n or None
        out[raiz][sinal] = detalhe
    return dict(out)
