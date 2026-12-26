# -*- coding: utf-8 -*-
"""Remuneração acima do TETO CONSTITUCIONAL (CF art. 37, XI) — com o PORQUÊ e classificação HONESTA.

Pedido do dono: quem recebeu acima do teto, **por quê**, e relatórios. O teto = subsídio dos Ministros do STF.
⚠ **Bruto > teto ≠ ilegal.** NÃO entram no teto (CF 37 §11 e jurisprudência STF/CNJ): **verbas indenizatórias**
(diárias, ajuda de custo, férias/licença-prêmio indenizadas, auxílios), **abono de permanência**, e os **rendimentos
recebidos acumuladamente (RRA / retroativos)** — pagamentos de exercícios anteriores num mês só (inflam o bruto mas
não são remuneração mensal). Acúmulo LÍCITO (art. 37 XVI) tem teto por vínculo. Por isso classificamos:

- **RRA/RETROATIVO_PROVAVEL** — bruto >> teto (≥ ~2,5×): provável pagamento acumulado, não supersalário mensal.
- **VERIFICAR** — bruto > teto mas sem detalhe de verbas: indenizatórias/abono podem explicar (não dá p/ concluir).
- **INDICIO_SUPERSALARIO** — com a composição, a **base do teto** (bruto − indenizatórias − abono − RRA) ainda > teto.

Honestidade: é **indício**, não acusação; cita a composição e a competência. `relatorio()` gera o porquê por servidor.
"""
from __future__ import annotations

import re
import statistics
import unicodedata

from compliance_agent.reporting.intel_base import moeda

# Subsídio mensal de Ministro do STF (CF 37 XI) — fonte ÚNICA, por competência: (primeiro mês, valor, ato, link). Cada
# valor foi lido no próprio ato em 24/12/2026. O marco é o do EFEITO FINANCEIRO: a Lei 13.752 é de 27/11/2018, mas a
# Resolução STF 628/2018 só a paga a partir de 1º/01/2019. Antes de 2015 não há valor conferido (INDISPONÍVEL). Lei
# nova → linha nova, nunca editar a antiga.
_PLANALTO = "https://www.planalto.gov.br/ccivil_03/"
_LEI_14520 = _PLANALTO + "_ato2023-2026/2023/lei/L14520.htm"
SUBSIDIO_STF = (
    ("2015-01", 33763.00, "Lei 13.091/2015, art. 1º; Resolução STF 544/2015",
     "https://www.stf.jus.br/ARQUIVO/NORMA/RESOLUCAO544-2015.PDF"),
    ("2019-01", 39293.32, "Lei 13.752/2018, art. 1º; Resolução STF 628/2018, art. 2º",
     "https://www.stf.jus.br/ARQUIVO/NORMA/RESOLUCAO628-2018.PDF"),
    ("2023-04", 41650.92, "Lei 14.520/2023, art. 1º, I", _LEI_14520),
    ("2024-02", 44008.52, "Lei 14.520/2023, art. 1º, II", _LEI_14520),
    ("2025-02", 46366.19, "Lei 14.520/2023, art. 1º, III", _LEI_14520),
)
TETO_CF_37_XI = SUBSIDIO_STF[-1][1]  # o vigente; mês passado → teto_da_competencia

# chaves de verba que NÃO contam para o teto (parciais, casefold)
_INDENIZATORIAS = ("indeniz", "diaria", "ajuda de custo", "auxilio", "ferias", "licenca premio",
                   "abono de permanencia", "abono permanencia", "terco de ferias", "1/3", "rra",
                   "retroativ", "exercicios anteriores", "verba indeniz")


def teto_da_competencia(competencia: str | None) -> float | None:
    """Teto do mês 'AAAA-MM'. None = INDISPONÍVEL: antes do primeiro ato conferido, ou competência sem mês."""
    c = str(competencia or "").strip()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", c):
        return None
    return next((valor for desde, valor, _, _ in reversed(SUBSIDIO_STF) if c >= desde), None)


def meses_vizinhos(competencia: str, n: int = 4) -> list[str]:
    """Os `n` meses antes e os `n` depois de 'AAAA-MM': o atrasado aparece como pico entre meses normais dos dois lados."""
    k = int(competencia[:4]) * 12 + int(competencia[5:7]) - 1
    return [f"{(k + i) // 12}-{(k + i) % 12 + 1:02d}" for i in range(-n, n + 1) if i]


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").strip().casefold()


def _cf(s: str) -> str:
    return (s or "").strip().casefold()


def _base_teto(bruto: float, componentes: dict | None) -> tuple[float, float]:
    """Retorna (base_para_teto, total_excluido). Sem componentes → base=bruto (não dá p/ excluir)."""
    if not componentes:
        return bruto, 0.0
    excl = 0.0
    for nome, val in componentes.items():
        if any(k in _cf(nome) for k in _INDENIZATORIAS):
            excl += float(val or 0)
    return max(0.0, bruto - excl), excl


def classificar(bruto: float, componentes: dict | None = None, teto: float = TETO_CF_37_XI) -> dict:
    """Classifica um registro de remuneração quanto ao teto. Honesto."""
    if bruto is None or bruto <= teto:
        return {"acima": False}
    base, excl = _base_teto(bruto, componentes)
    excesso = round(base - teto, 2)
    if bruto >= 2.5 * teto and not componentes:
        status, motivo = "RRA_RETROATIVO_PROVAVEL", ("bruto muito acima do teto (≥2,5×) — provável pagamento "
            "acumulado/retroativo (RRA) ou rescisório, NÃO remuneração mensal; não caracteriza supersalário")
    elif componentes is None:
        status, motivo = "VERIFICAR", ("acima do teto no BRUTO, mas sem detalhe de verbas — indenizatórias/abono "
            "de permanência podem explicar (não contam para o teto). Puxar a composição do contracheque")
    elif base > teto:
        status, motivo = "INDICIO_SUPERSALARIO", (f"mesmo excluindo verbas indenizatórias/abono (R$ {moeda(excl)}), "
            f"a base do teto (R$ {moeda(base)}) supera o teto em R$ {moeda(excesso)} — indício de supersalário a apurar")
    else:
        status, motivo = "DENTRO_APOS_EXCLUSAO", ("acima no bruto, mas dentro do teto após excluir verbas "
            "indenizatórias/abono — provavelmente regular")
    return {"acima": True, "status": status, "motivo": motivo, "teto": teto,
            "bruto": round(bruto, 2), "base_teto": round(base, 2), "excluido_indenizatorio": round(excl, 2),
            "excesso_sobre_teto": excesso}


# Rótulos que a folha oficial usa sem dizer o que são (abono de permanência, 1/3 do teto dos procuradores, retroativo…): não absolvem
# nem acusam.
# «Gratificações/adicionais Diversos» entrou em 26/12/2026: em 67 contracheques de 09/2026, o que sobra sem ela dá exatamente o teto depois
# do corte da própria folha, ou seja, o órgão a deixa fora do limite sem dizer por quê.
_GENERICAS = ("outras vantagens", "abonos e complementos", "gratificacoes/adicionais diversos")
_FORA_DO_TETO = ("ferias", "13 salario", "auxilio", "ajuda de custo")
_ABATE = "abate teto"                    # a folha lança o corte entre as vantagens: somado como ganho, criava excesso que não existe
_ESTADUAL = 0.9025                       # subteto do art. 37, XI e §12; qual vale para cada carreira depende de norma estadual ainda não lida
_FOLHA_13 = re.compile(r"13[ºo°]?\s*sal", re.I)


def classificar_contracheque(folhas: list[dict], teto: float, vizinhos: list[float] | None = None) -> dict:
    """Um mês inteiro da pessoa, com as verbas da fonte oficial: `folhas` = [{folha, vantagens: {verba: R$}, descontos: {…}}].

    A folha do 13º fica à parte (tem o seu próprio limite e o seu próprio corte). «Desconto Excedente» é o abate do teto feito pela
    folha: o que sobra dá exatamente o teto (46.366,19) ou 90,25% dele (41.845,48), conferido em 26/12/2026.

    `vizinhos`: bruto dos meses vizinhos. Mês que dobra a mediana deles, todos dentro do teto, é atrasado provável."""
    bruto = base = genericas = maior = ferias = auxilios = abate = cortes = 0.0
    for f in folhas:
        verbas = {_sem_acento(k): float(v or 0) for k, v in (f.get("vantagens") or {}).items()}
        bruto += sum(verbas.values())
        if _FOLHA_13.search(f.get("folha") or ""):
            continue
        abate += sum(v for k, v in verbas.items() if _ABATE in k)
        ferias += sum(v for k, v in verbas.items() if "ferias" in k)
        auxilios += sum(v for k, v in verbas.items() if "auxilio" in k or "ajuda de custo" in k)
        conta = {k: v for k, v in verbas.items() if _ABATE not in k and not any(x in k for x in _FORA_DO_TETO)}
        corte = float((f.get("descontos") or {}).get("Desconto Excedente") or 0)
        cortes += corte
        liquida, gen = max(0.0, sum(conta.values()) - corte), sum(v for k, v in conta.items() if k in _GENERICAS)
        base, genericas, maior = base + liquida, genericas + gen, max(maior, liquida - gen)
    base, genericas = round(base, 2), round(genericas, 2)
    maior = round(maior, 2)
    perto = [float(b) for b in vizinhos or [] if b]
    if base <= teto + 0.01:
        status, motivo = "DENTRO_APOS_EXCLUSAO", "cabe no teto sem férias, 13º, auxílios e o que a folha já abateu"
        duvida = [t for t, sim in (
            (f"férias de R$ {moeda(ferias)}, mais que a própria remuneração do mês (R$ {moeda(base)})", ferias > base + 0.01),
            (f"auxílios e ajuda de custo de R$ {moeda(auxilios)}, mais que o próprio teto", auxilios > teto),
            (f"«Abate Teto» de R$ {moeda(abate)} lançado como vantagem", abate > 0),
            (f"base de R$ {moeda(base)} depois do corte da folha, entre 90,25% e 100% do teto: falta a norma estadual da carreira",
             cortes > 0 and teto * _ESTADUAL + 0.01 < base < teto - 0.01),
        ) if sim]
        if duvida:                                    # só o rótulo da verba absolve: não basta para descartar
            status, motivo = "VERIFICAR", "a conferir: cabe no teto, mas há " + "; ".join(duvida)
    elif base - genericas <= teto + 0.01:
        status, motivo = "VERIFICAR", (f"a conferir: o que passa do teto (R$ {moeda(base - teto)}) cabe em verbas que a fonte não "
                                       f"detalha («Outras Vantagens», «Abonos E Complementos», «Diversos»: R$ {moeda(genericas)})")
    elif maior <= teto + 0.01:
        status, motivo = "VERIFICAR", (f"a conferir: só passa do teto (em R$ {moeda(base - teto)}) somando mais de uma folha do mês; se forem "
                                       "cargos que podem acumular, o limite vale para cada um (STF, Temas 377 e 384)")
    else:
        status, motivo = "INDICIO_SUPERSALARIO", (
            f"sem férias, 13º, auxílios, o que a folha já abateu e as verbas não detalhadas, a maior folha do mês (R$ {moeda(maior)}) passa "
            f"o teto em R$ {moeda(maior - teto)}; pode haver parcela que o órgão deixa fora do limite, com ou sem base legal")
    if status in ("VERIFICAR", "INDICIO_SUPERSALARIO") and base > teto + 0.01 and len(perto) >= 2 and max(perto) <= teto \
            and bruto >= 2 * statistics.median(perto):
        status, motivo = "RRA_RETROATIVO_PROVAVEL", (
            f"atrasado provável: o mês soma R$ {moeda(bruto)}, contra mediana de R$ {moeda(statistics.median(perto))} nos {len(perto)} meses "
            "vizinhos, todos dentro do teto; a fonte não separa o atrasado")
    excesso = maior - teto if status == "INDICIO_SUPERSALARIO" else base - teto
    return {"acima": status != "DENTRO_APOS_EXCLUSAO", "status": status, "motivo": motivo, "teto": teto, "bruto": round(bruto, 2),
            "base_teto": base, "nao_detalhado": genericas, "base_sem_nao_detalhado": maior,
            "excesso_sobre_teto": round(max(0.0, excesso), 2)}


def avaliar_com_contracheque(bruto: float, folhas: list[dict] | None, teto: float, vizinhos: list[float] | None = None) -> dict:
    """A decisão do alerta. `folhas` None = a fonte oficial não respondeu: «a conferir», nunca teto estourado."""
    if folhas is not None:
        return classificar_contracheque(folhas, teto, vizinhos)
    cls = classificar(bruto, None, teto)
    cls["motivo"] = "a conferir, contracheque não consultado — " + cls["motivo"]
    return cls


def texto_alerta(nome: str, liquido: float, bruto: float | None, competencia: str, cls: dict) -> tuple[str, str]:
    """(título, descrição) do alerta do teto."""
    titulo = (f"Remuneração acima do teto — {nome}" if cls["status"] == "INDICIO_SUPERSALARIO"
              else f"Remuneração a conferir com o teto — {nome}")
    return titulo, (f"'{nome}' recebeu R$ {moeda(liquido)} líquidos (R$ {moeda(bruto)} brutos) em {competencia}; teto de referência "
                    f"R$ {moeda(cls['teto'])}. {cls['status']}: {cls['motivo']} "
                    "(verba indenizatória não entra no teto — CF art. 37 §11). Indício a conferir, não acusação.")


def analisar(registros: list[dict], teto: float | None = None) -> dict:
    """registros: [{nome, orgao, cargo, vinculo, remuneracao_bruta, competencia, componentes?}]. Agrega + classifica.
    Sem `teto`, vale o da competência de cada registro; competência sem teto conferido é contada, não classificada."""
    achados = []
    sem_teto = 0
    for r in registros or []:
        t = teto if teto is not None else teto_da_competencia(r.get("competencia"))
        if t is None:
            sem_teto += 1
            continue
        cls = classificar(r.get("remuneracao_bruta"), r.get("componentes"), t)
        if not cls.get("acima"):
            continue
        achados.append({**{k: r.get(k) for k in ("nome", "orgao", "cargo", "vinculo", "competencia")}, **cls})
    cont = {}
    for a in achados:
        cont[a["status"]] = cont.get(a["status"], 0) + 1
    achados.sort(key=lambda a: -a["excesso_sobre_teto"])
    return {"ok": True, "n_acima_bruto": len(achados), "por_status": cont,
            "n_indicio": cont.get("INDICIO_SUPERSALARIO", 0), "achados": achados,
            "n_teto_indisponivel": sem_teto, "leitura": _leitura(len(achados), cont, teto, sem_teto)}


def relatorio(reg: dict, teto: float | None = None) -> str:
    """Relatório (o PORQUÊ) de um servidor acima do teto (sem `teto`, o da competência do registro)."""
    teto = teto if teto is not None else teto_da_competencia(reg.get("competencia"))
    if teto is None:
        return f"{reg.get('nome')}: teto INDISPONÍVEL para a competência {reg.get('competencia')} — não classificado."
    cls = classificar(reg.get("remuneracao_bruta"), reg.get("componentes"), teto)
    if not cls.get("acima"):
        return f"{reg.get('nome')}: dentro do teto (R$ {moeda(reg.get('remuneracao_bruta', 0))} ≤ R$ {moeda(teto)})."
    L = [f"# Acima do teto — {reg.get('nome')}",
         f"- Órgão/cargo: {reg.get('orgao')} / {reg.get('cargo')} ({reg.get('vinculo')}) · competência {reg.get('competencia')}",
         f"- Bruto: **R$ {moeda(cls['bruto'])}** · teto (CF 37 XI): R$ {moeda(teto)} · excesso sobre o teto: R$ {moeda(cls['excesso_sobre_teto'])}",
         f"- **Classificação:** {cls['status']} — {cls['motivo']}"]
    comp = reg.get("componentes")
    if comp:
        L.append("- Composição (por quê):")
        for nome, val in sorted(comp.items(), key=lambda x: -float(x[1] or 0))[:12]:
            conta = "↘ não conta p/ teto" if any(k in _cf(nome) for k in _INDENIZATORIAS) else "conta"
            L.append(f"    - {nome}: R$ {moeda(float(val or 0))} ({conta})")
    L.append("> Indício, não prova. Bruto > teto pode ser legal (indenizatórias/abono/RRA/acúmulo). CF 37 XI/§11.")
    return "\n".join(L)


def _leitura(n: int, cont: dict, teto: float | None, sem_teto: int = 0) -> str:
    ref = f"R$ {moeda(teto)}" if teto is not None else "subsídio do STF na competência"
    nota = f" Teto INDISPONÍVEL para a competência de {sem_teto} registro(s): não classificados." if sem_teto else ""
    if not n:
        return f"Nenhum registro acima do teto ({ref}) na amostra (ou base sem remuneração).{nota}"
    ind = cont.get("INDICIO_SUPERSALARIO", 0)
    rra = cont.get("RRA_RETROATIVO_PROVAVEL", 0)
    ver = cont.get("VERIFICAR", 0)
    return (f"**{n}** registro(s) com bruto acima do teto ({ref}). **Bruto > teto NÃO é ilegal por si** "
            f"(CF 37 §11): destes, **{rra}** são provável **RRA/retroativo** (não mensal), **{ver}** precisam da "
            f"**composição** (indenizatórias/abono podem explicar) e **{ind}** têm **indício de supersalário** "
            "(acima do teto mesmo excluindo indenizatórias). Puxar o contracheque detalhado para o 'porquê'." + nota)
