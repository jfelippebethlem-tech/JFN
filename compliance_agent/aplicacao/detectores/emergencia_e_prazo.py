# -*- coding: utf-8 -*-
"""E10 · emergência recontratada, emergência que esperou e edital com prazo curto (26/12/2026) — SOMBRA ⚖️.

As réguas são as de `emergencia_prazo` e `prazo_edital_pncp`, com os textos de `detectores/emergencia_e_prazo.py` (o que a página do
processo mostra). Aqui entram a elegibilidade da E9 e o contrato do E10, que é o que a perícia lê.

  e10.emergencia_recontratada  unidade compra_direta_tcerj; INDICIO (só o par com a unidade nomeada ou lido nos autos)
  e10.emergencia_esperou       unidade compra_direta_tcerj; INDICIO com termo de ajuste no intervalo, INCERTO sem ele
  e10.prazo_edital             unidade contrato_tcerj: a E9 não tem unidade de certame, então só se vê o certame que virou contrato
                               no espelho do TCE-RJ; os demais ficam contados em `sem_contrato_no_espelho`

Valores contratados ou estimados, nunca pagos. Indício, não acusação.
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from decimal import Decimal

from compliance_agent import emergencia_prazo, prazo_edital_pncp
from compliance_agent.aplicacao.detectores import Carga, Disparo, elegivel, sha_modulo
from compliance_agent.detectores import emergencia_e_prazo as T
from compliance_agent.dominio import processo_id as PID
from compliance_agent.dominio.achado import Fato, Papel
from compliance_agent.fracionamento_emergencia import _RE_ENQ_EMERGENCIA

# as réguas moram fora deste arquivo: o sha delas entra na versão, senão mudar a régua não refaria a rodada
_REGUAS = ("compliance_agent.emergencia_prazo", "compliance_agent.prazo_edital_pncp", "compliance_agent.detectores.emergencia_e_prazo")
VERSAO = "e10-emgprazo-1." + "".join(sha_modulo(m)[:4] for m in _REGUAS)
_ultima: tuple | None = None        # (conexão, nome, apuração): a conferência por amostra relê a fonte uma vez por conexão, não por grupo


def _tem(con: sqlite3.Connection, *tabelas: str) -> bool:
    return all(con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone() for t in tabelas)


def _uma_vez(con: sqlite3.Connection, nome: str, f):
    global _ultima
    if _ultima is None or _ultima[0] is not con or _ultima[1] != nome:
        _ultima = (con, nome, f(con))
    return _ultima[2]


class _Sinal:
    def __init__(self, id_: str, unidade: str, sinal: str, chave: str):
        self.ID, self.UNIDADE, self.VERSAO, self.sinal, self.chave = id_, unidade, VERSAO, sinal, chave

    def _itens(self, con: sqlite3.Connection) -> tuple[list[dict], dict]:
        """O universo medido, cada item com os achados dele (lista vazia = medido e limpo)."""
        if self.sinal == T.PRAZO:
            if not _tem(con, "pncp_certame_datas", "contratos_tcerj"):
                return [], {}
            xs, por = [x for x in _uma_vez(con, "prazo", prazo_edital_pncp.apurar)["achados"] if x["nivel"] == "forte"], {}
            for x in xs:
                por.setdefault(PID.chave_processo(x["processo"] or ""), []).append(x)
            medidos = {PID.chave_processo(p or "") for p, in con.execute("SELECT processo FROM pncp_certame_datas WHERE estado = 'ok'")} - {None}
            itens, vistos = [], set()
            for proc, num, uni in con.execute("SELECT processo, num_contratacao, unidade FROM contratos_tcerj ORDER BY processo, num_contratacao"):
                k = PID.chave_processo(proc or "")
                if k in medidos and k not in vistos:             # um item por processo: o edital é um só, os contratos podem ser vários
                    vistos.add(k)
                    itens.append({"chave_e9": f"{proc}|{num}", "grupo": k, "processo": proc, "unidade": uni, "achados": por.get(k, [])})
            return itens, {"sem_contrato_no_espelho": sum(len(v) for k, v in por.items() if k not in vistos)}
        if not _tem(con, "compras_diretas_tcerj", "contratos_siga"):
            return [], {}
        por = {}
        for x in _uma_vez(con, "emergencia", emergencia_prazo.apurar)[self.chave]:
            if x.get("nivel", "forte") == "forte":
                por.setdefault(x["sei_norm"], []).append(x)
        itens = {}
        for proc, sei, uni, enq in con.execute("SELECT processo, sei_norm, unidade, enquadramento_legal FROM compras_diretas_tcerj ORDER BY processo"):
            if sei and _RE_ENQ_EMERGENCIA.search(enq or "") and sei not in itens:
                itens[sei] = {"chave_e9": proc, "grupo": sei, "processo": proc, "unidade": uni, "achados": por.get(sei, [])}
        return list(itens.values()), {}

    def carregar(self, con: sqlite3.Connection, exercicio: int | None = None) -> Carga:
        itens, ctx = self._itens(con)
        return Carga(itens=itens, contexto={**ctx, "exercicio": exercicio})

    @staticmethod
    def grupo_de(d: Disparo) -> str:
        return d.grupo

    def carregar_grupo(self, con: sqlite3.Connection, grupo: str, exercicio: int | None = None) -> Carga:
        return Carga(itens=[c for c in self._itens(con)[0] if c["grupo"] == grupo], contexto={"exercicio": exercicio})

    def detectar(self, itens: list[dict], contexto: dict | None = None) -> list[Disparo]:
        ex, out = (contexto or {}).get("exercicio"), []
        for c in itens:
            if not elegivel(c):
                continue
            for x in c["achados"]:
                if ex is not None and int((x.get("contratado") or x.get("publicacao"))[:4]) != int(ex):
                    continue
                firme, num = T.firme(self.sinal, x), str(x.get("contratacao") or x.get("certame"))
                valor = x.get("valor") or x.get("valor_estimado")
                fatos = [Fato(papel=Papel.SUPORTE, tipo="contratacao", fonte="pncp_certame_datas" if self.sinal == T.PRAZO else "contratos_siga",
                              referencia=num, valor=Decimal(str(round(valor, 2))) if valor else None, descricao=str(x["objeto"])[:240],
                              dados={"unidade": x["unidade"], "veredito_e9": c["e9"]})]
                fatos += [Fato(papel=Papel.SUPORTE, tipo="termo_ajuste", fonte="doerj_tac", referencia=str(t["processo"]), valor=Decimal(str(t["valor"])),
                               descricao=f"termo {t['numero']}, {t['de']} a {t['ate']}", dados={"empresa": t["empresa"]}) for t in x.get("termos", [])[:20]]
                valores = {k: v for k, v in x.items() if k not in ("termos", "objeto", "extrato", "anterior_objeto")}
                if self.sinal == T.PRAZO:
                    valores["destaque"] = T.destaque(x)
                out.append(Disparo(
                    chave=f"{c['grupo']}|{num}", grupo=c["grupo"], estado="INDICIO" if firme else "INCERTO", processo=T.processo_sei(c["processo"]) or str(c["processo"]),
                    motivo_estado="" if firme else "sem termo de ajuste no intervalo: só os autos dizem se o processo nasceu como licitação",
                    observacao=f"{T.texto(self.sinal, x)} A afastar: {T.INOCENTE[self.sinal]}", evidencias=fatos, valores=valores,
                    entradas={"chave_e9": c["chave_e9"], **valores, "termos": [[t["processo"], t["numero"], t["valor"]] for t in x.get("termos", [])]}))
        return out

    @staticmethod
    def resumo(itens: list[dict], disparos: list[Disparo]) -> dict:
        por = Counter(c.get("e9") or "?:SEM_LINHA_E9" for c in itens)
        indet = sum(n for k, n in por.items() if k.startswith("?"))
        return {"universo_medido": len(itens), "elegiveis": sum(1 for c in itens if elegivel(c)), "indeterminados": indet,
                "por_veredito": dict(sorted(por.items())), "cobertura": round(1 - indet / len(itens), 4) if itens else None,
                "achados_fora_da_e9": sum(len(c["achados"]) for c in itens if not elegivel(c)),
                "disparos": len(disparos), "indicios": sum(1 for d in disparos if d.estado == "INDICIO")}


RECONTRATADA = _Sinal("e10.emergencia_recontratada", "compra_direta_tcerj", T.RECONTRATADA, "recontratada")
ESPEROU = _Sinal("e10.emergencia_esperou", "compra_direta_tcerj", T.ESPEROU, "esperou")
PRAZO = _Sinal("e10.prazo_edital", "contrato_tcerj", T.PRAZO, "achados")
