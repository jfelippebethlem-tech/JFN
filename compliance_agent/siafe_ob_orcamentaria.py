# -*- coding: utf-8 -*-
"""
SIAFE-Rio 2 — varredura da tela "Execução > Execução Financeira > OB Orçamentária"
(tela `ordemBancariaOrcamentariaCad.jsp`, tabela ADF `pt1:tblOBOrcamentaria:tabViewerDec`).

ABORDAGEM (a mais robusta): o Playwright LOGA (tratando o diálogo de sessão única do SIAFE) e abre a tela;
depois **rola a tabela virtualizada de verdade** e colhe as linhas do DOM à medida que o Oracle ADF as
carrega por PPR. Assim o navegador cuida de ViewState/clientTokens/fetch sozinho — sem replay frágil.

Login: SIAFE_USER (CPF) e SIAFE_PASS vêm SÓ do .env (nunca hardcoded). Sessão é única por usuário: ao logar,
o SIAFE pergunta "usuário já logado... Deseja continuar? [Sim]" e FECHA a outra sessão (ex.: seu navegador).

USO:
    cd ~/JFN
    .venv/bin/python -m compliance_agent.siafe_ob_orcamentaria --exercicio 2025 --max 300
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar

from compliance_agent.database.datas_iso import coluna_gerada
from compliance_agent.recursos import browser_lock_async
import json
import logging
import os
import re
import sys
import sqlite3
import time
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

logger = logging.getLogger(__name__)

# SIAFE 2.0 por padrão; aponte JFN_SIAFE_LOGIN_URL p/ o SIAFE 1 (www5.fazenda.rj.gov.br/SiafeRio,
# anos 2016–2023) — mesmo login/nav ADF. Sessões independentes → pode rodar 1 e 2 em paralelo.
LOGIN_URL = os.environ.get("JFN_SIAFE_LOGIN_URL", "https://siafe2.fazenda.rj.gov.br/Siafe/faces/login.jsp")
TABLE_DB = "pt1:tblOBOrcamentaria:tabViewerDec::db"   # container rolável do corpo da tabela
OB_RE = re.compile(r"20\d\dOB\d{5,6}P?")
_STATE = _REPO / "data" / "sei_cache" / "siafe_state.json"
_CKPT = _REPO / "data" / "sei_cache" / "ob_orcamentaria_checkpoint.json"


_DB = _REPO / "data" / "compliance.db"
# colunas da OB Orçamentária na ordem do header do SIAFE (23) -> nomes de coluna na base
_COLS_SIAFE = [
    "numero_ob", "ug_emitente", "ug_pagadora", "data_emissao", "status", "tipo", "finalidade",
    "tipo_ob", "nl", "credor", "nome_credor", "ug_liquidante", "valor", "competencia", "status_envio",
    "gd", "processo", "re", "pd", "tipo_regularizacao", "qtd_impressoes", "assinatura_digital",
    "vinculacao_pagamento",
]


def _norm_label(s: str) -> str:
    """Normaliza um rótulo de coluna do grid (minúsculo, sem acento/pontuação) p/ casar header×coluna."""
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return "".join(ch for ch in s.lower() if ch.isalnum())


# rótulo (normalizado) do header AO VIVO -> coluna da base. Cobre SIAFE 2 (23 col) E SIAFE 1 (19 col,
# SEM Tipo de OB/NL/Processo e em ordem diferente). Casamento por LABEL evita o desalinhamento posicional.
_LABEL2COL = {
    "numero": "numero_ob", "ugemitente": "ug_emitente", "ugpagadora": "ug_pagadora",
    "dataemissao": "data_emissao", "status": "status", "tipo": "tipo", "finalidade": "finalidade",
    "tipodeob": "tipo_ob", "tipoob": "tipo_ob", "nl": "nl", "notadeliquidacao": "nl",
    "credor": "credor", "nomedocredor": "nome_credor", "ugliquidante": "ug_liquidante",
    "valor": "valor", "datadecompetencia": "competencia", "competencia": "competencia",
    "statusdeenvio": "status_envio", "guiadevolucao": "gd", "gd": "gd", "processo": "processo",
    "re": "re", "pd": "pd", "tipoderegularizacao": "tipo_regularizacao",
    "qtdimpressoes": "qtd_impressoes", "qtddeimpressoes": "qtd_impressoes",
    "assinaturadigital": "assinatura_digital", "vinculacaodepagamento": "vinculacao_pagamento",
    "vinculacao": "vinculacao_pagamento",
}


def _money_br(s) -> float:
    """'32.087.593,78' -> 32087593.78. Vazio/—/inválido -> 0.0."""
    s = (str(s) or "").strip().replace(".", "").replace(",", ".")
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def _migrar_chave(con) -> int:
    """Troca a PK velha (`numero_ob`) pela real (`numero_ob, ug_emitente, exercicio`).

    O número da OB só é único DENTRO da unidade: no espelho, 133.295 de 198.894 números (67%)
    aparecem em mais de uma UG — `2024OB00284` está em 72. Com a chave velha, cada coleta apagava
    a linha homônima de outra unidade, em silêncio, na fonte canônica de PAGAMENTO. Rastro medido
    em 2026-08-09: o `siafe_sweep_full` registrou "180100 2023: 10046 ing | ok=True" em 19 fatias
    e a tabela guardava 1.000 linhas de numeração contígua — uma consulta capada, não 19 fatias.

    A migração NÃO recupera o que já se perdeu (o dado foi sobrescrito; só a recoleta traz de
    volta) — ela impede que a próxima coleta apague de novo. Roda uma vez: se a PK já é a certa,
    devolve 0 sem tocar em nada.
    """
    import sqlite3            # o módulo importa sqlite3 dentro das funções que o usam
    linha = con.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='ob_orcamentaria_siafe'"
    ).fetchone()
    if not linha or "PRIMARY KEY (numero_ob, ug_emitente, exercicio)" in (linha[0] or ""):
        return 0
    cols = [r[1] for r in con.execute("PRAGMA table_info(ob_orcamentaria_siafe)")]
    lista = ", ".join(cols)
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute(
            "CREATE TABLE ob_orcamentaria_siafe__novo ("
            + ", ".join(f"{c} TEXT" for c in _COLS_SIAFE if c != "valor")
            + ", valor REAL, exercicio INTEGER, coletado_em TEXT, "
            + coluna_gerada("data_emissao") + ", "      # O4.3: a reconstrução não pode perder a coluna gerada
            "PRIMARY KEY (numero_ob, ug_emitente, exercicio))")
        con.execute(f"INSERT OR REPLACE INTO ob_orcamentaria_siafe__novo ({lista}) "
                    f"SELECT {lista} FROM ob_orcamentaria_siafe")
        n = con.execute("SELECT COUNT(*) FROM ob_orcamentaria_siafe__novo").fetchone()[0]
        con.execute("DROP TABLE ob_orcamentaria_siafe")
        con.execute("ALTER TABLE ob_orcamentaria_siafe__novo RENAME TO ob_orcamentaria_siafe")
        con.execute("CREATE INDEX IF NOT EXISTS ix_obsiafe_ug ON ob_orcamentaria_siafe(ug_emitente)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_obsiafe_ex ON ob_orcamentaria_siafe(exercicio)")
        # 14 consultas filtram por credor (=/IN) e cada uma varria 1,3 mi de linhas (03/11/2026).
        con.execute("CREATE INDEX IF NOT EXISTS ix_obsiafe_credor ON ob_orcamentaria_siafe(credor)")
        # 19/11/2026: a soma do pago por processo (`ob_processo`) liga OB por número, NL, PD e processo — sem índice,
        # cada agente de perícia varria 1,36 mi de linhas (≈450 MB por consulta na VM-1).
        for _ix, _col in (("ix_obsiafe_numero", "numero_ob"), ("ix_obsiafe_nl", "nl"), ("ix_obsiafe_pd", "pd"),
                          ("ix_obsiafe_processo", "processo"),
                          ("ix_ob_orcamentaria_siafe_data_emissao_iso", "data_emissao_iso")):   # O4.3
            con.execute(f"CREATE INDEX IF NOT EXISTS {_ix} ON ob_orcamentaria_siafe({_col})")
        con.commit()
        return n
    except sqlite3.Error:
        # tudo aqui é SQLite (CREATE/INSERT/DROP/ALTER); desfaz e RELANÇA — migração que falha
        # pela metade deixaria a tabela num estado que ninguém sabe ler.
        con.rollback()
        raise


def _ckpt_sem_lastro(ug: str, exercicio: int, done: set, db=None) -> set:
    """Fatias que o checkpoint diz "feitas" e o banco não sustenta: zero linha no SIAFE, ou menos da
    metade do que o espelho TFE conhece. Voltam para a fila (zero legítimo custa segundos).

    04/11/2026: checkpoints de agosto, anteriores à correção de 24/10 que barrou o zero transitório,
    seguiam escondendo fatias inteiras — 100100/2023 com OB04–OB09 100% ausentes e "feitas"."""
    try:
        con = sqlite3.connect(f"file:{db or _DB}?mode=ro", uri=True, timeout=30)
    except sqlite3.Error:
        return set()
    try:
        fora = set()
        for pref in done:
            n_siafe = con.execute("SELECT COUNT(*) FROM ob_orcamentaria_siafe WHERE ug_emitente=? AND "
                                  "exercicio=? AND numero_ob LIKE ?", (str(ug), int(exercicio), pref + "%")
                                  ).fetchone()[0]
            n_esp = con.execute("SELECT COUNT(*) FROM ordens_bancarias WHERE ug_codigo=? AND numero_ob LIKE ?",
                                (str(ug), pref + "%")).fetchone()[0]
            if n_siafe == 0 or n_siafe < n_esp / 2:
                fora.add(pref)
        return fora
    except sqlite3.Error:
        return set()
    finally:
        con.close()


def ingerir(exercicio: int, header: list, linhas: list) -> dict:
    """
    Ingere as OBs da OB Orçamentária na `compliance.db`, tabela `ob_orcamentaria_siafe`.
    **SIAFE PREPONDERA**: chave = numero_ob; INSERT OR REPLACE (a versão do SIAFE sobrescreve a anterior).
    Guarda as 23 colunas ricas (NL, PD, Processo, Credor, Competência...) que o TFE não tem.
    """
    import sqlite3
    import time as _t
    if not linhas:
        return {"ok": True, "ingeridas": 0, "recusadas_outro_ano": 0, "exercicio": exercicio}
    # TIMEOUT NA ESCRITA, como o resto da casa faz. O banco tem vários escritores (sweeps do
    # SEI, avaliação 360, cruzamentos) e o padrão do sqlite é esperar só 5 s: medido em
    # 2026-08-09, a recoleta do SIAFE morreu com `database is locked` DEPOIS de 18 fatias, e
    # cada fatia custa minutos de browser. Esperar o outro escritor é sempre mais barato que
    # refazer a coleta.
    con = sqlite3.connect(str(_DB), timeout=120)
    try:
        con.execute(
            "CREATE TABLE IF NOT EXISTS ob_orcamentaria_siafe ("
            + ", ".join(f"{c} TEXT" for c in _COLS_SIAFE if c not in ("valor",))
            + ", valor REAL, exercicio INTEGER, coletado_em TEXT, "
            + coluna_gerada("data_emissao") + ", "      # O4.3: banco novo já nasce com a data ISO
            "PRIMARY KEY (numero_ob, ug_emitente, exercicio))"
        )
        _migrar_chave(con)
        con.execute("CREATE INDEX IF NOT EXISTS ix_obsiafe_ug ON ob_orcamentaria_siafe(ug_emitente)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_obsiafe_ex ON ob_orcamentaria_siafe(exercicio)")
        # 14 consultas filtram por credor (=/IN) e cada uma varria 1,3 mi de linhas (03/11/2026).
        con.execute("CREATE INDEX IF NOT EXISTS ix_obsiafe_credor ON ob_orcamentaria_siafe(credor)")
        # 19/11/2026: a soma do pago por processo (`ob_processo`) liga OB por número, NL, PD e processo — sem índice,
        # cada agente de perícia varria 1,36 mi de linhas (≈450 MB por consulta na VM-1).
        for _ix, _col in (("ix_obsiafe_numero", "numero_ob"), ("ix_obsiafe_nl", "nl"), ("ix_obsiafe_pd", "pd"),
                          ("ix_obsiafe_processo", "processo")):
            con.execute(f"CREATE INDEX IF NOT EXISTS {_ix} ON ob_orcamentaria_siafe({_col})")
        agora = _t.strftime("%Y-%m-%d %H:%M:%S", _t.gmtime())
        campos = _COLS_SIAFE + ["exercicio", "coletado_em"]
        sql = (f"INSERT OR REPLACE INTO ob_orcamentaria_siafe ({','.join(campos)}) "
               f"VALUES ({','.join('?' * len(campos))})")
        # mapeia coluna-de-índice pelo HEADER ao vivo (corrige SIAFE 1×2); fallback posicional se o header
        # não vier reconhecível (anti-regressão).
        col_por_idx = {}
        if header:
            for i, h in enumerate(header):
                col = _LABEL2COL.get(_norm_label(h))
                if col:
                    col_por_idx[i] = col
        usar_header = len(col_por_idx) >= 4
        n = recusadas = 0
        i_num = _COLS_SIAFE.index("numero_ob")
        for r in linhas:
            if usar_header:
                rowmap = {col_por_idx[i]: r[i] for i in col_por_idx if i < len(r)}
                vals = [(_money_br(rowmap.get(c, "")) if c == "valor" else rowmap.get(c, "")) for c in _COLS_SIAFE]
            else:
                vals = [(_money_br(r[i]) if c == "valor" else (r[i] if i < len(r) else "")) for i, c in enumerate(_COLS_SIAFE)]
            # OB de OUTRO ano não entra rotulada com este exercício (11/11/2026: SIAFE 2 sem 2022 na tela de
            # login caiu calado em 2026 e 592 OBs `2026OB…` foram gravadas como 2022).
            num = str(vals[i_num] or "").strip()
            if exercicio and len(num) >= 4 and num[:4].isdigit() and num[:4] != str(int(exercicio)):
                recusadas += 1
                continue
            vals += [int(exercicio) if exercicio else None, agora]
            con.execute(sql, vals)
            n += 1
        con.commit()
        tot = con.execute("SELECT COUNT(*) FROM ob_orcamentaria_siafe").fetchone()[0]
    finally:
        con.close()
    if recusadas:
        logger.warning("ingerir: %d OB(s) de outro ano recusadas para o exercício %s", recusadas, exercicio)
    if n:   # evento de verdade para o grafo (24/11/2026); a sonda MAX(rowid) segue como rede
        from compliance_agent import propagacao
        propagacao.avisar("siafe_ob", f"{n} OB(s) do exercício {exercicio} ingeridas do SIAFE (total {tot})")
    return {"ok": True, "ingeridas": n, "recusadas_outro_ano": recusadas, "total_tabela": tot,
            "exercicio": exercicio}


class SessaoPerdida(Exception):
    """Disparada quando o SIAFE nos desconecta no meio (ex.: o Mestre Jorge logou e tomou a sessão única)."""


async def _sessao_perdida(pg) -> bool:
    """Detecta se fomos REALMENTE deslogados. ESTRITO: só voltar pro login.jsp ou mensagem explícita de
    expiração conta — NÃO confundir com o widget 'Sua sessão expira em...' do workspace (falso positivo)."""
    try:
        url = (pg.url or "").lower()
        if "login.jsp" in url:
            # confirma que o form de login está presente (não só a URL)
            return await pg.evaluate("""()=>!!document.getElementById('loginBox:itxSenhaAtual::content')""")
        txt = ((await pg.inner_text("body")) or "").lower()
    except Exception:
        return True  # página morreu = trate como perda
    return any(k in txt for k in ("sessão expirada", "sessao expirada", "sessão encerrada",
                                  "sessao encerrada", "sua sessão expirou", "sua sessao expirou",
                                  "faça login novamente", "faca login novamente"))


async def _logado(pg) -> bool:
    return await pg.evaluate("""()=>[...document.querySelectorAll('a.xyo')].some(e=>(e.innerText||'').trim()==='Execução')""")


async def _logout(pg):
    """Clica 'Sair' (canto superior direito) para encerrar a sessão — necessário para TROCAR de exercício
    (o SIAFE reconecta automaticamente no exercício anterior se não sair)."""
    await pg.evaluate("""()=>{const a=[...document.querySelectorAll('a,button,span,td')].find(e=>(e.innerText||'').trim()==='Sair');if(a)a.click();}""")
    await pg.wait_for_timeout(4000)


async def _encerrar(pg, b):
    """SAIR do SIAFE antes de fechar o navegador. Medido em 28/10/2026: nenhum fluxo fazia logout; a sessão
    ficava viva no servidor (rodapé: "Sua sessão expira em: 29:49") e o login seguinte do dreno, ~4 min
    depois, caía na sessão órfã — NullPointerException no RootMenuParser em 217200/2022 e 254100/2020,
    exercícios que logam normalmente. Logout é melhor-esforço: falhar nele não pode impedir o fechamento."""
    from playwright.async_api import Error as PWError
    if (s := _SESSAO.get()) is not None and b is s.ctx:
        return                                       # janela permanente: nem sai, nem fecha
    try:
        if await _logado(pg):
            await _logout(pg)
    except PWError as exc:
        logger.debug("logout SIAFE antes de fechar falhou (sessão expira sozinha): %s", exc)
    await b.close()


# SENHA RECUSADA (30/10/2026, build 202609231239): o SIAFE responde "Usuário e/ou senha incorretos." num aviso com
# "OK". O clicador genérico de popups o fechava e sobrava `login_falhou` mudo; o retry e o dreno repetiam a senha
# errada ~20× no dia. Nomear e NÃO repetir (ver `_CREDENCIAL_RECUSADA`): trocar/atualizar a senha é ato do dono.
_SENHA_INCORRETA = "senha incorretos"
_ERRO_SENHA_INCORRETA = {"ok": False, "erro": "senha_incorreta",
                         "detail": "SIAFE recusou usuário/senha ('Usuário e/ou senha incorretos'). Dono: conferir a "
                                   "senha no SIAFE e atualizar SIAFE_PASS (ou SIAFE1_PASS/SIAFE2_PASS) no .env."}
_CREDENCIAL_RECUSADA = ("senha_incorreta", "senha_expirada")
# Página de AVISO da SEFAZ no lugar do sistema (27/12/2026, 16h04 e 17h54): não tem campo de senha, e a régua antiga
# («sumiu o campo de senha») a declarava login feito. É passageira — minutos depois o mesmo endereço entrou normal.
_AVISO_SEFAZ = "nosso serviço de segurança da informação"

# TRAVA ENTRE EXECUÇÕES (18/11/2026): o retry de dentro já não repete, mas o DIÁRIO das 05:00 voltava todo dia com a
# mesma senha recusada — 16, 17 e 18/11, três logins errados seguidos. Recusa grava a IMPRESSÃO (HMAC com o
# machine-id, nunca a senha) e nenhum coletor tenta essa senha de novo; senha nova no .env ou login ok liberam.
_TRAVA_SENHA = Path(__file__).resolve().parent.parent / "data" / "siafe_senha_recusada.json"
_TRAVA_PADRAO = _TRAVA_SENHA


def _trava_ativa() -> bool:
    """Sob pytest só vale se o teste apontou outro arquivo (página falsa de login não pode travar a conta real)."""
    return not (os.environ.get("PYTEST_CURRENT_TEST") and _TRAVA_SENHA == _TRAVA_PADRAO)


def _impressao(usuario: str, senha: str) -> str:
    import hashlib
    import hmac
    try:
        chave = Path("/etc/machine-id").read_bytes().strip()
    except OSError:
        chave = b"jfn-siafe"
    return hmac.new(chave, f"{usuario}\0{senha}".encode(), hashlib.sha256).hexdigest()


# 18/11/2026 22h: a recusa das 05:10 foi PASSAGEIRA — o dono confirmou a mesma senha e o login entrou às 22h. A trava
# permanente prendeu o SIAFE o dia inteiro. Agora a recusa trava por TRAVA_HORAS (uma tentativa por dia, no diário);
# só RECUSAS_PARA_TRAVAR seguidas da mesma senha travam até o .env mudar (protege a conta do bloqueio).
TRAVA_HORAS = 20.0
RECUSAS_PARA_TRAVAR = 3


def _ler_trava() -> dict:
    try:
        d = json.loads(_TRAVA_SENHA.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _senha_bloqueada(usuario: str, senha: str, agora: float | None = None) -> bool:
    d = _ler_trava()
    if d.get("impressao") != _impressao(usuario, senha):
        return False
    if int(d.get("recusas") or 1) >= RECUSAS_PARA_TRAVAR:
        return True
    agora = time.time() if agora is None else agora
    try:
        desde = time.mktime(time.strptime(str(d.get("desde")), "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return True                                    # carimbo ilegível: lado seguro, não tenta
    return agora - desde < TRAVA_HORAS * 3600


def _registrar_recusa(usuario: str, senha: str) -> None:
    try:
        imp = _impressao(usuario, senha)
        ant = _ler_trava()
        recusas = int(ant.get("recusas") or 1) + 1 if ant.get("impressao") == imp else 1
        _TRAVA_SENHA.parent.mkdir(parents=True, exist_ok=True)
        _TRAVA_SENHA.write_text(json.dumps({"impressao": imp, "desde": time.strftime("%F %T"), "recusas": recusas}),
                                encoding="utf-8")
        os.chmod(_TRAVA_SENHA, 0o600)
    except OSError as exc:
        logger.warning("trava de senha recusada não gravada: %s", exc)


def _liberar_senha() -> None:
    _TRAVA_SENHA.unlink(missing_ok=True)


# AVISO DA SEFAZ (regra do dono: parar e esperar ≥ 1 h). 29/12/2026: não havia trava entre rotinas, e a repetição de dentro voltava
# em 4 min, que só prolonga o aviso. Agora quem recebe carimba aqui e nenhum coletor abre o SIAFE por AVISO_HORAS.
_TRAVA_AVISO = Path(__file__).resolve().parent.parent / "data" / "siafe_aviso_sefaz.json"
_TRAVA_AVISO_PADRAO = _TRAVA_AVISO
AVISO_HORAS = 1.0
# 29/12/2026: aviso às 13h03, 19h20 e 20h35, o último no primeiro login depois de 75 min parado. Aviso que volta em menos de
# AVISO_REPETE_H dobra a espera, até AVISO_TETO_H.
AVISO_REPETE_H, AVISO_TETO_H = 12.0, 8.0


def _horas_do_aviso() -> float:
    try:
        return max(AVISO_HORAS, min(AVISO_TETO_H, float(json.loads(_TRAVA_AVISO.read_text(encoding="utf-8"))["horas"])))
    except (OSError, ValueError, KeyError, TypeError):
        return AVISO_HORAS


def _espera_do_aviso(agora: float | None = None) -> float:
    """Segundos que faltam para poder entrar de novo; 0 = livre."""
    if os.environ.get("PYTEST_CURRENT_TEST") and _TRAVA_AVISO == _TRAVA_AVISO_PADRAO:
        return 0.0
    try:
        desde = _TRAVA_AVISO.stat().st_mtime
    except OSError:
        return 0.0
    return max(0.0, desde + _horas_do_aviso() * 3600 - (time.time() if agora is None else agora))


def _registrar_aviso() -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") and _TRAVA_AVISO == _TRAVA_AVISO_PADRAO:
        return
    try:
        repetido = _TRAVA_AVISO.exists() and time.time() - _TRAVA_AVISO.stat().st_mtime < AVISO_REPETE_H * 3600
        horas = min(AVISO_TETO_H, 2 * _horas_do_aviso()) if repetido else AVISO_HORAS
        _TRAVA_AVISO.write_text(json.dumps({"desde": time.strftime("%F %T"), "horas": horas}), encoding="utf-8")
    except OSError as exc:
        logger.warning("aviso da SEFAZ não carimbado: %s", exc)


# LOGIN QUE FALHOU (29/12/2026, 19h12 a 19h20): a senha voltava 4 s depois, e o dia seguinte da fila entrava em seguida, com a
# sessão anterior ainda presa no servidor: erro interno e, no quinto login, o aviso da SEFAZ. O carimbo vale para toda rotina.
_CARIMBO_FALHA = _TRAVA_AVISO.with_name("siafe_login_falhou.json")
_CARIMBO_FALHA_PADRAO = _CARIMBO_FALHA
ESPERA_LOGIN_FALHOU_S = 240.0


def _espera_da_falha(agora: float | None = None) -> float:
    """Segundos até poder mandar a senha de novo depois de um login que falhou; 0 = livre."""
    if os.environ.get("PYTEST_CURRENT_TEST") and _CARIMBO_FALHA == _CARIMBO_FALHA_PADRAO:
        return 0.0
    try:
        desde = _CARIMBO_FALHA.stat().st_mtime
    except OSError:
        return 0.0
    return min(ESPERA_LOGIN_FALHOU_S, max(0.0, desde + ESPERA_LOGIN_FALHOU_S - (time.time() if agora is None else agora)))


def _carimbar_login(ok: bool) -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") and _CARIMBO_FALHA == _CARIMBO_FALHA_PADRAO:
        return
    try:
        if ok:
            _CARIMBO_FALHA.unlink(missing_ok=True)
        else:
            _CARIMBO_FALHA.write_text(json.dumps({"em": time.strftime("%F %T")}), encoding="utf-8")
    except OSError as exc:
        logger.warning("login do SIAFE não carimbado: %s", exc)


# TETO DE LOGINS (30/12/2026, dono: «nao pode fazer dezenas de logins»). Com a janela permanente bastam um por exercício e um por
# sessão vencida; acima disto há defeito nosso, e a coleta espera em vez de insistir.
_LOGINS = _TRAVA_AVISO.with_name("siafe_logins.json")
_LOGINS_PADRAO = _LOGINS
TETO_LOGINS = 6
SEM_ENTRAR = ("aviso_sefaz", "teto_de_logins")


def _logins_24h(agora: float | None = None) -> list[float]:
    if os.environ.get("PYTEST_CURRENT_TEST") and _LOGINS == _LOGINS_PADRAO:
        return []
    agora = time.time() if agora is None else agora
    try:
        return sorted(float(x) for x in json.loads(_LOGINS.read_text(encoding="utf-8")) if agora - float(x) < 86400)
    except (OSError, ValueError, TypeError):
        return []


def _espera_do_teto(agora: float | None = None) -> float:
    """Segundos até caber mais um login; 0 = cabe."""
    agora = time.time() if agora is None else agora
    feitos = _logins_24h(agora)
    return max(0.0, feitos[-TETO_LOGINS] + 86400 - agora) if len(feitos) >= TETO_LOGINS else 0.0


def _contar_login() -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") and _LOGINS == _LOGINS_PADRAO:
        return
    _LOGINS.write_text(json.dumps([*_logins_24h(), time.time()]), encoding="utf-8")      # sem o carimbo não há teto: erro sobe


# ANO BLOQUEADO PARA A CONTA (02/01/2027): cada rotina redescobria o bloqueio de 2027, saía da janela boa de 2026 e gastava até três
# logins; às 5h22 acabaram os seis do dia. O ano corrente abre a qualquer dia (tenta de novo em 3 dias); o antigo, só com pedido (30).
_ANOS_BLOQUEADOS = _TRAVA_AVISO.with_name("siafe_anos_bloqueados.json")
_ANOS_BLOQUEADOS_PADRAO = _ANOS_BLOQUEADOS
RETESTE_DIAS = (3, 30)


def _ler_anos_bloqueados() -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST") and _ANOS_BLOQUEADOS == _ANOS_BLOQUEADOS_PADRAO:
        return {}
    try:
        d = json.loads(_ANOS_BLOQUEADOS.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ano_bloqueado(exercicio: int, corrente: int | None = None) -> float:
    """Segundos até valer a pena tentar o ano de novo; 0 = pode tentar."""
    dias = RETESTE_DIAS[int(exercicio or 0) < (corrente or time.localtime().tm_year)]
    return max(0.0, float(_ler_anos_bloqueados().get(str(exercicio)) or 0) + dias * 86400 - time.time())


def _anotar_ano(exercicio: int, bloqueado: bool) -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") and _ANOS_BLOQUEADOS == _ANOS_BLOQUEADOS_PADRAO:
        return
    d = _ler_anos_bloqueados()
    if bloqueado or str(exercicio) in d:
        d.pop(str(exercicio), None)
        _ANOS_BLOQUEADOS.write_text(json.dumps({**d, **({str(exercicio): time.time()} if bloqueado else {})}), encoding="utf-8")


def porta_antiga() -> str:
    """Motivo para uma entrada antiga (navegador próprio) não abrir; vazio = liberada à mão por JFN_SIAFE_PORTA_ANTIGA=1."""
    if os.environ.get("JFN_SIAFE_PORTA_ANTIGA") == "1":
        return ""
    return "entrada antiga desligada: o SIAFE usa a janela permanente (siafe_ob_orcamentaria.navegador)"


async def _login(pg, exercicio: int):
    """Login com a trava entre execuções: senha já recusada (mesma impressão) não vai ao SIAFE; recusa nova grava a
    trava; login ok a libera. O resto é `_login_bruto` (que recarrega o ambiente de novo)."""
    from compliance_agent.envfile import carregar_env
    try:
        carregar_env()
    except (OSError, ValueError) as exc:
        logger.debug("falha ao carregar .env antes do login SIAFE: %s", exc)
    _sis = "1" if ("www5" in LOGIN_URL or "SiafeRio" in LOGIN_URL) else "2"
    u = (os.environ.get(f"SIAFE{_sis}_USER") or os.environ.get("SIAFE_USER") or "").strip()
    p = (os.environ.get(f"SIAFE{_sis}_PASS") or os.environ.get("SIAFE_PASS") or "").strip()
    if (falta := _espera_do_aviso()) > 0:
        return {"ok": False, "erro": "aviso_sefaz", "nao_tentei": True,
                "detail": f"Não tentei: o SIAFE mostrou o aviso da SEFAZ há pouco; livre em {falta / 60:.0f} min."}
    if (falta := _ano_bloqueado(exercicio)) > 0:             # antes de `retomar`, que sairia da janela boa do outro ano
        return {"ok": False, "erro": "exercicio_bloqueado", "nao_tentei": True, "ano": exercicio,
                "detail": f"Não tentei: o SIAFE disse que {exercicio} está bloqueado para esta conta; nova tentativa em {falta / 3600:.0f} h."}
    if (s := _SESSAO.get()) is not None and await s.retomar(pg, exercicio):
        return {"ok": True, "url": pg.url, "mesma_sessao": True}
    if (falta := _espera_do_teto()) > 0:
        return {"ok": False, "erro": "teto_de_logins", "nao_tentei": True,
                "detail": f"Não tentei: {TETO_LOGINS} logins nas últimas 24 h; livre em {falta / 60:.0f} min."}
    trava = _trava_ativa()
    if trava and u and p and _senha_bloqueada(u, p):
        return {**_ERRO_SENHA_INCORRETA, "nao_tentei": True,
                "detail": "Não tentei: esta mesma senha já foi recusada pelo SIAFE (trava data/siafe_senha_recusada.json). "
                          "Dono: atualizar SIAFE_PASS no .env — a próxima coleta tenta sozinha com a senha nova."}
    if (falta := _espera_da_falha()) > 0:
        print(f"   [login] o anterior falhou: espero {falta:.0f} s para a sessão dele vencer", flush=True)
        await pg.wait_for_timeout(falta * 1000)
    entrou = False
    _contar_login()
    try:
        r = await _login_bruto(pg, exercicio)
        entrou = isinstance(r, dict) and bool(r.get("ok"))
    finally:                                     # a queda no meio do login (exceção) também deixa a sessão presa
        _carimbar_login(entrou)
    if isinstance(r, dict) and r.get("erro") == "aviso_sefaz":
        _registrar_aviso()
    if entrou or isinstance(r, dict) and r.get("erro") == "exercicio_bloqueado":
        _anotar_ano(exercicio, not entrou)
    if s is not None and isinstance(r, dict) and r.get("ok"):
        s.entrou(pg, exercicio)
    if trava and u and p:
        if isinstance(r, dict) and r.get("erro") in _CREDENCIAL_RECUSADA:
            _registrar_recusa(u, p)
        elif isinstance(r, dict) and r.get("ok"):
            _liberar_senha()
    return r


async def _login_bruto(pg, exercicio: int):
    from compliance_agent.envfile import carregar_env
    try:
        carregar_env()
    except Exception as exc:
        logger.debug("falha ao carregar .env antes do login SIAFE: %s", exc)
    # Credenciais POR SISTEMA (opcional): SIAFE1_USER/PASS (www5) e SIAFE2_USER/PASS (siafe2) têm
    # precedência sobre SIAFE_USER/PASS. Permite plugar uma conta SIAFE 1 com acesso GLOBAL (todas as UGs)
    # sem mexer na credencial do SIAFE 2. Cai no SIAFE_USER/PASS quando a específica não existe.
    _sis = "1" if ("www5" in LOGIN_URL or "SiafeRio" in LOGIN_URL) else "2"
    u = (os.environ.get(f"SIAFE{_sis}_USER") or os.environ.get("SIAFE_USER") or "").strip()
    p = (os.environ.get(f"SIAFE{_sis}_PASS") or os.environ.get("SIAFE_PASS") or "").strip()
    if not u or not p:
        return {"ok": False, "erro": f"sem SIAFE{_sis}_USER/PASS nem SIAFE_USER/PASS no .env"}
    await pg.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
    await pg.wait_for_timeout(2500)
    # se o SIAFE reconectou numa sessão existente (exercício anterior), SAIR para poder escolher o ano
    if await _logado(pg):
        await _logout(pg)
        await pg.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
        await pg.wait_for_timeout(2500)
    # FLUXO QUE FUNCIONA: preencher usuário+senha, escolher o exercício (com retry — o ADF reverte o
    # <select> sozinho), repor a senha se o re-render limpou, e CLICAR o botão de login por ID.
    # SEM CAMPO DE USUÁRIO = a tela não é o formulário. Antes isso estourava "Page.fill: Timeout 30000ms" sem
    # dizer o que havia na tela (28/10/2026 09:47, SIAFE 1). Nomear com o começo da página dá o diagnóstico.
    from playwright.async_api import TimeoutError as _PwTimeoutCampo
    try:
        await pg.wait_for_selector('[id="loginBox:itxUsuario::content"]', timeout=20000)
    except _PwTimeoutCampo:
        corpo = " | ".join(((await pg.inner_text("body")) or "").split())[:300]
        return {"ok": False, "erro": "tela_login_sem_campo", "url": pg.url, "detail": corpo}
    await pg.fill('[id="loginBox:itxUsuario::content"]', u)
    # O CAMPO DE USUÁRIO DISPARA UM RE-RENDER ASSÍNCRONO (ADF carrega os exercícios da conta). Medido em
    # 24/10/2026 com sonda no SIAFE 1: preencher a senha logo em seguida a perdia, e o <select> voltava para
    # 2023 — 10 tentativas seguidas. Esperar a rede assentar ANTES da senha e do ano resolve o formulário.
    await pg.press('[id="loginBox:itxUsuario::content"]', "Tab")
    from playwright.async_api import TimeoutError as _PwTimeout
    try:
        await pg.wait_for_load_state("networkidle", timeout=10000)
    except _PwTimeout as exc:  # assentar é melhor-esforço; o retry do ano/senha abaixo cobre
        logger.debug("login SIAFE: rede não assentou após o usuário: %s", exc)
    await pg.wait_for_timeout(800)
    await pg.fill('[id="loginBox:itxSenhaAtual::content"]', p)
    if exercicio:
        alvo = str(exercicio)
        for _ in range(12):
            try:
                await pg.select_option('[id="loginBox:cbxExercicio::content"]', label=alvo)
            except Exception:
                break
            await pg.wait_for_timeout(150)
            atual = await pg.evaluate("""()=>{const s=document.getElementById('loginBox:cbxExercicio::content');return s?(s.options[s.selectedIndex]||{}).label:'';}""")
            if atual == alvo:
                break
        # ANO FORA DA LISTA = erro com nome. Antes o `break` acima seguia calado no exercício PADRÃO
        # (11/11/2026: SIAFE 2 oferece só 2023–2027; pedir 2022 logou em 2026 e gravou OBs de 2026 como 2022).
        atual = await pg.evaluate("""()=>{const s=document.getElementById('loginBox:cbxExercicio::content');return s?(s.options[s.selectedIndex]||{}).label:'';}""")
        if atual != alvo:
            opcoes = await pg.evaluate("""()=>{const s=document.getElementById('loginBox:cbxExercicio::content');return s?[...s.options].map(o=>o.label).filter(l=>/^\\d{4}$/.test(l)):[];}""")
            return {"ok": False, "erro": "exercicio_indisponivel", "ano": exercicio, "disponiveis": opcoes,
                    "detail": f"Exercício {exercicio} não está na tela de login deste SIAFE ({LOGIN_URL}); "
                              f"oferecidos: {', '.join(opcoes) or 'nenhum'}."}
        # repõe a senha se o re-render do ADF a limpou
        if (await pg.evaluate("""()=>{const e=document.getElementById('loginBox:itxSenhaAtual::content');return e?e.value.length:0;}""")) == 0:
            await pg.fill('[id="loginBox:itxSenhaAtual::content"]', p)
    await pg.wait_for_timeout(400)
    try:
        await pg.click('[id="loginBox:btnConfirmar"]', timeout=8000)
    except Exception:
        # o clique pode disparar a navegação ENQUANTO o evaluate roda → "context destroyed" é, na prática,
        # o login prosseguindo. Tolerar (o fluxo abaixo espera/verifica o estado).
        try:
            await pg.evaluate("""()=>{const b=document.getElementById('loginBox:btnConfirmar');if(b)b.click();}""")
        except Exception as exc:
            logger.debug("clique JS de fallback no botão de login (loginBox:btnConfirmar) falhou: %s", exc)
    await pg.wait_for_timeout(4000)
    # EXERCÍCIO BLOQUEADO para esta conta? (ex.: "O SIAFE-Rio 2023 está bloqueado...")
    body0 = ((await pg.inner_text("body")) or "")
    if "bloqueado" in body0.lower() and "exerc" in body0.lower() or "está bloqueado" in body0.lower():
        return {"ok": False, "erro": "exercicio_bloqueado", "ano": exercicio,
                "detail": f"Exercício {exercicio} bloqueado para esta conta (pedir liberação ao Administrador do SIAFE)."}
    # SENHA EXPIRADA (build 202609021528, 02/09/2026): o SIAFE abre o popup "Senha Expirada — informe uma
    # nova senha". Sem este teste, o clicador genérico abaixo apertava "Ok" com os campos vazios, o popup
    # fechava e o erro que sobrava era um "login_falhou" mudo — 7 dias de coleta zero sem ninguém saber
    # por quê. Trocar a senha é ato do DONO; aqui só se nomeia o motivo.
    # ERRO INTERNO DO SIAFE (24/10/2026, SIAFE 1 desde 13/09): com o formulário CERTO, o servidor responde
    # NullPointerException no RootMenuParser (montagem do menu do usuário) e cai em errorDisplay.jsp. Não é
    # bloqueio nem formulário: é o servidor/perfil. Nomear o motivo evita 652 tentativas mudas no dreno.
    if "nullpointerexception" in body0.lower() or "ocorreu um erro interno" in body0.lower():
        return {"ok": False, "erro": "erro_interno_siafe",
                "detail": "SIAFE respondeu erro interno (NullPointerException no RootMenuParser ao montar o menu "
                          "do usuário). Formulário correto; falha do servidor/perfil. Testar login manual e, se "
                          "repetir, abrir chamado na SEFAZ."}
    if _SENHA_INCORRETA in body0.lower():
        return dict(_ERRO_SENHA_INCORRETA)
    if "senha expirada" in body0.lower() or "sua senha expirou" in body0.lower():
        return {"ok": False, "erro": "senha_expirada",
                "detail": "SIAFE exige NOVA senha na tela de login (popup 'Senha Expirada'). "
                          "Dono: definir a nova senha no SIAFE e atualizar SIAFE_PASS no .env."}
    # SEQUÊNCIA DE POPUPS pós-Ok (sessão única "já logado" + MFA da build 13/07/2026 + avisos/termos).
    # Clica nos botões conhecidos até não haver mais (até 7 rodadas). MFA tem tratamento próprio ANTES do
    # clique genérico (senão o "Ok" do diálogo MFA seria clicado com o código vazio).
    for _ in range(7):
        # A senha expirada pode aparecer DEPOIS dos 4 s iniciais (05:00 de 09/09: o teste acima não viu
        # o popup e o clicador genérico o fechou — 'login_falhou' de novo). Reler a cada rodada.
        corpo_rodada = ((await pg.inner_text("body")) or "").lower()
        if _SENHA_INCORRETA in corpo_rodada:
            return dict(_ERRO_SENHA_INCORRETA)
        if "senha expirada" in corpo_rodada or "sua senha expirou" in corpo_rodada:
            return {"ok": False, "erro": "senha_expirada",
                    "detail": "SIAFE exige NOVA senha na tela de login (popup 'Senha Expirada'). "
                              "Dono: definir a nova senha no SIAFE e atualizar SIAFE_PASS no .env."}
        # EXERCÍCIO BLOQUEADO QUE CHEGA TARDE (14/11/2026, build 202611091117, exercício 2023): o aviso "O SIAFE-Rio
        # 2023 está bloqueado. Somente usuários com permissão podem acessá-lo." às vezes aparece depois dos 4 s e o
        # clicador abaixo apertava o "OK" dele — sobrava `login_falhou` mudo (mesma família da senha expirada).
        if "está bloqueado" in corpo_rodada and "somente usuários com permissão" in corpo_rodada:
            return {"ok": False, "erro": "exercicio_bloqueado", "ano": exercicio,
                    "detail": f"Exercício {exercicio} bloqueado para esta conta (pedir liberação ao Administrador do SIAFE)."}
        if await _mfa_presente(pg):
            r = await _resolver_mfa(pg)
            if not r.get("ok"):
                return r
            await pg.wait_for_timeout(3000)
            continue
        agiu = await pg.evaluate(
            """()=>{
                if ((document.body.innerText||'').includes('Autenticação Multifator')) return null;
                const vis = el => { if(!el) return false; const r=el.getBoundingClientRect(); const s=getComputedStyle(el);
                    return r.width>0 && r.height>0 && s.visibility!=='hidden' && s.display!=='none'; };
                // 1) botão "Sim" do diálogo de sessão única (id conhecido)
                const sim = document.getElementById('myBtnConfirm');
                if (vis(sim)) { sim.click(); return 'sim'; }
                // 2) qualquer botão/link visível de confirmação/aviso
                const alvo = ['Sim','Continuar','Confirmar','Ciente','Estou ciente','Acessar','Prosseguir','Fechar','OK','Ok'];
                const els = [...document.querySelectorAll('button,a,input[type=button],input[type=submit]')];
                for (const t of alvo) {
                    const el = els.find(e => ((e.innerText||e.value||'').trim()===t) && vis(e)
                                              && (e.id||'').indexOf('loginBox:btnConfirmar')<0);
                    if (el) { el.click(); return t; }
                }
                return null;
            }""")
        if not agiu:
            if await _mfa_presente(pg):
                continue
            break
        await pg.wait_for_timeout(2800)
    await pg.wait_for_timeout(3000)
    body = ((await pg.inner_text("body")) or "")
    bl = body.lower()
    # marcadores de sucesso: sumiu o campo de senha do login E/OU apareceu o menu do workspace
    tem_senha_login = await pg.evaluate("""()=>!!document.getElementById('loginBox:itxSenhaAtual::content')""")
    tem_workspace = await pg.evaluate("""()=>[...document.querySelectorAll('a.xyo')].some(e=>(e.innerText||'').trim()==='Execução')||/workspace/.test(location.href)""")
    # Não logar o corpo da página pós-login (higiene: evita despejar conteúdo sensível em stdout/log).
    print(f"   [login] url={pg.url} | senha_login={tem_senha_login} workspace={tem_workspace}", flush=True)
    if any(k in bl for k in ("token", "código de verificação", "autenticação de dois",
                             "autenticação multifator", "código de autenticação")):
        return {"ok": False, "erro": "mfa", "detail": "SIAFE pediu MFA e o código não foi resolvido a tempo."}
    if not tem_workspace and _AVISO_SEFAZ in " ".join(bl.split()):
        return {"ok": False, "erro": "aviso_sefaz", "url": pg.url, "detail": " ".join(body.split())[:300]}
    if tem_workspace or not tem_senha_login:
        return {"ok": True, "url": pg.url}
    try:
        await pg.screenshot(path=str(_REPO / "data/sei_cache/ERRO_login.png"))
    except Exception as exc:
        logger.debug("screenshot de erro de login (ERRO_login.png) falhou: %s", exc)
    return {"ok": False, "erro": "login_falhou", "url": pg.url, "body": body[:300]}


async def _mfa_presente(pg) -> bool:
    """Diálogo de Autenticação Multifator na tela? (novo na build 4.168.13, 13/07/2026 — código por e-mail).
    Sinal robusto: o campo de token do form MFA visível (id exato); fallback textual."""
    try:
        campo = await pg.evaluate(
            """()=>{const e=document.getElementById('loginBox:frmTokenMfa:itxTokenMfa::content');
                if(!e) return false; const r=e.getBoundingClientRect(); const s=getComputedStyle(e);
                return r.width>0 && r.height>0 && s.visibility!=='hidden' && s.display!=='none';}""")
        if campo:
            return True
        body = ((await pg.inner_text("body")) or "").lower()
    except Exception:
        return False
    return "autenticação multifator" in body or "código de autenticação" in body


async def _resolver_mfa(pg, timeout_s: int = 900) -> dict:
    """Resolve o MFA: marca "Dispensar código neste dispositivo por 30 dias" (persiste no perfil de browser),
    pede o código ao Mestre Jorge via Telegram (chega no e-mail ALERJ dele) e aguarda o Yoda gravar o flag
    (`siafe codigo NNNNNN` → siafe_coord.set_mfa). Preenche e confirma."""
    from compliance_agent import siafe_coord
    pedido_ts = time.time()
    siafe_coord.marcar_pedido_mfa()
    siafe_coord.notificar(
        "🔐 JFN — SIAFE-2 agora exige código MFA (mudança da SEFAZ em 13/07).\n\n"
        "Um código acabou de ser enviado ao seu e-mail da ALERJ.\n"
        "Responda aqui com o código — sozinho ou como /siafe XXXX.\n\n"
        "Vou marcar 'dispensar por 30 dias' — só pedirei de novo no mês que vem.")
    print("   [mfa] aguardando código do Mestre via Telegram...", flush=True)
    codigo = ""
    # DUAS PORTAS, PORQUE UMA DELAS NUNCA EXISTIU. `siafe_coord.get_mfa()` lê um flag que o Yoda
    # deveria gravar ao receber "siafe codigo XXXX" — mas NÃO HÁ handler que chame `set_mfa`: o
    # único chamador é o CLI (`siafe_coord.py:144`). Ou seja, a mensagem instruía o dono a responder
    # um comando que ninguém escutava, e a sessão ficava presa até o timeout.
    #
    # Medido em 2026-08-18: sessão parada 35 min pedindo o código, com o dono respondendo o formato
    # certo. Destravou só quando gravei o flag à mão.
    #
    # A segunda porta JÁ FUNCIONAVA e é usada pelo `siafe_session.py`: captura PASSIVA do state.db
    # do Yoda, sem handler nenhum. `extrair_codigo` aceita alfanumérico misto (o SIAFE manda
    # "wmNY6bkR", não 6 dígitos). Reaproveitar é melhor que remendar o Hermes — que o update
    # sobrescreve (ver `hermes-update-destroi-patches-locais`).
    from compliance_agent.mfa_telegram import extrair_codigo, mensagens_novas_telegram
    visto = pedido_ts - 60
    while time.time() - pedido_ts < timeout_s:
        codigo = siafe_coord.get_mfa(depois_de=pedido_ts - 60)
        if codigo:
            break
        try:
            for ts, texto in mensagens_novas_telegram(visto):
                visto = max(visto, ts)
                cod = extrair_codigo(texto)
                if cod:
                    codigo = cod
                    siafe_coord.set_mfa(cod)      # grava para quem só olha o flag
                    break
        except (sqlite3.Error, OSError, ImportError, ValueError) as exc:
            # ESPECÍFICO, não `Exception`: a catraca `test_except_exception_nao_cresce` reprovou o
            # genérico (1627 > 1626) e tem razão — aqui as falhas possíveis são o state.db do Yoda
            # ilegível/ausente (sqlite3/OSError), o módulo não instalado (ImportError) ou timestamp
            # corrompido (ValueError). Qualquer outra coisa é bug e DEVE subir.
            print(f"   [mfa] captura passiva falhou ({exc}); resta o flag", flush=True)
        if codigo:
            break
        await asyncio.sleep(10)
    if not codigo:
        return {"ok": False, "erro": "mfa_sem_codigo",
                "detail": f"Mestre não enviou o código MFA em {timeout_s//60}min (basta responder o código no Telegram)."}
    print("   [mfa] código recebido — preenchendo", flush=True)
    # IDs EXATOS do diálogo MFA (build 4.168.13). O form de login (usuário/senha) CONTINUA no DOM
    # atrás do popup — um seletor genérico digitava o código no campo Senha e a validação falhava.
    # Preenchimento NATIVO (Playwright type/press): o input ADF só comita o valor no modelo com
    # eventos de tecla reais — setar .value por JS não basta.
    campo = '[id="loginBox:frmTokenMfa:itxTokenMfa::content"]'
    try:
        await pg.click(campo, timeout=8000)
        await pg.fill(campo, "")
        await pg.type(campo, codigo, delay=60)  # digitação real, tecla a tecla
        # "dispensar 30 dias" → o cookie do perfil persistente evita novo MFA por 1 mês
        try:
            await pg.check('[id="loginBox:frmTokenMfa:ckTrustDevice::content"]', timeout=3000)
        except Exception as exc:
            logger.debug("checkbox 'dispensar 30 dias' não marcado (segue sem persistir): %s", exc)
    except Exception as exc:
        try:
            await pg.screenshot(path=str(_REPO / "data/sei_cache/ERRO_mfa.png"))
        except Exception:
            logging.getLogger(__name__).debug("exceção tolerada em siafe_ob_orcamentaria", exc_info=True)
        return {"ok": False, "erro": "mfa_campo_nao_encontrado", "detail": f"campo MFA inacessível: {exc}"}
    await pg.wait_for_timeout(400)
    # confirma: Enter no campo E clique no botão (o que disparar primeiro resolve)
    try:
        await pg.press(campo, "Enter")
    except Exception as exc:
        logger.debug("Enter no campo MFA falhou (segue p/ o clique do botão): %s", exc)
    try:
        await pg.click('[id="loginBox:frmTokenMfa:btnConfirmToken"]', timeout=5000)
    except Exception as exc:
        logger.debug("clique no botão Ok do MFA falhou (Enter pode ter resolvido): %s", exc)
    await pg.wait_for_timeout(4500)
    if await _mfa_presente(pg):
        # deixa evidência p/ diagnóstico (o valor entrou no campo? há msg de erro?)
        try:
            await pg.screenshot(path=str(_REPO / "data/sei_cache/ERRO_mfa.png"))
        except Exception:
            logging.getLogger(__name__).debug("exceção tolerada em siafe_ob_orcamentaria", exc_info=True)
        return {"ok": False, "erro": "mfa_codigo_rejeitado",
                "detail": "Código MFA preenchido mas o diálogo persiste (código errado/expirado?)."}
    siafe_coord.notificar("✅ Código MFA aceito — coleta SIAFE retomada. Dispensa de 30 dias marcada.")
    return {"ok": True}


async def _shot(pg, nome):
    # screenshots só quando JFN_SIAFE_DEBUG está setado, e vão para /tmp (efêmero) — não acumulam na base.
    if not os.environ.get("JFN_SIAFE_DEBUG"):
        return
    try:
        await pg.screenshot(path=f"/tmp/siafe_nav_{nome}.png")
    except Exception as exc:
        logger.debug("screenshot de debug siafe_nav_%s falhou: %s", nome, exc)


async def _contar_linhas(pg) -> int:
    return await pg.evaluate(
        r"""()=>{const db=document.getElementById('""" + TABLE_DB + r"""');
            return db ? [...db.querySelectorAll('tr')].filter(tr=>/20\d\dOB\d{5,6}/.test(tr.innerText||'')).length : 0;}""")


async def _glasspane_ativo(pg) -> bool:
    """True se há um glasspane/spinner de carregamento do ADF visível (tabela ainda carregando)."""
    return await pg.evaluate(r"""()=>{
        const vis = e => { const r=e.getBoundingClientRect(); const s=getComputedStyle(e);
            return r.width>3 && r.height>3 && s.visibility!=='hidden' && s.display!=='none'; };
        return [...document.querySelectorAll('.AFBlockingGlassPane,[id*="glassPane"],[id*="GlassPane"],.xlk,.x1ie')].some(vis);
    }""")


async def tabela_pronta(pg) -> bool:
    """Detector de 'load concluído': tabela existe + tem linhas de OB + sem glasspane + contagem estável."""
    if await _glasspane_ativo(pg):
        return False
    n1 = await _contar_linhas(pg)
    if n1 <= 0:
        return False
    await pg.wait_for_timeout(1500)
    if await _glasspane_ativo(pg):
        return False
    n2 = await _contar_linhas(pg)
    return n2 == n1 and n2 > 0  # estável entre duas leituras


_JS_RECADO = r"""(passar)=>{
    if ((document.body.innerText||'').toLowerCase().includes('nosso serviço de segurança da informação')) return '';
    const visto = e => e.getClientRects().length > 0;
    if (/aberto em outra janela/i.test(document.body.innerText||'')) {
        const sim = [...document.querySelectorAll('button,a,input,span,div,td')].filter(e => visto(e) && !e.children.length && (e.innerText||e.value||'').trim() === 'Sim')[0];
        if (sim) { sim.click(); return 'Sim'; } }
    const folhas = (raiz, r) => [...raiz.querySelectorAll('*')].filter(e => visto(e) && !e.children.length && r.test((e.innerText||e.value||e.textContent||'').trim()));
    const campo = e => [...e.querySelectorAll('input:not([type=hidden]):not([type=button]),select,textarea')].some(visto);
    for (const ok of folhas(document, /^(ok|fechar|ciente)$/i)) {
        let c = ok; const prox = () => folhas(c, /^próxim[ao]$/i)[0];
        const caixa = () => c.matches('[role=dialog],[role=alertdialog]') || prox();
        while (c.parentElement && c.parentElement !== document.body && !caixa()) c = c.parentElement;
        if (!caixa() || campo(c)) continue;
        const el = passar ? prox() : ok;
        if (!el) return '-';
        el.click(); return (el.innerText||el.value||el.textContent||'').trim(); }
    return '';}"""


async def fechar_recado(pg, paginas: int = 40) -> int:
    """Fecha o recado que cobre o menu, qualquer que seja o texto ou o número de páginas: OK; se continuar, «Próxima» e OK de
    novo. 29/12/2026: o recado do Natal, com o OK apagado até a última página, matava toda navegação sem dizer por quê.
    Caixa com campo de preencher (senha nova, filtro) não é recado: não se toca. «O Sistema está aberto em outra janela» leva Sim: o
    SIAFE só deixa uma janela ativa por vez, com o mesmo login."""
    from tools.siafe_mapear import _ev                              # aguenta a navegação que o próprio clique dispara
    n = 0
    for i in range(2 * paginas):
        feito = await _ev(pg, _JS_RECADO, bool(i % 2))              # OK; se o recado continua, «Próxima»; e OK de novo
        if not feito:
            break
        n += feito != "-"
        await pg.wait_for_timeout(1500)
    if n:
        print(f"   [recado] {n} clique(s) para fechar o recado do SIAFE", flush=True)
    return n


async def _clicar_ate(pg, js_clique: str, rotulo: str, tentativas: int = 10, passo_ms: int = 3000) -> bool:
    """Clica até o item `rotulo` do menu seguinte aparecer. 25/12/2026: o clique dado logo depois do login se perdia (a tela
    já mostra o menu e ainda não responde), os passos seguintes não achavam nada e a passada morria em `login_nav` depois de
    esperar 90 s pela grade: 43 dias de releitura perdidos assim. Contar segundos não prova que o menu abriu."""
    from playwright.async_api import Error as PWError
    ver = r"""(r)=>[...document.querySelectorAll('a')].some(e=>e.offsetParent&&(e.innerText||'').trim().toLowerCase().normalize('NFD')
        .replace(/[\u0300-\u036f]/g,'').replace(/\s+/g,' ')===r)"""
    for _ in range(tentativas):
        try:
            if await pg.evaluate(ver, rotulo):
                return True
            await fechar_recado(pg)
            await pg.evaluate(js_clique)
        except PWError as exc:                    # a página trocou no meio do clique: é o menu andando
            logger.debug("menu do SIAFE em troca de página: %s", str(exc)[:80])
        await pg.wait_for_timeout(passo_ms)
    return False


async def _navegar(pg) -> dict:
    """Execução → Execução Financeira → OB Orçamentária. Retorna {ok, itens_submenu} ou {ok: False, parou_em}."""
    await _shot(pg, "0_poslogin")
    if not await _clicar_ate(pg, r"""()=>{const a=[...document.querySelectorAll('a.xyo')].find(e=>(e.innerText||'').trim()==='Execução');if(a)a.click();}""",
                             "execucao financeira"):
        return {"ok": False, "parou_em": "Execução"}
    await _shot(pg, "1_execucao")
    # TEXTO PRIMEIRO, id como último recurso. O id `pt1:pt_np3:1:...` é o ÍNDICE do item no menu
    # do SIAFE 2; no SIAFE 1 o mesmo id existe e aponta para OUTRO item (lá "Execução" é o índice
    # 3), então o clique cego levava a sessão para fora do sistema e caía na página de bloqueio da
    # SEFAZ — que parece bloqueio de IP e não é: `curl` no login do www5 devolve a página normal, e
    # o print pós-login mostra o SIAFE-Rio aberto no exercício certo. Índice de menu não é
    # identidade; o rótulo é.
    if not await _clicar_ate(pg, r"""()=>{
        const norm = s => (s||'').trim().toLowerCase().replace(/\s+/g,' ');
        const a = [...document.querySelectorAll('a.xyo')]
                    .find(e => norm(e.innerText) === 'execução financeira'
                            || norm(e.innerText) === 'execucao financeira')
                  || document.getElementById('pt1:pt_np3:1:pt_cni4::disclosureAnchor');
        if (a) a.click();
    }""", "ob orcamentaria"):
        return {"ok": False, "parou_em": "Execução Financeira"}
    await _shot(pg, "2_execfinanceira")
    itens = await pg.evaluate(r"""()=>[...document.querySelectorAll('a')].map(e=>(e.innerText||'').trim()).filter(t=>t.length>2&&t.length<60)""")
    # clica EXATAMENTE em "OB Orçamentária" (não em "Execução Orçamentária", que também casa "orçamentária")
    clicou = await pg.evaluate(r"""()=>{
        const norm = s => (s||'').trim().toLowerCase().replace(/\s+/g,' ');
        const els = [...document.querySelectorAll('a')];
        let el = els.find(e => norm(e.innerText)==='ob orçamentária' || norm(e.innerText)==='ob orcamentaria');
        if(!el) el = els.find(e => /^ob\s+or[çc]ament[áa]ria$/.test(norm(e.innerText)));
        if(el){el.click();return (el.innerText||'').trim();}
        return null;
    }""")
    await pg.wait_for_timeout(2000)
    await _shot(pg, "3_clicou_ob_orcamentaria")
    # a grade é PESADA e demora bastante a aparecer/carregar — espera a tabela (poll até ~90s)
    achou = False
    for i in range(45):
        await pg.wait_for_timeout(2000)
        try:  # o evaluate pode estourar "context destroyed" se um PPR/navegação está em voo — tolerar e repetir
            achou = await pg.evaluate(r"""()=>!!document.querySelector('[id*="tblOBOrcamentaria"]')""")
        except Exception:
            achou = False
        if achou:
            break
        if i in (10, 25):
            await _shot(pg, f"4_aguardando_tabela_{i}")
    # detector de LOAD CONCLUÍDO: espera a tabela ficar pronta (linhas + sem spinner + contagem estável)
    pronta = False
    if achou:
        for i in range(30):  # até ~70s
            if await tabela_pronta(pg):
                pronta = True
                break
            # 30/12/2026: o dia subdividido acaba na fatia «2026OB9», vazia; o SIAFE guarda o filtro, a grade da coleta seguinte abria sem
            # linhas, e a limpeza só vinha depois de «pronta»: três tentativas perdidas na mesma sessão, e por fim outro login.
            if i in (4, 15) and not await _glasspane_ativo(pg) and await _contar_linhas(pg) == 0:
                await limpar_filtro(pg)
            await pg.wait_for_timeout(2000)
    await _shot(pg, "5_tabela_final")
    n_ini = await _contar_linhas(pg) if achou else 0
    return {"ok": bool(achou and pronta), "clicou": clicou, "linhas_iniciais": n_ini,
            "itens_submenu": [t for t in itens if "ob" in t.lower() or "orçament" in t.lower() or "orcament" in t.lower()][:10]}


async def _remover_limite(pg) -> str:
    """Marca o checkbox `chkRemoveLimit` da tabela OB Orçamentária p/ remover o teto de 1000 registros por
    consulta (ver docs/SIAFE-RIO2-GUIA-AUTOMACAO.md §5 — destrava o gargalo §8b). Best-effort: se o checkbox
    não existir ou já estiver marcado, segue o fluxo (com o limite padrão / filtros). Dispara o PPR do ADF e
    aguarda a tabela recarregar. Retorna 'marcado'|'ja_marcado'|'ausente'."""
    estado = await pg.evaluate(r"""()=>{
        const cb = document.getElementById('pt1:tblOBOrcamentaria:chkRemoveLimit::content')
                 || document.querySelector('[id*="tblOBOrcamentaria"][id*="chkRemoveLimit"][type="checkbox"]');
        if(!cb) return 'ausente';
        if(cb.checked) return 'ja_marcado';
        cb.click(); cb.dispatchEvent(new Event('change',{bubbles:true}));
        return 'marcado';
    }""")
    if estado == "marcado":
        # ADF recarrega a tabela sem o limite — aguardar o glasspane sumir / a tabela ficar pronta
        for _ in range(20):  # ~30s
            await pg.wait_for_timeout(1500)
            if await tabela_pronta(pg):
                break
    return estado


TABLE_SCROLLER = "pt1:tblOBOrcamentaria:tabViewerDec::scroller"


def _chave_linha(r: list, header: list) -> tuple[str, str] | None:
    """(número, UG emitente) da linha, a identidade da OB; None = não é linha de OB. 25/12/2026: a colheita descartava a
    repetida só pelo NÚMERO, que se repete entre unidades. Na consulta por DIA, 2026OB00885 da UG 590100 apagava a da 133100;
    e a linha a menos ainda baixava a conta do dia cortado para aquém do platô (16/10: 972), que passava por completo."""
    m = OB_RE.search(" ".join(r))      # com o «P» da provisória: OB19460P e OB19460 são duas linhas
    if not m:
        return None
    i = next((k for k, h in enumerate(header) if _LABEL2COL.get(_norm_label(h)) == "ug_emitente"), None)
    ug = r[i] if i is not None and i < len(r) else next((c for c in r if re.fullmatch(r"\d{6}", c)), "")
    return m.group(0), ug


async def _total_declarado(pg) -> int | None:
    """Quantas linhas o SIAFE diz que a consulta tem (`_rowCount` dos blocos da tabela); None = a tela não disse."""
    n = await pg.evaluate(r"""()=>{const db=document.getElementById('""" + TABLE_DB + r"""');
        const t=db&&db.querySelector('table[_rowCount]');return t?+t.getAttribute('_rowCount'):null;}""")
    return int(n) if n and n > 0 else None


async def _colher(pg, maxn: int, vistos: set, linhas: list, save_cb=None) -> list:
    """Colhe as OBs ROLANDO O CONTAINER VIRTUAL (`::scroller`, ~40000px), colhendo o corpo (`::db`) a cada
    passo. A tabela é virtualizada (só ~50 linhas no DOM por vez) e tem limite de 1000 registros por
    consulta — rolar o ::db (1950px) não bastava; é o ::scroller que dispara o fetch do ADF.
    Levanta SessaoPerdida se deslogar. `save_cb()` persiste o progresso."""
    header = await pg.evaluate(r"""()=>{
        const h=document.querySelector('[id="pt1:tblOBOrcamentaria:tabViewerDec::ch"]')||document.querySelector('[id*="tblOBOrcamentaria"][id*="::ch"]');
        if(!h)return[];return [...h.querySelectorAll('th,td')].map(c=>(c.innerText||'').replace(/\s+/g,' ').trim()).filter(x=>x);
    }""")
    js_rows = r"""()=>{const db=document.getElementById('""" + TABLE_DB + r"""');const o=[];if(db)db.querySelectorAll('tr').forEach(tr=>{const tds=[...tr.querySelectorAll('td')].map(td=>(td.innerText||'').replace(/\s+/g,' ').trim());if(tds.some(x=>x))o.push(tds);});return o;}"""
    js_geo = r"""()=>{const s=document.getElementById('""" + TABLE_SCROLLER + r"""');return s?{top:s.scrollTop,sh:s.scrollHeight,ch:s.clientHeight}:null;}"""

    def js_scroll_to(y):
        return (r"""()=>{const s=document.getElementById('""" + TABLE_SCROLLER + r"""');
            if(!s)return -1;s.scrollTop=""" + str(int(y)) + r""";
            s.dispatchEvent(new Event('scroll',{bubbles:true}));return s.scrollTop;}""")

    async def _harvest():
        novos = 0
        for r in await pg.evaluate(js_rows):
            k = _chave_linha(r, header)
            if k and k not in vistos and len([c for c in r if c]) >= 4:
                vistos.add(k); linhas.append(r); novos += 1
        return novos

    # Consulta nova e total declarado: para quando a conta fecha, sem rolar em vão até o fim (25/12/2026).
    total = None if vistos else await _total_declarado(pg)
    await _harvest()  # 1ª janela (já no DOM)
    geo = await pg.evaluate(js_geo) or {"sh": 0, "ch": 727}
    sh, ch = geo["sh"], max(geo["ch"], 300)
    passo = int(ch * 0.7)  # sobreposição p/ não pular linhas
    y, seco, ciclo = 0, 0, 0
    while len(linhas) < maxn and seco < 10 and not (total and len(vistos) >= total):
        y += passo
        # No fim da rolagem com a conta aberta falta o último bloco, que o ADF entrega atrasado: subir uma tela e descer de
        # novo refaz o pedido. 15/10/2026: 147 de 162 e 649 de 664, sempre as 15 últimas, porque saía no 1º giro sem linha.
        no_fim = bool(total) and seco > 0 and y >= sh - ch
        if no_fim:
            await pg.evaluate(js_scroll_to(max(0, sh - 3 * ch)))
            await pg.wait_for_timeout(700)
        await pg.evaluate(js_scroll_to(y))
        await pg.wait_for_timeout(2200 if no_fim else 1100)  # espera o ADF buscar/renderizar o próximo bloco
        novos = await _harvest()
        seco = 0 if novos else seco + 1
        if save_cb and novos:
            save_cb(header, linhas)
        ciclo += 1
        # chegou ao fim do scroller? recalcula (pode crescer conforme carrega) e encerra se passou do fim
        geo = await pg.evaluate(js_geo)
        if geo:
            sh = max(sh, geo["sh"])
            if y >= sh - ch and not novos and not total:
                break
        if ciclo % 8 == 0 and await _sessao_perdida(pg):
            if save_cb:
                save_cb(header, linhas)
            raise SessaoPerdida(f"deslogado após colher {len(linhas)} OBs")
    if save_cb:
        save_cb(header, linhas)
    return header


def _ckpt_load(exercicio: int) -> tuple[set, list, list]:
    try:
        d = json.loads(_CKPT.read_text(encoding="utf-8"))
        if d.get("exercicio") == exercicio:
            linhas = d.get("linhas", [])
            vistos = set()
            for r in linhas:
                if k := _chave_linha(r, d.get("header", [])):
                    vistos.add(k)
            return vistos, linhas, d.get("header", [])
    except Exception as exc:
        logger.debug("checkpoint de OBs (exercício %s) ausente ou ilegível em %s: %s", exercicio, _CKPT, exc)
    return set(), [], []


def _ckpt_save(exercicio: int, header: list, linhas: list):
    try:
        _CKPT.parent.mkdir(parents=True, exist_ok=True)
        _CKPT.write_text(json.dumps({"exercicio": exercicio, "header": header, "linhas": linhas},
                                    ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        logger.warning("falha ao salvar checkpoint de OBs (exercício %s) em %s: %s", exercicio, _CKPT, exc)


_PROFILE = _REPO / "data" / "siafe_profile"


_AGENTE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"


# JANELA PERMANENTE (30/12/2026, dono: «Siafe vc nao pode fazer dezenas de logins. Use sessoes permanentes. Sem abrir e fechar janelas»).
# O Chromium roda na própria unidade do systemd e segue vivo entre as rotinas; cada uma se liga à MESMA janela, que nunca é fechada.
# Uma só: «O Sistema está aberto em outra janela» — o SIAFE deixa uma ativa por vez, e a janela nova derrubava a anterior.
PORTA_JANELA = 9444
_UNIDADE_JANELA = "jfn-siafe-janela"
_VIVA = _REPO / "data" / "siafe_sessao_viva.json"
_VIVA_PADRAO = _VIVA
# 31/12/2026: `manter` era um job da fila e, com ela cheia, passava de 3 em 3 h (a sessão vence com 30 min parada): vencia de madrugada, cada
# rotina gastava um login e o teto do dia acabava às 21h. Agora quem chama é o temporizador jfn-siafe-viva, a cada 10 min.
OCIOSA_H = 14.0           # sem rotina usando há mais que isso, `manter` deixa a sessão vencer (cobre a noite inteira)


def _ler_viva() -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST") and _VIVA == _VIVA_PADRAO:
        return {}
    try:
        v = json.loads(_VIVA.read_text(encoding="utf-8"))
        return v if v.get("url") and v.get("exercicio") else {}
    except (OSError, ValueError, AttributeError):
        return {}


def _abrir_chromium(executavel: str) -> None:
    import subprocess
    _PROFILE.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        ["systemd-run", "--user", f"--unit={_UNIDADE_JANELA}", "--collect", "-p", "MemoryMax=2G", "--setenv=TZ=America/Sao_Paulo",
         executavel, "--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--password-store=basic", "--no-first-run",
         "--ignore-certificate-errors", "--lang=pt-BR", "--accept-lang=pt-BR,pt", "--window-size=1600,1000", "--disable-background-timer-throttling",
         "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "--remote-debugging-address=127.0.0.1",
         f"--remote-debugging-port={PORTA_JANELA}", f"--user-agent={_AGENTE}", f"--user-data-dir={_PROFILE}", "about:blank"],
        capture_output=True, text=True, timeout=30)
    if r.returncode:
        logger.warning("janela do SIAFE não abriu: %s", (r.stderr or "")[:200])


async def _janela_permanente(pw):
    """(contexto, página) do Chromium permanente; abre-o se ainda não está no ar."""
    from playwright.async_api import Error as PWError
    for i in range(30):
        try:
            nav = await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORTA_JANELA}", timeout=15_000)
            ctx = nav.contexts[0]
            return ctx, (ctx.pages[0] if ctx.pages else await ctx.new_page())
        except PWError as exc:
            causa = str(exc).splitlines()[0][:160]
            if i == 0:
                await asyncio.to_thread(_abrir_chromium, pw.chromium.executable_path)
            await asyncio.sleep(1)
    raise TimeoutError(f"a janela permanente do SIAFE não respondeu em 30 s: {causa}")


class Sessao:
    """A ligação de um processo com a janela permanente. Terminar só desliga: a janela e o login ficam para a próxima rotina."""

    def __init__(self):
        self.ctx = self.pg = self._pilha = None
        self.logins = self.retomadas = 0

    async def navegador(self, espera_max: float = 900):
        from contextlib import AsyncExitStack

        from playwright.async_api import async_playwright
        if self.ctx is None:
            async with AsyncExitStack() as pilha:
                await pilha.enter_async_context(browser_lock_async(nome="siafe", espera_max=espera_max))
                pw = await pilha.enter_async_context(async_playwright())
                self.ctx, self.pg = await _janela_permanente(pw)
                self._pilha = pilha.pop_all()
        return self.ctx, self.pg

    def _anotar(self, exercicio: int, url: str) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST") and _VIVA == _VIVA_PADRAO:
            return
        _VIVA.write_text(json.dumps({"exercicio": int(exercicio), "url": url, "usada_em": time.time()}), encoding="utf-8")

    def entrou(self, pg, exercicio: int) -> None:
        self.logins += 1
        self._anotar(exercicio, pg.url.split("?")[0])

    async def retomar(self, pg, exercicio: int, espera_s: int = 40, usar: bool = True) -> bool:
        """A janela ainda está logada neste exercício? Não: quem chama faz o login. Outro exercício: sai antes."""
        from playwright.async_api import Error as PWError
        if not (v := _ler_viva()):
            return False
        try:
            if int(exercicio) != int(v["exercicio"]):
                if await _logado(pg):
                    await fechar_recado(pg)
                    await _logout(pg)
                _VIVA.unlink(missing_ok=True)
                return False
            await pg.goto(v["url"], wait_until="domcontentloaded", timeout=60_000)
            for _ in range(espera_s // 2):
                await pg.wait_for_timeout(2000)
                if await _logado(pg):
                    await fechar_recado(pg)
                    self.retomadas += 1
                    if usar:
                        self._anotar(exercicio, v["url"])
                    return True
                if "login" in (pg.url or "").lower():
                    break
        except PWError as exc:
            logger.warning("SIAFE: a janela permanente não respondeu: %s", str(exc)[:160])
        print("   [sessao] a sessão venceu: será preciso um login", flush=True)
        _VIVA.unlink(missing_ok=True)
        return False

    async def fechar(self) -> None:
        pilha, self.ctx, self.pg, self._pilha = self._pilha, None, None, None
        if pilha is not None:
            await pilha.aclose()


async def manter() -> dict:
    """Recarrega a janela para a sessão não vencer entre duas rotinas. NUNCA faz login: sessão vencida fica para quem precisar."""
    v = _ler_viva()
    if not v or _espera_do_aviso() > 0:
        return {"ok": True, "estado": "sem sessão aberta" if not v else "aviso da SEFAZ: não toquei"}
    if time.time() - float(v.get("usada_em") or 0) > OCIOSA_H * 3600:
        return {"ok": True, "estado": f"sem uso há mais de {OCIOSA_H:g} h: deixo vencer"}
    async with sessao_unica() as s:
        try:
            _, pg = await s.navegador(espera_max=0)
        except TimeoutError as exc:          # 31/12/2026: esperava 15 min pela diária e o systemd matava aos 5; quem usa a janela já a mantém viva
            if "browser_lock_async" not in str(exc):
                raise
            return {"ok": True, "estado": "em uso por outra rotina"}
        return {"ok": True, "estado": "viva" if await s.retomar(pg, v["exercicio"], usar=False) else "venceu", "exercicio": v["exercicio"]}


_SESSAO: ContextVar[Sessao | None] = ContextVar("siafe_sessao", default=None)


@asynccontextmanager
async def sessao_unica():
    """Dentro deste bloco, toda coleta usa o mesmo login. Aninhar é seguro: vale a sessão de fora."""
    if (fora := _SESSAO.get()) is not None:
        yield fora
        return
    s = Sessao()
    ficha = _SESSAO.set(s)
    try:
        yield s
    finally:
        _SESSAO.reset(ficha)
        await s.fechar()
        if s.logins:
            print(f"   [sessao] {s.logins} login(s) para {s.logins + s.retomadas} coleta(s)", flush=True)


@asynccontextmanager
async def navegador(headless: bool = True):
    """(contexto, página) da janela permanente do SIAFE. Toda coleta passa por aqui; ninguém abre navegador próprio."""
    async with sessao_unica() as s:
        try:
            yield await s.navegador()
        except BaseException:
            await s.fechar()
            raise


async def coletar(exercicio=2025, maxn=300, headless=True, vistos=None, linhas=None) -> dict:
    """Uma passada: login → navega → colhe. Acumula em `vistos`/`linhas` (para retomar entre tentativas)."""
    vistos = vistos if vistos is not None else set()
    linhas = linhas if linhas is not None else []
    save_cb = lambda h, ls: _ckpt_save(exercicio, h, ls)
    async with navegador(headless) as (b, pg):
        _t0 = time.time()
        _log = lambda m: print(f"[{time.time()-_t0:5.1f}s] {m}", flush=True)
        try:
            _log("login: iniciando...")
            log = await _login(pg, exercicio)
            _log(f"login: {log}")
            if not log.get("ok"):
                return {"ok": False, "etapa": "login", **log}
            _log("navegação: Execução > Execução Financeira > OB Orçamentária...")
            nav = await _navegar(pg)
            _log(f"navegação: {nav}")
            if not nav.get("ok"):
                try:
                    await pg.screenshot(path=str(_REPO / "data/sei_cache/ERRO_nav_ob_orc.png"))
                except Exception as exc:
                    logger.debug("screenshot de erro de navegação (ERRO_nav_ob_orc.png) falhou: %s", exc)
                return {"ok": False, "etapa": "navegacao", "detail": "tabela tblOBOrcamentaria não apareceu",
                        "itens_submenu": nav.get("itens_submenu")}
            try:
                await b.storage_state(path=str(_STATE))
            except Exception as exc:
                logger.debug("falha ao salvar storage_state da sessão SIAFE em %s: %s", _STATE, exc)
            # remove o teto de 1000 registros/consulta antes de varrer (docs/SIAFE-RIO2-GUIA-AUTOMACAO.md §5)
            lim = await _remover_limite(pg)
            _log("limite 1000: " + {"marcado": "removido via chkRemoveLimit", "ja_marcado": "já removido",
                 "ausente": "checkbox ausente nesta tela — usar filtros/iteração p/ >1000"}.get(lim, lim))
            _log(f"colhendo (rolando a tabela, alvo {maxn})...")
            header = await _colher(pg, maxn, vistos, linhas, save_cb)
            _log(f"colheu {len(linhas)} OBs | header={header}")
            return {"ok": True, "exercicio": exercicio, "header": header, "n": len(linhas), "linhas": linhas}
        finally:
            await _encerrar(pg, b)


async def coletar_resiliente(exercicio=2025, maxn=100000, max_tentativas=24,
                             headless=True, coordenar=True, espera_fallback_s=3600,
                             _sleep=None, _aguardar=None) -> dict:
    """
    Varredura RESILIENTE à sessão única do SIAFE. Se o Mestre Jorge logar e nos derrubar (ou vice-versa),
    a sessão cai: salvamos o progresso (checkpoint) e, em vez de esperar um tempo fixo, **perguntamos no
    Telegram** e aguardamos o Jorge liberar (ele responde 'siafe livre' → o Yoda seta o flag). Aí RETOMAMOS
    de onde paramos. Se `coordenar=False`, cai no modo de espera fixa (`espera_fallback_s`).
    """
    _sleep = _sleep or asyncio.sleep
    try:
        from compliance_agent import siafe_coord
    except Exception:
        siafe_coord = None
    _aguardar = _aguardar or (siafe_coord.aguardar_liberacao if (siafe_coord and coordenar) else None)

    async def _esperar(motivo):
        if _aguardar:
            # roda o aguardar (bloqueante) numa thread para não travar o loop async
            await asyncio.to_thread(_aguardar, motivo)
            if siafe_coord:
                siafe_coord.set_status("coletor_rodando", "varredura em curso")
        else:
            await _sleep(espera_fallback_s)

    vistos, linhas, _ = _ckpt_load(exercicio)
    # antes de logar (e derrubar o Jorge), se ele marcou 'ocupado', pergunta e aguarda liberar
    if siafe_coord and coordenar and siafe_coord.get_status() == "ocupado":
        await _esperar("preciso iniciar a varredura, mas o flag está 'ocupado'")
    for tentativa in range(1, max_tentativas + 1):
        try:
            res = await coletar(exercicio, maxn, headless=headless, vistos=vistos, linhas=linhas)
        except SessaoPerdida as e:
            print(f"[resiliente] sessão perdida ({e}). {len(linhas)} OBs salvas. Coordenando via Telegram...", flush=True)
            await _esperar(f"fui desconectado no meio da varredura (já tenho {len(linhas)} OBs)")
            continue
        if not res.get("ok"):
            if res.get("erro") in ("exercicio_bloqueado", "exercicio_indisponivel"):
                # ano bloqueado para a conta (ex.: 2023) ou fora da tela de login. NÃO insistir — o sweep PULA.
                return {"ok": False, "erro": res.get("erro"), "ano": res.get("ano"),
                        "n": len(linhas), "detail": res.get("detail")}
            if res.get("erro") == "mfa":
                if siafe_coord:
                    siafe_coord.notificar("🔐 SIAFE pediu MFA na varredura — me mande o código, Mestre Jorge.")
                return {"ok": False, "erro": "mfa", "n": len(linhas),
                        "detail": "SIAFE pediu MFA — preciso do código do Mestre Jorge."}
            print(f"[resiliente] falha '{res.get('etapa')}' ({res.get('erro') or res.get('detail')}). Coordenando...", flush=True)
            await _esperar(f"falhei na etapa '{res.get('etapa')}' do SIAFE")
            continue
        if len(linhas) >= maxn:
            return {"ok": True, "completo": False, "exercicio": exercicio,
                    "header": res.get("header", []), "n": len(linhas), "linhas": linhas}
        # passada concluiu sem perder sessão → varredura completa
        return {"ok": True, "completo": True, "exercicio": exercicio,
                "header": res.get("header", []), "n": len(linhas), "linhas": linhas}
    return {"ok": False, "erro": "max_tentativas", "n": len(linhas), "linhas": linhas}


# ── Filtro ADF da OB Orçamentária (IDs VALIDADOS 2026-06-07 — docs/SIAFE-EVOLUCAO-TENTATIVAS §6) ──
_F_DISC = "pt1:tblOBOrcamentaria:sdtFilter::disAcr"
_F_PROP = "pt1:tblOBOrcamentaria:table_rtfFilter:0:cbx_col_sel_rtfFilter::content"
_F_OP = "pt1:tblOBOrcamentaria:table_rtfFilter:0:cbx_op_sel_rtfFilter::content"
_F_VAL_SEL = '[id*="table_rtfFilter:0"] input[type="text"]:visible'  # campo valor (locator robusto)
_FILTRO_CKPT = lambda ex: _REPO / "data" / "sei_cache" / f"siafe_filtro_ckpt_{ex}.json"


async def _click_real(pg, elem_id) -> bool:
    """Clique de MOUSE real no centro do bbox — o ADF IGNORA locator.click()/JS click em
    disclosure/popup (botão pode estar 0x0). Receita validada (siafe_contratos.click_vis)."""
    c = await pg.evaluate(
        """(id)=>{for(const e of document.querySelectorAll('[id=\"'+id+'\"]')){const r=e.getBoundingClientRect();if(r.width>0&&r.height>0)return{x:r.left+r.width/2,y:r.top+r.height/2}}return null}""",
        elem_id)
    if c:
        await pg.mouse.click(c["x"], c["y"]); return True
    return False


async def limpar_filtro(pg, tbl: str = "pt1:tblOBOrcamentaria") -> bool:
    """Tela aberta sem filtro de outra consulta. Na sessão única o SIAFE guarda as linhas do filtro: em 29/12/2026 a UG 180100
    saiu por fatias (2ª linha, «Número começa com») e as 6 UGs seguintes voltaram vazias, dadas como completas. False = a 2ª
    linha continua lá, e nada do que a tela mostrar vale."""
    from compliance_agent.siafe_adf import AdfSync
    adf = AdfSync(pg)
    linha = lambda n: pg.locator(f'[id="{tbl}:table_rtfFilter:{n}:cbx_col_sel_rtfFilter::content"]')
    if await linha(0).count() == 0:
        await _click_real(pg, f"{tbl}:sdtFilter::disAcr"); await adf.wait()
    if await linha(1).count() == 0:
        return True
    for _ in range(3):
        await _click_real(pg, f"{tbl}:btnClearFilter"); await adf.wait()
        for _ in range(5):
            if await linha(1).count() == 0:
                return True
            await pg.wait_for_timeout(2000)
    return False


async def _filtrar(pg, prop, op, valor) -> dict:
    """Filtro: fecha popups → disclosure (mouse real) → Propriedade/Operador (select) →
    Valor (keyboard.type+Enter), esperando o sync do ADF a cada passo. Receita validada."""
    from compliance_agent.siafe_adf import AdfSync
    adf = AdfSync(pg)
    for t in ("OK", "Sim"):  # popups que às vezes cobrem a tela
        try:
            e = pg.get_by_text(t, exact=True).first
            if await e.is_visible(timeout=800):
                await e.click(); await adf.wait()
        except Exception as exc:
            logger.debug("popup '%s' não encontrado/fechado antes do filtro: %s", t, exc)
    if await pg.locator(f'[id="{_F_PROP}"]').count() == 0:
        await _click_real(pg, _F_DISC); await adf.wait()
    if await pg.locator(f'[id="{_F_PROP}"]').count() == 0:
        return {"ok": False, "erro": "painel de filtro não abriu"}
    await pg.locator(f'[id="{_F_PROP}"]:visible').first.select_option(str(prop)); await adf.wait()
    await pg.locator(f'[id="{_F_OP}"]:visible').first.select_option(str(op)); await adf.wait()
    v = pg.locator(_F_VAL_SEL).last
    await v.click(); await v.press("Control+a"); await v.press("Delete")
    await pg.keyboard.type(str(valor), delay=80); await pg.keyboard.press("Enter")
    await adf.wait()
    return {"ok": True, "prop": prop, "op": op, "valor": valor}


def _ckpt_prefixos(ex) -> set:
    p = _FILTRO_CKPT(ex)
    try:
        return set(json.loads(p.read_text())) if p.exists() else set()
    except Exception:
        return set()


def _ckpt_marca(ex, pref) -> None:
    feitos = _ckpt_prefixos(ex); feitos.add(pref)
    try:
        _FILTRO_CKPT(ex).write_text(json.dumps(sorted(feitos)))
    except Exception as exc:
        logger.warning("falha ao gravar checkpoint de prefixo %s (exercício %s): %s", pref, ex, exc)


async def _sweep_sessao(exercicio, prefixos, maxn, headless, _log) -> dict:
    """UMA sessão SIAFE: login+nav, aplica cada prefixo PENDENTE, INGERE por prefixo (persiste) e
    marca o checkpoint. Para na 1ª falha (sessão ~1h caiu) p/ o chamador relogar e continuar."""
    from compliance_agent.siafe_adf import AdfSync
    pend = [p for p in prefixos if p not in _ckpt_prefixos(exercicio)]
    if not pend:
        return {"ok": True, "pendentes": []}
    async with navegador(headless) as (b, pg):
        try:
            lg = await _login(pg, exercicio); _log(f"login: {lg.get('ok')}")
            if not lg.get("ok"):
                return {"ok": False, "etapa": "login"}
            nv = await _navegar(pg); _log(f"nav: {nv.get('ok')}")
            if not nv.get("ok"):
                return {"ok": False, "etapa": "navegacao"}
            try:
                await b.storage_state(path=str(_STATE))
            except Exception as exc:
                logger.debug("falha ao salvar storage_state da sessão SIAFE em %s: %s", _STATE, exc)
            adf = AdfSync(pg); await adf.boot()
            for pref in pend:
                try:
                    fr = await _filtrar(pg, 0, 8, pref)
                    if not fr.get("ok"):
                        _log(f"filtro {pref} falhou ({fr.get('erro')}) — relogar"); return {"ok": False}
                    vistos, linhas = set(), []
                    header = await _colher(pg, maxn, vistos, linhas, None)
                    ing = ingerir(exercicio, header, linhas) if linhas else {"ingeridas": 0}
                    _ckpt_marca(exercicio, pref)
                    _log(f"prefixo {pref}: {len(linhas)} OBs, {ing.get('ingeridas')} ingeridas ✓")
                except Exception as e:
                    _log(f"prefixo {pref} ERRO {type(e).__name__}: {str(e)[:70]} — relogar")
                    return {"ok": False}
            return {"ok": True, "pendentes": []}
        finally:
            await _encerrar(pg, b)


async def coletar_filtrado(exercicio=2026, prefixos=None, headless=True, maxn=4000, max_sessoes=8) -> dict:
    """Sweep RESUMÍVEL por filtro Número 'começa com' (fura o teto de 1000). Ingere e dá checkpoint
    POR PREFIXO; se a sessão do SIAFE cair (~1h máx) ou der erro, RELOGA e CONTINUA de onde parou.
    Default: {ex}OB0..{ex}OB9 (subdividir prefixos se um bloco passar de ~1000)."""
    import time as _t
    if not prefixos:
        prefixos = [f"{exercicio}OB{d}" for d in range(10)]
    t0 = _t.time(); _log = lambda m: print(f"[{_t.time()-t0:6.1f}s] {m}", flush=True)
    for sessao in range(max_sessoes):
        if not [p for p in prefixos if p not in _ckpt_prefixos(exercicio)]:
            _log("todos os prefixos concluídos ✓")
            break
        pend = [p for p in prefixos if p not in _ckpt_prefixos(exercicio)]
        _log(f"sessão {sessao+1}/{max_sessoes}: {len(pend)} pendente(s): {pend}")
        try:
            await _sweep_sessao(exercicio, prefixos, maxn, headless, _log)
        except Exception as e:
            _log(f"sessão {sessao+1} caiu: {type(e).__name__}: {str(e)[:70]} — nova sessão")
    feitos = sorted(_ckpt_prefixos(exercicio))
    pend = [p for p in prefixos if p not in _ckpt_prefixos(exercicio)]
    return {"ok": not pend, "exercicio": exercicio, "feitos": feitos, "pendentes": pend}


async def _typeahead(pg, elem_id, text):
    """Seleciona um <select> ADF por TYPEAHEAD (evento CONFIÁVEL — select_option/dispatch são
    ignorados pelo ADF). Foco por mouse real → digita → Enter → Tab. Resolve o §8b."""
    await _click_real(pg, elem_id); await pg.wait_for_timeout(350)
    await pg.keyboard.type(str(text), delay=110); await pg.wait_for_timeout(500)
    await pg.keyboard.press("Enter"); await pg.wait_for_timeout(300)
    await pg.keyboard.press("Tab"); await pg.wait_for_timeout(1500)


async def _filtrar_ug(pg, ug_codigo) -> dict:
    """Filtra a OB Orçamentária por UG Emitente = <ug_codigo> (receita VALIDADA 2026-06-07).
    Propriedade/Operador por typeahead; VALOR commitado com **Tab** (Enter NÃO aplica)."""
    from compliance_agent.siafe_adf import AdfSync
    adf = AdfSync(pg)
    if await pg.locator(f'[id="{_F_PROP}"]').count() == 0:
        await _click_real(pg, _F_DISC); await adf.wait()
    if await pg.locator(f'[id="{_F_PROP}"]').count() == 0:
        return {"ok": False, "erro": "painel de filtro não abriu"}
    await _typeahead(pg, _F_PROP, "UG Emi"); await adf.wait()      # Propriedade = UG Emitente
    # "começa com" (não "igual"): UG tem 6 dígitos → equivale a igual no SIAFE 2 E renderiza o campo de
    # valor no SIAFE 1 (onde "igual" não rende). Unifica os dois sistemas.
    await _typeahead(pg, _F_OP, "começa com"); await adf.wait()
    val = pg.locator('[id*="in_value_rtfFilter"]:visible').last     # campo de valor (renderiza após os 2 typeaheads)
    if await val.count() == 0:
        return {"ok": False, "erro": "campo de valor não renderizou"}
    await val.click(); await val.press("Control+a"); await val.press("Delete")
    await pg.keyboard.type(str(ug_codigo), delay=100)
    await pg.keyboard.press("Tab")                                  # COMMIT por Tab (blur) → PPR refiltra
    await adf.wait(); await pg.wait_for_timeout(3000)
    return {"ok": True, "ug": ug_codigo}


# linha 1 do filtro (a tabela já vem com 2 linhas: 0 e 1) — p/ combinar UG (linha 0) + Número (linha 1)
_ESPERA_RELOGIN_ERRO_INTERNO_MS = 240_000


async def _login_e_navegar(pg, exercicio: int, tentativas: int = 3) -> dict:
    """Login + navegação até a grade, com RETRY — o prólogo do SIAFE 1 é intermitente.

    Medido em 2026-08-09, na mesma UG e no mesmo dia: uma passada logou e navegou e coletou seis
    fatias; a seguinte devolveu `etapa: nav` sem sair do lugar. O ADF redireciona no meio do
    `evaluate` (`Execution context was destroyed`), o workspace às vezes demora a montar, e
    qualquer um dos dois derruba a passada INTEIRA — depois de já ter pago o login, que leva
    minutos. Repetir o prólogo é barato perto de perder a coleta.
    """
    from playwright.async_api import Error as PWError   # import local: o módulo faz assim

    ultimo: dict = {}
    erros: list[str] = []
    for tentativa in range(max(1, tentativas)):
        try:
            ultimo = await _login(pg, exercicio)
            nav = await _navegar(pg) if ultimo.get("ok") else {}
            if nav.get("ok") and await limpar_filtro(pg):
                return {"ok": True, "tentativas": tentativa + 1, "erros_anteriores": erros}
            if nav.get("parou_em"):
                ultimo = {**ultimo, "parou_em": nav["parou_em"]}
        except PWError as exc:
            ultimo = {"ok": False, "erro": f"{type(exc).__name__}: {str(exc)[:90]}"}
        erros.append(str(ultimo.get("erro") or "navegacao"))
        if ultimo.get("erro") in (*_CREDENCIAL_RECUSADA, *SEM_ENTRAR, "exercicio_bloqueado"):      # repetir só aproxima o bloqueio da conta ou prolonga o aviso
            break
        # ERRO INTERNO = sessão do usuário ainda presa no servidor. Medido em 25/10/2026: re-login 45–90 s
        # depois falha de novo; com 240 s entra. Repetir em 4 s só empilhava tentativas e gastava as três.
        interno = ultimo.get("erro") in ("erro_interno_siafe", "tela_login_sem_campo")
        espera = _ESPERA_RELOGIN_ERRO_INTERNO_MS if interno else 4000
        if tentativa < max(1, tentativas) - 1:
            await pg.wait_for_timeout(espera)
            if interno:
                # SESSÃO NOVA, não a mesma. Medido em 29/10/2026 00:51–00:59: 1ª tentativa caiu no erro interno
                # e as seguintes (240 s depois) abriam login.jsp DIRETO na errorDisplay — o contexto levava o
                # cookie da sessão quebrada; um contexto limpo, no mesmo minuto, recebia o formulário. Limpa só
                # o domínio do SIAFE em uso: o cookie "dispensar MFA" do outro sistema fica.
                dominio = LOGIN_URL.split("//", 1)[-1].split("/", 1)[0]
                try:
                    await pg.context.clear_cookies(domain=dominio)
                except (PWError, TypeError, AttributeError) as exc:
                    logger.debug("limpar cookies de %s antes do re-login falhou: %s", dominio, exc)
    return {"ok": False, "etapa": "login_nav", "tentativas": tentativas, "ultimo": ultimo, "erros": erros}


async def _esperar_linha_filtro(pg, idx: int, adf, espera_s: int = 45) -> bool:
    """Espera a linha `idx` do filtro EXISTIR — ela nasce sozinha quando a anterior é preenchida.

    Não há botão de "adicionar linha": o inventário do painel (medido 2026-08-09) traz só
    "Ocultar este painel", "Limpar" e o botão de excluir de cada linha. O ADF acrescenta a linha
    seguinte por PPR, depois que a de cima tem propriedade, operador e valor. Quem seguia direto
    para a linha 1 estourava em `Locator.click: Timeout 30000ms ... table_rtfFilter:1` — e o erro
    parecia "a tela do SIAFE 1 não tem segunda linha", quando era corrida: numa passada anterior a
    mesma coleta funcionou e chegou a subdividir prefixos.

    Espera a PRESENÇA (não o conteúdo), cutucando com um blur a cada tentativa — é o blur que
    dispara o PPR quando o valor foi digitado e o campo não perdeu o foco.
    """
    from playwright.async_api import Error as PWError   # import local: o módulo faz assim

    alvo = f'[id*="table_rtfFilter:{idx}:"]'
    for tentativa in range(max(1, espera_s // 3)):
        if await pg.locator(alvo).count() > 0:
            return True
        if tentativa % 2 == 1:                      # cutuca: blur → PPR do ADF
            try:
                await pg.keyboard.press("Tab")
            except PWError as exc:
                logger.debug("blur para acordar o PPR falhou: %s", str(exc)[:80])
        await pg.wait_for_timeout(3000)
        try:
            await adf.wait()
        except PWError as exc:
            logger.debug("adf.wait durante a espera da linha %s: %s", idx, str(exc)[:80])
    return await pg.locator(alvo).count() > 0


_F_PROP1 = "pt1:tblOBOrcamentaria:table_rtfFilter:1:cbx_col_sel_rtfFilter::content"
_F_OP1 = "pt1:tblOBOrcamentaria:table_rtfFilter:1:cbx_op_sel_rtfFilter::content"
_F_VAL1_SEL = '[id*="table_rtfFilter:1"] input[type="text"]:visible'


async def _set_valor(pg, sel, valor):
    """Seta o campo de valor do filtro, LIMPANDO de forma confiável antes (Ctrl+A/Delete falha no
    campo ADF e concatena lixo → 0 resultados na 2ª iteração). Verifica que ficou só o valor novo.

    ESPERA O CAMPO EXISTIR antes de clicar. O ADF re-renderiza a linha do filtro a cada PPR, e no
    meio de um laço de prefixos o input some por instantes: medido em 2026-08-09, a coleta da UG
    180100/2023 morria em `Locator.click: Timeout 30000ms` **depois de 6 fatias já colhidas** —
    perdendo a passada inteira por uma janela de re-render. Esperar é barato; recomeçar não é.
    """
    from playwright.async_api import Error as PWError

    v = pg.locator(sel).last
    try:
        await v.wait_for(state="visible", timeout=30000)
    except PWError:
        await pg.wait_for_timeout(2500)          # deixa o PPR terminar e tenta uma segunda vez
        v = pg.locator(sel).last
        await v.wait_for(state="visible", timeout=30000)
    await v.click()
    await v.fill("")                       # limpeza confiável (síncrona)
    await pg.wait_for_timeout(150)
    await pg.keyboard.type(str(valor), delay=90)
    try:
        if (await v.input_value()).strip() != str(valor):
            await v.fill(""); await pg.wait_for_timeout(150)
            await pg.keyboard.type(str(valor), delay=90)
    except Exception as exc:
        logger.debug("verificação do valor '%s' no campo de filtro falhou: %s", valor, exc)
    # COMMIT do valor: dispara o valueChange via o CLIENTE ADF (FUNCIONA no SIAFE 1 — campo sem autoSubmit —
    # e no SIAFE 2). Sem isso, no SIAFE 1 o filtro não aplica. Tab fica como reforço (SIAFE 2).
    try:
        # `:visible` é seletor do PLAYWRIGHT, não CSS — dentro de `querySelectorAll` do navegador
        # ele lança `DOMException: is not a valid selector` e o commit NUNCA acontece. Medido em
        # 2026-08-09: o log trazia a exceção a cada valor de filtro, e sem o commit o SIAFE 1 não
        # aplica o filtro nem cria a linha seguinte — daí a coleta parecer intermitente. A
        # visibilidade já é filtrada em JS logo abaixo, então basta remover o sufixo.
        # `r"""` OBRIGATÓRIO: sem o prefixo raw, o Python converte `\b` em BACKSPACE antes de o
        # JS ver a regex — ela vira `/:visible\x08/` e não casa com nada. O conserto do seletor
        # ficou inerte por isso, e o log seguiu acusando DOMException a cada valor. O resto do
        # arquivo já usa `r"""` nos blocos de JS exatamente por esta razão.
        await pg.evaluate(
            r"""(args)=>{const [sel0,val]=args;
               const sel = sel0.replace(/:visible\b/g, '');
               const els=[...document.querySelectorAll(sel)].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0;});
               const el=els[els.length-1]; if(!el)return;
               const id=el.id.replace(/::content$/,'');
               try{const c=AdfPage.PAGE.findComponentByAbsoluteId(id);
                   if(c){ if(c.setValue)c.setValue(val);
                          if(typeof AdfValueChangeEvent!=='undefined') new AdfValueChangeEvent(c, '', val).queue(true); }
               }catch(e){}}""",
            [sel, str(valor)])
    except Exception as exc:
        logger.warning("commit ADF do valor '%s' no filtro (%s) falhou — filtro pode não aplicar no SIAFE 1: %s", valor, sel, exc)
    await pg.keyboard.press("Tab")


# PLATÔ MEDIDO DA COLHEITA, não o teto teórico do SIAFE. Em 5.893 fatias já coletadas, NENHUMA
# chegou a 990 (o limiar antigo) e 76 pararam exatamente em 989 ou 984: a tabela é virtualizada e o
# scroller satura antes do teto nominal de 1.000. Com o guard em 990, 124 fatias truncadas entraram
# no banco como se fossem o universo. Errar para o lado de subdividir custa consulta; errar para o
# outro custa dado que ninguém sabe que falta.
# 980 → 975 (31/10/2026): o dia 18/09/2026 colheu 979 OBs, passou por completo e o espelho TFE publica 2.074 para
# ele. O platô medido já começava em 975 (`tools/siafe_recoletar_dias.PLATO`, e 27/10 parou em 975 exatos) — eram
# duas cópias do mesmo número, divergindo.
_FATIA_CAPOU = 975
_PROF_MAX_PREFIXO = 7


def _fatia_capou(n: int, prefixo: str, exercicio: int) -> bool:
    """A fatia bateu no platô da colheita E ainda cabe subdividir? (ver `_FATIA_CAPOU`)"""
    profundidade = len(prefixo) - len(str(exercicio)) - 2   # tira "{ano}OB"
    return n >= _FATIA_CAPOU and profundidade < _PROF_MAX_PREFIXO


def _sem_prova(n: int, total: int | None) -> bool:
    """A tela não disse quantas linhas tem e a janela (50) veio cheia: pode haver mais. 23/03/2026: 50 de 994 saíram como dia completo."""
    return not total and n >= 50


def _o_que_falta(faltou: dict[str, int], colhidas: set, primeira: set) -> tuple[list[str], set]:
    """(fatias abaixo do total declarado, OB da 1ª colheita que nenhuma fatia explica). 13/11/2026: a fatia declarou 410, a divisão
    trouxe 398 e as 12 restantes eram da 1ª colheita: o total da mãe fecha com as duas leituras juntas, e o dia saía reprovado."""
    juntas = colhidas | primeira
    n = {p: sum(k[0].startswith(p) for k in juntas) for p in faltou}
    curtas = [f"{p}: {n[p]} de {t}" for p, t in faltou.items() if n[p] < t]
    fechadas = tuple(p for p, t in faltou.items() if n[p] == t)
    return curtas, {k for k in primeira - colhidas if not k[0].startswith(fechadas)}


def _divide_curta(prefixo: str, exercicio: int) -> bool:
    """Fatia que a grade não entrega inteira ainda cabe dividir? Só até os 5 dígitos do número: além disso toda filha é vazia."""
    return len(prefixo) - len(str(exercicio)) - 2 < 5


async def coletar_por_ug_grande(exercicio=2026, ug="180100", headless=True, prefixos=None, maxn=20000) -> dict:
    """UG GRANDE (>1000/ano): combina UG Emitente (linha 0) + Número 'começa com' <prefixo> (linha 1),
    iterando prefixos {ano}OB0..9 (sub-divide se uma fatia ainda bater ~1000). Fura o teto p/ UGs grandes."""
    from compliance_agent.siafe_adf import AdfSync
    if not prefixos:
        prefixos = [f"{exercicio}OB{d}" for d in range(10)]
    async with navegador(headless) as (b, pg):
        try:
            pronto = await _login_e_navegar(pg, exercicio)   # retry: o prólogo é intermitente
            if not pronto.get("ok"):
                return {"ok": False, **pronto}
            adf = AdfSync(pg); await adf.boot()
            if await pg.locator(f'[id="{_F_PROP}"]').count() == 0:
                await _click_real(pg, _F_DISC); await adf.wait()
            # linha 0 = UG Emitente igual <ug>  (uma vez)
            await _typeahead(pg, _F_PROP, "UG Emi"); await adf.wait()
            await _typeahead(pg, _F_OP, "começa com"); await adf.wait()  # vale SIAFE 1 e 2 (UG=6 dígitos)
            await _set_valor(pg, _F_VAL_SEL, ug); await adf.wait()
            # linha 1 = Número começa com (prop/op uma vez; valor por prefixo). ELA NASCE SOZINHA
            # depois que a linha 0 fica completa — esperar a PRESENÇA antes de usar (ver
            # `_esperar_linha_filtro`); ir direto estourava em Timeout e parecia falta de tela.
            if not await _esperar_linha_filtro(pg, 1, adf):
                return {"ok": False, "etapa": "filtro_linha1",
                        "erro": ("a 2ª linha do filtro não apareceu depois da 1ª completa; sem ela "
                                 "não há subdivisão por prefixo e o teto de 1.000 não é furado")}
            await _typeahead(pg, _F_PROP1, "Número"); await adf.wait()
            await _typeahead(pg, _F_OP1, "começa com"); await adf.wait()
            # worklist com SUBDIVISÃO automática + CHECKPOINT por prefixo (RESUMÍVEL: se cair no meio de uma
            # UG enorme, retoma sem re-coletar as fatias já feitas). Ckpt: {done:[leaf ok], capped:[subdivididos]}.
            import json as _json
            ckp = _REPO / "data" / "sei_cache" / f"uggrande_{ug}_{exercicio}.json"
            try:
                _st = _json.loads(ckp.read_text()) if ckp.exists() else {}
            except Exception:
                _st = {}
            done = set(_st.get("done", [])); capped = set(_st.get("capped", []))
            _sem_lastro = _ckpt_sem_lastro(ug, exercicio, done)
            if _sem_lastro:                     # "feito" sem linha no banco não é feito
                print(f"  {ug} {exercicio}: checkpoint sem lastro em {len(_sem_lastro)} fatia(s) → "
                      f"refazendo {sorted(_sem_lastro)}", flush=True)
                done -= _sem_lastro

            def _save_ckpt():
                try:
                    ckp.write_text(_json.dumps({"done": sorted(done), "capped": sorted(capped)}, ensure_ascii=False))
                except Exception as exc:
                    logger.warning("falha ao gravar checkpoint da UG %s (exercício %s) em %s: %s", ug, exercicio, ckp, exc)

            try:
                from compliance_agent import siafe_runner as _sr
            except Exception:
                _sr = None
            por_prefixo, tot, work = {}, 0, list(prefixos)
            while work:
                if _sr:
                    _sr.refresh_lock()                 # heartbeat por sub-prefixo (UG grande pode levar >30min)
                pref = work.pop(0)
                if pref in done:                       # já coletado numa execução anterior
                    continue
                if pref in capped:                     # já se sabe que estoura → subdivide sem re-consultar
                    work[:0] = [f"{pref}{d}" for d in range(10)]
                    continue
                await _set_valor(pg, _F_VAL1_SEL, pref); await adf.wait(); await pg.wait_for_timeout(2200)
                # `_colher` DEVOLVE o cabeçalho ao vivo — e é ele que diz em que coluna está o
                # número da OB. Este caminho passava `_COLS_SIAFE` (os nomes internos), que
                # `_LABEL2COL` não reconhece: a ingestão caía no mapa POSICIONAL e, no SIAFE 1
                # (19 colunas contra 23), tudo deslocava. Medido em 2026-08-09: as fatias entravam
                # com `numero_ob` VAZIO, colapsavam todas na mesma chave primária e sobrava UMA
                # linha por fatia — 100 OBs colhidas viravam 1 gravada, calada.
                header, vistos, linhas, total = await _colher_conferido(pg, maxn)
                n = len(linhas)
                # platô medido, ou grade que não entrega o fim nem na 2ª rolagem (25/12/2026): fatias menores cabem na 1ª janela
                if ((total and n < total or _sem_prova(n, total)) and _divide_curta(pref, exercicio)) or _fatia_capou(max(n, total or 0), pref, exercicio):
                    capped.add(pref); _save_ckpt()
                    work[:0] = [f"{pref}{d}" for d in range(10)]
                    print(f"  {ug} {exercicio} pref {pref}: {n} de {total or '?'} → subdividindo", flush=True)
                else:
                    if linhas:                          # ingere fatia COMPLETA
                        tot += ingerir(exercicio, header, linhas).get("ingeridas", 0)
                        if not total or n >= total:     # veio menos do que o SIAFE declara: grava, mas refaz depois
                            done.add(pref); _save_ckpt()
                    # ZERO NÃO ENTRA NO CHECKPOINT. 24/10/2026: a UG 326100/2025 devolveu 0 em TODAS as fatias
                    # numa rodada e 1.000+ na seguinte, com o mesmo código — zero transitório. Gravado como
                    # `done`, ele escondia o par para sempre (conflito checkpoint × medidor). Re-consultar
                    # um zero legítimo (UG pequena não tem 2025OB5…) custa segundos.
                    por_prefixo[pref] = n
                    print(f"  {ug} {exercicio} pref {pref}: {n} OBs ✓", flush=True)
            # ZERO FATIA NÃO É SUCESSO — e este `ok:true` já me enganou. Quando todos os
            # prefixos estão no checkpoint `done` de uma execução anterior, o laço não consulta
            # nada e a função devolvia `ok:true, fatias:0, ingeridas:0`, que o operador lê como
            # "coletei e não havia nada". São coisas diferentes: "nada a fazer porque já foi" tem
            # de dizer isso, com o caminho do checkpoint, para quem quiser refazer saber onde
            # mexer. (Medido 2026-08-09 refazendo a UG 180100/2023.)
            if por_prefixo and not any(por_prefixo.values()):
                return {"ok": False, "erro": "todas_as_fatias_zeradas", "exercicio": exercicio, "ug": ug,
                        "fatias": len(por_prefixo),
                        "detail": "nenhuma fatia trouxe linha — UG sem OB no exercício OU consulta falhou; "
                                  "zero não foi gravado como feito, a próxima rodada re-consulta"}
            if not por_prefixo:
                return {"ok": True, "nada_a_fazer": True, "exercicio": exercicio, "ug": ug,
                        "ingeridas": 0, "fatias": 0, "por_prefixo": {},
                        "motivo": (f"todos os {len(prefixos)} prefixos já constam como feitos no "
                                   f"checkpoint {ckp}; apague o arquivo (ou remova as fatias que "
                                   "quiser refazer da lista `done`) para recoletar")}
            return {"ok": True, "exercicio": exercicio, "ug": ug, "ingeridas": tot,
                    "fatias": len(por_prefixo), "por_prefixo": por_prefixo}
        finally:
            await _encerrar(pg, b)


async def _colher_conferido(pg, maxn: int, divide: bool = False) -> tuple[list, set, list, int | None]:
    """(cabeçalho, chaves, linhas, total declarado). Veio menos do que o SIAFE declara → rola de novo do topo, uma vez, somando.
    `divide`: fatia que ainda se subdivide e já se declara no teto não é lida (as filhas a leem inteira)."""
    total = await _total_declarado(pg) if divide else None
    if total and total >= _FATIA_CAPOU:
        return [], set(), [], total
    vistos, linhas = set(), []
    header = await _colher(pg, maxn, vistos, linhas, None)
    total = await _total_declarado(pg)
    if total and len(linhas) < total:
        outras: list = []
        await _colher(pg, maxn, set(), outras, None)
        for r in outras:
            k = _chave_linha(r, header)
            if k and k not in vistos:
                vistos.add(k); linhas.append(r)
    return header, vistos, linhas, total


async def coletar_por_data(exercicio=2026, data="", headless=True, maxn=20000) -> dict:
    """VERIFICADOR/COMPLETADOR de DIA: coleta todas as OBs com Data Emissão = <data> (DD/MM/AAAA).
    Se o dia tiver >1000 OBs (cap), subdivide por Número 'começa com' prefixo (Data na linha 0 + Número
    na linha 1). Detecta o estouro (algum dia com >1000) E coleta o dia completo. Idempotente.
    ⚠️ Formato do campo de data (in_date) a validar ao vivo — assume DD/MM/AAAA. Ver doc §verificador-dia."""
    from compliance_agent.siafe_adf import AdfSync
    async with navegador(headless) as (b, pg):
        try:
            pronto = await _login_e_navegar(pg, exercicio)   # retry: o prólogo é intermitente
            if not pronto.get("ok"):
                return {"ok": False, **pronto}
            adf = AdfSync(pg); await adf.boot()
            if await pg.locator(f'[id="{_F_PROP}"]').count() == 0:
                await _click_real(pg, _F_DISC); await adf.wait()
            # linha 0 = Data Emissão igual <data>  (campo é in_date, não in_value)
            await _typeahead(pg, _F_PROP, "Data Emi"); await adf.wait()
            await _typeahead(pg, _F_OP, "igual"); await adf.wait()
            datasel = '[id*="table_rtfFilter:0"] input[id*="in_date"]:visible, [id*="table_rtfFilter:0"] input[type="text"]:visible'
            await _set_valor(pg, datasel, data); await adf.wait(); await pg.wait_for_timeout(2500)
            # O ESTOURO SE MEDE NO QUE FOI COLHIDO, não no DOM. A versão anterior usava
            # `_contar_linhas` logo após o filtro — mas a tabela do ADF renderiza ~50 linhas e carrega o
            # resto rolando, então `n0` nunca chegava a 980 e o verificador NUNCA disparou: 0 estouros em
            # 236 conferências (log do diário até 24/10/2026), enquanto 8 dias de 2026 ficaram parados no
            # platô do teto (981–997 OBs, entre eles 19 e 21/10). Colhe-se primeiro; se bateu no platô,
            # o que veio é ingerido (idempotente) e o dia é refeito por subdivisão de Número.
            header, primeira, linhas, total = await _colher_conferido(pg, maxn)   # cabeçalho VIVO
            ing = ingerir(exercicio, header, linhas) if linhas else {"ingeridas": 0}
            if max(len(linhas), total or 0) < _FATIA_CAPOU:
                if not _sem_prova(len(linhas), total) and len(linhas) >= (total or 0):
                    return {"ok": True, "data": data, "estouro": False, "colhidas": len(linhas), "declaradas": total,
                            "ingeridas": ing.get("ingeridas")}
            # ESTOURO (>1000 no dia) ou grade que não entrega o fim → subdivide por Número (linha 1). A linha nasce sozinha
            # depois da 1ª completa — esperar a PRESENÇA, como na coleta por UG grande.
            if not await _esperar_linha_filtro(pg, 1, adf):
                return {"ok": False, "data": data, "etapa": "filtro_linha1",
                        "erro": "a 2ª linha do filtro não apareceu; sem ela o dia estourado não "
                                "pode ser subdividido"}
            await _typeahead(pg, _F_PROP1, "Número"); await adf.wait()
            await _typeahead(pg, _F_OP1, "começa com"); await adf.wait()
            try:
                from compliance_agent import siafe_runner as _sr
            except Exception:
                _sr = None
            # Fatia que volta vazia ou curta não é fatia sem OB: a tela falha assim de passagem (UG 326100, 24/10/2026).
            # O dia só sai completo se cada fatia fechou com o total declarado E tudo o que a 1ª colheita viu reapareceu.
            tot, work, colhidas, faltou = 0, [f"{exercicio}OB{d}" for d in range(10)], set(), {}
            while work:
                if _sr:
                    _sr.refresh_lock()
                pref = work.pop(0)
                await _set_valor(pg, _F_VAL1_SEL, pref); await adf.wait(); await pg.wait_for_timeout(2000)
                header, vistos, linhas, total = await _colher_conferido(
                    pg, maxn, divide=_fatia_capou(_FATIA_CAPOU, pref, exercicio))   # cabeçalho VIVO, ver acima
                if _fatia_capou(max(len(linhas), total or 0), pref, exercicio):
                    work[:0] = [f"{pref}{d}" for d in range(10)]
                    continue
                # 15/10/2026: duas fatias pararam 15 linhas antes do fim em quatro rolagens, e o dia lido inteiro (1.483 = soma das
                # fatias) saía reprovado. Completa com o que a 1ª colheita viu; se ainda falta, fatias menores cabem na 1ª janela.
                if _sem_prova(len(linhas), total) and _divide_curta(pref, exercicio):
                    work[:0] = [f"{pref}{d}" for d in range(10)]
                if total and len(vistos) < total:
                    com_primeira = vistos | {k for k in primeira if k[0].startswith(pref)}
                    if len(com_primeira) == total:
                        vistos = com_primeira
                    else:
                        faltou[pref] = total
                        if _divide_curta(pref, exercicio):
                            work[:0] = [f"{pref}{d}" for d in range(10)]
                colhidas |= vistos
                if linhas:
                    tot += ingerir(exercicio, header, linhas).get("ingeridas", 0)
            # filha que volta vazia não declara total: quem prova a fatia dividida é o total que a mãe declarou
            curtas, sumidas = _o_que_falta(faltou, colhidas, primeira)
            r = {"ok": not (curtas or sumidas), "data": data, "estouro": True, "colhidas": len(colhidas | primeira), "ingeridas": tot}
            if r["ok"]:
                return {**r, "detalhe": f"dia {data} coletado completo por subdivisão de Número"}
            return {**r, "erro": "colheita_incompleta",
                    "detail": f"fatias curtas: {curtas[:5]}; {len(sumidas)} OB da 1ª colheita não reapareceram na subdivisão"}
        finally:
            await _encerrar(pg, b)


async def coletar_por_ug(exercicio=2026, ug="133100", headless=True, maxn=20000) -> dict:
    """Coleta TODAS as OBs de uma UG num exercício (fura o teto de 1000 filtrando por UG Emitente).
    Login → nav → filtra UG → colhe (scroll) → ingere. Ver docs/SIAFE-RIO2-GUIA-AUTOMACAO.md §8b."""
    from compliance_agent.siafe_adf import AdfSync
    async with navegador(headless) as (b, pg):
        try:
            lg = await _login(pg, exercicio)
            if not lg.get("ok"):
                return {"ok": False, "etapa": "login", **lg}
            if not (await _navegar(pg)).get("ok"):
                return {"ok": False, "etapa": "navegacao"}
            adf = AdfSync(pg); await adf.boot()
            if not await limpar_filtro(pg):
                return {"ok": False, "etapa": "filtro_antigo"}
            fr = await _filtrar_ug(pg, ug)
            if not fr.get("ok"):
                return {"ok": False, "etapa": "filtro", **fr}
            vistos, linhas = set(), []
            header = await _colher(pg, maxn, vistos, linhas, None)
            ing = ingerir(exercicio, header, linhas) if linhas else {"ingeridas": 0}
            return {"ok": True, "exercicio": exercicio, "ug": ug,
                    "colhidas": len(linhas), "ingeridas": ing.get("ingeridas")}
        finally:
            await _encerrar(pg, b)


def main():
    # SIAFE aceita UMA sessão por IP: logar de duas máquinas DERRUBA a sessão em curso.
    # A trava é código porque a restrição é invisível — um cron copiado para outra VM
    # a quebraria em silêncio. Ver compliance_agent/host_siafe.py.
    from compliance_agent.host_siafe import exigir_autorizacao
    exigir_autorizacao()

    ap = argparse.ArgumentParser()
    ap.add_argument("--exercicio", type=int, default=2025)
    ap.add_argument("--max", type=int, default=300)
    ap.add_argument("--ingerir", action="store_true", help="grava as OBs colhidas na compliance.db (SIAFE prepondera)")
    ap.add_argument("--resiliente", action="store_true", help="coordena via Telegram e retoma se a sessão cair")
    ap.add_argument("--por-numero", action="store_true", help="sweep por filtro Número 'começa com' (fura o teto de 1000)")
    ap.add_argument("--por-ug", default="", help="coleta TODAS as OBs de uma UG Emitente (ex: 133100 p/ ITERJ); fura o teto de 1000")
    ap.add_argument("--ug-grande", action="store_true", help="UG grande (>1000/ano): combina UG + Número 'começa com' por prefixo")
    ap.add_argument("--prefixos", default="", help="prefixos custom p/ --por-numero, separados por vírgula (ex: 2026OB0,2026OB1)")
    ap.add_argument("--manter", action="store_true", help="recarrega a janela permanente para a sessão não vencer; nunca faz login")
    a = ap.parse_args()
    if a.manter:
        print(json.dumps(asyncio.run(manter()), ensure_ascii=False))
        return
    if a.por_ug:
        fn = coletar_por_ug_grande if a.ug_grande else coletar_por_ug
        # `--prefixos` já era aceito por `coletar_por_ug_grande` e o CLI o descartava: quem
        # precisava recolher UMA faixa (ex.: o mês em que uma OB específica foi emitida) tinha de
        # varrer a UG inteira, horas de browser para minutos de trabalho. Só vale no modo grande —
        # sem subdivisão não há prefixo que aplicar.
        pref_ug = [x.strip() for x in a.prefixos.split(",") if x.strip()] or None
        if pref_ug and not a.ug_grande:
            print(json.dumps({"ok": False, "erro": "--prefixos exige --ug-grande (é o modo que "
                                                   "subdivide por prefixo de número)"},
                             ensure_ascii=False)); return
        res = asyncio.run(fn(a.exercicio, a.por_ug.strip(), prefixos=pref_ug)
                          if a.ug_grande else fn(a.exercicio, a.por_ug.strip()))
        print(json.dumps(res, ensure_ascii=False, indent=1)); return
    if a.por_numero:
        pref = [p.strip() for p in a.prefixos.split(",") if p.strip()] or None
        res = asyncio.run(coletar_filtrado(a.exercicio, pref, maxn=a.max))
        print(json.dumps(res, ensure_ascii=False, indent=1)); return
    elif a.resiliente:
        res = asyncio.run(coletar_resiliente(a.exercicio, a.max))
    else:
        res = asyncio.run(coletar(a.exercicio, a.max))
    if not res.get("ok"):
        print(json.dumps(res, ensure_ascii=False, indent=1)); return
    print(f"OK — {res['n']} OBs colhidas (exercício {res['exercicio']})")
    if a.ingerir:
        ing = ingerir(res["exercicio"], res.get("header", []), res.get("linhas", []))
        print(f"INGESTÃO: {ing.get('ingeridas')} OBs gravadas | total na tabela: {ing.get('total_tabela')}")
    print("HEADER:", res.get("header"))
    for r in res.get("linhas", [])[:5]:
        print("  ", r[:10])


if __name__ == "__main__":
    main()
