# -*- coding: utf-8 -*-
"""Achado copiado que fala dos números do processo de ORIGEM (26/12/2026).

O documento comum a dois processos é julgado uma vez e o achado vai junto para o outro. O trecho vale nos dois; a descrição pode
citar a OB, a NE ou o TAC da origem como se fossem «deste processo»: 080002/023163/2026 dizia R$ 1.493.500,21 em OB, que são as OB
2026OB31544 e 2026OB31545 do 080002/020414/2026 (a dele é a 2026OB40527, de R$ 1.541.588,96). Só cai o que as bases oficiais dão à
origem, não dão ao destino e não está no documento comum: conta feita sobre o próprio documento continua valendo. Sem o texto do
documento, só cai o que é de pagamento (OB, NL, PD): valor e número de TAC, NE ou contrato podem estar escritos nele.

O TAC é diferente: a página do DOERJ publica vários, e o extrato do outro está mesmo no documento comum. O achado que só fala do TAC da
origem não é deste processo (080002/026804/2026 trazia o TAC 3392/2026, do HTO Baixada; o dele é o 3288/2026, do CEDI Lagos)."""
from __future__ import annotations

import re
import sqlite3

from compliance_agent.vigencia import so_digitos

_RX_VALOR = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})+,\d\d|\d+,\d\d)")
_RX_NUMERO = re.compile(r"\b20\d\d(?:NE|NL|OB|PD)\d{3,6}\b|\b\d{6}/\d{6}/20\d\d\b")
_RX_CORTADO = re.compile(r"R\$\s*(\d{3}|\d{1,3}(?:\.\d{3})+)\.?\s*$")     # descrição cortada no meio do número: «OB de R$ 671»
_RX_TAC = re.compile(r"\b(?:TACs?|Termo de Ajuste de Contas)\s*(?:n[ºo°.]*\s*)?(\d{1,5}/20\d\d)")


def _valor(t: str) -> float:
    return round(float(t.replace(".", "").replace(",", ".")), 2)


def _comeca_por(valores: set, pedaco: str) -> set:
    """Os valores que, escritos em reais, continuam o número cortado («671» → 671.821,74). O inteiro exato não conta como corte."""
    def escrito(v: float) -> str:
        return f"{v:,.2f}".translate(str.maketrans(",.", ".,"))
    return {v for v in valores if isinstance(v, float) and escrito(v).startswith((pedaco + ".", pedaco + ","))}


def oficiais(fonte: sqlite3.Connection, processo: str) -> dict:
    """{valores, numeros} que SIAFE, SIGA e DOERJ dão ao processo: OB paga (e o total), NL, PD, NE, contrato e TAC. `so_pagamento` =
    os que só vêm da OB; `tac` = nº e valor dos TAC."""
    from compliance_agent.ob_processo import chave_processo, obs_por_processo
    k = chave_processo(processo)
    d = (obs_por_processo(fonte, [processo], autos=True, so_pagos=True).get(k) if k else None) or {}
    valores, numeros = {round(float(d.get("total") or 0), 2)}, {processo}
    for o in d.get("obs") or []:
        valores |= {round(float(o.get(c) or 0), 2) for c in ("valor", "valor_efetivo")}
        numeros |= {str(o[c]) for c in ("numero_ob", "nl", "pd") if o.get(c)}
    pagos, outros, tac = valores | numeros - {processo}, {processo}, set()
    grafias = (processo, f"SEI-{processo}")
    for tabela, sql, args in (
            ("ne_siafe", "SELECT numero, valor FROM ne_siafe WHERE processo IN (?, ?)", grafias),
            ("contratos_siga", "SELECT NULL, valor_contrato FROM contratos_siga WHERE sei_norm = ?", (so_digitos(processo),)),
            ("doerj_tac", "SELECT 'TAC ' || numero_tac, valor FROM doerj_tac WHERE processo IN (?, ?)", grafias)):
        if fonte.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (tabela,)).fetchone():
            for n, v in fonte.execute(sql, args):
                numeros |= {str(n)} if n else set()
                valores.add(round(float(v or 0), 2))
                outros |= {str(n), round(float(v or 0), 2)}
                tac |= {str(n), round(float(v or 0), 2)} if tabela == "doerj_tac" else set()
    return {"valores": valores - {0.0}, "numeros": numeros, "so_pagamento": pagos - outros, "tac": tac - {0.0}}


def alheios(a: dict, origem: dict, destino: dict, texto: str | None = None) -> list[str]:
    """O que a descrição do achado copiado diz e é só da origem (`oficiais`), fora do trecho citado e do documento comum. Puro."""
    d = str(a.get("descricao") or "")
    termos = {f"TAC {n}": f"TAC {n}" for n in _RX_TAC.findall(d)}
    ditos = {_valor(v): f"R$ {v}" for v in _RX_VALOR.findall(d)} | termos
    do_outro = [ditos[x] for x in ditos if x in origem["tac"]]
    if do_outro and termos.keys() <= origem["tac"] and not ditos.keys() & (destino["valores"] | destino["numeros"]):
        return do_outro
    so_origem = (origem["valores"] - destino["valores"]) | (origem["numeros"] - destino["numeros"])
    if texto is None:
        so_origem &= origem["so_pagamento"]
    perto = "".join(f"{a.get('citacao') or ''} {texto or ''}".split())
    fora = [f"R$ {v}" for v in _RX_VALOR.findall(d) if _valor(v) in so_origem and v not in perto]
    fora += [n for n in _RX_NUMERO.findall(d) if n in so_origem and n not in perto]
    fora += [f"TAC {n}" for n in _RX_TAC.findall(d) if f"TAC {n}" in so_origem and n not in perto]
    if (m := _RX_CORTADO.search(d)) and _comeca_por(so_origem, m[1]) and not _comeca_por(destino["valores"], m[1]) \
            and not re.search(rf"(?<![\d.]){re.escape(m[1])}[.,]\d", perto):
        fora.append(f"R$ {m[1]}…")
    return list(dict.fromkeys(fora))


class Conferente:
    """`alheios` para muitos achados de um processo, com os números de cada processo lidos uma vez. `texto(doc_id)` só é
    chamado para o achado já suspeito: o documento comum não é reaberto à toa."""

    def __init__(self, fonte: sqlite3.Connection, processo: str, texto=None):
        self.fonte, self.processo, self.texto, self.memoria = fonte, processo, texto, {}

    def _de(self, processo: str) -> dict:
        if processo not in self.memoria:
            self.memoria[processo] = oficiais(self.fonte, processo)
        return self.memoria[processo]

    def __call__(self, a: dict, origem: str) -> list[str]:
        d = str(a.get("descricao") or "")
        if origem == self.processo or not any(rx.search(d) for rx in (_RX_VALOR, _RX_NUMERO, _RX_TAC, _RX_CORTADO)):
            return []
        de, para = self._de(origem), self._de(self.processo)
        if not alheios(a, de, para, ""):                 # nada suspeito: o documento comum nem é aberto
            return []
        return alheios(a, de, para, self.texto(a["doc_id"]) if self.texto else None)
