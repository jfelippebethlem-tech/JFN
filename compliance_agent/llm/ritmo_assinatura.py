# -*- coding: utf-8 -*-
"""ritmo_assinatura — a assinatura do Claude tem de durar até a virada da semana (sábado 19:00).

Pedido do dono (16/11/2026): "vamos organizar o sistema jfn de modo que a assinatura não acabe antes do sábado 19:00".
Medido no mesmo dia, 18h: janela semanal aberta no sábado 14/11 19:00, 45% gastos em 47 h (~23%/dia) — no ritmo,
a conta acabaria na quarta à noite.

COMO MEDE: o mesmo endpoint da conta que o `/usage` do Claude Code lê (`api/oauth/usage`), com o token OAuth que o
próprio CLI mantém em `~/.claude/.credentials.json` (lido em memória, nunca gravado nem logado). Grava só números em
`data/claude_assinatura_uso.json` (último) e `data/claude_assinatura_uso.jsonl` (histórico, para ver o ritmo).

LINHA DE RITMO: o gasto semanal permitido cresce em linha reta até `ALVO_SEMANA` (90%) na virada; os 10% finais são
folga para o dono (sessões interativas, Claude Desktop) — a conta é UMA para tudo.
  linha(t) = PISO + (ALVO_SEMANA − PISO) × fração da semana decorrida
  · uso ≥ linha  ou  uso ≥ TETO_DURO  → CONTIDO: o motor do JFN não chama o Claude (só o canário); tudo segue pela
    cascata de outros modelos e vai à fila de conferência do Opus (`llm/contingencia`, regra do dono de 14/11);
  · linha − FOLGA ≤ uso < linha        → ECONOMIA: só as tarefas do Opus que CONFEREM (verificação/conferência);
    o volume (perícia integral, perícia de execução, triagem) vai à cascata;
  · abaixo disso                        → NORMAL.
O secretário do WhatsApp lê o mesmo arquivo e, fora do NORMAL, faz as sugestões de rascunho com o Sonnet (os comandos
do dono, os lotes e a saúde continuam no Opus).

Medição velha (> 2 h) ou ilegível ⇒ NORMAL com `medido=False` (INDISPONÍVEL não vira restrição inventada; os tetos
diários do motor continuam valendo).

  python -m compliance_agent.llm.ritmo_assinatura --medir     # cron a cada 10 min
  python -m compliance_agent.llm.ritmo_assinatura --status
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from compliance_agent.llm import arquivo_estado as arq

URL = "https://api.anthropic.com/api/oauth/usage"
SEMANA_S = 7 * 86400
PISO = 5.0            # % liberado logo na abertura da janela (sem isso a linha começa em 0 e trava tudo)
ALVO_SEMANA = 90.0    # % previsto na virada; o resto é do dono
TETO_DURO = 90.0      # daqui para cima o motor só volta na semana seguinte (dono 20/11/2026: 85 → 90)
# Dono, 20/11/2026: "deixe sempre as tarefas muito mais pesadas pra sábado pra avançar tudo sábado pra usar toda
# cota semanal". No DIA da virada (sábado, das 00:00 até as 19:00) a linha vai a 100% e o teto sobe para 97% (100% nas 2 h finais) — o
# que sobrou da semana é gasto no pesado.
TETO_FINAL = 97.0    # dono 20/11/2026: "faz o motor pra 90% e 10% amanhã" …
TETO_FIM = 100.0     # … "3% da cota vc guarda pra usar de 17:00 às 19:00 de sábado"
FIM_S = 2 * 3600     # as 2 h finais antes da virada


def dia_da_virada(volta_ts: float, agora: float) -> bool:
    """Mesmo dia do calendário (hora local) da virada da semana, antes dela."""
    return agora < volta_ts and datetime.fromtimestamp(agora).date() == datetime.fromtimestamp(volta_ts).date()
FOLGA = 5.0           # faixa de ECONOMIA abaixo da linha…
FOLGA_REL = 0.2       # …mas no máximo 20% da linha: logo após a virada a linha é baixa (5% na 1ª hora) e a faixa
                      # fixa de 5 pontos punha o motor em economia já com 0,3% usado (21/11)
VALIDADE_S = 2 * 3600
REAVALIAR_S = 15 * 60
# 26/11/2026: o endpoint de uso devolve 429 (retry-after 300 s) com ~5 chamadas em poucos segundos; chamar de novo
# dentro da espera renova o bloqueio. O 429 grava até quando esperar e `medir` não chama o endpoint antes disso.
ESPERA_ARQ = "claude_assinatura_espera.json"
RETRY_PADRAO_S = 300
RETRY_MAX_S = 3600


def arquivo() -> Path:
    return arq.dados() / "claude_assinatura_uso.json"


def _retry_s(e: urllib.error.HTTPError) -> float:
    try:
        return min(RETRY_MAX_S, max(1.0, float((e.headers or {}).get("retry-after") or RETRY_PADRAO_S)))
    except (TypeError, ValueError):
        return RETRY_PADRAO_S


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")


def _ts(iso: str | None) -> float | None:
    try:
        return datetime.fromisoformat(iso).timestamp() if iso else None
    except (TypeError, ValueError):
        return None


def _token() -> str | None:
    try:
        c = json.loads((Path.home() / ".claude" / ".credentials.json").read_text())
        return (c.get("claudeAiOauth") or {}).get("accessToken")
    except (OSError, ValueError):
        return None


def _buscar() -> dict:
    tok = _token()
    if not tok:
        raise RuntimeError("sem credencial do CLI")
    req = urllib.request.Request(URL, headers={"Authorization": f"Bearer {tok}",
                                               "anthropic-beta": "oauth-2025-04-20", "User-Agent": "claude-code"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def extrair(bruto: dict, agora: float | None = None) -> dict:
    """Só números: % da sessão (5 h) e da semana, com as viradas. Formato inesperado ⇒ ValueError."""
    agora = time.time() if agora is None else agora
    s, w = bruto.get("five_hour") or {}, bruto.get("seven_day") or {}
    if w.get("utilization") is None or not w.get("resets_at"):
        raise ValueError("resposta sem seven_day")
    return {"em": _iso(agora), "medido_ts": agora,
            "sessao_pct": s.get("utilization"), "sessao_volta": _iso(_ts(s.get("resets_at"))) if s.get("resets_at") else None,
            "semana_pct": float(w["utilization"]), "semana_volta": _iso(_ts(w["resets_at"]))}


def linha(volta_ts: float, agora: float) -> float:
    frac = min(1.0, max(0.0, 1 - (volta_ts - agora) / SEMANA_S))
    return PISO + (ALVO_SEMANA - PISO) * frac


LIBERACAO_ARQ = "claude_assinatura_liberacao_semana.json"


def liberacao_local() -> dict | None:
    """Liberação do dono para ESTA semana (27/11/2026: «pode continuar tudo até 100% se preciso da cota»):
    {"teto_pct": 100, "ate": "<virada ISO>", "por": "...", "motivo": "..."} em data/. Vale só até `ate` (a virada):
    depois a regra de sempre volta sozinha. Viaja com a medição para o PG (fluxo/ritmo.publicar)."""
    d = arq.ler_json(arq.dados() / LIBERACAO_ARQ)
    return d if isinstance(d, dict) and d.get("teto_pct") is not None and d.get("ate") else None


TETO_DONO_ARQ = "claude_assinatura_teto_dono.json"
ENV_FAIXA = "JFN_ASSINATURA_FAIXA_PCT"   # interruptor `faixa_assinatura_pct` (fluxo/interruptores.py, dono 4/12)


def faixa_do_interruptor() -> dict | None:
    """A faixa que o supervisor do fluxo tirou do interruptor (dono 4/12/2026: «crie interruptores pros nossos
    setups»): vence a do arquivo e a que veio com a medição — mudar no PG vale em todos os nós sem esperar medir."""
    v = os.environ.get(ENV_FAIXA, "").strip()
    try:
        return {"teto_pct": float(v), "por": "interruptor faixa_assinatura_pct"} if v else None
    except ValueError:
        return None


def teto_dono_local() -> dict | None:
    """Faixa do dono para o motor do JFN, sem prazo (4/12/2026: «não é pra baixar o teto da assinatura e sim ir fazendo
    até 85%»): {"teto_pct": 85, "por": "...", "motivo": "..."} em data/. Teto E linha passam a ser esse número: a linha
    de ritmo não segura antes e o motor para nele. Vale até o dono mudar.
    Viaja com a medição para o PG (fluxo/ritmo.publicar), como a liberação. O interruptor do fluxo vence o arquivo."""
    if (f := faixa_do_interruptor()) is not None:
        return f
    d = arq.ler_json(arq.dados() / TETO_DONO_ARQ)
    return d if isinstance(d, dict) and d.get("teto_pct") is not None else None


def _teto_dono_valido(d: dict | None) -> float | None:
    try:
        return float(d["teto_pct"]) if isinstance(d, dict) else None
    except (KeyError, TypeError, ValueError):
        return None


def _liberacao_valida(lib: dict | None, agora: float) -> float | None:
    if not isinstance(lib, dict):
        return None
    ate = _ts(lib.get("ate"))
    try:
        teto = float(lib.get("teto_pct"))
    except (TypeError, ValueError):
        return None
    return min(teto, 100.0) if ate is not None and agora < ate else None


def _linha_da_liberacao(lib: dict, teto: float, agora: float) -> float | None:
    """Dono 21/12/2026: «gastar toda cota em ritmo até 24/12 às 19:30 porque temos uma redefinição» — a cota renova
    ANTES da virada que o endpoint informa. Com `de` e `pct_de`, a linha sobe reta de `pct_de` até o teto e chega nele
    FIM_S antes de `ate` (a medição é inteira e atrasa: sem essa folga sobraria cota). Sem os campos ⇒ None."""
    de, ate = _ts(lib.get("de")), _ts(lib.get("ate"))
    try:
        p0 = float(lib["pct_de"])
    except (KeyError, TypeError, ValueError):
        return None
    if de is None or ate is None or ate - FIM_S <= de:
        return None
    return round(min(teto, p0 + (teto - p0) * max(0.0, (agora - de) / (ate - FIM_S - de)) + 1.0), 1)


# Trava de VELOCIDADE (dono 11/12/2026: 24/7 sem rajada). A linha acumulada deixa o motor «recuperar o atraso» de uma
# vez quando o uso ficou abaixo dela; a velocidade segura isso: subiu na última hora mais que RAJADA × o ritmo que
# leva o que resta do teto até a virada ⇒ ECONOMIA (só o Opus que confere) até a velocidade normalizar — sozinho.
RAJADA = 2.0
RITMO_MIN_H = 0.5        # pontos/h sempre permitidos (o arredondamento da medição é de 1 ponto)


PAUSA_MAX_S = 6 * 3600


def freio_pausado(agora: float, no: str | None = None) -> str | None:
    """Interruptor `freio_pausado_ate` (dono 11/12/2026: «faz aí o proxy com cache de 5 min pra termos por 1 hora»):
    até a hora gravada a trava de VELOCIDADE não segura — faixa, linha e teto seguem. Mais de 6 h à frente, já
    vencido ou PG ilegível ⇒ None (o freio de sempre)."""
    from compliance_agent.fluxo import interruptores
    try:
        v, _origem = interruptores.ler("freio_pausado_ate", no or os.environ.get("JFN_NO", "vm1"))
        ate = time.mktime(time.strptime(v, "%Y-%m-%dT%H:%M")) if v else None
    except (ValueError, TypeError):
        return None
    if ate is None or not 0 < ate - agora <= PAUSA_MAX_S:
        return None
    return v


def _velocidade_excessiva(ritmo_h, pct: float, teto: float, volta: float, agora: float, rajada: float = RAJADA) -> str | None:
    if ritmo_h is None:
        return None
    horas = max(1.0, (volta - agora) / 3600)
    permitido = max(RITMO_MIN_H, (teto - pct) / horas)
    if float(ritmo_h) <= rajada * permitido:
        return None
    return (f"assinatura subindo {float(ritmo_h):.1f} pontos/h na última hora — o ritmo que faz {teto:.0f}% durar até a "
            f"virada é {permitido:.1f}/h: só o Opus que confere até normalizar")


def ritmo_da_ultima_hora(historico: list[dict], pct: float, agora: float) -> float | None:
    """Pontos/h entre a medição mais antiga dos últimos 50–90 min e a atual (None = sem medição na janela)."""
    janela = [h for h in historico if h.get("semana_pct") is not None and (t := _ts(h.get("em"))) is not None
              and 3000 <= agora - t <= 5400]
    if not janela:
        return None
    h0 = min(janela, key=lambda h: _ts(h["em"]))
    return round((pct - float(h0["semana_pct"])) * 3600 / (agora - _ts(h0["em"])), 2)


def classificar(m: dict | None, agora: float | None = None) -> dict:
    agora = time.time() if agora is None else agora
    base = {"nivel": "normal", "medido": False, "semana_pct": None, "linha_pct": None, "semana_volta": None,
            "reavaliar_em": _iso(agora + REAVALIAR_S), "motivo": None}
    if not m or agora - float(m.get("medido_ts") or 0) > VALIDADE_S:
        return dict(base, motivo="uso da assinatura INDISPONÍVEL (medição ausente ou velha) — sem restrição de ritmo")
    volta = _ts(m.get("semana_volta"))
    pct = m.get("semana_pct")
    if volta is None or pct is None:
        return dict(base, motivo="medição sem a virada da semana — sem restrição de ritmo")
    final = dia_da_virada(volta, agora)
    teto = (TETO_FIM if volta - agora <= FIM_S else TETO_FINAL) if final else TETO_DURO
    vespera = not final and 0 <= volta - agora <= 2 * 86400   # sexta (véspera): motor até o teto (dono 20/11)
    ln = 100.0 if final else (TETO_DURO if vespera else round(linha(volta, agora), 1))
    lib_bruta = m.get("liberacao") or liberacao_local()
    lib = _liberacao_valida(lib_bruta, agora)
    if lib is not None:                                   # dono liberou a semana até `lib` %: teto e linha sobem
        teto, ln = max(teto, lib), max(ln, lib)
    dono = _teto_dono_valido(faixa_do_interruptor() or m.get("teto_dono") or teto_dono_local())
    if dono is not None:
        # faixa do dono = ALVO da semana, não teto plano (dono 11/12/2026: «o sistema todo funcione 24/7 sem gastar toda
        # cota semanal e não apenas limitando um uso diário»). Antes (4/12) a faixa virava linha E teto: 80% liberados a
        # qualquer hora — 11/12 13h24→14h30 a semana foi de 50% a 58% (7 pontos/h). Agora a linha sobe em reta até a
        # faixa na virada; véspera e dia da virada (pesado no sábado, 20/11) vão à faixa; nunca acima dela.
        teto = min(dono, 100.0)
        ln = teto if (final or vespera) else min(teto, round(PISO + (teto - PISO) * (1 - (volta - agora) / SEMANA_S), 1))
    # Liberação com `acima_da_faixa` (dono 13/12/2026, «teste com as pericias rodando» → «soltar até 25%»): só ela passa
    # da faixa, até `ate`; sem a marca a liberação segue sem passar da faixa (4/12). A velocidade continua segurando.
    acima = lib is not None and bool(lib_bruta.get("acima_da_faixa"))
    atrasado = False
    if acima:
        teto, ln = max(teto, lib), max(ln, lib)
        reta = _linha_da_liberacao(lib_bruta, lib, agora)
        if reta is not None:
            ln, volta = reta, min(volta, _ts(lib_bruta["ate"]))      # a velocidade também mira a redefinição
            final = False
            # 22/12/2026: 12 pontos abaixo da linha do dono e o freio parou as perícias 24 min (17h04). Com linha própria,
            # recuperar o atraso é o pedido («pode acelerar a producao»): o freio dá o dobro da folga e só contém rajada.
            atrasado = pct < ln - FOLGA
    out = dict(base, medido=True, semana_pct=pct, linha_pct=ln, semana_volta=m.get("semana_volta"),
               janela_final=final)
    if pct >= teto:
        return dict(out, nivel="contido", motivo=f"assinatura em {pct:.0f}% da semana (teto {teto:.0f}%) — o resto é "
                                                 f"do dono até {m['semana_volta'][:16]}")
    if final:
        return dict(out, motivo=f"assinatura em {pct:.0f}% — dia da virada da semana ({m['semana_volta'][:16]}): "
                                f"pesado liberado até {teto:.0f}%")
    if pct >= ln:
        return dict(out, nivel="contido", motivo=f"assinatura em {pct:.0f}% da semana, acima do ritmo ({ln:.0f}%) que a "
                                                 f"faz durar até {_iso(volta)[:16]}")
    # `sem_freio` (dono 22/12/2026: «pode soltar todo o ritmo até 98%»): vale enquanto a liberação valer; o teto segue
    solto = freio_pausado(agora) or (acima and lib_bruta.get("sem_freio"))
    vel = None if solto else _velocidade_excessiva(m.get("ritmo_h"), pct, teto, volta, agora,
                                                                  RAJADA * 2 if atrasado else RAJADA)
    if vel:
        return dict(out, nivel="economia", motivo=vel)
    if not acima and pct >= ln - min(FOLGA, ln * FOLGA_REL):
        return dict(out, nivel="economia", motivo=f"assinatura em {pct:.0f}% da semana, perto do ritmo ({ln:.0f}%) — "
                                                  f"só o Opus que confere")
    return dict(out, motivo=f"assinatura em {pct:.0f}% da semana, abaixo do ritmo ({ln:.0f}%)")


def _historico_recente(n: int = 40) -> list[dict]:
    try:
        linhas = (arq.dados() / "claude_assinatura_uso.jsonl").read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for ln in linhas:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue                     # linha cortada não cega a medição
    return out


def ler() -> dict | None:
    return arq.ler_json(arquivo()) or None


def nivel(agora: float | None = None) -> dict:
    """Leitura barata (só arquivo) para o motor, a contingência, o secretário e o painel."""
    return classificar(ler(), agora)


def medir(buscar=None) -> dict:
    """Mede, grava o último + histórico e devolve a classificação. Falha de rede ⇒ mantém o último (e diz)."""
    agora = time.time()
    try:
        ate = float(arq.ler_json(arq.dados() / ESPERA_ARQ).get("ate") or 0)
    except (TypeError, ValueError):
        ate = 0.0
    if agora < ate:
        return dict(nivel(agora), erro="HTTPError 429 (esperando o retry-after)", retry_ate=_iso(ate))
    try:
        m = extrair((buscar or _buscar)(), agora)
    except urllib.error.HTTPError as e:                 # antes do OSError (subclasse): o código decide
        if e.code == 429:
            arq.gravar_json(arq.dados() / ESPERA_ARQ, {"ate": agora + _retry_s(e), "em": _iso(agora)})
        return dict(nivel(agora), erro=f"HTTPError {e.code}")
    except (OSError, ValueError, RuntimeError, urllib.error.URLError) as e:
        return dict(nivel(agora), erro=type(e).__name__)
    if m.get("semana_pct") is not None:
        m = dict(m, ritmo_h=ritmo_da_ultima_hora(_historico_recente(), float(m["semana_pct"]), agora))
    c = classificar(m, agora)
    m = dict(m, nivel=c["nivel"], linha_pct=c["linha_pct"])
    arq.gravar_json(arquivo(), m)
    with (arq.dados() / "claude_assinatura_uso.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({k: m[k] for k in ("em", "sessao_pct", "semana_pct", "linha_pct", "nivel")}) + "\n")
    return c


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ritmo semanal da assinatura do Claude")
    ap.add_argument("--medir", action="store_true")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args(argv)
    r = medir() if a.medir else nivel()
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
