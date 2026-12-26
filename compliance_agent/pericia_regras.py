# -*- coding: utf-8 -*-
"""pericia_regras — CAMADA DETERMINÍSTICA do funil da perícia (E11): o que é CÁLCULO sai do código, não da IA.

Origem (29/11/2026, dono: "pode aprovar tudo"): das 160 divergências cascata × Opus da perícia integral
(`data/conferencia_opus.db`, `fila`, tarefa `pericia_integral`, conferido, concorda = 0 — ver
`~/vault/refatoracao/funil-pericia-divergencias.md`), os pontos que mais divergiam eram ou CÁLCULO (datas, tetos,
somas, presença de peça) ou a regra R1 (ausência ≠ irregularidade). Esta camada responde os calculáveis por código,
com teste de controle POSITIVO e NEGATIVO (`tests/test_pericia_regras.py`), e o funil (`aplicacao/estagios/
pericia_funil.py`) só manda ao juízo o que ela sinalizou e depende de EFEITO (R4), valor alto ou sorteio 1/8.

O QUE NÃO SE REESCREVE (regra "detector novo → conferir se já existe"): o regime é `dominio.regime.regime_contrato`;
o teto de dispensa é `limites_dispensa.teto_dispensa` / `situacao_no_teto`; a OB paga é a régua única `_ob_paga`
(via `ob_processo.obs_por_processo`); sanção é `lex_conflito.sancoes_siga` / `lista_suja`. Aqui só se liga o FATO
verificado do E8 (citação literal conferida por código) à regra que já existe.

SAÍDA: `ResultadoRegra` por regra. `sinal`: True = bandeira · False = sem sinal · None = não avaliável
(INDISPONÍVEL ≠ "sem sinal"). `estado` = VERIFICADO só quando TODOS os insumos vêm de fato verificado/SIAFE/tabela
legal e a conta fecha por código; senão PENDENTE ou INDISPONIVEL. Bandeira NUNCA é irregularidade nem grau: é
premissa para quem julga. Ausência de peça é LACUNA (R1) — nenhuma regra daqui dá sinal por ausência.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date

VERIFICADO, PENDENTE, INDISPONIVEL = "VERIFICADO", "PENDENTE", "INDISPONIVEL"
VERSAO = "pr-7"   # pr-7 (25/12): valor sem ponto de milhar ou em grafia inglesa é lido inteiro; R_EMPENHO_PREVIO usa a cadeia OB→NL→NE quando os fatos não trazem as datas; pr-6 (5/12): R_OB_CONTRATO usa o valor registrado no SIGA quando os fatos não trazem o do contrato; pr-2 (29/11): datas aa + R_EMPENHO_PREVIO (O2); pr-3: R_SITUACAO_NA_DATA (F4); pr-4: R_IDADE_FORNECEDOR (F2); pr-5: R_PORTE_FATURAMENTO (F3)

# ── fontes normativas (texto literal; cópias com md5 em ~/vault/fontes/juridicas/, como em dominio/regime.py) ──
FONTE_L4320_62 = ("Lei 4.320/1964, art. 62: \"O pagamento da despesa só será efetuado quando ordenado após sua "
                  "regular liquidação.\"")
FONTE_L14_125 = ("Lei 14.133/2021, art. 125: \"... o contratado será obrigado a aceitar, nas mesmas condições "
                 "contratuais, acréscimos ou supressões de até 25% (vinte e cinco por cento) do valor inicial "
                 "atualizado do contrato ... e, no caso de reforma de edifício ou de equipamento, o limite para os "
                 "acréscimos será de 50% (cinquenta por cento).\"; Lei 8.666/1993, art. 65, §1º (mesmos limites)")
FONTE_DISPENSA = ("Lei 14.133/2021, art. 75, I e II (valores atualizados por decreto — `limites_dispensa`); "
                  "Lei 8.666/1993, art. 24, I e II")
FONTE_REGIME = "Lei 14.133/2021, arts. 190, 191 e 193, II (red. LC 198/2023) — `dominio.regime`"
FONTE_SANCAO = "Lei 14.133/2021, art. 156 e art. 14, III; CEIS/CNEP e sanções do Estado (SIGA)"

_MESES = {m: i + 1 for i, m in enumerate(("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
                                          "agosto", "setembro", "outubro", "novembro", "dezembro"))}
_RX_DMY = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_RX_DMY2 = re.compile(r"(?<![\d/.-])(\d{1,2})[/.-](\d{1,2})[/.-](\d{2})(?![\d/.-])")
_RX_EXT = re.compile(r"\b(\d{1,2})º?\s+de\s+([a-zç]+)\s+de\s+(\d{4})\b", re.I)
# '1.234,56' e '1234,56'; '1,234.56' (planilha em inglês); o lookbehind impede ler só o fim de um número maior
_RX_VALOR = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+,\d{2,}|\d+,(?:\d{4}|\d{2}))(?!\d|[.,]\d)")
_RX_VALOR_US = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+\.\d{2})(?!\d|[.,]\d)")
_RX_VALOR_PONTO = re.compile(r"(?:R\$)?\s*(\d+\.\d{2})")          # só a célula inteira: 'R$ 7.90'; no meio do texto pode ser data ou item


def data_de(v) -> date | None:
    """'19/12/2025' | '07 de novembro de 2024' → date; o resto → None (nunca chuta)."""
    s = str(v or "")
    m = _RX_DMY.search(s)
    try:
        if m:
            return date(int(m[3]), int(m[2]), int(m[1]))
        # ano com 2 dígitos (NE do SIAFE: «09/10/26»; 11% das datas do E8): até o ano corrente + 1 → 20aa, senão 19aa
        m = _RX_DMY2.search(s)
        if m:
            aa, lim = int(m[3]), date.today().year % 100 + 1
            return date((2000 if aa <= lim else 1900) + aa, int(m[2]), int(m[1]))
        m = _RX_EXT.search(s)
        if m:
            mes = _MESES.get(m[2].lower().replace("ç", "c"))
            return date(int(m[3]), mes, int(m[1])) if mes else None
    except ValueError:
        return None
    return None


def valor_de(v) -> float | None:
    """'R$ 1.127.083,91' | '1127083,91' | '1,127,083.91' → float; sem valor → None (ausência ≠ 0). Até 25/12/2026 só lia a
    1ª grafia e pegava o PEDAÇO que cabia nas outras: '15000,00' virava 0,00 e '341,785.47' virava 341,78."""
    s = str(v or "").strip()
    if m := _RX_VALOR.search(s):
        return float(m[1].replace(".", "").replace(",", "."))
    m = _RX_VALOR_US.search(s) or _RX_VALOR_PONTO.fullmatch(s)
    return float(m[1].replace(",", "")) if m else None


@dataclass(frozen=True)
class ResultadoRegra:
    regra: str
    pontos: tuple[str, ...]          # pontos do E11 (periciar.EIXOS) que a regra informa
    estado: str                      # VERIFICADO | PENDENTE | INDISPONIVEL
    sinal: bool | None               # True bandeira · False sem sinal · None não avaliável
    precisa_efeito: bool             # R4: virar grau 2 depende de EFEITO, que é juízo — vai ao juiz
    resumo: str
    fonte: str
    evidencias: tuple[dict, ...] = field(default_factory=tuple)   # {doc_id, citacao} dos fatos usados

    def como_dict(self) -> dict:
        return asdict(self)


def brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _ev(f: dict) -> dict:
    return {"doc_id": f.get("doc_id"), "citacao": str(f.get("citacao") or "")[:300]}


def _de(fatos, tipo: str | None, rx: re.Pattern, campo: str = "descricao") -> list[dict]:
    return [f for f in fatos if (tipo is None or f.get("tipo") == tipo) and rx.search(str(f.get(campo) or ""))]


# ══ R_REGIME — regime legal pela citação e pela data (premissa de todas as outras) ══════════════════════════════
_RX_ASSIN = re.compile(r"assinatura d[oe] (contrato|instrumento)|contrato.{0,30}(assinad|celebrad|firmad)", re.I)
_RX_EDITAL = re.compile(r"(publica[çc][ãa]o|data) d[oe] (edital|aviso)|ratifica[çc][ãa]o da (dispensa|inexig)", re.I)
_RX_LEI = re.compile(r"14[.\s]?133|(?<![\d.])8[.\s]?666(?!\d)|13[.\s]?303|10[.\s]?520|14[.\s]?065|13[.\s]?979")


def regime(fatos: list[dict]) -> tuple[ResultadoRegra, str | None]:
    """(resultado, regime p/ `teto_dispensa`). Fundamento = citações verificadas que citam lei de licitação."""
    from compliance_agent.dominio import regime as R
    cits = [f for f in fatos if _RX_LEI.search(str(f.get("citacao") or ""))]
    assin = sorted(d for d in (data_de(f.get("valor")) for f in _de(fatos, "data", _RX_ASSIN)) if d)
    edit = sorted(d for d in (data_de(f.get("valor")) for f in _de(fatos, "data", _RX_EDITAL)) if d)
    dec = R.regime_contrato(lei_declarada_texto=" | ".join(str(f["citacao"]) for f in cits) or None,
                            data_edital=edit[0] if edit else None, data_assinatura=assin[0] if assin else None)
    ev = tuple(_ev(f) for f in cits[:5])
    if dec.regime == R.Regime.INDETERMINADO:
        # citar as duas leis é comum e regular ("a 14.133, que revogou a 8.666"): não é bandeira, é premissa a ler
        # no instrumento (medido 29/11 em 403 processos: 36 "conflitos", nenhum com efeito por si só)
        return (ResultadoRegra("R_REGIME", ("J1",), INDISPONIVEL, None, False,
                               f"regime INDETERMINADO: {dec.fonte_da_decisao}", FONTE_REGIME, ev), None)
    lei = {"L8666": "8666", "L14133": "14133", "L13303": "13303", "L14065_PANDEMIA": "14065",
           "L13979_COVID": "13979"}.get(dec.regime.value)
    return (ResultadoRegra("R_REGIME", ("J1",), VERIFICADO if cits else PENDENTE, False, False,
                           f"regime {dec.regime.value}: {dec.fonte_da_decisao}"
                           + (f" (ressalvas: {'; '.join(dec.ressalvas)})" if dec.ressalvas else ""),
                           FONTE_REGIME, ev), lei)


# ══ R_DISPENSA_TETO — dispensa POR VALOR acima do teto legal da data ════════════════════════════════════════════
_RX_DISP_VALOR = re.compile(r"(art(?:igo)?\.?\s*)(75|24)\s*,?\s*(?:inciso\s+)?(I{1,2})(?![IVX])", re.I)
_RX_VALOR_CONTRATO = re.compile(r"valor\s+(global|total|anual|estimado|inicial|original)?\s*(previsto\s+)?"
                                r"(do|deste|desse|da)\s+(contrat|dispensa|aquisi)|valor\s+contratad|valor\s+global",
                                re.I)
_RX_OBRA = re.compile(r"\bobras?\b|engenharia", re.I)


def dispensa_teto(fatos: list[dict], lei: str | None) -> ResultadoRegra:
    disp = [f for f in fatos if _RX_DISP_VALOR.search(str(f.get("citacao") or ""))]
    disp = [f for f in disp if (m := _RX_DISP_VALOR.search(str(f["citacao"]))) and
            ((m[2] == "75" and lei == "14133") or (m[2] == "24" and lei in ("8666", "14065")))]
    if not disp:
        return ResultadoRegra("R_DISPENSA_TETO", ("J1",), INDISPONIVEL, None, False,
                              "sem dispensa por valor citada nos fatos verificados (ou regime não decidido)",
                              FONTE_DISPENSA)
    from compliance_agent.limites_dispensa import situacao_no_teto, teto_dispensa
    # o valor tem de vir do MESMO documento que cita a dispensa por valor: medido 29/11, o maior valor do processo
    # (outra contratação, o orçamento da UG) punha R$ 209 mi "acima do teto" de uma dispensa de compras
    docs_disp = {f.get("doc_id") for f in disp}
    valores = [(valor_de(f.get("valor")), f) for f in _de(fatos, "valor", _RX_VALOR_CONTRATO)
               if f.get("doc_id") in docs_disp]
    valores = [(v, f) for v, f in valores if v]
    datas = sorted(d for d in (data_de(f.get("valor")) for f in fatos if f.get("tipo") == "data") if d)
    if not valores or not datas:
        return ResultadoRegra("R_DISPENSA_TETO", ("J1",), INDISPONIVEL, None, False,
                              "dispensa por valor citada, mas sem valor da contratação ou sem data verificada",
                              FONTE_DISPENSA, tuple(_ev(f) for f in disp[:2]))
    v, fv = max(valores, key=lambda x: x[0])
    tipo = "obras" if any(_RX_OBRA.search(str(f.get("citacao") or "")) for f in disp) else "compras"
    teto = teto_dispensa(lei=lei, tipo=tipo, data_fato=datas[0])
    sit = situacao_no_teto(v, teto)
    ev = tuple(_ev(f) for f in (disp[0], fv))
    if sit == "INDETERMINADO":
        return ResultadoRegra("R_DISPENSA_TETO", ("J1", "C6"), INDISPONIVEL, None, False,
                              f"teto indeterminado: {teto.motivo}", FONTE_DISPENSA, ev)
    acima = sit == "ACIMA"
    return ResultadoRegra("R_DISPENSA_TETO", ("J1", "C6"), VERIFICADO, acima, acima,
                          f"valor {brl(v)} {'ACIMA' if acima else 'dentro'} do teto de dispensa ({teto.ato}: "
                          f"{brl(teto.valor)}, {tipo}, {datas[0].isoformat()})" if teto.valor is not None else
                          f"valor {brl(v)} {sit} da faixa de tetos possíveis", FONTE_DISPENSA, ev)


# ══ R_OB_CONTRATO — OB paga (SIAFE, `_ob_paga`) × valor do contrato + teto de acréscimo ═════════════════════════
_RX_REFORMA = re.compile(r"reforma\s+(de\s+)?(edif|pr[ée]dio|im[óo]vel|equipamento)", re.I)
TOLERANCIA = 0.01          # 1%: arredondamento de retenção/GD; acima disso a diferença é fato, não ruído


def ob_acima_do_contrato(fatos: list[dict], ob_paga: float | None,
                         contratos_siga: list[dict] | None = None) -> ResultadoRegra:
    if ob_paga is None:
        return ResultadoRegra("R_OB_CONTRATO", ("O6", "P3"), INDISPONIVEL, None, False,
                              "OB paga INDISPONÍVEL (SIAFE não consultado) — não é R$ 0,00", "régua `_ob_paga`")
    valores = [(valor_de(f.get("valor")), f) for f in _de(fatos, "valor", _RX_VALOR_CONTRATO)]
    valores = [(v, f) for v, f in valores if v]
    if not valores:
        return _ob_contrato_siga(ob_paga, contratos_siga)
    v, fv = max(valores, key=lambda x: x[0])     # o MAIOR valor citado (já inclui aditivos citados): conservador
    fator = 1.5 if any(_RX_REFORMA.search(str(f.get("citacao") or "")) for f in fatos) else 1.25
    limite = v * fator
    acima = ob_paga > limite * (1 + TOLERANCIA)
    return ResultadoRegra("R_OB_CONTRATO", ("O6", "P3", "X3"), VERIFICADO, acima, acima,
                          f"OB paga {brl(ob_paga)} × maior valor de contrato citado {brl(v)} × {fator:.2f} "
                          f"(teto de acréscimo) = {brl(limite)}: {'ACIMA' if acima else 'dentro'}"
                          + (" — pode ser contrato contínuo prorrogado (o valor renova a cada prorrogação): juízo"
                             if acima else ""), FONTE_L14_125 + " · régua `_ob_paga`", (_ev(fv),))


def _ob_contrato_siga(ob_paga: float, contratos: list[dict] | None) -> ResultadoRegra:
    """5/12/2026: sem valor de contrato nos fatos, o valor REGISTRADO no SIGA para o processo (soma dos contratos do
    mesmo nº — a OB do processo paga todos). PENDENTE, nunca VERIFICADO: o registro pode não trazer aditivo nem
    prorrogação (o TCE-RJ não publica termos aditivos) — a bandeira manda o juiz procurá-los nos autos."""
    vals = [float(c["valor"]) for c in contratos or [] if isinstance(c.get("valor"), (int, float)) and c["valor"] > 0]
    if not vals:
        return ResultadoRegra("R_OB_CONTRATO", ("O6", "P3"), INDISPONIVEL, None, False,
                              "valor do contrato não está nos fatos verificados nem no SIGA", "régua `_ob_paga`")
    v = sum(vals)
    limite = v * 1.25
    acima = ob_paga > limite * (1 + TOLERANCIA)
    return ResultadoRegra("R_OB_CONTRATO", ("O6", "P3", "X3"), PENDENTE, acima, acima,
                          f"OB paga {brl(ob_paga)} × valor REGISTRADO no SIGA {brl(v)} ({len(vals)} contrato(s)) × 1,25 "
                          f"= {brl(limite)}: {'ACIMA' if acima else 'dentro'} — registro pode omitir aditivo/prorrogação"
                          + ("; procure-os nos autos (contínuo prorrogado renova o valor): juízo" if acima else ""),
                          FONTE_L14_125 + " · contratos_siga · régua `_ob_paga`")


# ══ R_SEQ_PAGAMENTO — OB (SIAFE) antes de TODO atesto / de TODA NF dos autos ════════════════════════════════════
_RX_ATESTO = re.compile(r"(?<!solicit)(?<!solicitando )\batest(ad|o|a[çc][ãa]o)|recebimento\s+(definitivo|provis)", re.I)
_RX_SOLICITA = re.compile(r"solicit|pedid|aguard", re.I)
_RX_NF = re.compile(r"emiss[ãa]o.{0,25}(nota\s+fiscal|\bnf|danfe|fatura)|(nota\s+fiscal|\bnf\b|danfe).{0,25}emitid",
                    re.I)


def seq_pagamento(fatos: list[dict], datas_ob: list[str] | None) -> ResultadoRegra:
    """Conservadora de propósito: processo de pagamento tem vários ciclos; só há sinal quando a ÚLTIMA OB paga é
    anterior ao PRIMEIRO atesto (ou à primeira NF) — aí nenhum ciclo dos autos tem atesto antes do pagamento."""
    obs = sorted(d for d in (data_de(x) for x in (datas_ob or [])) if d)
    if not obs:
        return ResultadoRegra("R_SEQ_PAGAMENTO", ("X6", "O3", "O5"), INDISPONIVEL, None, False,
                              "sem data de OB paga no SIAFE para o processo", FONTE_L4320_62)
    at = [f for f in _de(fatos, "data", _RX_ATESTO) if not _RX_SOLICITA.search(str(f.get("descricao") or ""))]
    nf = _de(fatos, "data", _RX_NF)
    d_at = sorted([(d, f) for d, f in ((data_de(f.get("valor")), f) for f in at) if d], key=lambda x: x[0])
    d_nf = sorted([(d, f) for d, f in ((data_de(f.get("valor")), f) for f in nf) if d], key=lambda x: x[0])
    if not d_at and not d_nf:
        return ResultadoRegra("R_SEQ_PAGAMENTO", ("X6", "O3", "O5"), INDISPONIVEL, None, False,
                              "sem data de atesto nem de NF nos fatos verificados (lacuna, não irregularidade — R1)",
                              FONTE_L4320_62)
    antes_at = bool(d_at) and obs[-1] < d_at[0][0]
    antes_nf = bool(d_nf) and obs[-1] < d_nf[0][0]
    sinal = antes_at or antes_nf
    ev = tuple(_ev(f) for _, f in (d_at[:1] + d_nf[:1]))
    partes = []
    if d_at:
        partes.append(f"1º atesto {d_at[0][0].isoformat()}")
    if d_nf:
        partes.append(f"1ª NF {d_nf[0][0].isoformat()}")
    return ResultadoRegra("R_SEQ_PAGAMENTO", ("X6", "O3", "O5"), VERIFICADO, sinal, sinal,
                          f"OB paga de {obs[0].isoformat()} a {obs[-1].isoformat()} × {', '.join(partes)}: "
                          + ("TODA OB anterior ao 1º " + ("atesto" if antes_at else "NF") + " dos autos — "
                             "pode ser ciclo cujo atesto não foi capturado: juízo" if sinal else
                             "há atesto/NF dos autos até a última OB"), FONTE_L4320_62, ev)


# ══ R_DOCS — peças obrigatórias PRESENTES (ausência é lacuna, nunca sinal — R1) ═════════════════════════════════
PECAS = (
    ("parecer_juridico", ("J4",), re.compile(r"parecer.{0,40}jur[ií]dic|assessoria jur[ií]dica|procuradoria", re.I)),
    ("designacao_fiscal", ("X1",), re.compile(r"(design|portaria).{0,60}fiscal|fiscal.{0,40}design", re.I)),
    ("atesto", ("X4", "X6"), _RX_ATESTO),
    ("nota_fiscal", ("X3",), re.compile(r"nota\s+fiscal|\bnf-?e?\b|danfe|fatura", re.I)),
    ("pesquisa_precos", ("P1",), re.compile(r"pesquisa\s+de\s+pre[çc]|cota[çc][ãa]o|mapa\s+comparativo", re.I)),
    ("termo_referencia", ("C1",), re.compile(r"termo\s+de\s+refer[êe]ncia|projeto\s+b[áa]sico", re.I)),
    ("etp", ("C1",), re.compile(r"estudo\s+t[ée]cnico\s+preliminar|\bETP\b", re.I)),
    ("dotacao", ("O1",), re.compile(r"dota[çc][ãa]o|disponibilidade\s+or[çc]ament", re.I)),
)


def documentos(fatos: list[dict]) -> ResultadoRegra:
    presentes, ev = [], []
    for nome, _pts, rx in PECAS:
        achado = next((f for f in fatos if rx.search(str(f.get("descricao") or "")) or
                       rx.search(str(f.get("citacao") or ""))), None)
        if achado:
            presentes.append(nome)
            ev.append(_ev(achado))
    ausentes = [n for n, _, _ in PECAS if n not in presentes]
    return ResultadoRegra("R_DOCS", tuple(p for _, pts, _ in PECAS for p in pts), VERIFICADO, None, False,
                          f"peças citadas nos fatos: {', '.join(presentes) or 'nenhuma'}; não localizadas nos autos "
                          f"lidos (LACUNA, R1 — nunca irregularidade): {', '.join(ausentes) or 'nenhuma'}",
                          "R1 do E11 (ausência = lacuna)", tuple(ev))


# ══ R_SANCAO — sanção/lista suja do CNPJ do contratado (bases da casa) ══════════════════════════════════════════
def sancao(cnpj: str | None, *, sancoes=None, suja=None) -> ResultadoRegra:
    dig = re.sub(r"\D", "", cnpj or "")
    if len(dig) != 14:
        return ResultadoRegra("R_SANCAO", ("S2",), INDISPONIVEL, None, False, "CNPJ do contratado não resolvido",
                              FONTE_SANCAO)
    try:
        if sancoes is None or suja is None:
            from compliance_agent import lex_conflito as L
            sancoes = L.sancoes_siga if sancoes is None else sancoes
            suja = L.lista_suja if suja is None else suja
        s, ls = sancoes(dig) or [], suja(dig)
    except (ImportError, AttributeError, KeyError, TypeError, ValueError, OSError, sqlite3.Error) as e:
        # base ausente/ilegível no nó = INDISPONÍVEL, nunca "nada consta"
        return ResultadoRegra("R_SANCAO", ("S2",), INDISPONIVEL, None, False,
                              f"bases de sanção indisponíveis: {type(e).__name__}", FONTE_SANCAO)
    vig = [x for x in s if str(x.get("status") or "").lower().startswith("vigente")]
    sinal = bool(vig or ls)
    return ResultadoRegra("R_SANCAO", ("S2",), VERIFICADO, sinal, sinal,
                          (f"{len(vig)} sanção(ões) vigente(s) no SIGA" if vig else "nenhuma sanção vigente no SIGA")
                          + ("; consta na lista suja do MTE" if ls else "")
                          + (" — a vigência NA DATA do contrato/pagamento é juízo" if sinal else ""), FONTE_SANCAO)


# ══ R_DEA_INDENIZACAO — pagamento sem cobertura contratual (DEA, reconhecimento de dívida, indenização, TAC) ═══════
FONTE_DEA = ("Lei 4.320/1964, art. 37 (despesas de exercícios encerrados); Decreto RJ 41.880/2009, art. 15, §2º "
             "(identificação dos servidores responsáveis pelos atos ou omissões motivadores da dívida); Lei 14.133/2021, "
             "art. 149 (indenização e apuração de responsabilidade)")
_RX_DEA = re.compile(r"despesas?\s+de\s+exerc[ií]cios?\s+anterior|\bDEA\b|reconhecimento\s+de\s+d[ií]vida|"
                     r"\bindeniza[çc][ãa]o\b|termo\s+de\s+ajuste\s+de\s+contas|\bTAC\b", re.I)


def dea_indenizacao(fatos: list[dict]) -> ResultadoRegra:
    """Medido 29/11: grau 2 do Opus (070002/002062/2024, DEA "fabricada pela anulação do saldo") passava pela triagem
    sem bandeira. O fato (há DEA/indenização) é verificável por código; se houve motivo e apuração é juízo (O4)."""
    hits = [f for f in fatos if _RX_DEA.search(str(f.get("citacao") or "")) or
            _RX_DEA.search(str(f.get("descricao") or ""))]
    sinal = bool(hits)
    return ResultadoRegra("R_DEA_INDENIZACAO", ("O4", "O7"), VERIFICADO, sinal, sinal,
                          (f"{len(hits)} fato(s) verificado(s) de DEA/reconhecimento de dívida/indenização/TAC — a "
                           "motivação e a apuração de responsabilidade são juízo") if sinal else
                          "nenhum fato de DEA/reconhecimento de dívida/indenização/TAC nos fatos verificados",
                          FONTE_DEA, tuple(_ev(f) for f in hits[:3]))


# ══ R_OB_LIQUIDA — OB (SIAFE) = bruto da NF − retenções (auditoria P7, 29/11/2026) ════════════════════════════════
# Nas 409 perícias de execução conferidas, o rascunho grátis dava nota +1,9 acima do Opus; boa parte das «discrepâncias
# NF × OB» que ele apontava eram retenção (IRRF, ISS, INSS, PIS/COFINS/CSLL): a OB é o LÍQUIDO. Retenções federais +
# INSS + ISS somam, no máximo usual, ~22% do bruto — acima de `RETENCAO_MAX` a diferença não se explica assim.
FONTE_RETENCAO = ("Lei 4.320/1964, arts. 62–64 (pagamento após liquidação); IN RFB 1.234/2012 (retenções federais na "
                  "fonte); Lei 8.212/1991, art. 31 (INSS 11% na cessão de mão de obra); LC 116/2003, art. 6º (ISS)")
RETENCAO_MAX = 0.25
_RX_RETENCAO = re.compile(r"\b(guia|darf|dam|gps|reten[çc][ãa]o|retid[oa]|irrf|inss|iss\b|issqn|pis|cofins|csll)", re.I)
_TOL_CENTAVOS = 0.05


def ob_liquida(fatos: list[dict], obs_valores: list[float] | None) -> ResultadoRegra:
    nome, pontos = "R_OB_LIQUIDA", ("O6", "P3")
    if not obs_valores:
        return ResultadoRegra(nome, pontos, INDISPONIVEL, None, False,
                              "OB do processo INDISPONÍVEL (SIAFE não consultado ou sem OB casada) — não é R$ 0,00",
                              "régua `_ob_paga`")
    nfs = [(valor_de(f.get("valor")), f) for f in fatos if str(f.get("tipo")) == "nf"]
    nfs = [(v, f) for v, f in nfs if v]
    if not nfs:
        return ResultadoRegra(nome, pontos, INDISPONIVEL, None, False,
                              "nenhuma NF com valor nos fatos verificados", FONTE_RETENCAO)
    ret = [(valor_de(f.get("valor")), f) for f in fatos
           if _RX_RETENCAO.search(f"{f.get('descricao') or ''} {f.get('citacao') or ''}") and str(f.get("tipo")) != "nf"]
    ret = [(v, f) for v, f in ret if v]
    maior_nf = max(v for v, _ in nfs)
    linhas, pendente, ev = [], False, []
    for ob in obs_valores:
        if ob > maior_nf * (1 + 0.005):
            return ResultadoRegra(nome, pontos, VERIFICADO, True, True,
                                  f"OB {brl(ob)} MAIOR que o bruto de toda NF citada (maior {brl(maior_nf)}): "
                                  "retenção não explica — pode ser NF não capturada ou pagamento acumulado (juízo)",
                                  FONTE_RETENCAO, tuple(_ev(f) for _, f in nfs[:3]))
        casou = None
        for v, f in nfs:
            dif = v - ob
            if -_TOL_CENTAVOS <= dif <= v * RETENCAO_MAX:
                guias = [g for g, _ in ret if abs(g - dif) <= _TOL_CENTAVOS]
                soma_todas = sum(g for g, _ in ret)
                fecha = bool(guias) or (ret and abs(soma_todas - dif) <= _TOL_CENTAVOS) or abs(dif) <= _TOL_CENTAVOS
                casou = (v, f, dif, fecha)
                if fecha:
                    break
        if casou is None:
            linhas.append(f"OB {brl(ob)} sem NF cujo bruto menos até {RETENCAO_MAX:.0%} de retenção a explique")
            pendente = True
            continue
        v, f, dif, fecha = casou
        ev.append(_ev(f))
        linhas.append(f"NF {brl(v)} − OB {brl(ob)} = {brl(dif)} ({dif / v:.1%})"
                      + (" = retenções citadas nos autos" if fecha else " — compatível com retenção; guia não está nos fatos"))
        pendente = pendente or not fecha
    estado = PENDENTE if pendente else VERIFICADO
    return ResultadoRegra(nome, pontos, estado, False, False,
                          "; ".join(linhas) + ". Diferença NF × OB explicada por retenção NÃO é discrepância.",
                          FONTE_RETENCAO, tuple(ev[:3]))


# ══ R_EMPENHO_PREVIO — execução iniciada antes do 1º empenho (ponto O2; funil §7.2, 29/11/2026) ══════════════════
# Medido no E8 (29/11): 151 processos com data de NE, 57 com data de início de execução, 26 com as duas. Conservadora:
# processo plurianual tem uma NE por exercício e a do 1º ano pode não ter sido capturada — por isso o sinal exige
# o 1º empenho DATADO no MESMO exercício do início e nenhuma NE desse exercício sem data (que poderia ser a anterior).
# Reforço/complemento/anulação não é o empenho que autoriza a despesa: fica fora.
FONTE_L4320_60 = 'Lei 4.320/1964, art. 60: "É vedada a realização de despesa sem prévio empenho."'
_RX_NE = re.compile(r"(nota\s+de\s+)?empenh|\bNE\b", re.I)
_RX_NE_NAO_ORIGINAL = re.compile(r"refor[çc]|complement|anula|cancel|compet[êe]ncia", re.I)
_RX_INICIO = re.compile(r"in[ií]cio\s+d[aoe]s?\s+(execu|servi|presta|obra|fornec|ativid)|ordem\s+de\s+(in[ií]cio|servi|fornec)",
                        re.I)
_RX_NUM_NE = re.compile(r"\b20\d{2}NE\d{3,6}\b", re.I)


# natureza em que empenhar depois da competência costuma ser regular: folha, repasse, tributo e despesa de exercício anterior
_NAT_EMPENHO_DEPOIS = re.compile(r"^(319|33[59]04[17]|334041|444041|\d{4}92)")


def empenho_previo_siafe(cadeia: list[dict] | None) -> ResultadoRegra | None:
    """Reserva de `empenho_previo` pela cadeia OB→NL→NE do SIAFE: empenho emitido depois do FIM da competência paga.
    Nunca é bandeira de efeito: em indenização (339093) o empenho posterior é a própria forma. None = sem cadeia."""
    nome, pontos, fonte = "R_EMPENHO_PREVIO", ("O2",), FONTE_L4320_60 + " · SIAFE OB→NL→NE"
    uteis = [c for c in cadeia or [] if not _NAT_EMPENHO_DEPOIS.match(str(c.get("natureza") or ""))
             and len(re.sub(r"\D", "", str(c.get("credor") or ""))) == 14]
    medidas = [c for c in uteis if c.get("fim_competencia") and c.get("data_ne")]
    if not medidas:
        return None
    depois = [c for c in medidas if c["data_ne"] > c["fim_competencia"] and not c.get("reforco")]
    if depois:
        p = max(depois, key=lambda c: (c["data_ne"] - c["fim_competencia"]).days)
        return ResultadoRegra(nome, pontos, VERIFICADO, True, False,
                              f"{len(depois)} de {len(medidas)} OB com empenho emitido depois do fim da competência paga; maior "
                              f"distância: OB {p['ob']}, competência encerrada em {p['fim_competencia'].isoformat()}, "
                              f"{p['ne']} de {p['data_ne'].isoformat()} (natureza {p['natureza']}). Em indenização/TAC é a forma "
                              "do ato; se havia cobertura anterior é juízo", fonte)
    if len(medidas) < len(uteis):
        return None                                      # OB sem NE coletada: não se afirma «sem sinal»
    return ResultadoRegra(nome, pontos, VERIFICADO, False, False,
                          f"{len(medidas)} OB com empenho até o fim da competência paga", fonte)


def empenho_previo(fatos: list[dict], cadeia: list[dict] | None = None) -> ResultadoRegra:
    r = _empenho_previo_fatos(fatos)
    return (empenho_previo_siafe(cadeia) or r) if r.sinal is None else r


def _empenho_previo_fatos(fatos: list[dict]) -> ResultadoRegra:
    nome, pontos = "R_EMPENHO_PREVIO", ("O2",)
    ini = sorted([(d, f) for d, f in ((data_de(f.get("valor")), f) for f in _de(fatos, "data", _RX_INICIO)) if d],
                 key=lambda x: x[0])
    nes = []
    for f in fatos:
        txt = f"{f.get('descricao') or ''}"
        if not _RX_NE.search(txt) or _RX_NE_NAO_ORIGINAL.search(txt):
            continue
        # a data vem do valor (fato do tipo «data») ou de «emitida em dd/mm/aa» na descrição (fato do tipo «ne»)
        d = data_de(f.get("valor")) if f.get("tipo") == "data" else data_de(txt)
        if d:
            nes.append((d, f))
    nes.sort(key=lambda x: x[0])
    if not ini or not nes:
        falta = " e ".join(x for x, ok in (("início da execução", ini), ("emissão de empenho", nes)) if not ok)
        return ResultadoRegra(nome, pontos, INDISPONIVEL, None, False,
                              f"sem data de {falta} nos fatos verificados (lacuna, não irregularidade — R1)", FONTE_L4320_60)
    d_ini, f_ini = ini[0]
    d_ne, f_ne = nes[0]
    ev = (_ev(f_ini), _ev(f_ne))
    if d_ne <= d_ini:
        return ResultadoRegra(nome, pontos, VERIFICADO, False, False,
                              f"1º empenho {d_ne.isoformat()} ≤ início da execução {d_ini.isoformat()}", FONTE_L4320_60, ev)
    # NE numerada do exercício do início (ou anterior) sem data nos fatos pode ser o empenho prévio que faltou datar
    numeradas = {m.group(0).upper() for f in fatos
                 for m in _RX_NUM_NE.finditer(f"{f.get('valor') or ''} {f.get('descricao') or ''} {f.get('citacao') or ''}")}
    outro_exercicio = d_ne.year != d_ini.year
    ne_anterior = any(int(n[:4]) < d_ini.year for n in numeradas)
    # casar por NÚMERO: NE do exercício do início que não aparece em nenhum fato datado pode ser a original sem data.
    # (Contar fatos não serve: dois fatos datados da MESMA NE posterior «compensavam» a original — caso 080001/040644/2026.)
    datadas = {m.group(0).upper() for _, f in nes
               for m in _RX_NUM_NE.finditer(f"{f.get('valor') or ''} {f.get('descricao') or ''} {f.get('citacao') or ''}")}
    sem_data_no_ano = any(int(n[:4]) == d_ini.year and n not in datadas for n in numeradas)
    if outro_exercicio or ne_anterior or sem_data_no_ano:
        return ResultadoRegra(nome, pontos, PENDENTE, None, False,
                              f"início da execução {d_ini.isoformat()} e 1º empenho DATADO {d_ne.isoformat()}"
                              + (" (outro exercício)" if d_ne.year != d_ini.year else "")
                              + ": o empenho do exercício do início pode não ter sido capturado — lacuna (R1)",
                              FONTE_L4320_60, ev)
    return ResultadoRegra(nome, pontos, VERIFICADO, True, True,
                          f"início da execução {d_ini.isoformat()} ANTES do 1º empenho {d_ne.isoformat()} "
                          f"({(d_ne - d_ini).days} dias) no mesmo exercício — se houve regularização (emergência, DEA, "
                          "reconhecimento de dívida) e qual o efeito é juízo", FONTE_L4320_60, ev)


# ══ R_SITUACAO_NA_DATA — fornecedor baixado/inapto e PAGO DEPOIS disso (ponto F4; funil §7.3, 29/11/2026) ═══════════
# A régua da casa (memória situacao-cadastral-vigencia-na-data, 04/08/2026): o teste é a situação NA DATA DO ATO, não
# o retrato de hoje — 78,7% dos CNPJs hoje irregulares tiveram TODO o pagamento antes da irregularidade. A situação e
# a data vêm da base primária da Receita (`investigacao_dd.situacao_com_data`), injetadas pelo funil.
FONTE_SITUACAO = ("Lei 14.133/2021, arts. 62 e 68 (regularidade fiscal/jurídica na contratação e na execução); "
                  "Receita Federal, situação cadastral e data da situação (dump oficial `receita_estab.db`)")


def _ativa(s: str) -> bool:
    s = str(s or "").strip().upper()
    return s in ("02", "2") or s.startswith("ATIV")


def situacao_na_data(situacao: tuple[str, date | None] | None, datas_ob: list[str] | None) -> ResultadoRegra:
    nome, pontos = "R_SITUACAO_NA_DATA", ("F4",)
    sit, quando = situacao or ("", None)
    if not sit:
        return ResultadoRegra(nome, pontos, INDISPONIVEL, None, False,
                              "situação cadastral do fornecedor INDISPONÍVEL (sem CNPJ ou fora da base da Receita)", FONTE_SITUACAO)
    if _ativa(sit):
        return ResultadoRegra(nome, pontos, VERIFICADO, False, False, "fornecedor ATIVO na Receita", FONTE_SITUACAO)
    if quando is None:
        return ResultadoRegra(nome, pontos, PENDENTE, None, False,
                              f"situação {sit} sem data na Receita: não se apura se o pagamento foi antes ou depois",
                              FONTE_SITUACAO)
    obs = sorted(d for d in (data_de(x) for x in (datas_ob or [])) if d)
    if not obs:
        return ResultadoRegra(nome, pontos, PENDENTE, None, False,
                              f"situação {sit} desde {quando.isoformat()}, mas nenhuma OB paga A ESSE CNPJ no processo",
                              FONTE_SITUACAO)
    depois = [d for d in obs if d > quando]
    if not depois:
        return ResultadoRegra(nome, pontos, VERIFICADO, False, False,
                              f"situação {sit} desde {quando.isoformat()}, posterior a TODA OB do processo (última "
                              f"{obs[-1].isoformat()}): irregularidade posterior ao pagamento não é sinal", FONTE_SITUACAO)
    return ResultadoRegra(nome, pontos, VERIFICADO, True, True,
                          f"{len(depois)} OB paga(s) DEPOIS de {quando.isoformat()}, quando o fornecedor já estava "
                          f"{sit} (de {depois[0].isoformat()} a {depois[-1].isoformat()}) — se havia regularização e qual o "
                          "efeito é juízo", FONTE_SITUACAO)


# ══ R_IDADE_FORNECEDOR — empresa aberta às vésperas do 1º pagamento (ponto F2; funil §7.3, 29/11/2026) ═══════════
# Mesma régua das duas que a casa já usa e concordam (`empresa_fantasma._s_aberta_as_vesperas`, Couto D03): aberta
# ≤ 365 dias antes da 1ª OB paga A ELA e ≥ R$ 500 mil recebidos. Aqui medida no processo (OB do credor no processo).
FONTE_IDADE = ("Receita Federal, data de início de atividade (dump oficial `receita_estab.db`); OB SIAFE pagas ao credor; "
               "régua da casa `empresa_fantasma.aberta_as_vesperas` / Couto D03 (≤ 365 dias e ≥ R$ 500 mil)")
DIAS_VESPERAS, VALOR_VESPERAS = 365, 500_000.0


def idade_fornecedor(abertura: date | None, obs_credor: list[tuple[str, float]] | None) -> ResultadoRegra:
    nome, pontos = "R_IDADE_FORNECEDOR", ("F2",)
    if abertura is None:
        return ResultadoRegra(nome, pontos, INDISPONIVEL, None, False,
                              "data de abertura do credor INDISPONÍVEL (sem CNPJ credor ou fora da base da Receita)", FONTE_IDADE)
    obs = sorted((d, float(v or 0)) for d, v in ((data_de(x), v) for x, v in (obs_credor or [])) if d)
    if not obs:
        return ResultadoRegra(nome, pontos, PENDENTE, None, False,
                              f"aberta em {abertura.isoformat()}, mas nenhuma OB paga a esse CNPJ no processo", FONTE_IDADE)
    primeira, total = obs[0][0], sum(v for _, v in obs)
    dias = (primeira - abertura).days
    if dias < 0:
        return ResultadoRegra(nome, pontos, PENDENTE, None, False,
                              f"1ª OB ({primeira.isoformat()}) ANTES da abertura ({abertura.isoformat()}): conferir o CNPJ "
                              "(filial/sucessão)", FONTE_IDADE)
    if dias <= DIAS_VESPERAS and total >= VALOR_VESPERAS:
        return ResultadoRegra(nome, pontos, VERIFICADO, True, True,
                              f"aberta {dias} dias antes da 1ª OB do processo ({primeira.isoformat()}); {brl(total)} pagos "
                              "a ela no processo — capacidade técnica/econômica na habilitação é juízo", FONTE_IDADE)
    return ResultadoRegra(nome, pontos, VERIFICADO, False, False,
                          f"aberta {dias} dias antes da 1ª OB do processo (régua: ≤ {DIAS_VESPERAS} dias e ≥ R$ 500 mil)",
                          FONTE_IDADE)


# ══ R_PORTE_FATURAMENTO — ME/EPP que recebeu do Estado, num ano, acima do teto do porte (ponto F3; funil §7.3) ═══════
# Régua do Couto D04 (a mais fina da casa): OB paga à EMPRESA (CNPJ básico) por ano-calendário, todas as UGs — o pago
# pelo Estado é PISO da receita bruta; sinal só acima de (1 + 20%) × teto (LC 123/2006, art. 3º, §9º-A).
FONTE_PORTE = ("LC 123/2006, art. 3º, I e II e §9º-A (teto anual e tolerância de 20%); Receita Federal, porte atual "
               "(`empresas_cadastro`); OB SIAFE paga à empresa por ano-calendário (régua do Couto D04)")


def porte_faturamento(porte: str | None, pico: tuple[int, float] | None, cnae: str | None = None) -> ResultadoRegra:
    from compliance_agent.limites_porte import CNAE_CONTA_ALHEIA, TETO_ANUAL_POR_PORTE, TOLERANCIA_PORTE
    nome, pontos = "R_PORTE_FATURAMENTO", ("F3",)
    if not porte:
        return ResultadoRegra(nome, pontos, INDISPONIVEL, None, False,
                              "porte do credor INDISPONÍVEL (sem CNPJ credor ou fora do cadastro da Receita)", FONTE_PORTE)
    teto = TETO_ANUAL_POR_PORTE.get(porte)
    if teto is None:
        return ResultadoRegra(nome, pontos, VERIFICADO, False, False,
                              f"porte '{porte}': sem teto de receita (não é ME/EPP)", FONTE_PORTE)
    if not pico:
        return ResultadoRegra(nome, pontos, PENDENTE, None, False,
                              f"{porte} (teto {brl(teto)}/ano), ano de pico não medido (sem OB paga à empresa, ou fonte sem o CNAE dela)", FONTE_PORTE)
    ano, v = pico
    limite = teto * (1 + TOLERANCIA_PORTE)
    if v > limite and cnae in CNAE_CONTA_ALHEIA:
        return ResultadoRegra(nome, pontos, PENDENTE, None, False,
                              f"{porte} que recebeu {brl(v)} do Estado em {ano}, mas é {CNAE_CONTA_ALHEIA[cnae]}: repassa a "
                              "terceiros e a receita dela é só a comissão (LC 123, art. 3º, §1º), que o pago não mostra", FONTE_PORTE)
    if v > limite:
        return ResultadoRegra(nome, pontos, VERIFICADO, True, True,
                              f"{porte} hoje (teto {brl(teto)}/ano) e recebeu {brl(v)} do Estado em {ano} — acima de 1,2 × "
                              "o teto; o pago é piso da receita bruta. Porte é o retrato ATUAL: o declarado no certame e "
                              "a fruição do benefício são juízo", FONTE_PORTE)
    return ResultadoRegra(nome, pontos, VERIFICADO, False, False,
                          f"{porte}: maior ano {ano} com {brl(v)} do Estado (limite com tolerância {brl(limite)})"
                          + (" — dentro da tolerância de 20%" if v > teto else ""), FONTE_PORTE)


# ══ tudo junto ══════════════════════════════════════════════════════════════════════════════════════════════════
def avaliar(fatos: list[dict], *, ob_paga: float | None, datas_ob: list[str] | None, cnpj: str | None,
            sancoes=None, suja=None, obs_valores: list[float] | None = None,
            situacao: tuple[str, date | None] | None = None,
            obs_credor: list[tuple[str, float]] | None = None,
            abertura: date | None = None, porte: str | None = None,
            pico_empresa: tuple[int, float] | None = None, cnae: str | None = None,
            contratos_siga: list[dict] | None = None, cadeia: list[dict] | None = None) -> list[ResultadoRegra]:
    fatos = [f for f in (fatos or []) if f.get("citacao")]
    r_reg, lei = regime(fatos)
    return [r_reg, dispensa_teto(fatos, lei), ob_acima_do_contrato(fatos, ob_paga, contratos_siga), seq_pagamento(fatos, datas_ob),
            documentos(fatos), sancao(cnpj, sancoes=sancoes, suja=suja), dea_indenizacao(fatos),
            ob_liquida(fatos, obs_valores), empenho_previo(fatos, cadeia), situacao_na_data(situacao, [d for d, _ in obs_credor or []] or None),
            idade_fornecedor(abertura, obs_credor), porte_faturamento(porte, pico_empresa, cnae)]


# regras que medem EFEITO financeiro/legal: sem elas medidas o código não afirma "sem sinal" (vai ao juízo)
REGRAS_DE_EFEITO = ("R_OB_CONTRATO", "R_SEQ_PAGAMENTO", "R_SANCAO")


def bandeiras(resultados: list[ResultadoRegra]) -> list[ResultadoRegra]:
    """As que vão ao juízo: sinal True e dependem de EFEITO (R4)."""
    return [r for r in resultados if r.sinal is True and r.precisa_efeito]


def premissas(resultados: list[ResultadoRegra]) -> str:
    """Bloco de texto para o juiz: resultado das regras como PREMISSAS calculadas (não citáveis)."""
    linhas = ["RESULTADOS DA CAMADA DETERMINÍSTICA (calculados por código sobre fatos verificados e SIAFE; são "
              "PREMISSAS — não as recalcule nem as cite como documento; confirme ou afaste cada BANDEIRA com o "
              "documento dos autos):"]
    for r in resultados:
        marca = {True: "BANDEIRA", False: "sem sinal", None: "não avaliável"}[r.sinal]
        linhas.append(f"- {r.regra} [{marca}; {r.estado}; pontos {', '.join(r.pontos)}]: {r.resumo} "
                      f"(fonte: {r.fonte})")
    return "\n".join(linhas)
