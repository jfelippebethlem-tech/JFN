# -*- coding: utf-8 -*-
"""
siafe_runner — ponto ÚNICO de orquestração da coleta SIAFE (diária + sweep), com LOCKFILE de sessão única.

Filosofia (decisão do Mestre Jorge 2026-06-07):
- A coleta DIÁRIA incremental mantém os dados frescos: a aba OB Orçamentária lista as OBs MAIS NOVAS
  primeiro (DESC); como o volume/dia é pequeno (<1000), uma passada SEM filtro já captura o que entrou.
  Rodando todo dia, NÃO precisa de sweep diário (as OBs ficam atualizadas na aba). Idempotente (PK numero_ob).
- O SWEEP completo (por UG, fura o teto de 1000) é p/ BACKFILL histórico ou quando comandado — não diário.
- SESSÃO ÚNICA do SIAFE: um LOCKFILE impede coletas concorrentes (diária × sweep) que se derrubariam.

CLI:
  python -m compliance_agent.siafe_runner diario [ANO]      # atualização incremental (default: ano corrente)
  python -m compliance_agent.siafe_runner sweep [2|1]       # sweep completo (sistema 2=2024-26, 1=2016-23)
  python -m compliance_agent.siafe_runner ug <UG> [ANO]     # uma UG (fura o teto)
  python -m compliance_agent.siafe_runner retentar [MIN]    # retentativa diurna: avisa o dono MIN min antes (MFA)
  python -m compliance_agent.siafe_runner status [DIAS] [ANO]  # recoleta status_envio das OBs intermediárias
  python -m compliance_agent.siafe_runner gd [UGS] [ANO]       # Guias de Devolução, fila por valor
O diário roda lacunas do TFE + status + gd ao final (pós-coleta, teto POS_MINUTOS; desliga com JFN_SIAFE_POS_DIARIO=0).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import sqlite3
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from compliance_agent.siafe_adf import numa_sessao

_REPO = Path(__file__).resolve().parent.parent
_LOCK = _REPO / "data" / "sei_cache" / "siafe_lock.json"
# Último resultado do diário — o painel (LED de frescor do SIAFE) lê isto para dizer POR QUE a coleta
# parou. Sem isto, 7 dias de "senha expirada" (02→09/09/2026) apareceram como um LED só desatualizado.
ULTIMO = _LOCK.parent / "siafe_runner_ultimo.json"


def ultimo_ok_iso() -> str | None:
    """Quando o diário deu certo pela última vez (sobrevive às falhas — `iso` é o da última TENTATIVA)."""
    try:
        d = json.loads(ULTIMO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d.get("ultimo_ok_iso") or (d.get("iso") if d.get("ok") else None)


def _ultimo_efeito_iso() -> str | None:
    try:
        return json.loads(ULTIMO.read_text(encoding="utf-8")).get("ultimo_efeito_iso")
    except (OSError, ValueError, AttributeError):
        return None


def gravar_ultimo(res: dict) -> None:
    try:
        agora = datetime.now(timezone.utc).isoformat()
        ok_ant = ultimo_ok_iso()
        # EFEITO (laudo 13/11/2026): só renova com OB INGERIDA — é o que o AO VIVO mede; "ok" com 0 OB não conta
        produziu = bool(res.get("ok")) and (res.get("ingeridas") or 0) > 0
        efeito = agora if produziu else _ultimo_efeito_iso()
        ULTIMO.parent.mkdir(parents=True, exist_ok=True)
        ULTIMO.write_text(json.dumps({"iso": agora, "ok": bool(res.get("ok")),
                                      "erro": res.get("erro") or res.get("etapa"), "detail": (res.get("detail") or "")[:300],
                                      "n": res.get("n"), "ultimo_ok_iso": agora if res.get("ok") else ok_ant,
                                      "ultimo_efeito_iso": efeito},
                                     ensure_ascii=False))
    except OSError as exc:
        logger.debug("não gravei o último resultado do diário: %s", exc)


def dias_a_verificar(ultimo_ok: str | None, agora: datetime | None = None, minimo: int = 2,
                     maximo: int = 10) -> list[int]:
    """Quantos dias para trás o verificador anti-teto confere. Ontem e anteontem bastam quando o diário
    roda todo dia; depois de uma LACUNA, os dias do meio também caíram abaixo da posição 1000. Medido em
    24/10/2026: o diário morreu 4 madrugadas seguidas (lock do browser) e o verificador só olharia 22-23/10,
    deixando 19-21/10 sem conferência. Teto de 10 dias = ~1 h de browser no pior caso."""
    agora = agora or datetime.now(timezone.utc)
    lacuna = minimo
    if ultimo_ok:
        try:
            lacuna = (agora - datetime.fromisoformat(ultimo_ok)).days + 1
        except ValueError:
            lacuna = maximo
    return list(range(1, max(minimo, min(maximo, lacuna)) + 1))


def ultimo_resultado() -> dict | None:
    try:
        return json.loads(ULTIMO.read_text())
    except (OSError, ValueError):
        return None


_MOTIVO_LEGIVEL = {
    "tela_login_sem_campo": "a tela de entrada do SIAFE abriu sem o campo de usuário",
    "senha_expirada": "a senha do SIAFE venceu e o sistema exige uma NOVA senha",
    "senha_incorreta": "o SIAFE recusou a senha", "login_falhou": "a entrada no SIAFE não se completou",
    "mfa": "o SIAFE pediu o código de verificação e ele não chegou a tempo",
    "mfa_sem_codigo": "o código de verificação do SIAFE não chegou", "mfa_codigo_rejeitado": "o SIAFE recusou o código de verificação",
    "mfa_campo_nao_encontrado": "a tela do código de verificação não abriu", "aviso_sefaz": "o SIAFE mostrou um aviso da SEFAZ na entrada",
    "teto_de_logins": "o limite diário de logins do SIAFE foi atingido",
    "exercicio_bloqueado": "o exercício está bloqueado no SIAFE", "exercicio_indisponivel": "o exercício não aparece no SIAFE",
    "erro_interno_siafe": "erro interno do SIAFE", "navegador_ocupado": "o navegador estava ocupado com outra coleta",
    "lock": "outra coleta do SIAFE estava em andamento", "max_tentativas": "as tentativas se esgotaram",
}


def detalhe_frescor(base: str) -> str:
    """Texto do LED de frescor do SIAFE: o `base` quando a última coleta foi bem, senão o MOTIVO."""
    u = ultimo_resultado()
    if not u or u.get("ok"):
        return base
    iso = u.get("iso") or ""
    quando = f"de {iso[8:10]}/{iso[5:7]}, {iso[11:13]}h{iso[14:16]} (UTC), " if len(iso) >= 16 else ""
    erro = u.get("erro") or ""                          # o `detail` (às vezes o corpo da página) fica só no arquivo do resultado
    motivo = _MOTIVO_LEGIVEL.get(erro) or erro.replace("_", " ") or "sem motivo registrado"
    return f"⛔ última coleta {quando}falhou: {motivo} · {base}"

_LOG = _REPO / "data" / "siafe_runner.log"
LOCK_TTL = 1800  # lock vence em 30min SEM heartbeat (recuperação de crash). Processos longos (sweep)
                 # RENOVAM o lock via refresh_lock() a cada passo → fica vivo enquanto ativo, sem colisão.


def _ano_corrente() -> int:
    return datetime.now().year                 # hora local: em UTC o ano virava às 21h de 31/12


logger = logging.getLogger(__name__)


def _log(m: str):
    line = f"[{int(time.time())}] {m}"
    print(line, flush=True)
    try:
        with open(_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception as exc:
        logger.debug("não gravou no log %s: %s", _LOG, exc)


def _vivo(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, TypeError, ValueError):      # existe e é de outro usuário, ou trava antiga sem pid
        return True
    return True


def lock_status() -> dict:
    try:
        if not _LOCK.exists():
            return {"locked": False}
        d = json.loads(_LOCK.read_text())
        if time.time() - d.get("ts", 0) > LOCK_TTL:
            return {"locked": False, "stale": True, "quem": d.get("quem")}
        if d.get("maquina") == socket.gethostname() and not _vivo(d.get("pid")):
            return {"locked": False, "stale": True, "quem": d.get("quem")}      # o dono morreu sem soltar (27/12/2026)
        return {"locked": True, **d}
    except Exception:
        return {"locked": False}


def _acquire(quem: str) -> bool:
    st = lock_status()
    if st.get("locked"):
        return False
    try:
        _LOCK.parent.mkdir(parents=True, exist_ok=True)
        _LOCK.write_text(json.dumps({"quem": quem, "ts": time.time(), "pid": os.getpid(), "maquina": socket.gethostname(),
                                     "iso": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))
        return True
    except Exception:
        return False


def _release():
    try:
        _LOCK.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("release do lock falhou: %s", exc)


def refresh_lock(quem: str | None = None) -> None:
    """Heartbeat: renova o ts do lock (processos longos como o sweep chamam a cada passo p/ não vencer)."""
    try:
        if not _LOCK.exists():
            return
        d = json.loads(_LOCK.read_text())
        d["ts"] = time.time()
        d["iso"] = datetime.now(timezone.utc).isoformat()
        if quem:
            d["quem"] = quem
        _LOCK.write_text(json.dumps(d, ensure_ascii=False))
    except Exception as exc:
        logger.warning("heartbeat do lock não atualizado (lock pode parecer órfão e ser roubado): %s", exc)


def ano_ainda_fechado(res: dict) -> bool:
    """O SIAFE ainda não abriu o exercício novo, ou abriu sem nenhuma OB: não é falha, é janeiro."""
    return res.get("erro") in ("exercicio_indisponivel", "exercicio_bloqueado") or bool(res.get("ok")) and not res.get("n")


@numa_sessao
async def atualizar_diario(exercicio: int | None = None, maxn: int = 1000) -> dict:
    """Coleta incremental: pega as OBs mais novas da aba (sem filtro) do ano corrente e ingere.
    Mantém a base fresca sem sweep. Idempotente (PK numero_ob)."""
    inicio = time.time()
    from compliance_agent import siafe_ob_orcamentaria as M
    ano = int(exercicio or _ano_corrente())
    if not _acquire(f"diario:{ano}"):
        return {"ok": False, "erro": "lock", "detail": "Outra coleta SIAFE em andamento", "lock": lock_status()}
    try:
        _log(f"diário {ano}: iniciando (maxn={maxn})")
        ok_anterior = ultimo_ok_iso()      # lido ANTES de gravar este resultado — é a régua da lacuna

        async def _coletar(ano):
            # BROWSER OCUPADO NÃO PODE MATAR O DIÁRIO CALADO. 21→24/10/2026: o dreno das 04:50 segurava o
            # browser do SIAFE até ~05:45, o `browser_lock_async` estourava aos 15 min e a exceção subia
            # crua — sem `gravar_ultimo`, sem Telegram. Quatro madrugadas sem OB e só o SLO (123 h) notou.
            try:
                return await M.coletar(ano, maxn=maxn)
            except TimeoutError as e:
                return {"ok": False, "etapa": "browser_lock", "erro": "navegador_ocupado",
                        "detail": f"{e} — outra coleta SIAFE segurava o navegador"}

        res = await _coletar(ano)
        virada = exercicio is None and datetime.now().month == 1
        fechamento = None                      # em janeiro ainda entram OB do ano que acabou
        if virada and ano_ainda_fechado(res):
            _log(f"diário {ano}: exercício sem OB ou fechado ({res.get('erro') or 'vazio'}): colho {ano - 1}")
            ano -= 1
            res = await _coletar(ano)
        elif virada and res.get("ok"):
            fechamento = await _coletar(ano - 1)
            if fechamento.get("ok"):
                fechamento = M.ingerir(ano - 1, fechamento.get("header", []), fechamento.get("linhas", []))
            _log(f"diário {ano}: fechamento de {ano - 1}: {fechamento.get('ingeridas', fechamento.get('erro'))}")
        if not res.get("ok") and res.get("etapa") == "navegacao":
            # 11/09/2026 05:00: 'tabela tblOBOrcamentaria não apareceu' com login OK — transitório do SIAFE
            # às 5 h (às 16 h a mesma navegação colheu 971). Uma 2ª tentativa custa 3 min; o alarme, um dia.
            _log(f"diário {ano}: navegação falhou ({res.get('detail')}) — 2ª tentativa em 90 s")
            await asyncio.sleep(90)
            res = await _coletar(ano)
        if not res.get("ok"):
            _log(f"diário {ano}: coleta falhou: {res}")
            gravar_ultimo(res)
            # falha NUNCA silenciosa: o dono fica sabendo na hora (a defasagem de 16-17/07 passou batida)
            try:
                from compliance_agent import siafe_coord
                siafe_coord.notificar(
                    f"🚨 JFN — coleta diária do SIAFE {ano} FALHOU: {res.get('erro') or res.get('etapa')}\n"
                    f"{(res.get('detail') or '')[:200]}\nOs dados de OB ficam defasados até resolver."
                    + ("\nRetento em horário diurno e aviso 10 min antes do novo pedido de código."
                       if res.get("erro") in ("mfa_sem_codigo", "mfa_codigo_rejeitado") else ""))
            except Exception as exc:
                logger.debug("notificação de falha do diário não enviada: %s", exc)
            return {"ok": False, "etapa": "coleta", **res}
        ing = M.ingerir(ano, res.get("header", []), res.get("linhas", []))
        _log(f"diário {ano}: {res.get('n')} colhidas, {ing.get('ingeridas')} ingeridas (total {ing.get('total_tabela')})")
        gravar_ultimo({"ok": True, "n": res.get("n"), "ingeridas": ing.get("ingeridas")})
        # VERIFICADOR: o incremental pega as ~1000 OBs mais novas GLOBAIS; se um dia teve >1000 OBs (ex.: dia de
        # FOLHA), as OBs antigas desse dia caem abaixo da posição 1000 e seriam PERDIDAS. Conferimos o dia anterior
        # por Data Emissão; se estourou (>1000), coletar_por_data subdivide por Número e completa o dia.
        from datetime import timedelta
        verif = {}
        dias = [(datetime.now(timezone.utc) - timedelta(days=n)).strftime("%d/%m/%Y")
                for n in dias_a_verificar(ok_anterior)]      # ontem e anteontem — ou toda a lacuna desde o último OK
        # 1º/01/2027: a conferência que falhava virava «estouro: None», sem linha no log; 31/12 ficou com 0 OB (229 em 2025) e
        # ninguém saberia se era zero ou falha. Agora cada dia diz o que achou, e o que falhou é tentado de novo no fim.
        for d in dias + dias:
            if verif.get(d, {}).get("ok"):
                continue
            try:
                r = await M.coletar_por_data(int(d[-4:]), d)       # em 1º de janeiro, ontem é do outro exercício
            except Exception as e:  # noqa: BLE001
                r = {"ok": False, "erro": f"{type(e).__name__}: {str(e)[:60]}"}
            verif[d] = {k: r.get(k) for k in ("ok", "estouro", "colhidas", "declaradas", "ingeridas", "etapa", "erro") if k in r}
            if r.get("estouro"):
                _log(f"diário {ano}: ⚠️ dia {d} teve >1000 OBs — completado por subdivisão (+{r.get('ingeridas')})")
            else:
                _log(f"diário {ano}: dia {d} conferido: {verif[d]}")
        # CORRELAÇÃO OB↔SEI: propaga o nº de processo SEI (que o SIAFE traz) p/ ordens_bancarias.
        # Roda no fim do diário p/ manter os links frescos automaticamente (insumo do Lex/cruzamento).
        corr = {}
        try:
            from compliance_agent import correlacao_sei
            corr = correlacao_sei.correlacionar()
            _log(f"diário {ano}: correlação OB↔SEI → {corr.get('ordens_com_sei')} OBs com SEI ({corr.get('processos_sei_distintos')} processos)")
        except Exception as e:  # noqa: BLE001
            _log(f"diário {ano}: correlação SEI falhou: {type(e).__name__}: {str(e)[:60]}")
        # RESUMO DE FAVORECIDOS: a tabela `favorecido_resumo` (GROUP BY de OB por favorecido_cpf, 74k linhas)
        # acelera ~15× o resolver de fornecedor (buscar_candidatos). Reconstruída AQUI, após a ingestão
        # incremental, p/ não ficar stale conforme novas OBs entram (refresh de menor acoplamento; o diário
        # já roda no cron 05:00). Idempotente e best-effort — falha aqui NÃO derruba o diário.
        resumo_fav = {}
        try:
            from compliance_agent.reporting.inteligencia import atualizar_favorecido_resumo
            resumo_fav = atualizar_favorecido_resumo()
            _log(f"diário {ano}: favorecido_resumo → {resumo_fav.get('linhas')} favorecidos")
        except Exception as e:  # noqa: BLE001
            _log(f"diário {ano}: favorecido_resumo falhou: {type(e).__name__}: {str(e)[:60]}")
        # PÓS-COLETA (verificação Fable 13/11/2026): status das OBs intermediárias + Guias de Devolução. Aqui, e
        # não num cron próprio, porque só roda depois de um login que deu certo — sem MFA pendente de madrugada.
        minutos = min(POS_MINUTOS, int((DIARIO_TETO_S - (time.time() - inicio)) / 60))
        pos = await pos_coleta(ano, minutos) if minutos >= 5 else {"ok": True, "pulado": "sem tempo: o status e a GD têm rotina própria"}
        return {"ok": True, "exercicio": ano, "colhidas": res.get("n"),
                "ingeridas": ing.get("ingeridas"), "total_tabela": ing.get("total_tabela"),
                **({"fechamento_ano_anterior": fechamento} if fechamento is not None else {}),
                "verificador_dias": verif, "correlacao_sei": corr, "favorecido_resumo": resumo_fav,
                "pos_coleta": pos}
    finally:
        _release()


POS_MINUTOS = 45        # teto da pós-coleta: o diário das 05:00 termina antes das ~06:15 (dreno às 06:50)
DIARIO_TETO_S = 6600     # o job morre em 7.200 s (config/fluxo.yaml): a diária e a pós-coleta juntas acabam antes
POS_MAX_DIAS = 6        # dias de OB recolhidos por passada (~37 mil OBs intermediárias em ~200 dias)
POS_MAX_UGS_GD = 2
POS_MAX_DIAS_TFE = 2    # dias de lacuna TFE por passada (5–12 min cada, medido em 31/10/2026)


async def pos_coleta(ano: int, minutos: int = POS_MINUTOS, _status=None, _gd=None, _lacunas=None,
                     _relogio=time.time) -> dict:
    """Lacunas apontadas pelo espelho TFE, recoleta de status (maior valor intermediário primeiro) e depois a fila da
    GD, com um prazo comum conferido entre dias/UGs/fatias. Uma etapa que falha não derruba a outra nem o diário.
    Desliga com JFN_SIAFE_POS_DIARIO=0. Quem chama segura o lock do runner.

    As lacunas moram aqui desde 24/12/2026: o único caminho delas era o `--remediar` da automelhoria, que saiu do fluxo
    em 25/11, e o sensor acusou por 430 rodadas sem ninguém recolher. Vêm primeiro porque o status costuma gastar o
    prazo inteiro e tem passada própria de dia (`siafe_status_releitura`); sem lacuna, a etapa só custa um SELECT."""
    import os
    if os.environ.get("JFN_SIAFE_POS_DIARIO", "1") == "0":
        return {"ok": True, "pulado": "JFN_SIAFE_POS_DIARIO=0"}
    from playwright.async_api import Error as PwError
    if _status is None:
        from compliance_agent import siafe_status_ob

        async def _status(a, max_dias, prazo):
            return await siafe_status_ob.recoletar(a, max_dias=max_dias, prazo=prazo, batimento=refresh_lock)
    if _gd is None:
        from compliance_agent import siafe_gd

        async def _gd(a, max_ugs, ate):
            return await siafe_gd.coletar_fila(a, max_ugs=max_ugs, ate=ate, batimento=refresh_lock)
    if _lacunas is None:
        from tools import siafe_recoletar_dias

        async def _lacunas(a, max_dias, prazo):
            a, alvos, fila = siafe_recoletar_dias.proximos_tfe(a, max_dias)
            dias = await siafe_recoletar_dias.recoletar_tfe(alvos, a, prazo=prazo, batimento=refresh_lock)
            return {"ok": all(r.get("ok") for r in dias.values()), "exercicio": a, "fila": fila, "dias": dias}
    prazo = _relogio() + minutos * 60
    ate = datetime.fromtimestamp(prazo).strftime("%Y-%m-%dT%H:%M")
    saida: dict = {"ok": True}
    for nome, etapa in (("lacunas_tfe", lambda: _lacunas(ano, POS_MAX_DIAS_TFE, prazo)),
                        ("status", lambda: _status(ano, POS_MAX_DIAS, prazo)),
                        ("gd", lambda: _gd(ano, POS_MAX_UGS_GD, ate))):
        refresh_lock()
        # 29/12/2026: a sessão que caiu no status ainda prende o acesso; a GD em seguida só somava login recusado
        ultimo = next((x for x in reversed((saida.get("status") or {}).get("dias") or []) if "pulado" not in x), {})
        if nome == "gd" and str(ultimo.get("erro") or "").startswith(("tela:TimeoutError", "tela:Error", "login")):
            saida[nome] = {"ok": True, "pulado": "sessão do SIAFE caiu no status: fica para a próxima passada"}
            continue
        try:
            # 31/12/2026: cada etapa só olhava o prazo ENTRE dias; um dia cheio passou de 1 h, o job morreu nas 2 h e recomeçou do zero, duas vezes
            falta = prazo - _relogio()
            saida[nome] = await asyncio.wait_for(etapa(), falta) if falta > 0 else {"ok": True, "pulado": "prazo"}
        except (TimeoutError, OSError, ValueError, sqlite3.Error, PwError) as e:
            saida[nome] = {"ok": False, "erro": f"{type(e).__name__}: {str(e)[:120]}"}
        _log(f"pós-coleta {ano} {nome}: {json.dumps(saida[nome], ensure_ascii=False)[:400]}")
    return saida


# MFA (laudo de motores 13/11/2026, 4.5): o diário das 05:00 espera 15 min pelo código no Telegram e o dono dorme
# — 10, 12 e 13/11 sem OB. A retentativa só dispara em horário em que ele responde e AVISA antes, para o código
# (que chega no e-mail) não expirar sem leitura.
JANELA_DIURNA = (8, 21)            # [início, fim) em hora local
_ERROS_DE_SENHA = ("senha_incorreta", "senha_expirada")


def decidir_retentativa(agora: datetime) -> tuple[bool, str]:
    """(pode, motivo_de_não_poder). Função pura sobre `ULTIMO` + relógio."""
    u = ultimo_resultado() or {}
    ok_iso = ultimo_ok_iso()
    if ok_iso:
        try:
            if datetime.fromisoformat(ok_iso).astimezone().date() == agora.date():
                return False, "diário de hoje já deu certo"
        except ValueError as exc:
            logger.debug("ultimo_ok_iso ilegível (%r): %s — sigo como se não houvesse ok hoje", ok_iso, exc)
    if u.get("erro") in _ERROS_DE_SENHA:
        return False, f"senha recusada ({u.get('erro')}): retentar só soma login errado — trocar SIAFE_PASS"
    if not (JANELA_DIURNA[0] <= agora.hour < JANELA_DIURNA[1]):
        return False, f"fora do horário diurno ({JANELA_DIURNA[0]}h–{JANELA_DIURNA[1]}h): o código MFA ficaria sem resposta"
    return True, ""


def texto_aviso_previo(minutos: int, ultimo_ok: str | None) -> str:
    desde = ""
    if ultimo_ok:
        try:
            desde = f" Última coleta com sucesso: {datetime.fromisoformat(ultimo_ok).astimezone():%d/%m %H:%M}."
        except ValueError as exc:
            logger.debug("ultimo_ok ilegível no aviso prévio (%r): %s", ultimo_ok, exc)
    return (f"🛰️ JFN — SIAFE: em {minutos} min vou rodar a coleta diária de OBs (a das 05:00 não foi concluída).{desde}\n"
            "Se o SIAFE pedir o código MFA, ele chega no seu e-mail da ALERJ: responda aqui com o código "
            "(sozinho ou como /siafe XXXX). Espero até 15 min por ele.")


async def retentar(antecedencia_min: int = 10, _sleep=asyncio.sleep, _agora=datetime.now) -> dict:
    """Retentativa DIURNA do diário: só se hoje ainda não deu certo; avisa o dono `antecedencia_min` antes."""
    pode, motivo = decidir_retentativa(_agora())
    if not pode:
        _log(f"retentativa do diário pulada: {motivo}")
        return {"ok": True, "pulado": motivo}
    from compliance_agent import siafe_coord
    enviado = siafe_coord.notificar(texto_aviso_previo(antecedencia_min, ultimo_ok_iso()))
    _log(f"retentativa do diário: aviso prévio {'enviado' if enviado else 'NÃO enviado'}; disparo em {antecedencia_min} min")
    await _sleep(antecedencia_min * 60)
    return await atualizar_diario()


async def verificar_dia(data: str, exercicio: int | None = None) -> dict:
    """Verifica/completa um dia específico (DD/MM/AAAA): conta OBs por Data Emissão; se >1000, subdivide."""
    from compliance_agent import siafe_ob_orcamentaria as M
    ano = int(exercicio or _ano_corrente())
    if not _acquire(f"verificar:{data}"):
        return {"ok": False, "erro": "lock", "lock": lock_status()}
    try:
        return await M.coletar_por_data(ano, data)
    finally:
        _release()


async def coletar_ug(ug: str, exercicio: int | None = None) -> dict:
    """Uma UG (fura o teto de 1000). Tenta filtro simples; se capar, usa subdivisão por prefixo."""
    from compliance_agent import siafe_ob_orcamentaria as M
    ano = int(exercicio or _ano_corrente())
    if not _acquire(f"ug:{ug}:{ano}"):
        return {"ok": False, "erro": "lock", "lock": lock_status()}
    try:
        r = await M.coletar_por_ug(ano, ug)
        # PLATÔ MEDIDO, não teto nominal: em 5.893 fatias coletadas, NENHUMA chegou a 990 e 76
        # pararam em 989/984 — a colheita satura antes do limite do SIAFE. Com o limiar antigo
        # este caminho nunca subdividia (ver `_fatia_capou`, corrigido nos outros três pontos).
        if r.get("ok") and r.get("colhidas", 0) >= M._FATIA_CAPOU:
            r = await M.coletar_por_ug_grande(ano, ug)
        return r
    finally:
        _release()


RC_ADIADO = 75                     # EX_TEMPFAIL (`legado.RC_ADIADO`): volta à fila sem gastar tentativa


def gd_colhida_hoje(db=None) -> bool:
    from compliance_agent import siafe_documento as D
    try:
        con = sqlite3.connect(f"file:{db or D._DB}?mode=ro", uri=True, timeout=30)
        try:
            ult = con.execute("SELECT MAX(coletado_em) FROM gd_siafe").fetchone()[0]
        finally:
            con.close()
    except sqlite3.OperationalError:
        return False
    return str(ult or "")[:10] == f"{date.today():%Y-%m-%d}"


async def passada_gd(ano: int, max_ugs: int = POS_MAX_UGS_GD, minutos: int = POS_MINUTOS, _gd=None, _hoje=gd_colhida_hoje) -> dict:
    """Passada da GD com prazo próprio (rotina `siafe_gd`). 29/12/2026: a GD só rodava no fim do diário, depois do status,
    que gastava o prazo inteiro — 7 dias sem uma guia nova, com o job «feito». Quem chama segura o lock do runner."""
    if _hoje():
        return {"ok": True, "pulado": "a GD de hoje já foi colhida"}
    if _gd is None:
        from compliance_agent import siafe_gd

        async def _gd(a, n, ate):
            return await siafe_gd.coletar_fila(a, max_ugs=n, ate=ate, batimento=refresh_lock)
    r = await _gd(ano, max_ugs, datetime.fromtimestamp(time.time() + minutos * 60).strftime("%Y-%m-%dT%H:%M"))
    tentadas = [u for u in r.get("ugs") or [] if "pulada" not in u]
    if tentadas and not any(u.get("ok") for u in tentadas):
        r = {**r, "ok": False, "erro": tentadas[0].get("erro") or tentadas[0].get("etapa")}
    return r


def imprimir_e_sair(r: dict) -> None:
    """28/12/2026: a coleta diária achou a sessão ocupada, desistiu em 20 s com rc 0 e a rotina valeu como «feita»: o dia
    ficou sem as OBs. Sessão ocupada é espera. As outras falhas seguem com o `retentar`, que avisa o dono antes do login."""
    print(json.dumps(r, ensure_ascii=False, indent=1))
    dentro_do_aviso = r.get("erro") in ("aviso_sefaz", "teto_de_logins") and r.get("nao_tentei")       # 1 h sem entrar: espera, não falha
    if r.get("erro") in ("lock", "navegador_ocupado") or dentro_do_aviso:
        sys.exit(RC_ADIADO)


def main():
    # SIAFE aceita UMA sessão por IP: logar de duas máquinas DERRUBA a sessão em curso.
    # A trava é código porque a restrição é invisível — um cron copiado para outra VM
    # a quebraria em silêncio. Ver compliance_agent/host_siafe.py.
    from compliance_agent.host_siafe import exigir_autorizacao
    exigir_autorizacao()

    cmd = sys.argv[1] if len(sys.argv) > 1 else "diario"
    if cmd == "diario":
        ano = int(sys.argv[2]) if len(sys.argv) > 2 else None
        imprimir_e_sair(asyncio.run(atualizar_diario(ano)))
    elif cmd == "retentar":
        ant = int(sys.argv[2]) if len(sys.argv) > 2 else 10
        print(json.dumps(asyncio.run(retentar(ant)), ensure_ascii=False, indent=1))      # não volta à fila: cada volta avisaria o dono de novo
    elif cmd == "ug":
        ug = sys.argv[2]; ano = int(sys.argv[3]) if len(sys.argv) > 3 else None
        print(json.dumps(asyncio.run(coletar_ug(ug, ano)), ensure_ascii=False, indent=1))
    elif cmd == "verificar":
        data = sys.argv[2]; ano = int(sys.argv[3]) if len(sys.argv) > 3 else None
        print(json.dumps(asyncio.run(verificar_dia(data, ano)), ensure_ascii=False, indent=1))
    elif cmd in ("status", "gd"):
        args, minutos = sys.argv[2:], POS_MINUTOS
        if "--minutos" in args:
            i = args.index("--minutos")
            minutos = int(args[i + 1])
            del args[i:i + 2]
        n = int(args[0]) if args else (POS_MAX_DIAS if cmd == "status" else POS_MAX_UGS_GD)
        ano = int(args[1]) if len(args) > 1 else _ano_corrente()
        if not _acquire(f"{cmd}:{ano}"):
            imprimir_e_sair({"ok": False, "erro": "lock", "lock": lock_status()}); return
        try:
            if cmd == "status":
                from compliance_agent import siafe_status_ob
                r = asyncio.run(siafe_status_ob.recoletar(ano, max_dias=n, batimento=refresh_lock))
            else:
                r = asyncio.run(passada_gd(ano, n, minutos))
            imprimir_e_sair(r)
        finally:
            _release()
        if cmd == "gd" and not r.get("ok"):
            sys.exit(1)                # coleta que não trouxe nenhuma UG = job que falhou, não «feito»
    elif cmd == "sweep":
        sistema = sys.argv[2] if len(sys.argv) > 2 else "2"
        if not _acquire(f"sweep:{sistema}"):
            print(json.dumps({"ok": False, "erro": "lock", "lock": lock_status()})); return
        try:
            from tools import siafe_sweep_full
            sys.argv = ["siafe_sweep_full", sistema]
            asyncio.run(siafe_sweep_full.main())
        finally:
            _release()
    else:
        print(json.dumps({"ok": False, "erro": f"comando desconhecido: {cmd}"}))


if __name__ == "__main__":
    main()
