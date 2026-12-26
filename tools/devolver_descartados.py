"""Devolve ao laudo os achados que as regras largas de até 26/12/2026 descartaram à toa («nega OB» e «só ausência»): 770 e 27 em laudo
vigente. Sem IA e sem cota: o achado está inteiro em `descartados`, com a citação já conferida, e passa pelas MESMAS regras da perícia de hoje
(`periciar.regras_do_achado`). Cada laudo ganha versão nova (a anterior fica guardada) e o aviso de laudo novo.

    python -m tools.devolver_descartados                       # ensaio: lista o que mudaria
    python -m tools.devolver_descartados --processo 080001/038956/2026
    python -m tools.devolver_descartados --executar             # o aviso de laudo novo pede a conferência (E12), que gasta a assinatura
    python -m tools.devolver_descartados --executar --sem-aviso # só grava; a conferência fica para quando houver cota
    python -m tools.devolver_descartados --executar --poupar-conferidos  # deixa para depois quem tem conferência válida

Versão nova derruba a conferência do laudo: o painel deixa de contá-lo como conferido e um grave REBAIXADO volta a aparecer como grave até ser
reconferido. Por isso `--poupar-conferidos` existe (laudo que muda de nota entra mesmo assim: a conferência dele julgou outra nota).
"""
from __future__ import annotations

import argparse
import copy
import os
import re

from compliance_agent.aplicacao.estagios import periciar as E11

# Conferido no texto primário em 26/12/2026 (40 sorteados e todos os que mudam a nota): estas classes erram e ficam onde estão.
# Certidão vencida no pagamento: 2 de 7 tinham a renovação em outra peça do processo (150161/002347/2022, 180002/003441/2026).
_CERTIDAO = re.compile(r"certid|certificad|CRF|FGTS|CND|SICAF", re.I)
# O próprio achado diz que a resposta está em peça que ele não leu (140001/105505/2026: a OB era dos honorários, dito no ofício).
_OUTRA_FATIA = re.compile(r"outras? fatias?", re.I)


def fica_fora(a: dict) -> bool:
    return (a.get("ponto") == "S2" and bool(_CERTIDAO.search(a["descricao"]))) or bool(_OUTRA_FATIA.search(a["descricao"]))


MOTIVOS = (E11.MOTIVO_NEGA_OB, E11.MOTIVO_SO_AUSENCIA)


def _igual(a: dict) -> tuple:
    return a.get("doc_id"), a.get("ponto"), a.get("citacao"), a.get("descricao")


def laudo_com_devolvidos(laudo: dict, incertos: frozenset[str] = frozenset()) -> tuple[dict, list[tuple[str, dict]]] | None:
    """(laudo novo, [(eixo, achado devolvido)]) ou None. Eixo INCERTO só vira PROPOSTA quando o motivo era não ter achado válido;
    `incertos` = eixos que o modelo declarou incertos em alguma fatia: continuam incertos. `chave_lida` = a chave da leitura (sem ela a perícia releria tudo)."""
    novo, voltaram = copy.deepcopy(laudo), []
    for nome, e in novo["eixos"].items():
        ja, ficam, meus = {_igual(a) for a in e.get("achados") or []}, [], []
        for a in e.get("descartados") or []:
            r = E11.regras_do_achado({**a, "estado": E11.E8.VERIFICADO, "motivo": None}, laudo.get("ob_paga")) \
                if a.get("motivo") in MOTIVOS and a.get("grau") in (1, 2) and not fica_fora(a) else a
            if r["estado"] != E11.E8.VERIFICADO or _igual(a) in ja:
                ficam.append(a)
                continue
            ja.add(_igual(a))
            meus.append({**r, "devolvido": a["motivo"]})
        if not meus:
            continue
        e["achados"], e["descartados"] = (e.get("achados") or []) + meus, ficam
        sobra = {a["descricao"][:200] for a in meus} - {a["descricao"][:200] for a in ficam}
        e["lacunas"] = [x for x in e.get("lacunas") or [] if x not in sobra] if any(a["devolvido"] == E11.MOTIVO_SO_AUSENCIA for a in meus) \
            else e.get("lacunas") or []
        e["grau"] = max(e.get("grau") or 0, *(a["grau"] for a in meus))
        if e.get("estado") == E11.INCERTO and e.get("motivo") in (E11.SEM_GRAU_VALIDADO, E11.SEM_SINAL_PARCIAL):
            e["estado"], e["motivo"] = (E11.INCERTO, "o modelo declarou o eixo incerto") if nome in incertos else (E11.PROPOSTA, None)
        voltaram += [(nome, a) for a in meus]
    if not voltaram:
        return None
    E11.aplicar_regra_do_tac(novo["eixos"])
    novo["chave_lida"] = laudo.get("chave_lida") or laudo["chave"]
    novo["chave"] = E11._sha(f"{laudo['chave']}|devolver-descartados")
    novo["grau_global"] = E11.grau_global(novo["eixos"])
    if novo["grau_global"]:
        novo["estado_global"] = E11.PROPOSTA
        novo.pop("eixos_nao_julgados", None)
    novo["e12"] = E11.motivos_e12(novo)
    return novo, voltaram


def eixos_incertos(con, processo: str) -> frozenset[str]:
    return frozenset(r[0] for r in con.execute(
        "SELECT DISTINCT x.key FROM laudo_fatias f, jsonb_each(f.resposta) x WHERE f.processo = %s AND jsonb_typeof(x.value) = 'object' "
        "AND x.value->>'incerto' = 'true'", (processo,)).fetchall())


def conferencia_valida(con, processo: str, versao: int) -> bool:
    return con.execute("SELECT 1 FROM conferencia_e12 c JOIN laudos_v2 l ON l.processo = c.ref AND l.versao = %s WHERE c.alvo = 'laudo' "
                       "AND c.estado = 'CONFERIDO' AND c.ref = %s AND c.em >= l.criado_em LIMIT 1", (versao, processo)).fetchone() is not None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--executar", action="store_true")
    ap.add_argument("--sem-aviso", action="store_true")
    ap.add_argument("--poupar-conferidos", action="store_true")
    ap.add_argument("--processo")
    a = ap.parse_args(argv)
    os.environ[E11.ENV_TAC_REGRA] = "1"
    from compliance_agent.fluxo import fila
    con = E11.conectar()
    fluxo = fila.conectar() if a.executar and not a.sem_aviso else None
    achados = laudos = sobem = poupados = 0
    try:
        for (proc,) in con.execute("SELECT processo FROM laudos_v2 WHERE vigente AND (%s::text IS NULL OR processo = %s) ORDER BY processo",
                                   (a.processo, a.processo)).fetchall():
            v = E11.laudo_vigente(con, proc)            # um por vez, lido na hora: a perícia pode gravar versão nova no meio
            if v is None or laudo_com_devolvidos(v["laudo"]) is None:
                continue
            novo, voltaram = laudo_com_devolvidos(v["laudo"], eixos_incertos(con, proc))
            antes, depois = v["laudo"]["grau_global"], novo["grau_global"]
            if a.poupar_conferidos and antes == depois and conferencia_valida(con, proc, v["versao"]):
                poupados += 1
                continue
            laudos, achados, sobem = laudos + 1, achados + len(voltaram), sobem + (antes != depois)
            print(f"{proc}: {len(voltaram)} achado(s), nota {antes} → {depois}")
            for nome, x in voltaram if antes != depois else ():
                print(f"    {nome} {x['ponto']} {x['doc_id']}: {x['descricao'][:300]}")
            if a.executar:
                g = E11.gravar_laudo(con, novo)
                for ev in E11.eventos_do_laudo(proc, {"nova_versao": g["nova"]}) if fluxo is not None else ():
                    fila.emitir(fluxo, ev["fonte"], ev["tipo"], ev["chave"], {"regra": "devolver-descartados", "versao": g["versao"]})
    finally:
        con.close()
        if fluxo is not None:
            fluxo.close()
    print(f"devolver_descartados: {achados} achados em {laudos} laudos, {sobem} mudam de nota, {poupados} poupados por já conferidos" + ("" if a.executar else " (ensaio: nada gravado)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
