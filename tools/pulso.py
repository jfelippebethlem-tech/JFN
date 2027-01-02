# -*- coding: utf-8 -*-
"""Pulso das filas: a cada 5 minutos compara o que espera com o que saiu, para pegar o que PARA sem dar erro.

28/12/2026 (dono: «Por que todos os erros nao sao avisados de imediato a voce?»): a placa parou três vezes na mesma noite e nenhum
trabalho falhou. O sensor de ritmo roda de 3 em 3 horas sobre a média de 2 horas, e a parada de minutos sumia na média.

`data/pulso.json` guarda o que está aberto agora e desde quando; `data/pulso.log` ganha uma linha só quando algo abre ou fecha.

    python -m tools.pulso
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
JANELA_MIN = 15
FILA_MIN = 1000
# {tipo: feitos em 15 min abaixo dos quais, com fila, a produção parou}: cerca de um quarto do ritmo de 28/12/2026
MINIMO = {"texto": 300, "ocr": 8, "confirmar_ocr": 10}
# 29/12/2026: com documentos de 60 páginas o OCR dobrou de ritmo (4.300 páginas por hora) e o alarme abriu por «7 prontos».
# Poucos documentos só é parada se também houver poucas páginas
MINIMO_PAGINAS = {"ocr": 250, "confirmar_ocr": 100}
SEM_CORRENTE_MIN = 12
TENTATIVAS_AVISO = 2          # rotina que falhou duas vezes já não é tropeço
QUEDA_MIN = 60                # queda de serviço fica aberta por 1 h
DE_OUTRO_SENSOR = ("falha:", "queda:")     # a fila da automelhoria já recebe estes pelos sensores motor e systemd-queda

# Parado em quarentena ou sem o resultado esperado (sem janela: não sai sozinho) e rotina que segue errando.
# Processo restrito (`fora_de_alcance`) é resultado do domínio, não erro.
_SQL_FALHAS = """
SELECT tipo, coalesce(erro_resumo, ''), estado FROM jobs
WHERE (estado IN ('quarentena', 'falhou_efeito') AND coalesce(erro_resumo, '') NOT LIKE '[fora_de_alcance]%%'
       -- original sumido: a triagem do minuto 50 pede a recaptura do que está parado há mais de 1 h; só avisa se ela não resolver
       AND NOT (coalesce(erro_resumo, '') LIKE '%%não está no disco (procurei%%' AND concluido_em > now() - interval '130 minutes'))
   OR (estado = 'fila' AND erro_tipo = 'erro' AND tipo LIKE 'legado:%%' AND tentativas >= %(tentativas)s)"""

_SQL = """
SELECT t.tipo,
  (SELECT count(*) FROM (SELECT 1 FROM jobs WHERE tipo = t.tipo AND estado = 'fila' AND disponivel_em <= now() LIMIT %(teto)s) x),
  (SELECT count(*) FROM jobs WHERE tipo = t.tipo AND estado = 'feito' AND concluido_em > now() - make_interval(mins => %(janela)s)),
  (SELECT coalesce(sum((efeito->>'rasterizacoes_distintas')::int), 0) FROM jobs
    WHERE tipo = t.tipo AND estado = 'feito' AND concluido_em > now() - make_interval(mins => %(janela)s)),
  EXISTS (SELECT 1 FROM jobs WHERE tipo = 'legado:' || t.tipo || '_corrente_itcampo' AND estado = 'reservado'),
  -- devolvida pela parada do supervisor (toda publicação) conta desde a devolução, não desde a última rodada completa
  (SELECT extract(epoch FROM now() - max(coalesce(concluido_em, disponivel_em))) / 60 FROM jobs
    WHERE tipo = 'legado:' || t.tipo || '_corrente_itcampo' AND (estado = 'feito' OR (estado = 'fila' AND erro_tipo = 'parada'))),
  (SELECT erro_resumo FROM jobs WHERE tipo = 'legado:' || t.tipo || '_corrente_itcampo' AND estado = 'fila'
    ORDER BY criado_em DESC LIMIT 1)
FROM unnest(%(tipos)s::text[]) t(tipo)"""

# 02/01/2027: a captura do SEI ficou 13 h parada, com 1.154 na fila e a VM-3 livre, porque a trava de disco do it-campo fechou o estágio. Nenhum aviso.
SEM_SAIDA_H = 2
_SQL_SEM_SAIDA = """
SELECT t.tipo, (SELECT count(*) FROM (SELECT 1 FROM jobs WHERE tipo = t.tipo AND estado = 'fila' AND disponivel_em < now() - make_interval(hours => %(h)s) LIMIT 1000) x),
  EXISTS (SELECT 1 FROM jobs WHERE tipo = t.tipo AND (estado = 'reservado' OR (estado = 'feito' AND concluido_em > now() - make_interval(hours => %(h)s)))),
  (SELECT 'estágio fechado pela trava de disco: ' || no || ' com ' || round(livre_pct::numeric, 1) || '%% livre' FROM pausas_disco WHERE estagio = t.estagio)
FROM (VALUES ('arvore', 'E2'), ('capturar', 'E3'), ('arquivar', 'E7')) t(tipo, estagio)"""


def avaliar_sem_saida(linhas: list[tuple]) -> dict[str, str]:
    """{parada:<tipo>: motivo} da fila que espera há horas sem nada sair, em máquina nenhuma. Puro."""
    return {f"parada:{tipo}": f"{tipo}: {n if n < 1000 else '1.000 ou mais'} na fila e nada saiu em {SEM_SAIDA_H} h" + (f"; {motivo}" if motivo else "")
            for tipo, n, saiu, motivo in linhas if n and not saiu}


def avaliar(linhas: list[tuple], itcampo_vivo: bool) -> dict[str, str]:
    """{chave: o que está errado}. Puro. Máquina desligada não é defeito; fila pequena também não."""
    out = {}
    if not itcampo_vivo:
        return out
    for tipo, prontos, feitos, paginas, rodando, fim_min, espera in linhas:
        if prontos < FILA_MIN:
            continue
        if not rodando and (fim_min is None or fim_min > SEM_CORRENTE_MIN):
            ha = "nunca rodou" if fim_min is None else f"parada há {fim_min:.0f} min"
            out[f"corrente:{tipo}"] = f"corrente de {tipo} {ha}, com fila" + (f"; espera: {espera[:100]}" if espera else "")
        if feitos < MINIMO[tipo] and paginas < MINIMO_PAGINAS.get(tipo, 1):
            out[f"ritmo:{tipo}"] = (f"{tipo}: {feitos} prontos em {JANELA_MIN} min, com fila (mínimo {MINIMO[tipo]}"
                                    + (f" ou {MINIMO_PAGINAS[tipo]} páginas; foram {paginas})" if tipo in MINIMO_PAGINAS else ")"))
    return out


def avaliar_falhas(linhas: list[tuple], declaradas: set[str]) -> dict[str, str]:
    """{falha:<tipo>:<causa>: o que aconteceu}, um por (tipo, causa). Puro. A chave não leva a contagem: só abre e fecha."""
    from tools.automelhoria_geral import _causa, aposentada
    grupos: dict[tuple[str, str], list[str]] = {}
    for tipo, erro, estado in linhas:
        if not aposentada(tipo, declaradas):
            grupos.setdefault((tipo, _causa(erro)), []).append(estado)
    return {f"falha:{tipo}:{hashlib.sha1(causa.encode()).hexdigest()[:8]}": f"{tipo} ({estados[0]}, {len(estados)}×): {causa[:140]}"
            for (tipo, causa), estados in grupos.items()}


def avaliar_quedas(linhas: list[str], agora: datetime) -> dict[str, str]:
    """Quedas de serviço registradas pelo OnFailure (data/falhas_systemd.jsonl) na última hora. Puro."""
    out = {}
    for ln in linhas:
        try:
            q = json.loads(ln)
            idade = (agora - datetime.strptime(q["t"][:19], "%Y-%m-%d %H:%M:%S")).total_seconds()
        except (ValueError, KeyError, TypeError):
            continue
        if idade <= QUEDA_MIN * 60:
            out[f"queda:{q.get('unidade')}"] = f"{q.get('unidade')} caiu às {q['t'][11:16]}: {str(q.get('motivo') or '')[:120]}"
    return out


def _quedas() -> dict[str, str]:
    try:
        linhas = (DATA / "falhas_systemd.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return {}
    return avaliar_quedas(linhas[-200:], datetime.now())


def mudancas(antes: dict, agora: dict[str, str], hora: str) -> tuple[dict, list[str]]:
    """(estado novo, linhas do registro): só o que abriu ou fechou."""
    novo = {k: {"desde": antes.get(k, {}).get("desde", hora), "que": v} for k, v in agora.items()}
    abriu = [f"{hora} ABRIU {k} — {v}" for k, v in agora.items() if k not in antes]
    fechou = [f"{hora} FECHOU {k} (aberto desde {v['desde']})" for k, v in antes.items() if k not in agora]
    return novo, abriu + fechou


def ler() -> dict:
    try:
        return json.loads((DATA / "pulso.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main() -> int:
    from compliance_agent.fluxo import fila
    con = fila.conectar()
    try:
        vivo = con.execute("SELECT heartbeat_em > now() - interval '10 minutes' FROM nos WHERE no = 'itcampo'").fetchone()
        linhas = con.execute(_SQL, {"teto": FILA_MIN, "janela": JANELA_MIN, "tipos": list(MINIMO)}).fetchall()
        falhas = con.execute(_SQL_FALHAS, {"tentativas": TENTATIVAS_AVISO}).fetchall()
        sem_saida = con.execute(_SQL_SEM_SAIDA, {"h": SEM_SAIDA_H}).fetchall()
    finally:
        con.close()
    from compliance_agent.collectors.folha_mes import sem_conferir
    from tools.automelhoria_geral import rotinas_declaradas
    errado = avaliar(linhas, bool(vivo and vivo[0])) | {f"fonte:{k}": v for k, v in sem_conferir().items()}
    errado |= avaliar_falhas(falhas, rotinas_declaradas()) | _quedas() | avaliar_sem_saida(sem_saida)
    novo, registro = mudancas(ler(), errado, f"{datetime.now():%F %T}")
    tmp = DATA / "pulso.json.tmp"
    tmp.write_text(json.dumps(novo, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA / "pulso.json")
    if registro:
        with (DATA / "pulso.log").open("a", encoding="utf-8") as f:
            f.write("\n".join(registro) + "\n")
    print(json.dumps({"abertos": len(novo), "mudancas": registro}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
