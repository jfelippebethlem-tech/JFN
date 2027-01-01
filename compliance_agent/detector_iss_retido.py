# -*- coding: utf-8 -*-
"""ISS declarado RETIDO na NFS-e × OB que pagou o prestador SEM a retenção (pedido do dono, 18/11/2026).

ORIGEM (medido em 18/11/2026 lendo a fonte primária): quando a NFS-e manda o tomador reter o ISS, a OB ao
prestador deveria sair por bruto − retenções federais aplicáveis − ISS. Se a OB = bruto − retenções federais
(sem o ISS), o valor do ISS foi pago ao prestador. AGILE CORP × SEEDUC (1ª medição manual: 35 processos, R$ 2.270.009,39; o detector fecha 38 / R$ 2.437.189,45 NF a NF) e
IDESI × FSERJ (jan.–jul./2024 e 2025, NF de Matias Barbosa/MG) são os casos-índice
(`~/vault/casos/agile-corp-seeduc-emergencia-do-incumbente.md`, `~/vault/casos/idesi-fundacao-saude-rj.md`).

A PROVA (independe do layout da NF): W = Σ bruto das NFs − Σ OB paga ao prestador.
  · "ISS não retido" só quando W fecha AO CENTAVO (tolerância de arredondamento por NF) com um subconjunto das
    retenções federais DECLARADAS na própria NF (INSS, IRRF, PIS, COFINS, CSLL…) e NÃO fecha com esse subconjunto
    + o ISS. OB = bruto (nenhuma retenção) é o subconjunto vazio.
  · fecha com o ISS e não sem ele → RETIDO (correto).
  · fecha dos dois jeitos → INDISPONÍVEL (ambíguo). Não fecha → INDISPONÍVEL (pagamento parcial, glosa, outra NF).

HIPÓTESES INOCENTES EXCLUÍDAS POR CÓDIGO
  · regime muda no mesmo fornecedor (IDESI ago.–set./2024, "Data de vencimento do ISS" = o prestador recolhe):
    a bandeira é lida NF a NF; só NF que manda o TOMADOR reter entra (`extrair_nfs`, `_bandeira`);
  · PIS/COFINS/CSLL destacados e não retidos pelo tomador estadual: qualquer subconjunto das federais é aceito
    como "o que o Estado reteve" — a falta delas nunca vira ISS (`decidir`);
  · retenção paga em OB separada ao Município/Fundo/DARM: OB paga a QUALQUER outro credor no mesmo processo ou na
    mesma NL rebaixa a PENDENTE (`decidir`, `_obs_terceiros`);
  · arredondamento de centavos: tolerância de R$ 0,05 por NF, e o ISS tem de ser > 20× a tolerância (`decidir`);
  · OCR que troca dígito: o ISS só é aceito se ≈ base × alíquota (2% a 5%) e a NF fecha a própria conta
    (líquido = bruto − retenções declaradas); formato que não fecha não é lido (`_validar_*`);
  · documento órfão na pasta do processo: só documentos DECLARADOS no manifesto (`ler_nfs_do_processo`).

DOMÍNIO: NFS-e de serviço (Nota Carioca e layouts "VALOR DA NOTA =", ISSnet, Futurize, DANFSe nacional) em
processos de pagamento do acervo SEI com OB Contabilizada do SIAFE (`_ob_paga`). Fora disso: INDISPONÍVEL com
o motivo. O detector afirma que o VALOR do ISS foi pago ao prestador; se o prestador recolheu o ISS por conta
própria, não há dano — o recolhimento é INDISPONÍVEL aqui (pedir as guias à Secretaria de Fazenda do Município).
Indício para requerer documentos, não acusação.

CLI:
  python -m compliance_agent.detector_iss_retido [--processo SEI-…] [--saida data/iss_nao_retido.json]
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ACERVO = REPO / "data" / "sei_arquivo"
DB = REPO / "data" / "compliance.db"
SAIDA = REPO / "data" / "iss_nao_retido.json"

TOL_POR_NF = 0.05          # arredondamento de centavos por NF somada
ISS_MIN_X_TOL = 20         # ISS precisa ser > 20× a tolerância para a decisão valer
ALIQ_MIN, ALIQ_MAX = 2.0, 5.0   # LC 116/2003 art. 8º-A e art. 8º, II

# Documento que é (ou carrega) NFS-e: pelo título ou pelo arquivo declarado no manifesto.
RE_DOC_NF = re.compile(r"nota[\s_]+fiscal|\bnfs|nfse|danfse|(?:^|[\s_])nf(?:[\s_.]|$)", re.I)

# nota sem efeito, pelo título no SEI ou pelo carimbo: não é ela que se paga (240002/003347/2026, «NF 06 - CANCELADA»)
_RE_SEM_EFEITO = re.compile(r"(?<!substitui a )(?<!substitui )\b(?:cancelad[ao]|substitu[ií]da)\b", re.I)
_RE_CARIMBO_CANCELADA = re.compile(r"^\s*CANCELADA\s*$", re.M)

_MOEDA = r"(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}"      # com ou sem ponto de milhar


def _num(s: str) -> float:
    return float(s.replace("R$", "").strip().replace(".", "").replace(",", "."))


def _fmt(v: float) -> str:
    """1234567.8 → '1.234.567,80' (como a NF imprime)."""
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _iss_confere(base: float, aliq: float, iss: float) -> bool:
    return ALIQ_MIN <= aliq <= ALIQ_MAX and abs(round(base * aliq / 100, 2) - iss) <= 0.02


def _nf(formato, numero, bruto, iss, aliq, retido, comps, liquido, segmento) -> dict:
    return {"formato": formato, "numero": numero, "bruto": round(bruto, 2), "iss": round(iss, 2), "aliquota": aliq,
            "iss_retido_tomador": retido, "componentes": {k: round(v, 2) for k, v in comps.items() if v > 0.004},
            "liquido_nf": None if liquido is None else round(liquido, 2), "_digitos": re.sub(r"\D", "", segmento)}


# ───────────────────────────── extratores (cada um valida a própria conta da NF) ─────────────────────────────

# ISSnet (Duque de Caxias e outros): bloco de 7 retenções + "Valor Líquido da Nota Fiscal".
_RE_ISSNET_BLOCO = re.compile(
    r"Reten[çc][õo]es de Impostos\s*PIS\s*COFINS\s*INSS\s*IRRF\s*CSLL\s*Outras Reten[çc][õo]es\s*ISSQN\s*"
    r"((?:R\$\s*" + _MOEDA + r"\s*){7})Valor L[íi]quido da Nota Fiscal\s*R\$\s*(" + _MOEDA + ")")


def _issnet(texto: str) -> list[dict]:
    out, ini = [], 0
    for m in _RE_ISSNET_BLOCO.finditer(texto):
        seg = texto[ini:m.end()]
        ini = m.end()
        v = [_num(x) for x in re.findall(_MOEDA, m.group(1))]
        pis, cofins, inss, irrf, csll, outras, iss = v
        liq = _num(m.group(2))
        mb = re.findall(r"Desconto Condicionado\s*R\$\s*(" + _MOEDA + ")", seg)
        mr = re.search(r"ISSQN Retido(.{0,300}?)\b(Sim|N[ãa]o)\b", seg, re.S)
        ma = re.search(r"Al[íi]quota.{0,300}?\n\s*(\d{1,2},\d{2})\s*\n", seg, re.S)
        mn = re.search(r"N[úu]mero da Nota Fiscal\s*\n\s*(\d+)", seg)
        if not (mb and mr and ma):
            continue
        bruto, aliq = _num(mb[-1]), _num(ma.group(1))
        if abs(bruto - (pis + cofins + inss + irrf + csll + outras + iss) - liq) > 0.05:
            continue                        # a NF não fecha a própria conta (leitura errada) → não se usa
        retido = mr.group(2).lower() == "sim"
        if retido and not _iss_confere(bruto, aliq, iss):
            continue
        out.append(_nf("issnet", mn.group(1) if mn else None, bruto, iss, aliq, retido,
                       {"PIS": pis, "COFINS": cofins, "INSS": inss, "IRRF": irrf, "CSLL": csll, "Outras": outras},
                       liq, seg))
    return out


# ISSnet «NotaFiscal» (Duque de Caxias, Cuiabá): 5 valores e o «Sim», depois 7 retenções e o líquido. 31/12/2026: 286 notas sem leitura.
_RE_ISSNET2 = re.compile(r"ISSQN Retido\s*Desconto Condicionado\s*((?:R\$\s*" + _MOEDA + r"\s*){5})(Sim|N[ãa]o)\s*R\$\s*" + _MOEDA + r"\s*PIS\s*COFINS\s*INSS\s*IRRF\s*CSLL\s*"
                         r"Outras Reten[çc][õo]es\s*Vl\. ISSQN Retido\s*Vl\. L[íi]quido da Nota\s*Fiscal\s*((?:R\$\s*" + _MOEDA + r"\s*){8})")


def _issnet2(texto: str) -> list[dict]:
    out, ini = [], 0
    for m in _RE_ISSNET2.finditer(texto):
        seg, ini = texto[ini:m.end()], m.end()
        bruto, _incond, _ded, base, _total = (_num(x) for x in re.findall(_MOEDA, m.group(1)))
        *fed, iss, liq = (_num(x) for x in re.findall(_MOEDA, m.group(3)))
        aliq = round(100 * iss / base, 2) if base else 0.0
        retido = m.group(2).lower() == "sim" and iss > 0.004
        if abs(bruto - sum(fed) - iss - liq) > 0.05 or (retido and not _iss_confere(base, aliq, iss)):
            continue
        mn = re.search(r"N[úu]mero da\s*Nota\s*Fiscal\s*\n\s*(\d+)", seg)
        out.append(_nf("issnet2", mn.group(1) if mn else None, bruto, iss, aliq, retido,
                       dict(zip(["PIS", "COFINS", "INSS", "IRRF", "CSLL", "Outras"], fed)), liq, seg))
    return out


# O mesmo ISSnet lido por OCR: some coluna e sobra «|», mas a linha das retenções (… ISS retido, líquido) fecha a conta com o total dos serviços.
_RE_ISSNET_OCR = re.compile(r"COFINS\s+INSS\s+IRRF\s+\w{4}\s+Outras\s+Reten")


def _issnet_ocr(texto: str) -> list[dict]:
    out, ini = [], 0
    for m in _RE_ISSNET_OCR.finditer(texto):
        antes, depois = texto[max(ini, m.start() - 700):m.start()], texto[m.end():m.end() + 420]
        seg, ini = texto[ini:m.end() + 420], m.end()
        if not re.search(r"ISS\w{0,2}!?\s+Retido.{0,300}?\bSim\b", antes, re.S | re.I):
            continue
        brutos = {v for v in map(_num, re.findall(_MOEDA, antes)) if v}
        vals = [_num(x) for x in re.findall(_MOEDA, depois)][:9]
        achou = next(((b, vals[:k]) for k in range(len(vals), 1, -1) for b in brutos
                      if vals[k - 2] and abs(b - sum(vals[:k - 1]) - vals[k - 1]) <= 0.05), None)
        if not achou:
            continue
        bruto, (*fed, iss, liq) = achou
        aliq = round(100 * iss / bruto, 2)
        if not _iss_confere(bruto, aliq, iss):
            continue
        comps = dict(zip(["PIS", "COFINS", "INSS", "IRRF", "CSLL", "Outras"], fed)) if len(fed) == 6 else {"retencoes_federais_nf": round(sum(fed), 2)}
        mn = re.search(r"N[úu]mero da\s*Nota\s*Fiscal\s*\n\s*(\d+)", seg)
        out.append(_nf("issnet_ocr", mn.group(1) if mn else None, bruto, iss, aliq, True, comps, liq, seg))
    return out


# Futurize (Matias Barbosa/MG e outros): 7 federais + 8 valores do ISS.
_RE_FUTURIZE = re.compile(
    r"PIS \(R\$\)\s*COFINS \(R\$\)\s*INSS \(R\$\)\s*IR \(R\$\)\s*CSLL \(R\$\)\s*SEST SENAT \(R\$\)\s*"
    r"Outras Reten[çc][õo]es \(R\$\)\s*((?:" + _MOEDA + r"\s*){7})"
    r"Dedu[çc][õo]es \(R\$\)\s*Desc\. Incond \+ Cond\s*\(R\$\)\s*Base de C[áa]lculo \(R\$\)\s*Al[íi]quota \(%\)\s*"
    r"Valor do ISS \(R\$\)\s*ISS Retido \(R\$\)\s*ISS Devido \(R\$\)\s*Valor L[íi]quido \(R\$\)\s*"
    r"((?:" + _MOEDA + r"\s*){8})")


def _futurize(texto: str) -> list[dict]:
    out, ini = [], 0
    for m in _RE_FUTURIZE.finditer(texto):
        seg = texto[ini:m.end()]
        ini = m.end()
        fed = [_num(x) for x in re.findall(_MOEDA, m.group(1))]
        ded, desc, base, aliq, iss, iss_ret, _devido, liq = [_num(x) for x in re.findall(_MOEDA, m.group(2))]
        mb = re.findall(r"VALOR TOTAL DE SERVI[ÇC]OS\s*=\s*R\$\s*(" + _MOEDA + ")", seg)
        mn = re.search(r"N[ºo°] da Nota\s*\n\s*([\d/]+)", seg)
        if not mb:
            continue
        bruto = _num(mb[-1])
        if abs(bruto - ded - desc - sum(fed) - iss_ret - liq) > 0.05 or abs(bruto - ded - desc - base) > 0.05:
            continue
        retido = iss_ret > 0.004
        if retido and (abs(iss_ret - iss) > 0.02 or not _iss_confere(base, aliq, iss)):
            continue
        nomes = ["PIS", "COFINS", "INSS", "IRRF", "CSLL", "SEST_SENAT", "Outras"]
        out.append(_nf("futurize", mn.group(1) if mn else None, bruto, iss, aliq, retido, dict(zip(nomes, fed)),
                       liq, seg))
    return out


# DANFSe (NFS-e nacional): pares rótulo → valor na linha seguinte; um arquivo pode ter várias notas.
def _campo(seg: str, rotulo: str) -> str | None:
    m = re.search(rotulo + r"\s*\n\s*([^\n]+)", seg)
    return m.group(1).strip() if m else None


def _val(s: str | None) -> float | None:
    if s is None:
        return None
    if s.strip() in {"-", "R$", ""}:
        return 0.0
    m = re.search(_MOEDA, s)
    return _num(m.group(0)) if m else None


def _danfse(texto: str) -> list[dict]:
    out = []
    partes = re.split(r"Documento Auxiliar da NFS-e", texto)
    for seg in partes[1:]:
        reten = _campo(seg, r"Reten[çc][ãa]o do ISSQN")
        bruto = _val(_campo(seg, r"Valor do Servi[çc]o"))
        iss = _val(_campo(seg, r"ISSQN Apurado"))
        aliq_s = _campo(seg, r"Al[íi]quota Aplicada")
        liq = _val(_campo(seg, r"Valor L[íi]quido da NFS-e"))
        irrf = _val(_campo(seg, r"\nIRRF"))
        cp = _val(_campo(seg, r"CP Retido"))
        pcc = _val(_campo(seg, r"PIS/COFINS/CSLL Retidos"))
        if None in (reten, bruto, iss, liq, irrf, cp, pcc) or not aliq_s:
            continue
        ma = re.search(r"(\d{1,2},\d{2})\s*%", aliq_s)
        if not ma:
            continue
        aliq = _num(ma.group(1))
        retido = reten.lower().startswith("retido pelo tomador")
        bc = _val(_campo(seg, r"BC ISSQN")) or bruto
        if abs(bruto - (iss if retido else 0) - irrf - cp - pcc - liq) > 0.05:
            continue
        if retido and not _iss_confere(bc, aliq, iss):
            continue
        out.append(_nf("danfse", _campo(seg, r"N[úu]mero da NFS-e"), bruto, iss, aliq, retido,
                       {"IRRF": irrf, "INSS": cp, "PIS_COFINS_CSLL": pcc}, liq, seg))
    return out


# Nota Carioca e layouts "VALOR (TOTAL) DA NOTA = R$" (Nova Iguaçu e outros, quase sempre OCR).
_RE_RETIDO_TOMADOR = re.compile(r"ser[áa]\s+RETIDO\s+pelo\s+Tomador|ISS\s+RETIDO\s+NA\s+FONTE\s+PELO\s+TOMADOR", re.I)
_RE_PRESTADOR_RECOLHE = re.compile(r"Data\s+de\s+vencimento\s+do\s+I[S5$3]{2}|(?<!CSLL: )N[ÃA]O\s+RETIDO|ISS\s+A\s+RECOLHER", re.I)      # «PIS/COFINS/CSLL: Não Retidos» não fala do ISS
_RE_CARIOCA_BRUTO = re.compile(r"VALOR\s+(?:TOTAL\s+)?DA\s+NOTA\s*=\s*R\$\s*(" + _MOEDA + ")", re.I)
_RE_FED_PCT = re.compile(r"\b(PIS|COFINS|INSS|IRRF|IR|CSLL)\s*\(\s*(\d{1,2},\d{2,4})\s*%\s*\)", re.I)


def _bandeira(seg: str) -> bool | None:
    pos, neg = bool(_RE_RETIDO_TOMADOR.search(seg)), bool(_RE_PRESTADOR_RECOLHE.search(seg))
    return None if pos == neg else pos


def _carioca(texto: str) -> list[dict]:
    out = []
    achados = list(_RE_CARIOCA_BRUTO.finditer(texto))
    for i, m in enumerate(achados):
        a = achados[i - 1].end() if i else 0
        b = achados[i + 1].start() if i + 1 < len(achados) else len(texto)
        seg = texto[a:b]
        bruto = _num(m.group(1))
        retido = _bandeira(seg)
        if retido is None:
            continue
        valores = sorted({_num(x) for x in re.findall(_MOEDA, seg)})
        # ISS = base × alíquota, conferido contra um valor IMPRESSO na nota (OCR troca dígito; a conta não)
        iss = aliq = None
        for al in sorted({_num(x) for x in re.findall(r"(?<![\d,.])(\d{1,2}(?:,\d{1,2})?)\s*%", seg)}, reverse=True):
            if not (ALIQ_MIN <= al <= ALIQ_MAX):
                continue
            for base in [bruto] + [v for v in valores if v < bruto]:
                cand = round(base * al / 100, 2)
                # 0,015: a Nota Carioca TRUNCA o centavo (681.234,34 × 5% = 34.061,717 → impresso 34.061,71)
                if base >= bruto * 0.3 and any(abs(cand - v) <= 0.015 for v in valores):
                    iss, aliq = next(v for v in valores if abs(cand - v) <= 0.015), al
                    break
            if iss is not None:
                break
        if iss is None:
            continue
        ml = re.search(r"Valor\s+L[íi]quido(?:\s+a\s+Pagar)?:?\s*R\$\s*(" + _MOEDA + ")", seg, re.I)
        liq = _num(ml.group(1)) if ml else None
        comps: dict[str, float] = {}
        # federais com percentual impresso: valor = alguma base × % ; aceitas só se a NF fechar a conta inteira
        for nome, pct in _RE_FED_PCT.findall(seg):
            p = _num(pct)
            for v in valores:
                if any(abs(round(bb * p / 100, 2) - v) <= 0.015 for bb in valores if bb > v):
                    comps["IRRF" if nome.upper() == "IR" else nome.upper()] = v
                    break
        if liq is not None:
            resto = bruto - (iss if retido else 0) - liq
            if resto < -0.05:
                continue
            if comps and abs(sum(comps.values()) - resto) > 0.05:
                comps = {}
            if not comps and resto > 0.05:
                comps = {"retencoes_federais_nf": resto}   # só o total: vale como bloco único
        elif comps:
            comps = {}                                     # sem líquido não há como conferir as federais
        mn = re.search(r"N[úu]mero da Nota\s*\n+[^\n]*?(\d{5,9})", seg)
        out.append(_nf("carioca", mn.group(1).lstrip("0") if mn else None, bruto, iss, aliq, retido, comps, liq, seg))
    return out


# Magé (nfs-e.mage.rj.gov.br) e o mesmo sistema em outros municípios: pares "RÓTULO:" → "R$ valor", com quebra de
# linha em qualquer ponto do rótulo e entre o "R$" e o número. Medido em 18/11/2026: FAETEC × Scalle (Grupo Nolasco),
# 260005/007167/2024 NFS-e 1001711 (ISS retido R$ 128.111,34) e 260005/012007/2025 NFS-e 1002673 (R$ 151.660,53) — o
# "VALOR TOTAL DA NOTA: R$" tem DOIS-PONTOS, não "=", e nenhum extrator lia. A base é a do serviço MENOS a dedução de
# material (LC 116/2003, art. 7º §2º, I): o ISS confere com a BASE impressa, e a NF fecha a conta sobre o VALOR SERVIÇOS.
def _r(rot: str) -> str:
    return r"\s*".join(rot.split()) + r":\s*(?:R\$\s*)?(" + _MOEDA + ")"


_RE_MAGE = re.compile(
    _r("VALOR SERVI[ÇC]OS") + r"\s*" + _r("VALOR DEDU[ÇC][ÃA]O") + r"\s*" + _r("DESC. INCOND") + r"\s*"
    + _r("BASE DE C[ÁA]LCULO") + r"\s*AL[ÍI]QUOTA:\s*(\d{1,2}(?:,\d{1,4})?)\s*%\s*" + _r("VALOR ISS") + r"\s*"
    + _r("VALOR ISS RETIDO") + r"\s*" + _r("DESC. COND") + r"[\s_]*" + _r("VALOR PIS") + r"\s*" + _r("VALOR COFINS")
    + r"\s*" + _r("VALOR IR") + r"\s*" + _r("VALOR INSS") + r"\s*" + _r("VALOR CSLL") + r"\s*"
    + _r("OUTRAS RETEN[ÇC][ÕO]ES") + r"\s*" + _r("VALOR L[ÍI]QUIDO"), re.I)


def _mage(texto: str) -> list[dict]:
    out, ini = [], 0
    for m in _RE_MAGE.finditer(texto):
        seg = texto[ini:m.end() + 400]
        ini = m.end()
        bruto, ded, dinc, base = (_num(m.group(k)) for k in (1, 2, 3, 4))
        aliq = _num(m.group(5)) if "," in m.group(5) else float(m.group(5))
        iss, iss_ret, dcond, pis, cofins, ir, inss, csll, outras, liq = (_num(m.group(k)) for k in range(6, 16))
        fed = {"PIS": pis, "COFINS": cofins, "IRRF": ir, "INSS": inss, "CSLL": csll, "Outras": outras}
        if abs(bruto - dinc - dcond - sum(fed.values()) - iss_ret - liq) > 0.05:
            continue                        # a NF não fecha a própria conta (leitura errada) → não se usa
        mr = re.search(r"ISSQN\s+RETIDO\s*\n?\s*(Sim|N[ãa]o)\b", seg, re.I)
        retido = iss_ret > 0.004
        if mr and (mr.group(1).lower() == "sim") != retido:
            continue                        # bandeira e valor discordam → ambíguo, não se usa
        if retido and not _iss_confere(base, aliq, iss_ret):
            continue
        mn = re.search(r"N[úu]mero da Nota:?\s*\n?\s*(\d+)", texto[max(0, m.start() - 6000):m.start()])
        out.append(_nf("mage", mn.group(1) if mn else None, bruto, iss_ret if retido else iss, aliq, retido, fed,
                       liq, texto[max(0, m.start() - 6000):m.end()]))
    return out


# GovBR (govbr.cloud/nfse.portal, vários municípios): o valor vem ANTES do rótulo. 31/12/2026: Pisossul × Teatro Municipal,
# SEI-180005/000917/2025, NFS-e 552 com R$ 107.400,00 de ISS retido e OB pelo bruto; nenhum extrator lia.
_RE_GOVBR = re.compile(r"\s*".join(
    "(" + _MOEDA + r")\s*" + r"\s+".join(rot.split()) for rot in
    ("Base C[áa]lculo ISSQN Retido", "Valor do ISSQN Retido", "Valor Total do ISSQN", "Valor Dedu[çc][ãa]o/Descontos",
     "Valor Total da NFS-e", "Valor L[íi]quido da NFS-e")), re.I)


def _govbr(texto: str) -> list[dict]:
    out, ini = [], 0
    for m in _RE_GOVBR.finditer(texto):
        seg, ini = texto[ini:m.end()], m.end()
        base, iss, _total, ded, bruto, liq = (_num(x) for x in m.groups())
        aliq = round(100 * iss / base, 2) if base else 0.0
        resto = bruto - ded - iss - liq
        if not _iss_confere(base, aliq, iss) or base > bruto + 0.05 or resto < -0.05:
            continue                        # sem ISS retido, ou a NF não fecha a própria conta
        mn = re.search(r"(\d{6,15})\s*N[úu]mero\s+da\s+NFS-e", seg)
        out.append(_nf("govbr", mn.group(1) if mn else None, bruto, iss, aliq, True,
                       {"retencoes_federais_nf": resto} if resto > 0.05 else {}, liq, seg))
    return out


# NFS-e nacional (DANFSe v1 e v2) e ISSnet novo. O OCR embaralha a ordem dos campos: vale a CONTA, não a posição. 31/12/2026 MEDIDO:
# 3.686 notas com ISS retido em 1.933 processos sem leitura, 2.405 delas nacionais (140001/086007/2025: retido na nota, pago pelo bruto).
_RE_NAC_TOTAIS = re.compile(r"VALOR\s+TOTAL\s+DA\s+NFS-?e\b(.{0,900}?)(?:TOTAIS\s+APROX|INFORMA[ÇC][ÕO]ES\s+COMPLEMENT|\Z)"
                            r"|Total\s+de\s+Reten[çc][ãa]o\s+Valor\s+Total\s+do\s+CBS(.{0,400}?)(?:INFORMA[ÇC][ÕO]ES\s+COMPLEMENT|\Z)", re.I | re.S)
_RE_NAC_MUNICIPAL = re.compile(r"(?:TRIBUTA[ÇC][ÃA]O\s+MUNICIPAL|QUALQUER\s+NATUREZA)(.{0,1800}?)TRIBUTA[ÇC][ÃA]O\s+(?:FEDERAL|NACIONAL)", re.I | re.S)
_RE_NAC_FEDERAIS = tuple((n, re.compile(r + r"\s*\n\s*R\$\s*(" + _MOEDA + ")", re.I)) for n, r in (
    ("IRRF", r"\bIRRF"), ("INSS", r"Contribui[çc][ãa]o\s+Previdenci[áa]ria\s*-\s*Retida"), ("PIS_COFINS_CSLL", r"Contribui[çc][õo]es\s+Sociais\s*-\s*Retidas")))


def _iss_do_bloco(bloco: str) -> set[tuple[float, float, float]]:
    """(base, alíquota, ISS) impressos no bloco em que base × alíquota = ISS."""
    vals = {_num(x) for x in re.findall(_MOEDA, bloco)}
    aliqs = {float(x.replace(",", ".")) for rx in (r"(?<![\d.,])(\d{1,2}(?:[.,]\d{1,4})?)\s*%", r"%\s*(\d{1,2}[.,]\d{1,4})(?![\d.,])") for x in re.findall(rx, bloco)}
    return {(b, a, i) for b in vals for a in aliqs for i in vals if 0 < i < b and _iss_confere(b, a, i)}


def _nacional(texto: str) -> list[dict]:
    out, ini = [], 0
    for m in _RE_NAC_TOTAIS.finditer(texto):
        seg, ini = texto[ini:m.end()], m.end()
        mun = _RE_NAC_MUNICIPAL.findall(seg)
        if not re.search(r"Retido\s+pelo\s+Tomador", seg, re.I):
            continue
        blocos = [re.split(r"BC\s+ISSQN", mun[-1], flags=re.I)[-1], mun[-1]] if mun and re.search(r"Retido\s+pelo\s+Tomador", mun[-1], re.I) else []
        # a descrição do serviço cita «4,8% de IR», que também fecha a conta: primeiro só o que vem depois de «BC ISSQN»; a
        # página inteira é o último recurso (o OCR lê a nota em colunas)
        iss_de = next((c for b in (*blocos, seg) if (c := _iss_do_bloco(b))), set())
        if len({i for _, _, i in iss_de}) != 1:
            continue
        base, aliq, iss = max(iss_de)
        tot = {_num(x) for x in re.findall(_MOEDA, m.group(1) or m.group(2))}
        bruto = max(tot | {base})
        # v1 imprime só as retenções federais; v2 e ISSnet, a soma com o ISS. O líquido e a retenção têm de estar os dois na nota
        fecha = {(round(r - (iss if com_iss else 0), 2), q) for q in tot for r in tot | {0.0} for com_iss in (True, False)
                 if q > bruto / 2 and abs(bruto - r - (0 if com_iss else iss) - q) <= 0.011 and r - (iss if com_iss else 0) > -0.011}
        if len(fecha) != 1:
            continue
        fed, liq = fecha.pop()
        comps = {n: _num(x.group(1)) for n, rx in _RE_NAC_FEDERAIS if (x := rx.search(seg))}
        if abs(sum(comps.values()) - fed) > 0.02:
            comps = {"retencoes_federais_nf": fed}
        mn = re.search(r"N[úu]mero\s+da\s+(?:NFS-?e|Nota\s+Fiscal)\s*\n\s*(\d+)", seg, re.I)
        out.append(_nf("nacional", mn.group(1) if mn else None, bruto, iss, aliq, True, comps, liq, seg))
    return out


# Leitor por RÓTULOS, para os municípios sem leitor próprio (Caxias NFeI, GestãoISS, GISS, São Paulo, Paracambi, visualizador da nacional). Cada sistema arruma
# os campos de um jeito, mas todos imprimem rótulo e valor: uma fila de rótulos seguida de uma fila de valores casa na ordem. A prova continua sendo a conta.
_ROTULOS = (
    ("iss_ret", r"(?:VALOR\s+|VL\.?\s*)?ISS(?:QN)?\s+RETIDO(?:\s+PELO\s+TOMADOR)?"),
    ("proprio", r"(?:PIS|COFINS)\s*-\s*(?:D[ÉE]BITO|AL[ÍI]QUOTA|VALOR\s+DO\s+IMPOSTO)[^\n]{0,30}"),        # contribuição da própria empresa, não retenção
    ("PIS", r"(?<!/)\bPIS(?:/PASEP)?\b(?!\s*/)"), ("COFINS", r"(?<!/)\bCOFINS\b(?!\s*/)"), ("CSLL", r"(?<!/)\bCSLL\b|CONTRIBUI[ÇC][ÕO]ES\s+SOCIAIS\s*-\s*RETID[AO]S"),
    ("INSS", r"\bINSS\b|RETIDO\s+CP\b|\bCP\s+RETIDO|CONTRIB(?:UI[ÇC][ÃA]O|\.)\s+PREVIDENCI[ÁA]RIA\s*-\s*RETIDA"), ("IRRF", r"\bIRRF\b|\bIR\b"),
    ("OUTRAS", r"OUTRAS\s+RETEN[ÇC][ÕO]ES(?!\s*:?\s*\n\s*PIS)"),
    ("bruto", r"(?:VALOR|VL\.?)\s+(?:TOTAL\s+)?D[AEO]'?S?\s*(?:OPERA[ÇC][ÃA]O\s*/\s*)?SERVI[ÇC]OS?|(?:VALOR|VL\.?)\s*SERVI[ÇC]OS|VALOR\s+(?:TOTAL|BRUTO)\s+DA\s+NOTA(?:\s+FISCAL)?|VALOR\s+DA\s+OPERA[ÇC][ÃA]O\s*/\s*SERVI[ÇC]O"),
    ("liquido", r"(?:VALOR|VL\.?)\s+L[ÍI]QUIDO(?:\s+DA\s+N(?:FS-?E|OTA(?:\s+FISCAL)?))?"),
    ("iss", r"(?:VALOR|VL\.?)\s+(?:DO\s+)?ISS(?:QN)?\b|ISSQN\s+APURADO|(?<!AL[ÍI]QUOTA )(?<!C[ÁA]LCULO )\bISS\b(?=\s*\(R)"),
    ("x", r"DEDU[ÇC][ÕO]ES(?:\s+DA\s+BASE)?|DESC(?:ONTO|\.)\s*(?:IN)?COND(?:ICIONA(?:DO|L)|\.)|(?:BASE\s+DE\s+C[ÁA]LCULO|BC)(?:\s+(?:DO\s+)?ISS(?:QN)?)?|AL[ÍI]QUOTA(?:\s+(?:ISS|APLICADA))?"
          r"|(?:TOTAL\s+DAS\s+)?RETEN[ÇC][ÕO]ES\s+FEDERAIS(?=[\s:()R$]*\d)|TOTAL\s+DAS\s+RETEN[ÇC][ÕO]ES|CR[ÉE]DITO|\bIPI\b"),
)
_RE_FICHA = re.compile("|".join(f"(?P<{n}>{r})" for n, r in _ROTULOS) + r"|(?P<valor>(?<![\d.,])(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2,4}(?![\d,])|\*{3,}|(?<=[\s$])-{1,3}(?=\s*(?:\n|$)))", re.I)
_RE_CABECALHO = re.compile(r"(?=Identifica[çc][ãa]o\s+da\s+NFS-e\b)|(?=NOTA\s+FISCAL\s+(?:DE\s+SERVI[ÇC]OS\s+)?ELETR[ÔO]NICA)|(?=DANFSe\s+v)|(?=CHAVE\s+DE\s+ACESSO\s+DA\s+NFS-e\s*\n)", re.I)
_RE_TOMADOR_RETEM = re.compile(r"(?<!ISSQN )(?<!ISS )(?<!imposto )Retido\s+pelo\s+Tomador\b(?!\s*\?)|ser[áa]\s+RETIDO\s+pelo\s+Tomador", re.I)
_RE_TOMADOR_NAO_RETEM = re.compile(r"\bISS(?:QN)?\s+RETIDO\s*[:?]?\s*N[ãa]o\b|\(\s*\)\s*Sim\s*\(\s*X\s*\)\s*N[ãa]o|\bISS(?:QN)?\b[^\n]{0,20}\bN[ãa]o\s+Retido\b|ISS\s+A\s+RECOLHER", re.I)
_FEDERAIS = ("PIS", "COFINS", "CSLL", "INSS", "IRRF", "OUTRAS")


def _casar_rotulos(seg: str) -> dict[str, list[float | None]]:
    """{rótulo: [valores]}: cada fila de k rótulos casa com os k primeiros valores seguintes; «*****» e «-» são None."""
    out, fila, vals, fim = defaultdict(list), [], [], 0
    fichas = [(m.lastgroup, m.group(), m.start(), m.end()) for m in _RE_FICHA.finditer(seg)] + [("fim", "", 0, 0)]
    for tipo, s, ini, pos in fichas:
        if tipo == "valor":
            if not (vals and len(vals) >= len(fila) and re.search(r"[A-Za-zÀ-ú]{3}", seg[fim:ini])):        # depois de texto corrido, já não é coluna
                vals.append(_num(s) if s[0].isdigit() else None)
                fim = pos
            continue
        if vals:
            if len(vals) == 1:
                fila = fila[-1:]                                            # valor solto é do rótulo que está colado nele
            if fila and len(vals) >= len(fila):
                for r, v, w in zip(fila, vals, vals[len(vals) - len(fila):]):
                    if r == "iss_ret" and bool(v) != bool(w):               # sobra valor: um rótulo se perdeu no OCR e a coluna pode ser outra
                        continue
                    out[r].append(v)
            fila, vals = [], []
        fila.append(tipo)
    return out


def _rotulos(texto: str) -> list[dict]:
    out = []
    for seg in _RE_CABECALHO.split(texto):
        r = _casar_rotulos(seg)
        zero = bool(r["iss_ret"]) and not any(r["iss_ret"])
        pos = bool(_RE_TOMADOR_RETEM.search(seg)) or any(r["iss_ret"])
        if pos == (zero or bool(_RE_TOMADOR_NAO_RETEM.search(seg))):       # calada ou contraditória
            continue
        comps = {k: v for k in _FEDERAIS if (v := next((x for x in reversed(r[k]) if x), None))}
        vals = {_num(x) for x in re.findall(_MOEDA, seg)}
        campo = {*r["iss"], *r["iss_ret"]}
        conta = {c for c in _iss_do_bloco(seg) | _iss_por_campo(vals, campo) if c[2] >= 1} if pos else {(0.0, None, 0.0)}
        conta = {c for c in conta if c[2] in campo} or conta
        # só PIS, COFINS e CSLL podem sobrar da conta: alguns municípios imprimem ali a contribuição da própria empresa
        subs = [s for k in range(len(comps), -1, -1) for s in itertools.combinations(comps, k) if not {"INSS", "IRRF", "OUTRAS"} & (set(comps) - set(s))]
        fecha = {}
        for base, aliq, iss in sorted(conta, key=lambda c: -c[0]):
            for b in sorted({v for v in r["bruto"] if v and v > base} | ({base} if pos else set()), reverse=True):
                achou = next(((q, s) for s in subs for q in vals if abs(b - sum(comps[c] for c in s) - iss - q) <= 0.011), None)
                if achou and iss not in fecha:
                    fecha[iss] = (b, aliq, *achou)
        if len(fecha) == 1:
            (iss, (bruto, aliq, liq, sub)), = fecha.items()
            comps = {c: comps[c] for c in sub}
        elif fecha or any(r["liquido"]) or re.search(r"L[ÍI]QUIDO[^\d]{0,40}" + _MOEDA, seg, re.I) or len({i for *_, i in conta}) != 1:
            continue
        else:                                                                                # a nota não imprime o líquido: só com o ISS no campo dele
            base, aliq, iss = max(conta, key=lambda c: c[0])
            bruto, liq = max([v for v in r["bruto"] if v] + [base]), None
            if not bruto or (pos and iss not in campo):
                continue
        mn = re.search(r"N[úu]mero\s+da\s+(?:NFS-?e|Nota(?:\s+Fiscal)?)\s*:?\s*(\d+)\b", seg, re.I)
        out.append(_nf("rotulos", mn.group(1).lstrip("0") if mn else None, bruto, iss or 0.0, aliq, pos, comps, liq, seg))
    return out


def _iss_por_campo(vals: set[float], campo: set) -> set[tuple[float, float, float]]:
    """Alíquota sem «%» ao lado: só vale a conta que dá o ISS do próprio campo."""
    return {(b, a, i) for i in campo if i for b in vals for a in vals if b > i and _iss_confere(b, a, i)}


# Reserva (01/01/2027), para o layout que nenhum leitor reconhece: a nota AFIRMA a retenção, o ISS vem rotulado e é base impressa × alíquota legal.
_RE_ISS_ROTULADO = re.compile(r"(?:Valor d[oe] ISS\w*(?: \(R\$\))?|ISS(?:QN)?\s+Retido|ISSQN\s+Apurado|ISSQN\s+RETEN[ÇC][ÃA]O\s+CORRENTE|RETEN[ÇC][ÃA]O\s+DE\s+ISS\b[^\n]{0,40}VALOR)"
                              r"(?:\s*\(\d,\d{1,4}\s*%\))?[^\d\n]{0,15}\n?\s*[^\d\n]{0,8}(" + _MOEDA + ")", re.I)
# linha da tabela: base, alíquota e, adiante, o produto; só sob cabeçalho de ISS sem COFINS no meio (3% também é a alíquota dela)
_RE_BASE_ALIQ = re.compile(r"\bISS(?:(?!COFINS).){0,250}?(" + _MOEDA + r")\s+([2-5],\d{2})(?:\d\d)?\b(?:(?!COFINS).){0,90}", re.I | re.S)
_RE_LINHA_ISS = re.compile(r"(" + _MOEDA + r")[^\d\n]{0,4}\s([2-5],\d{2})[^\d\n]{0,4}\s+(" + _MOEDA + ")")
_RE_AFIRMA_RETIDO = re.compile(r"ISS\s+RETIDO\s+NA\s+FONTE\s+PELO\s+TOMADOR|Retido\s+pelo\s+Tomador(?!\s*[:?]\s*N[ãa]o)|\(-\)\s*ISSQN\s+Retido", re.I)
_ALIQUOTAS = (5.0, 4.5, 4.0, 3.5, 3.0, 2.5, 2.0)


def _pela_conta(texto: str) -> list[dict]:
    texto = re.sub(r"\b[1Il][5Ss8][5Ss8](?=QN|\b)", "ISS", texto)            # OCR: «155 Retido», «Valor do I55»
    if not _RE_AFIRMA_RETIDO.search(texto) or _RE_TOMADOR_NAO_RETEM.search(texto):
        return []
    impressos = {_num(x) for x in re.findall(_MOEDA, texto)}
    bases = impressos | ({round(v / 2, 2) for v in impressos} if re.search(r"\b50(?:,00)?\s*%", texto) else set())      # construção: base de 50%
    lidos, rotulados = {}, {_num(x) for x in _RE_ISS_ROTULADO.findall(texto)}
    for m in () if rotulados - {0.0} else _RE_BASE_ALIQ.finditer(texto):
        rotulados |= {v for v in map(_num, re.findall(_MOEDA, m.group(0))) if abs(_num(m.group(1)) * _num(m.group(2)) / 100 - v) <= 0.015}
    todos = [_num(x) for x in re.findall(_MOEDA, texto)]
    for b, al, v in () if rotulados - {0.0} else _RE_LINHA_ISS.findall(texto):
        certo = _fmt(round(_num(b) * _num(al) / 100 - 0.004, 2))             # as prefeituras truncam o centavo
        # um algarismo trocado pelo OCR: vale a conta, se a base é o total impresso mais de uma vez
        if len(certo) == len(v) and sum(x != y for x, y in zip(certo, v)) == 1 and todos.count(_num(b)) > 1:
            rotulados.add(_num(certo))
    for iss in rotulados:
        for al in _ALIQUOTAS:
            bs = [b for b in bases if iss >= 1 and abs(b * al / 100 - iss) <= 0.015]
            if bs:
                dobro = [v for v in impressos if any(abs(v - 2 * b) <= 0.02 for b in bs)]
                lidos[iss] = (max(dobro or [b for b in bs if b in impressos], default=None), al)
                break
    if len(lidos) != 1 or None in next(iter(lidos.values())):                       # duas notas no mesmo texto: não se escolhe
        return []
    (iss, (bruto, al)), = lidos.items()
    ml = re.search(r"L[íi]quido[^\d\n]{0,40}\n?[^\d\n]{0,8}(" + _MOEDA + ")", texto, re.I)
    liq = _num(ml.group(1)) if ml else None
    if liq is not None and not bruto / 2 <= liq <= bruto - iss + 0.05:      # coluna trocada: outro valor sob o rótulo do líquido
        liq = None
    resto = round(bruto - iss - liq, 2) if liq else 0.0
    partes = sorted(v for v in impressos if 0 < v <= resto + 0.05)[-24:]
    if abs(resto) > 0.05 and not any(abs(sum(c) - resto) <= 0.05 for k in range(1, 5) for c in itertools.combinations(partes, k)):
        return []                                                   # o líquido impresso não fecha com as retenções impressas
    return [_nf("pela_conta", None, bruto, iss, al, True, {"retencoes_federais_nf": resto} if resto > 0.05 else {}, liq, texto[:4000])]


def extrair_nfs(texto: str) -> list[dict]:
    """NFs de serviço lidas e conferidas num texto. Formato que não fecha a própria conta não entra."""
    texto = re.sub(r"(?<=\d),(?=\d{3},\d{2}(?!\d))", ".", texto)              # OCR: «19,379,26»
    for f in (_danfse, _futurize, _issnet, _issnet2, _issnet_ocr, _mage, _govbr, _nacional):
        r = f(texto)
        if r:
            return r
    return _carioca(texto) or _rotulos(texto) or _pela_conta(texto)


# Prova de que o ISS foi RECOLHIDO por alguém (o prestador com guia própria, ou o Estado em PD de retenção): rebaixa a
# PENDENTE. Medido em 18/11/2026: Construverde/Brasform/RJL2/Ctesa juntam "Guia de ISS e comp. pagto" ("IMPOSTO ISS PAG
# ANTECIPADO REF NF 4732") — o prestador recolheu e o Estado reembolsou na OB: sem dano. Só TÍTULO do documento ou
# CONTEÚDO de guia contam: o e-mail de faturamento da SEEDUC PEDE "comprovante de pagamento de ISS" no checklist, e
# pedir não é provar (AGILE, 22 processos com o checklist e nenhuma guia nos autos).
_RE_TITULO_GUIA_ISS = re.compile(
    r"guia\W{0,3}(?:d[eo]\W{1,3})?iss|\bdarm\b|comp\w*\W{1,3}(?:d[eo]\W{1,3})?(?:pag\w*|recolh\w*)\W{1,3}(?:d[eo]\W{1,3})?iss"
    r"|programa[çc][ãa]o\W{1,3}de\W{1,3}desembolso.{0,60}\biss", re.I)
_RE_CONTEUDO_GUIA_ISS = re.compile(
    r"Documento\s+de\s+Arrecada[çc][ãa]o\s+(?:de\s+Receitas\s+)?Municipa|ISSQN\s+RETEN[ÇC][ÃA]O\s+CORRENTE"
    r"|IMPOSTO\s+ISS\s+PAG|Tipo\s+de\s+Reten[çc][ãa]o\s*\n\s*ISS"
    # A PRÓPRIA NF declara que o prestador recolhe por ordem judicial, apesar do "ISSQN RETIDO Sim" do sistema
    # emissor (Scalle × EMOP, 330003/002539/2024: "ISS a ser recolhido no município de execução das obras pelo
    # Prestador devido a Decisão Judicial"). Não é guia, mas é explicação inocente declarada → PENDENTE.
    r"|recolhid\w*\s+no\s+munic[íi]pio.{0,80}?pelo\s+Prestador.{0,20}?Decis[ãa]o\s+Judicial", re.I | re.S)


def provas_de_recolhimento(docs: list[tuple[str, str, str]]) -> list[str]:
    """[(arquivo, título, texto)] → evidências literais de guia/DARM/PD de ISS nos autos."""
    out = []
    for arq, tit, txt in docs:
        m = _RE_TITULO_GUIA_ISS.search(tit) or _RE_TITULO_GUIA_ISS.search(Path(arq).name.replace("_", " "))
        m = m or _RE_CONTEUDO_GUIA_ISS.search(txt)
        if m:
            out.append(f"{arq}: «{' '.join(m.group(0).split())}»")
    return out


def nf_menciona_iss_retido(texto: str) -> bool:
    """Para a cobertura: o texto fala em ISS retido pelo tomador (lido ou não)."""
    return bool(_RE_RETIDO_TOMADOR.search(texto) or re.search(
        r"Retido pelo Tomador(?!\s*[:?]\s*N[ãa]o)|ISSQN Retido.{0,300}?\bSim\b|ISS Retido \(R\$\)", texto, re.I | re.S))


# ───────────────────────────── decisão (pura, testável) ─────────────────────────────

def _somas_federais(nfs: list[dict]) -> list[tuple[float, tuple[str, ...]]]:
    """Σ de cada subconjunto de NOMES de retenção federal (o mesmo tratamento para todas as NFs do conjunto)."""
    nomes = sorted({k for n in nfs for k in n["componentes"]})
    out = []
    for r in range(len(nomes) + 1):
        for sub in itertools.combinations(nomes, r):
            out.append((sum(n["componentes"].get(k, 0.0) for n in nfs for k in sub), sub))
    return out


def decidir(nfs: list[dict], obs_prestador: list[dict], obs_terceiros: list[dict],
            provas: list[str] | None = None) -> dict:
    """Um conjunto de NFs (todas do mesmo prestador) × as OB pagas ao prestador que as quitam.

    Devolve {classe, estado, motivo, w, iss, subconjunto}. classe ∈ ISS_NAO_RETIDO | RETIDO | INDISPONIVEL |
    FORA_DO_DOMINIO. estado ∈ VERIFICADO | PENDENTE | INDISPONÍVEL."""
    if not nfs:
        return {"classe": "INDISPONIVEL", "estado": "INDISPONÍVEL", "motivo": "nenhuma NF lida"}
    if any(n["iss_retido_tomador"] is not True for n in nfs):
        return {"classe": "FORA_DO_DOMINIO", "estado": "INDISPONÍVEL",
                "motivo": "a NF não manda o tomador reter o ISS (o prestador recolhe)"}
    if not obs_prestador:
        return {"classe": "INDISPONIVEL", "estado": "INDISPONÍVEL", "motivo": "sem OB paga ao prestador no processo"}
    tol = TOL_POR_NF * len(nfs)
    bruto = sum(n["bruto"] for n in nfs)
    iss = round(sum(n["iss"] for n in nfs), 2)
    ob = round(sum(o["valor"] for o in obs_prestador), 2)
    w = round(bruto - ob, 2)
    base = {"w": w, "iss": iss, "bruto": round(bruto, 2), "ob": ob, "tolerancia": round(tol, 2)}
    if iss <= ISS_MIN_X_TOL * tol:
        return {**base, "classe": "INDISPONIVEL", "estado": "INDISPONÍVEL", "motivo": "ISS menor que a margem de arredondamento"}
    somas = _somas_federais(nfs)
    sem = [sub for s, sub in somas if abs(w - s) <= tol]
    com = [sub for s, sub in somas if abs(w - s - iss) <= tol]
    if sem and com:
        return {**base, "classe": "INDISPONIVEL", "estado": "INDISPONÍVEL",
                "motivo": "a conta fecha com e sem o ISS (ambíguo)"}
    if com:
        return {**base, "classe": "RETIDO", "estado": "VERIFICADO", "subconjunto": list(com[0]),
                "motivo": "OB = bruto − retenções federais − ISS: o ISS foi retido"}
    if not sem:
        return {**base, "classe": "INDISPONIVEL", "estado": "INDISPONÍVEL",
                "motivo": "a OB não fecha com a NF (pagamento parcial, glosa ou outra NF)"}
    r = {**base, "classe": "ISS_NAO_RETIDO", "subconjunto": list(sem[0]),
         "motivo": "OB = bruto − " + (" − ".join(sem[0]) if sem[0] else "nada") + ": o ISS foi pago ao prestador"}
    if provas:
        return {**r, "estado": "PENDENTE", "provas_recolhimento": provas[:5],
                "motivo": r["motivo"] + "; os autos trazem guia/DARM/PD de ISS — o ISS pode ter sido recolhido (sem dano)"}
    if obs_terceiros:
        return {**r, "estado": "PENDENTE",
                "motivo": r["motivo"] + "; há OB a outro credor no mesmo processo/NL — conferir se é o recolhimento do ISS"}
    return {**r, "estado": "VERIFICADO"}


def _casar(nfs: list[dict], obs: list[dict], terceiros: list[dict], provas: list[str] | None = None) -> list[dict]:
    """Casa NFs com OB. 1º o processo inteiro (todas as NFs × todas as OB); se não fecha, NF a NF contra cada NL."""
    if not nfs:
        return []
    tudo = decidir(nfs, obs, terceiros, provas)
    if tudo["classe"] in ("ISS_NAO_RETIDO", "RETIDO") or len(nfs) == 1 and len({o.get("nl") for o in obs}) <= 1:
        return [{**tudo, "nfs": nfs, "obs": obs}]
    por_nl = defaultdict(list)
    for o in obs:
        por_nl[o.get("nl") or o["numero_ob"]].append(o)
    out, usadas = [], set()
    for n in nfs:
        achou = None
        for nl, grupo in por_nl.items():
            if nl in usadas:
                continue
            ter = [t for t in terceiros if not t.get("nl") or t.get("nl") == nl or t.get("so_processo")]
            d = decidir([n], grupo, ter, provas)
            if d["classe"] in ("ISS_NAO_RETIDO", "RETIDO"):
                achou = {**d, "nfs": [n], "obs": grupo}
                usadas.add(nl)
                break
        if achou is None:
            achou = _casar_subconjunto(n, [o for nl, g in por_nl.items() if nl not in usadas for o in g],
                                       terceiros, provas)
            if achou:
                usadas |= {o.get("nl") or o["numero_ob"] for o in achou["obs"]}
        out.append(achou or {**decidir([n], [], []), "motivo": "nenhuma OB/NL do processo fecha com esta NF",
                             "classe": "INDISPONIVEL", "estado": "INDISPONÍVEL", "nfs": [n], "obs": []})
    return out


MAX_OB_SUBCONJUNTO = 14     # 2^14 combinações no pior caso — acima disso não se tenta (INDISPONÍVEL)
MAX_TAM_SUBCONJUNTO = 5


def _casar_subconjunto(n: dict, obs: list[dict], terceiros: list[dict], provas: list[str] | None) -> dict | None:
    """A NF paga em parcelas lançadas em NL DIFERENTES (Scalle × EMOP, SEI-330003/002626/2024: NF 1002000 quitada por
    3 OB de 3 NL, e a vinculação por `ob_processo` trouxe também a 2024OB03306 de outra medição). Procura o MENOR
    subconjunto de OB cuja soma fecha a NF em `decidir`; a OB de outra medição não entra porque a soma deixa de fechar.
    Dois subconjuntos mínimos com classes diferentes → ambíguo, None."""
    if not obs or len(obs) > MAX_OB_SUBCONJUNTO:
        return None
    for k in range(1, min(MAX_TAM_SUBCONJUNTO, len(obs)) + 1):
        achados = []
        for comb in itertools.combinations(obs, k):
            nls = {o.get("nl") for o in comb}
            ter = [t for t in terceiros if not t.get("nl") or t.get("nl") in nls or t.get("so_processo")]
            d = decidir([n], list(comb), ter, provas)
            if d["classe"] in ("ISS_NAO_RETIDO", "RETIDO"):
                achados.append({**d, "nfs": [n], "obs": list(comb)})
        if achados:
            if len({a["classe"] for a in achados}) > 1:
                return None
            return achados[0]
    return None


# ───────────────────────────── leitura do acervo e do SIAFE ─────────────────────────────

def processo_sei(pasta: Path) -> str | None:
    m = re.fullmatch(r"(\d{6})_(\d{6})_(\d{4})", pasta.name)
    return f"SEI-{m[1]}/{m[2]}/{m[3]}" if m else None


def ler_nfs_do_processo(pasta: Path) -> tuple[list[dict], int, list[str]]:
    """(NFs lidas e deduplicadas, nº de documentos que falam em ISS retido pelo tomador mas não foram lidos,
    provas de recolhimento de ISS nos autos — só lidas se houver NF de ISS retido).
    Só documentos DECLARADOS no manifesto (a pasta pode ter órfãos de outra captura)."""
    from compliance_agent.sei import acervo_texto as A
    try:
        man = json.loads((pasta / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], 0, []
    vistos, valores, sem_numero, nfs, nao_lidos = set(), set(), set(), [], 0
    for d in man.get("docs") or []:
        if not isinstance(d, dict) or not d.get("texto"):
            continue
        if not (RE_DOC_NF.search(str(d.get("titulo") or "")) or RE_DOC_NF.search(Path(str(d["texto"])).name)):
            continue
        try:
            t = A.ler(pasta, d)
        except OSError:
            continue
        if _RE_SEM_EFEITO.search(str(d.get("titulo") or "")) or _RE_CARIMBO_CANCELADA.search(t):
            continue
        lidas = extrair_nfs(t)
        if not lidas and nf_menciona_iss_retido(t):
            nao_lidos += 1
        for n in lidas:
            chave = (n["numero"], n["bruto"], n["iss"]) if n["numero"] else (None, n["bruto"], n["iss"])
            valor = (n["bruto"], n["iss"])
            if chave in vistos or (not n["numero"] and valor in valores):
                continue
            if n["numero"] and valor in sem_numero:       # outra via da nota que já entrou sem número
                sem_numero.discard(valor)
                vistos.add(chave)
                continue
            vistos.add(chave)
            valores.add(valor)
            if not n["numero"]:
                sem_numero.add(valor)
            nfs.append({**n, "documento": f"{pasta.name}/{d['texto']}", "titulo_sei": str(d.get("titulo") or "")[:160]})
    provas: list[str] = []
    if any(n["iss_retido_tomador"] for n in nfs):
        docs = []
        for d in man.get("docs") or []:
            if isinstance(d, dict) and d.get("texto"):
                try:
                    docs.append((str(d["texto"]), str(d.get("titulo") or ""), A.ler(pasta, d)))
                except OSError:
                    continue
        provas = provas_de_recolhimento(docs)
    return nfs, nao_lidos, provas


_COLS_OB = "numero_ob, ug_emitente, data_emissao, nl, credor, nome_credor, valor, exercicio, processo"


def _obs_dos_processos(con, processos: list[str]) -> dict[str, list[dict]]:
    """OB PAGA ao processo pelas camadas de `ob_processo` (nº exato/normalizado + NL/PD/OB juntadas nos autos).
    19/11/2026: o `processo IN (…)` literal perdia a OB com `processo` vazio (2021–2023) ou grafado "…/23", e
    somava a OB devolvida pela GD e a reemitida — o W da NF fechava contra o dobro. Aqui `valor` = valor EFETIVO
    (pago − devolvido); OB devolvida por inteiro não entra. Todo processo daqui tem pasta no acervo: autos=True."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    pago = obs_por_processo(con, processos, autos=True, so_pagos=True)
    out = defaultdict(list)
    meta: dict[tuple[str, str], tuple] = {}
    pares = sorted({(o["numero_ob"], o["ug"]) for d in pago.values() for o in d["obs"]})
    for i in range(0, len(pares), 500):
        lote = sorted({ob for ob, _ in pares[i:i + 500]})
        q = (f"SELECT numero_ob, ug_emitente, nome_credor, exercicio FROM ob_orcamentaria_siafe "
             f"WHERE numero_ob IN ({','.join('?' * len(lote))}) AND {_ob_paga(con)}")
        for ob, ug, nome, ex in con.execute(q, lote):
            meta[(ob, ug)] = (nome, ex)
    for sei in processos:
        for o in (pago.get(chave_processo(sei) or "") or {}).get("obs", []):
            if o["valor_efetivo"] <= 0:
                continue
            nome, ex = meta.get((o["numero_ob"], o["ug"]), ("", None))
            out[sei].append({"numero_ob": o["numero_ob"], "ug_emitente": o["ug"], "data_emissao": o["data"],
                             "nl": o["nl"], "credor": o["credor"], "nome_credor": nome, "valor": o["valor_efetivo"],
                             "exercicio": ex, "processo": o["processo_siafe"], "via": o["via"]})
    return out


def _obs_terceiros_por_nl(con, chaves: set[tuple[str, str]]) -> dict[tuple[str, str], list[dict]]:
    """OB paga a OUTRO credor na mesma NL (mesma UG), fora do processo — a retenção pode sair assim."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    out = defaultdict(list)
    nls = sorted({nl for nl, _ in chaves if nl})
    for i in range(0, len(nls), 500):
        lote = nls[i:i + 500]
        q = f"SELECT {_COLS_OB} FROM ob_orcamentaria_siafe WHERE nl IN ({','.join('?' * len(lote))}) AND {_ob_paga(con)}"
        for r in con.execute(q, lote):
            d = dict(zip([c.strip() for c in _COLS_OB.split(",")], r))
            if (d["nl"], d["ug_emitente"]) in chaves:
                out[(d["nl"], d["ug_emitente"])].append(d)
    return out


def avaliar_processo(sei: str, nfs: list[dict], obs: list[dict], obs_nl: dict | None = None,
                     provas: list[str] | None = None) -> list[dict]:
    """Agrupa as NFs por prestador (CNPJ do credor da OB impresso na NF) e decide cada grupo."""
    obs_nl = obs_nl or {}
    credores = {o["credor"] for o in obs if o.get("credor")}
    res = []
    for cred in sorted(credores):
        raiz = re.sub(r"\D", "", cred)[:8]
        if len(raiz) < 8:
            continue
        do_cred = [n for n in nfs if raiz in n["_digitos"]]
        if not do_cred:
            continue
        obs_p = [o for o in obs if o["credor"] == cred]
        ter = [{**o, "so_processo": True} for o in obs if o["credor"] != cred]
        for o in obs_p:
            ter += [t for t in obs_nl.get((o.get("nl"), o.get("ug_emitente")), []) if t["credor"] != cred
                    and t["numero_ob"] not in {x["numero_ob"] for x in ter}]
        retidas = [n for n in do_cred if n["iss_retido_tomador"]]
        for r in _casar(retidas, obs_p, ter, provas) if retidas else []:
            res.append(_registro(sei, cred, obs_p, r, ter))
        for n in do_cred:
            if not n["iss_retido_tomador"]:
                d = decidir([n], obs_p, ter)
                res.append(_registro(sei, cred, obs_p, {**d, "nfs": [n], "obs": []}, ter))
    return res


def _registro(sei, cred, obs_p, r, ter) -> dict:
    nome = next((o["nome_credor"] for o in obs_p if o.get("nome_credor")), "")
    ugs = sorted({o["ug_emitente"] for o in (r.get("obs") or obs_p)})
    return {
        "processo": sei, "credor": cred, "nome_credor": nome, "ug": ugs[0] if len(ugs) == 1 else ",".join(ugs),
        "classe": r["classe"], "estado": r["estado"], "motivo": r["motivo"],
        "iss_nao_retido": r.get("iss") if r["classe"] == "ISS_NAO_RETIDO" else 0.0,
        "bruto": r.get("bruto"), "ob": r.get("ob"), "w": r.get("w"), "iss": r.get("iss"),
        "subconjunto_federal": r.get("subconjunto"),
        "nfs": [{k: v for k, v in n.items() if not k.startswith("_")} for n in r["nfs"]],
        "obs": [{k: o[k] for k in ("numero_ob", "ug_emitente", "data_emissao", "nl", "valor")} for o in r.get("obs", [])],
        "obs_terceiros": [{k: o[k] for k in ("numero_ob", "nome_credor", "nl", "valor")} for o in ter][:10]
        if r["classe"] == "ISS_NAO_RETIDO" else [],
        "provas_recolhimento": r.get("provas_recolhimento", []),
    }


# ───────────────────────────── varredura e resumo ─────────────────────────────

def varrer(acervo: Path = ACERVO, db: Path = DB, so: str | None = None, workers: int = 1,
           limite: int | None = None) -> dict:
    pastas = sorted(p for p in acervo.iterdir() if p.is_dir() and processo_sei(p)) if not so else \
        [acervo / so.replace("SEI-", "").replace("/", "_")]
    pastas = pastas[:limite] if limite else pastas
    lidas: dict[str, list[dict]] = {}
    provas: dict[str, list[str]] = {}
    cobertura = defaultdict(int)
    if workers > 1:
        from multiprocessing import Pool
        with Pool(workers) as pool:
            leituras = pool.map(ler_nfs_do_processo, pastas, chunksize=32)
    else:
        leituras = map(ler_nfs_do_processo, pastas)
    for p, (nfs, nao, prv) in zip(pastas, leituras):
        cobertura["docs_iss_retido_nao_lidos"] += nao
        if nfs:
            lidas[processo_sei(p)] = nfs
            provas[processo_sei(p)] = prv
            cobertura["nfs_lidas"] += len(nfs)
            cobertura["nfs_lidas_iss_retido_tomador"] += sum(1 for n in nfs if n["iss_retido_tomador"])
            for n in nfs:
                cobertura[f"formato_{n['formato']}"] += 1
    cobertura["processos_com_nf_lida"] = len(lidas)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    obs = _obs_dos_processos(con, sorted(lidas))
    chaves = {(o["nl"], o["ug_emitente"]) for v in obs.values() for o in v if o.get("nl")}
    obs_nl = _obs_terceiros_por_nl(con, chaves)
    con.close()
    registros = []
    for sei, nfs in lidas.items():
        registros += avaliar_processo(sei, nfs, obs.get(sei, []), obs_nl, provas.get(sei))
    return {"gerado_em": datetime.now().isoformat(timespec="seconds"),
            "fonte": {"nf": "data/sei_arquivo/*/texto (documentos declarados no manifesto)",
                      "ob": "ob_orcamentaria_siafe, filtro cruzamentos_intel._ob_paga"},
            "parametros": {"tol_por_nf": TOL_POR_NF, "iss_min_x_tol": ISS_MIN_X_TOL, "aliquota": [ALIQ_MIN, ALIQ_MAX]},
            "cobertura": dict(cobertura), "registros": registros, **resumir(registros)}


def resumir(registros: list[dict]) -> dict:
    """Por fornecedor×UG e grupo de controle: os DEMAIS fornecedores da mesma UG com NF de ISS retido decidida."""
    forn = defaultdict(lambda: {"processos_nao_retido": set(), "processos_retido": set(), "iss_nao_retido": 0.0,
                                "bruto_nao_retido": 0.0, "pendentes": set(), "indisponiveis": 0, "nome": ""})
    contadas: set = set()   # COR-12: a mesma NF (credor, número, bruto) juntada em dois processos soma uma vez só
    for r in registros:
        f = forn[(r["ug"], r["credor"])]
        f["nome"] = r["nome_credor"]
        chaves = {(r["credor"], n.get("numero"), n.get("bruto")) for n in r.get("nfs") or []}
        if r["classe"] == "ISS_NAO_RETIDO" and r["estado"] == "VERIFICADO" and chaves and chaves <= contadas:
            continue
        contadas |= chaves if r["classe"] == "ISS_NAO_RETIDO" and r["estado"] == "VERIFICADO" else set()
        if r["classe"] == "ISS_NAO_RETIDO" and r["estado"] == "VERIFICADO":
            f["processos_nao_retido"].add(r["processo"])
            f["iss_nao_retido"] += r["iss"]
            f["bruto_nao_retido"] += r["bruto"]
        elif r["classe"] == "ISS_NAO_RETIDO":
            f["pendentes"].add(r["processo"])
        elif r["classe"] == "RETIDO":
            f["processos_retido"].add(r["processo"])
        elif r["classe"] == "INDISPONIVEL":
            f["indisponiveis"] += 1
    linhas = []
    for (ug, cred), f in forn.items():
        nr, rt = len(f["processos_nao_retido"]), len(f["processos_retido"] - f["processos_nao_retido"])
        if nr + rt + len(f["pendentes"]) == 0:
            continue
        outros = [(k, g) for k, g in forn.items() if k[0] == ug and k[1] != cred]
        c_nr = sum(len(g["processos_nao_retido"]) for _, g in outros)
        c_rt = sum(len(g["processos_retido"] - g["processos_nao_retido"]) for _, g in outros)
        c_forn = [g for _, g in outros if g["processos_nao_retido"] or g["processos_retido"]]
        linhas.append({
            "ug": ug, "credor": cred, "nome_credor": f["nome"],
            "processos_iss_nao_retido": nr, "processos_iss_retido": rt, "processos_pendentes": len(f["pendentes"]),
            "nfs_indisponiveis": f["indisponiveis"],
            "iss_nao_retido": round(f["iss_nao_retido"], 2), "bruto_nao_retido": round(f["bruto_nao_retido"], 2),
            "controle_ug": {"fornecedores_decididos": len(c_forn),
                            "fornecedores_com_nao_retido": sum(1 for g in c_forn if g["processos_nao_retido"]),
                            "processos_nao_retido": c_nr, "processos_retido": c_rt,
                            "taxa_nao_retido": round(c_nr / (c_nr + c_rt), 4) if c_nr + c_rt else None},
        })
    linhas.sort(key=lambda x: -x["iss_nao_retido"])
    por_ug = defaultdict(lambda: {"iss_nao_retido": 0.0, "processos": 0, "fornecedores": 0})
    for x in linhas:
        if x["processos_iss_nao_retido"]:
            u = por_ug[x["ug"]]
            u["iss_nao_retido"] = round(u["iss_nao_retido"] + x["iss_nao_retido"], 2)
            u["processos"] += x["processos_iss_nao_retido"]
            u["fornecedores"] += 1
    tot = {"processos_iss_nao_retido_verificado": sum(x["processos_iss_nao_retido"] for x in linhas),
           "fornecedores": sum(1 for x in linhas if x["processos_iss_nao_retido"]),
           "iss_nao_retido_verificado": round(sum(x["iss_nao_retido"] for x in linhas), 2),
           "processos_pendentes": sum(x["processos_pendentes"] for x in linhas),
           "processos_iss_retido": sum(x["processos_iss_retido"] for x in linhas)}
    return {"totais": tot, "por_fornecedor": linhas, "por_ug": dict(por_ug)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--processo")
    ap.add_argument("--saida", default=str(SAIDA))
    ap.add_argument("--sem-gravar", action="store_true")
    ap.add_argument("--workers", type=int, default=1, help="processos de leitura em paralelo (use no it-campo)")
    ap.add_argument("--acervo", default=str(ACERVO))
    ap.add_argument("--db", default=str(DB))
    a = ap.parse_args(argv)
    r = varrer(Path(a.acervo), Path(a.db), so=a.processo, workers=a.workers)
    if not a.sem_gravar and not a.processo:
        tmp = Path(a.saida).with_suffix(".tmp")
        tmp.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(a.saida)
    json.dump({k: r[k] for k in ("cobertura", "totais")}, sys.stdout, ensure_ascii=False, indent=1)
    print()
    for x in r["por_fornecedor"][:40]:
        if x["processos_iss_nao_retido"] or x["processos_pendentes"]:
            print(f"{x['ug']} {x['credor']} {x['nome_credor'][:40]:40} nr={x['processos_iss_nao_retido']} "
                  f"ret={x['processos_iss_retido']} pend={x['processos_pendentes']} ISS=R$ {_fmt(x['iss_nao_retido'])} "
                  f"controle={x['controle_ug']}")
    if a.processo:
        for reg in r["registros"]:
            print(json.dumps({k: v for k, v in reg.items() if k != "nfs"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
