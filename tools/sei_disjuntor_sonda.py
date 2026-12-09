"""Sonda do disjuntor do SEI (9/12/2026).

O disjuntor (`tools/sei_reader.suspender_sei_por_credencial`, dono 4/12) tira E2/E3 da `liberacao` na 1ª recusa de
credencial, para nenhum nó martelar a senha e bloquear a conta. Religar era só à mão. Em 6/12 20h55 uma recusa da
VM-2 era flap (9/12: 1 login limpo com a mesma senha passou) e a captura do SEI ficou 2 dias parada sem ninguém
ver (o sensor da automelhoria só anota).

Esta sonda roda pela agenda (a cada 6 h). Com E2/E3 suspensos PELO DISJUNTOR, faz UM login (1 tentativa a cada 6 h
não bloqueia conta): passou → religa E2/E3 com nota e métrica `sei_disjuntor_religado`; recusado → continua
suspenso (o disjuntor registra a recusa nova). Parada geral do dono (liberação vazia) ou suspensão por outro motivo
→ não toca em nada.

    python -m tools.sei_disjuntor_sonda          # decide e age
    python -m tools.sei_disjuntor_sonda --medir  # só diz o que faria
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime

ESTAGIOS = ("E2", "E3")
SINAL_SISTEMA_LIGADO = {"E1", "E4"}       # religar_o90 apaga a liberação inteira; sem estes, é parada do dono


def decidir(liberados: set[str], ultima_recusa: datetime | None, ultima_religacao: datetime | None) -> str:
    """Puro. 'liberados' | 'parada_geral' | 'fora_do_disjuntor' | 'testar'."""
    if set(ESTAGIOS) <= liberados:
        return "liberados"
    if not SINAL_SISTEMA_LIGADO <= liberados:
        return "parada_geral"
    if ultima_recusa is None or (ultima_religacao is not None and ultima_religacao > ultima_recusa):
        return "fora_do_disjuntor"
    return "testar"


def _estado(con) -> tuple[set[str], datetime | None, datetime | None]:
    lib = {r[0] for r in con.execute("SELECT estagio FROM liberacao").fetchall()}
    rec = con.execute("SELECT max(quando) FROM metricas WHERE nome = 'sei_credencial_recusada'").fetchone()[0]
    rel = con.execute("SELECT max(quando) FROM metricas WHERE nome = 'sei_disjuntor_religado'").fetchone()[0]
    return lib, rec, rel


async def _um_login() -> tuple[bool, str]:
    """UM login pelo MESMO caminho da produção (estágio arvore): `SR.navegador_sei` (no it-campo, o navegador FIXO já
    logado via SEI_CDP_URL; fora dele, Chromium com UA desktop e os args do vm_guard), sob o browser_lock, e
    `SR.entrar`, que reaproveita a sessão viva antes de digitar a senha. 9/12/2026: a sonda lançava um Chromium cru
    com o UA headless e levava ERR_CONNECTION_CLOSED nos 3 nós; a falha era do método, não do acesso."""
    import os
    from playwright.async_api import async_playwright
    from compliance_agent.recursos import browser_lock_async
    from tools import sei_reader as R
    from tools import vm_guard as G
    async with browser_lock_async(espera_max=600), async_playwright() as pw:
        b, ctx, fixo = await R.navegador_sei(
            pw, args=G.guarded_launch_args(os.environ.get("SEI_CHROMIUM_ARGS", "").split() or None))
        pg = await ctx.new_page()
        try:
            await pg.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
            # 25 = o mesmo da produção (estágio arvore). A nota canônica: «Chromium real passa de forma intermitente →
            # retry+backoff resolve». As tentativas repetem a NAVEGAÇÃO; senha recusada encerra na hora (o _login
            # devolve False e levanta o disjuntor), então no máximo UMA senha é enviada e recusada.
            ok = await R.entrar(pg, fixo=fixo, tentativas=25)
            return ok, ("credencial recusada: " if R.CREDENCIAL_RECUSADA else "") + (R.ULTIMA_FALHA_LOGIN or "")[:200]
        finally:
            await R.fechar_sei(b, pg, fixo=fixo)


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--medir", action="store_true", help="só diz o que faria")
    args = a.parse_args(argv)
    from compliance_agent.fluxo.fila import conectar
    with conectar() as con:
        lib, rec, rel = _estado(con)
        d = decidir(lib, rec, rel)
        if d != "testar" or args.medir:
            print(f"sei_disjuntor_sonda: {d} (última recusa {rec}, última religação {rel})")
            return 0
        ok, motivo = asyncio.run(_um_login())
        if not ok:
            print(f"sei_disjuntor_sonda: login falhou — E2/E3 seguem suspensos ({motivo})")
            return 0
        por = f"sonda do disjuntor {datetime.now():%d/%m %H:%M}: login limpo passou após a recusa de {rec:%d/%m %H:%M} UTC"
        for e in ESTAGIOS:
            con.execute("INSERT INTO liberacao(estagio, por) VALUES (%s, %s) ON CONFLICT DO NOTHING", (e, por))
        con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (%s, %s, %s, %s)",
                    (os.environ.get("JFN_NO") or os.uname().nodename, "sei_disjuntor_religado", 1.0,
                     json.dumps({"recusa": str(rec), "religados": list(ESTAGIOS)})))
        print(f"sei_disjuntor_sonda: religado — {por}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
