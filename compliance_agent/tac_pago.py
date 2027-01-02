"""TAC PAGO: quanto cada empresa recebeu por Termo de Ajuste de Contas (indenização, sem contrato), do Diário Oficial à OB (23/12/2026).

O extrato no Diário Oficial (`doerj_tac`) quase nunca traz CNPJ, e o valor publicado é promessa. O número do processo liga o extrato à
Ordem Bancária do SIAFE, que diz quem recebeu e quanto. Só conta o processo em que o pago BATE com o publicado (de 78%, porque há
retenção de tributo, a 102%): processo com valores diferentes pode misturar contrato regular e fica de fora, contado à parte.
O piso era 85% e cortava quem cede mão de obra (INSS 11% + ISS 5% + IR até 4,8% = 20,8%): 1.149 processos, R$ 787,9 milhões; a Agile
aparecia com zero. Abaixo de 78% quase não há processo. Medido em 29/12: 9.101 de 9.163 batem.

Até 2023 a OB não traz o número do processo, e os TACs daqueles anos sumiam da conta (um deles de R$ 41,6 milhões). Para essas OBs o
elo é empresa + valor ao centavo + data (`_por_valor`): o valor publicado inteiro ou menos uma retenção usual, uma única OB possível.
Com proporções inventadas no lugar das retenções a regra liga perto de zero; se houver duas OBs possíveis, não liga.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from datetime import date

MINIMO, MAXIMO = 0.78, 1.02
# inteiro; menos 1,5%, 4,8%, 5% e 11%; INSS 11% + IR 1,2%, + IR 4,8%, + ISS 5% + IR 1,2%, + ISS 5% + IR 4,8%
RETIDO = (1.0, 0.985, 0.952, 0.95, 0.89, 0.878, 0.842, 0.828, 0.792)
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
    pagos: dict[str, dict] = {}
    batem = fora = 0
    com_credor = credores(fonte, set(pub))
    for p, c in com_credor.items():
        v, data = pub[p]
        if MINIMO <= c["pago"] / v <= MAXIMO:
            batem += 1
            pagos[p] = c
            por[c["cnpj"][:8]].append((data, c["pago"], c["nome"]))
        else:
            fora += 1
    por_valor = _por_valor(fonte, [(f, v, d) for k, f, v, d in linhas if k not in com_credor])
    for cnpj, nome, pago, data in por_valor:
        por[cnpj[:8]].append((data, pago, nome))
    return {"batem": batem, "nao_batem": fora, "por_valor": len(por_valor), "pagos": pagos, "empresas": {r: {
        "nome": xs[-1][2], "tacs": len(xs), "pago": round(sum(x[1] for x in xs), 2), "meses": len({x[0][:7] for x in xs}),
        "de": min(x[0] for x in xs), "ate": max(x[0] for x in xs), "serie": sorted((x[0], round(x[1], 2)) for x in xs)} for r, xs in por.items()}}


MESES_CADEIA = 6
_RX_PERIODO = re.compile(r"PERIODO DE\s*(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\s*(?:ATE|A|E|-)?\s*(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})")
_MESES = ("JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO")
_RX_QUANDO = re.compile(r"\b(?:PERIODOS?|COMPETENCIAS?|MES(?:ES)?)\b(.{4,170}?(?=,? CONFORME|,? SEM (?:A )?(?:DEVIDA )?COBERTURA|,? PARA |,? APOS |,? EM DECORR|, TENDO|$)|.{4,90})")
_RX_QUANDO_PARTE = re.compile(rf"(?<![\d/.])(?:(\d{{1,2}})[/.])?(\d{{1,2}})[/.](20\d{{2}}|\d{{2}})(?![\d/.]\d)|\b({'|'.join(_MESES)})\b|(?<![\d.-])(20\d{{2}})(?!\d)")
_RX_UNIDADE = re.compile(r"\bPARA (?:O |A |OS |AS )?(.{3,110}?),? (?:NO|DURANTE O|REFERENTE AO) (?:PERIODO|MES)")
_RX_SIGLA = re.compile(r"^(.*)\s*[-(]\s*([A-Z]{3,8})\)?$")


def _maiusculas(s: str | None) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()).strip()


def _unidade(nome: str) -> tuple[str, str | None]:
    """(nome, sigla). A sigla só vale para UMA unidade de nome longo que comece pela mesma letra: «UPA 24H - PENHA» não tem sigla, e
    extrato que lista várias unidades fica com o nome inteiro, para não entrar na conta da última."""
    m = _RX_SIGLA.match(nome)
    if m and len(m.group(1).split()) >= 3 and " - " not in m.group(1) and "," not in m.group(1) and m.group(1)[0] == m.group(2)[0]:
        return m.group(1).strip(), m.group(2)
    return nome, None


def _cabe(ini: int, fim: int) -> tuple[int, int] | None:
    return (ini, fim) if 2015 * 12 < ini and 0 <= fim - ini <= 12 else None


# «Descarte de inservíveis gerados em julho e agosto de 2020»: a data é a do material vencido; o serviço foi em março de 2025
# (autos 080001/019310/2025, parecer 269/2025). Vale para toda a família de descarte da Saúde.
_RX_DATA_DO_MATERIAL = re.compile(r"\bDESCARTE\b.{0,80}\bINSERVIVEIS\b")


def _periodo(objeto: str) -> tuple[int, int] | None:
    """(primeiro, último) mês do serviço, contados em meses desde o ano zero; None se o extrato não diz ou diz algo impossível."""
    if _RX_DATA_DO_MATERIAL.search(objeto):
        return None
    objeto = re.sub(r"/{2,}", "/", objeto)
    if not (m := _RX_PERIODO.search(objeto)):
        return next((p for m in _RX_QUANDO.finditer(objeto) if (p := _periodo_solto(m.group(1)))), None)
    _, mi, ai, _, mf, af = (int(x) for x in m.groups())
    ini, fim = (ai + 2000 * (ai < 100)) * 12 + mi - 1, (af + 2000 * (af < 100)) * 12 + mf - 1
    return _cabe(ini, fim) if 1 <= mi <= 12 and 1 <= mf <= 12 else None


def _periodo_solto(t: str) -> tuple[int, int] | None:
    """O período por extenso ou em data solta: «01 A 28 DE FEVEREIRO DE 2026», «MARCO/2021», «MESES DE FEVEREIRO A JUNHO/2024».
    25/12/2026: só a data em números era lida, e 2.281 termos ficavam sem período (a Judkal, já punida ao servir, escapava).
    Meses soltos com buraco no meio («JANEIRO, FEVEREIRO E JUNHO») não viram período: diriam serviço em mês que não houve."""
    meses, ano = [], None
    for m in reversed(list(_RX_QUANDO_PARTE.finditer(t))):            # de trás para a frente: o mês sem ano herda o ano seguinte
        dia, mes_n, ano_n, nome, so_ano = m.groups()
        if so_ano:
            ano = int(so_ano)
        elif nome and ano:
            meses.append((ano * 12 + _MESES.index(nome), m.start()))
        elif mes_n and 1 <= int(mes_n) <= 12:
            ano = int(ano_n) + 2000 * (int(ano_n) < 100)
            meses.append((ano * 12 + int(mes_n) - 1, m.start()))
    if not meses:
        return None
    vistos = sorted({x for x, _ in meses})
    ini, fim = vistos[0], vistos[-1]
    if fim - ini + 1 > len(vistos):                                   # há buraco: só vale «de X a Y»
        pos = sorted(p for _, p in meses)
        if len(vistos) > 2 or not re.search(r"\b(?:A|AO|ATE)\b", t[pos[0]:pos[-1]]):
            return None
    return _cabe(ini, fim)


def _possivel(per: tuple[int, int], publicado: str, meses_da_ob) -> tuple[int, int] | None:
    """O período, se não acaba depois do mês da publicação: indenização é de serviço já prestado. Se acaba, é ano digitado errado, e só se
    troca pelo anterior quando a competência da OB confirma (SEI-310003/000023/2025: «dezembro de 2025» publicado em 12/03/2025, OB de 12/2024)."""
    if per[1] <= int(publicado[:4]) * 12 + int(publicado[5:7]) - 1:
        return per
    antes = (per[0] - 12, per[1] - 12)
    return antes if any(m is not None and antes[0] <= m <= antes[1] and m < per[0] for m in meses_da_ob) else None


def periodo_pago(termos: list[tuple[float, tuple[int, int] | None, str]], obs: list[tuple[float, int | None, date | None]]) -> tuple[int, int] | None:
    """O período de serviço do termo que as OBs do processo pagaram; None se não dá para saber qual foi. `termos` = (valor, período, publicação
    AAAA-MM-DD); `obs` = (valor, mês da competência, dia). 02/01/2027: valia o primeiro extrato do banco, e a OB de janeiro e fevereiro saía
    como de maio e junho (SEI-100005/001761/2026). Manda a competência da OB; depois, o valor."""
    meses = [m for _, m, _ in obs]
    ts = [(v, _possivel(p, pub, meses), pub) for v, p, pub in termos if p]
    if len({p for _, p, _ in ts}) < 2 and len(ts) == len(termos):
        return ts[0][1] if ts else None
    pagos: dict[tuple[int, int], float] = defaultdict(float)
    for valor, mes, dia in obs:
        notas = defaultdict(set)
        for v, p, pub in ts:
            if p and not (dia and (dia - date.fromisoformat(pub[:10])).days < DIAS[0]):         # a OB não sai antes do termo
                notas[mes is not None and p[0] <= mes <= p[1], bool(v) and MINIMO <= valor / v <= MAXIMO].add(p)
        melhor = max(notas, default=(False, False))
        if any(melhor) and len(notas[melhor]) == 1:
            pagos[next(iter(notas[melhor]))] += valor
    if not pagos:
        return None
    ps = sorted(pagos)
    seguidos = all(b[0] <= a[1] + 1 for a, b in zip(ps, ps[1:]))
    return (ps[0][0], max(b for _, b in ps)) if seguidos else max(ps, key=lambda p: pagos[p])


def _mes(m: int) -> str:
    return f"{m % 12 + 1:02d}/{m // 12}"


def cadeias(fonte: sqlite3.Connection, pagos: dict[str, dict], minimo: int = MESES_CADEIA) -> list[dict]:
    """A mesma empresa paga por TAC na mesma unidade, MÊS APÓS MÊS (do período do serviço, não da publicação): a exceção que virou
    contrato sem licitação. Um mês sem TAC pago quebra a cadeia, então o tamanho é piso. `pagos` vem de `por_empresa`."""
    from compliance_agent.dominio import processo_id as PID
    achou, sigla_de = {}, {}
    nomes: dict[str, Counter] = defaultdict(Counter)
    for proc, objeto in fonte.execute("SELECT processo, objeto FROM doerj_tac WHERE processo <> '' AND valor > 0"):
        k, t = PID.chave_processo(proc), _maiusculas(objeto)
        per, uni = _periodo(t), _RX_UNIDADE.search(t)
        if k in pagos and per and uni:
            nome, sigla = _unidade(uni.group(1).strip(" ,.-"))
            if sigla:
                sigla_de.setdefault(nome, sigla)
            achou[k] = (per, sigla or nome)
            nomes[sigla or nome][nome] += 1
    grupos: dict[tuple[str, str], dict[str, tuple[int, int]]] = defaultdict(dict)
    for k, (per, nome) in achou.items():
        u = sigla_de.get(nome, nome)
        grupos[pagos[k]["cnpj"][:8], u][k] = per
    out = []
    for (raiz, u), ps in grupos.items():
        meses = sorted({m for a, b in ps.values() for m in range(a, b + 1)})
        trechos: list[list[int]] = []
        for m in meses:
            if trechos and m == trechos[-1][-1] + 1:
                trechos[-1].append(m)
            else:
                trechos.append([m])
        for t in trechos:
            if len(t) >= minimo:
                dentro = sorted(k for k, (a, b) in ps.items() if a >= t[0] and b <= t[-1])
                out.append({"cnpj_raiz": raiz, "nome": pagos[dentro[0]]["nome"], "unidade": max(nomes[u], key=lambda n: (" " in n, nomes[u][n], n)), "meses": len(t), "de": _mes(t[0]),
                            "ate": _mes(t[-1]), "tacs": len(dentro), "pago": round(sum(pagos[k]["pago"] for k in dentro), 2), "processos": dentro})
    return sorted(out, key=lambda x: (-x["pago"], x["cnpj_raiz"], x["unidade"], x["de"]))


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
