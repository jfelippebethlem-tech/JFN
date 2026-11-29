"""Ciclo de vida do PROCESSO: VIVO × ENCERRANDO × ENCERRADO × SEM VIGÊNCIA CONHECIDA (PLANO-MESTRE-20261129, trilha E).

Pergunta do dono (29/11): o contrato já acabou (o processo sai da fila) ou ainda está em vigor (o SEI vai receber
medições, aditivos e OB e precisa ser relido)? Hoje não há um estado único que decida reler ou encerrar.

Medido em 29/11 (E1): dos 2.834 processos periciados, 2.361 (83%) NÃO têm contrato na base do território — a vigência
não pode vir só de lá. Este módulo junta três sinais, todos opcionais (ausência ≠ encerrado):
  • contratos do território (`territorio_contrato_estado`: status + vig_fim);
  • vigências CITADAS nos fatos verificados do E8 ("13/05/2026 a 12/05/2027");
  • data da última OB PAGA do processo (SIAFE, régua `_ob_paga`).
Regra (plano §4a):
  VIVO        — contrato em execução ou vigência ≥ hoje; OU OB paga nos últimos 90 dias.
  ENCERRANDO  — vigência terminou há < 180 dias (restos a pagar, recebimento definitivo, garantia).
  ENCERRADO   — vigência terminou há ≥ 180 dias E sem OB há ≥ 180 dias E recebimento definitivo/encerramento nos autos.
  SEM VIGÊNCIA CONHECIDA — nada disso legível: vai para a fila de DESCOBERTA; nunca vira "encerrado" por falta de dado.
Sem o recebimento definitivo nos autos, vigência vencida há muito vira ENCERRANDO (não ENCERRADO): na dúvida, relê.
Função pura (sem banco): o chamador lê as fontes. Indício ≠ acusação; INDISPONÍVEL ≠ zero.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

VIVO, ENCERRANDO, ENCERRADO, SEM_VIGENCIA = "VIVO", "ENCERRANDO", "ENCERRADO", "SEM VIGÊNCIA CONHECIDA"
OB_RECENTE_DIAS = 90
ENCERRANDO_DIAS = 180

_RX_DATA = r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})"
_RX_FAIXA = re.compile(_RX_DATA + r"\s*(?:a|até|ate|—|–|-)\s*" + _RX_DATA, re.I)
_RX_RECEB = re.compile(r"recebimento\s+definitivo|termo\s+de\s+encerramento|encerramento\s+do\s+contrato|"
                       r"termo\s+de\s+quita[çc][ãa]o", re.I)


def _d(dd, mm, aa) -> date | None:
    a = int(aa)
    a = a + 2000 if a < 100 else a
    try:
        return date(a, int(mm), int(dd))
    except ValueError:
        return None


def vigencias_do_texto(texto: str) -> list[tuple[date, date]]:
    """'Vigência: 13/05/2026 a 12/05/2027' → [(2026-05-13, 2027-05-12)]. Faixa invertida ou data impossível: fora."""
    out = []
    for m in _RX_FAIXA.finditer(str(texto or "")):
        ini, fim = _d(*m.group(1, 2, 3)), _d(*m.group(4, 5, 6))
        if ini and fim and fim >= ini:
            out.append((ini, fim))
    return out


_RX_ATE = re.compile(r"(?:vig[êe]ncia|prazo|vigente|prorrog)[^.;]{0,80}?\bat[ée]\s+" + _RX_DATA, re.I)


def fins_do_texto(texto: str) -> list[date]:
    """Fins de vigência citados: faixas «dd/mm/aaaa a dd/mm/aaaa» e «vigência/prazo/prorrogado … até dd/mm/aaaa».
    Prazo em MESES não entra (precisaria da data de início certa — prorrogação e prazo da obra confundem)."""
    fins = [fim for _, fim in vigencias_do_texto(texto)]
    fins += [d for d in (_d(*m.group(1, 2, 3)) for m in _RX_ATE.finditer(str(texto or ""))) if d]
    return sorted(set(fins))


def tem_recebimento_definitivo(textos) -> bool:
    return any(_RX_RECEB.search(str(t or "")) for t in (textos or []))


@dataclass(frozen=True)
class Estado:
    estado: str
    motivo: str
    fim_vigencia: date | None = None
    ultima_ob: date | None = None


def estado_processo(*, hoje: date, status_contratos=(), fins_vigencia=(), ultima_ob: date | None = None,
                    recebimento_definitivo: bool = False) -> Estado:
    """Decide o estado do processo. `fins_vigencia`: datas de fim conhecidas (território + fatos do E8)."""
    fins = sorted(f for f in fins_vigencia if f)
    fim = fins[-1] if fins else None
    ob_recente = ultima_ob is not None and (hoje - ultima_ob).days <= OB_RECENTE_DIAS
    if "em_execucao" in set(status_contratos) or (fim and fim >= hoje):
        return Estado(VIVO, "contrato em execução" if "em_execucao" in set(status_contratos) else
                      f"vigência até {fim.isoformat()}", fim, ultima_ob)
    if ob_recente:
        return Estado(VIVO, f"OB paga em {ultima_ob.isoformat()} (≤ {OB_RECENTE_DIAS} dias)", fim, ultima_ob)
    if fim is None:
        return Estado(SEM_VIGENCIA, "nenhuma vigência legível (território nem fatos) — fila de descoberta", None, ultima_ob)
    dias = (hoje - fim).days
    if dias < ENCERRANDO_DIAS:
        return Estado(ENCERRANDO, f"vigência terminou há {dias} dias (< {ENCERRANDO_DIAS})", fim, ultima_ob)
    sem_ob = ultima_ob is None or (hoje - ultima_ob).days >= ENCERRANDO_DIAS
    if sem_ob and recebimento_definitivo:
        return Estado(ENCERRADO, f"vigência terminou há {dias} dias, sem OB há ≥ {ENCERRANDO_DIAS} dias e recebimento "
                      "definitivo nos autos — reabre só por evento", fim, ultima_ob)
    falta = "sem recebimento definitivo nos autos" if not recebimento_definitivo else "OB recente demais"
    return Estado(ENCERRANDO, f"vigência terminou há {dias} dias, mas {falta}: na dúvida, relê", fim, ultima_ob)


__all__ = ["estado_processo", "vigencias_do_texto", "fins_do_texto", "tem_recebimento_definitivo", "Estado",
           "VIVO", "ENCERRANDO", "ENCERRADO", "SEM_VIGENCIA"]
