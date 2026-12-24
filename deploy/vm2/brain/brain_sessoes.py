"""Sessões de Claude de TODAS as máquinas e a lembrança automática a cada pedido (dono, 24/12/2026: «queremos que todos os
claudes e todas as maquinas integrem com o mesmo cerebro»).

  turno(...)    o gancho manda o pedido; volta o que o cérebro sabe (só acima do limiar, sem repetir na mesma sessão) e, na
                primeira vez, quem mais está trabalhando agora. O pedido fica registrado na sessão, não vira memória.
  fechar(...)   o que a sessão deixou: arquivos, commits, último texto. Sem modelo.
  sessoes(...)  quem fez o quê, em que máquina.
Sessão fica FORA do recall de propósito: registro em série disputava lugar com as decisões do dono (71% do recall em 19/11/2026)."""
from __future__ import annotations

import re

import brain_core as B
import brain_notas as N
import cerebro_fts as F

LIMIAR = 13.0          # medido em 24/12/2026 com 10 pedidos reais: certo ≥ 14, ruído ≤ 12 (nota BM25 da memória)
COBERTURA = 0.6        # a nota do vault precisa ter 60% das palavras de conteúdo do pedido
SERIE = re.compile(r"^(?:alerta |li[çc][ãa]o candidata|confer[êe]ncia opus)", re.I)
DDL = """CREATE TABLE IF NOT EXISTS sessao(
  sessao text PRIMARY KEY, maquina text NOT NULL, pasta text, inicio timestamptz NOT NULL DEFAULT now(),
  ultimo timestamptz NOT NULL DEFAULT now(), turnos int NOT NULL DEFAULT 0, primeiro text, ultimo_pedido text,
  vistos text[] NOT NULL DEFAULT '{}', fim timestamptz, arquivos text[], commits text[], desfecho text);
CREATE INDEX IF NOT EXISTS sessao_ultimo ON sessao(ultimo DESC);"""


def preparar() -> None:
    with B.pool().connection() as c:
        c.execute(DDL)


def lembrar(texto: str, vistos: set[str], k: int = 3) -> list[dict]:
    ts = F.termos(texto)
    if len(ts) < 2:
        return []
    out = []
    for m in B.recall(texto, k=8):
        ref = f"mem:{m['id']}"
        if m["score"] >= LIMIAR and ref not in vistos and not SERIE.match(m["subject"] or ""):
            out.append({"ref": ref, "quando": m["created_at"][:10], "texto": m["content"]})
    con = F.abrir(N.FTS)
    try:
        for n in F.consultar(con, texto, 4):
            corpo = F.sem_acento(" ".join(con.execute("SELECT titulo, nome, resumo, corpo FROM nota WHERE chave=?", (n["nota"],)).fetchone()).lower())
            palavras = set(re.findall(r"[a-z0-9]+", corpo))
            if n["nota"] not in vistos and sum(t in palavras for t in ts) >= max(3, COBERTURA * len(ts)):
                out.append({"ref": n["nota"], "quando": "", "texto": n["trecho"]})
                break
    finally:
        con.close()
    return out[:k]


def turno(maquina: str, sessao: str, pasta: str, texto: str, buscar: bool = True) -> dict:
    with B.pool().connection() as c:
        r = c.execute("SELECT vistos, turnos FROM sessao WHERE sessao=%s", (sessao,)).fetchone()
        vistos, primeiro_turno = set(r[0]) if r else set(), r is None
        achou = lembrar(texto, vistos) if buscar else []
        outras = [] if not primeiro_turno else [
            {"maquina": m, "pasta": p, "pedido": u} for m, p, u in c.execute(
                "SELECT maquina, pasta, ultimo_pedido FROM sessao WHERE sessao<>%s AND fim IS NULL AND ultimo > now() - interval '45 min' "
                "ORDER BY ultimo DESC LIMIT 4", (sessao,))]
        c.execute("""INSERT INTO sessao(sessao, maquina, pasta, turnos, primeiro, ultimo_pedido, vistos) VALUES (%s,%s,%s,1,%s,%s,%s)
                     ON CONFLICT (sessao) DO UPDATE SET ultimo=now(), turnos=sessao.turnos+1, fim=NULL, pasta=EXCLUDED.pasta,
                       ultimo_pedido=EXCLUDED.ultimo_pedido, vistos=sessao.vistos || EXCLUDED.vistos""",
                  (sessao, maquina, pasta, texto[:400], texto[:400], [a["ref"] for a in achou]))
    return {"lembrancas": achou, "outras": outras}


def fechar(maquina: str, sessao: str, pasta: str, arquivos: list[str], commits: list[str], desfecho: str, fim: bool) -> dict:
    with B.pool().connection() as c:
        c.execute("""INSERT INTO sessao(sessao, maquina, pasta, arquivos, commits, desfecho, fim)
                     VALUES (%(s)s,%(m)s,%(p)s,%(a)s,%(k)s,%(d)s, CASE WHEN %(f)s THEN now() END)
                     ON CONFLICT (sessao) DO UPDATE SET ultimo=now(), arquivos=EXCLUDED.arquivos, commits=EXCLUDED.commits,
                       desfecho=EXCLUDED.desfecho, fim=EXCLUDED.fim""",
                  {"s": sessao, "m": maquina, "p": pasta, "a": arquivos[:60], "k": commits[:30], "d": desfecho[:1200], "f": fim})
    return {"ok": True}


def sessoes(dias: float = 2, maquina: str | None = None, q: str | None = None, limite: int = 20) -> list[dict]:
    cols = ("sessao", "maquina", "pasta", "inicio", "ultimo", "turnos", "primeiro", "ultimo_pedido", "fim", "arquivos", "commits", "desfecho")
    with B.pool().connection() as c:
        linhas = c.execute(
            f"SELECT {', '.join(cols)} FROM sessao WHERE ultimo > now() - make_interval(secs => %(s)s) "
            "AND (%(m)s::text IS NULL OR maquina=%(m)s) AND (%(q)s::text IS NULL OR concat_ws(' ', pasta, primeiro, ultimo_pedido, desfecho, "
            "array_to_string(arquivos,' '), array_to_string(commits,' ')) ILIKE '%%'||%(q)s||'%%') ORDER BY ultimo DESC LIMIT %(n)s",
            {"s": dias * 86400, "m": maquina, "q": q, "n": min(limite, 100)}).fetchall()
    return [{k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in zip(cols, r)} for r in linhas]
