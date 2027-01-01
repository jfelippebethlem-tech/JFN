# -*- coding: utf-8 -*-
"""Fila durável do motor de fluxo (`fluxo.jobs`; plano mestre v2 §3.2/§3.3, O1.8).

Evolução da fila de compliance_agent/evidencias.py (mesmos nomes: estado, prazo, ficha, chave; mesma reserva atômica
`UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED) RETURNING`), com o que faltava para virar o motor único:
prioridade, recursos, backoff, quarentena, efeito conferido e outbox de eventos.

Regras que este módulo garante (e os testes em esquema temporário medem):
  · idempotência pela `chave` (UNIQUE): enfileirar duas vezes não cria dois jobs;
  · reserva concorrente sem duplicar: dois nós nunca recebem o mesmo job;
  · lease (`prazo`) renovado por heartbeat; vencido, o job volta à fila (`recuperar_vencidos`);
  · ficha de posse (fencing): vem de uma sequência GLOBAL a cada reserva; quem tem a ficha velha — ou o lease
    vencido — é recusado ao concluir, falhar ou renovar, e não grava resultado velho por cima do novo;
  · "feito" SÓ com efeito conferido; sem conferência o job VOLTA com backoff gastando a tentativa e, esgotadas,
    é `falhou_efeito` (contrato de estágio, §3.2) — o motivo da conferência vai ao `erro_resumo`;
  · erro transitório volta com backoff exponencial; esgotou `max_tentativas` ou erro permanente ⇒ `quarentena`
    (com `concluido_em`: a saúde vê toda quarentena aberta);
  · espera CONHECIDA (`Adiado`: ritmo da assinatura, porta fechada) volta à fila na reabertura SEM gastar tentativa;
  · eventos do job concluído entram na MESMA transação do "feito" (outbox: nada some entre um e outro).

Todo SQL é sem schema: `conectar` fixa o search_path SÓ no esquema do fluxo (produção `fluxo`; teste, o temporário),
então `jobs` aqui nunca é a `public.jobs` do evidencias.py.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Iterable, Mapping

from compliance_agent.dominio.processo_id import chave_para_pedir
from compliance_agent.evidencias import dsn_vigente
from compliance_agent.fluxo.schema import ESQUEMA_PADRAO, validar_esquema

log = logging.getLogger("jfn.fluxo.fila")

ENV_ESQUEMA = "JFN_FLUXO_ESQUEMA"       # o supervisor repassa ao filho: handler e supervisor no MESMO esquema
BACKOFF_BASE_S = 30.0
BACKOFF_TETO_S = 3600.0
TERMINAIS = ("feito", "falhou_efeito", "quarentena", "cancelado")
ADIADO_PADRAO_S = 900.0                 # Adiado sem reabertura informada: volta em 15 min
ADIADO_MIN_S, ADIADO_MAX_S = 30.0, 7 * 86400.0


class Adiado(RuntimeError):
    """Espera CONHECIDA (ritmo da assinatura, porta fechada, teto): o job não falhou — volta à fila em `reabre_em`
    (datetime aware; None = ADIADO_PADRAO_S) sem gastar tentativa (fila.adiar). Herda de RuntimeError: quem já
    capturava RuntimeError (CLI dos estágios) segue igual. `no`: a máquina que pode fazer o trabalho."""

    def __init__(self, motivo: str = "", reabre_em=None, no: str | None = None):
        super().__init__(motivo)
        self.reabre_em = reabre_em
        self.no = no


def esquema_vigente() -> str:
    return validar_esquema(os.environ.get(ENV_ESQUEMA) or ESQUEMA_PADRAO)


def conectar(dsn: str | None = None, esquema: str | None = None):
    """Conexão psycopg em autocommit com search_path = só o esquema do fluxo. Sob pytest, `dsn_vigente()` não lê o
    arquivo do banco real: o teste tem de passar o DSN explicitamente."""
    import psycopg
    dsn = dsn or dsn_vigente()
    if not dsn:
        raise RuntimeError("sem DSN do PostgreSQL (JFN_EVIDENCIAS_DSN)")
    con = psycopg.connect(dsn, autocommit=True)
    con.execute(f'SET search_path TO "{validar_esquema(esquema or esquema_vigente())}"')
    return con


@dataclass
class Job:
    id: int
    tipo: str
    chave: str
    ficha: int
    payload: dict
    recursos: list[str]
    tentativas: int
    max_tentativas: int
    correlation_id: str | None = None
    volta: dict | None = None


@dataclass
class Resultado:
    """O que o estágio devolve (contrato §3.2): o efeito declarado, se o supervisor o CONFERIU, e os eventos que
    sujam os estágios seguintes."""
    efeito: dict = field(default_factory=dict)
    efeito_conferido: bool = False
    eventos: list[dict] = field(default_factory=list)


def backoff_s(tentativas: int) -> float:
    """Espera antes da próxima tentativa: 30 s, 60 s, 120 s… até 1 h."""
    return min(BACKOFF_TETO_S, BACKOFF_BASE_S * 2 ** max(0, tentativas - 1))


# 25/12/2026: processo passado à frente (árvore com prioridade ≤ 30; o contrato é 50 e o urgente chega a 46) perdia a vez na
# etapa seguinte, que nascia com a do contrato: 416 processos e 10.886 documentos no fim da fila. A cadeia de LEITURA herda.
PASSADO_A_FRENTE = 30
# 26/12/2026 (ordem do coordenador): a prioridade 1 não passa ao despacho de encaminhamento, ao e-mail e à certidão (`burocratica` no
# payload do `texto`, posta na expansão). O OCR e a confirmação do mesmo arquivo não têm o título: olham o job de texto dele.
SO_PARA_PROVA = 1
HERDA_DO_PROCESSO = ("capturar", "expandir:texto", "texto", "ocr", "confirmar_ocr", "fatos", "periciar")


def _burocratica(con, tipo: str, chave: str, payload: Mapping) -> bool:
    if tipo == "texto":
        return bool(payload.get("burocratica"))
    return tipo in ("ocr", "confirmar_ocr") and con.execute(
        "SELECT 1 FROM jobs WHERE chave = %s AND payload ? 'burocratica'", (f"texto:{chave.partition(':')[2]}",)).fetchone() is not None


def enfileirar(con, tipo: str, chave: str, payload: Mapping | None = None, prioridade: int = 100,
               recursos: Iterable[str] | None = None, volta: Mapping | None = None, *, no_preferido: str | None = None,
               correlation_id: str | None = None, max_tentativas: int = 5, atraso_s: float = 0.0,
               reabrir: bool = False) -> int | None:
    """Põe o job na fila. Idempotente pela `chave`: já existindo, não cria outro e devolve None.
    `reabrir=True` (propagação: a fonte sujou de novo) devolve à fila um job JÁ TERMINADO em feito/falhou_efeito,
    zerando as tentativas; job em fila ou reservado fica como está, salvo a prioridade ≤ 30, que passa à frente (quem chama decide o que fazer — ver
    planejador.propagar_eventos) e quarentena só sai por gente. `atraso_s` = debounce."""
    # 1º/01/2027: reabrir renovava tudo menos isto, e o job agrupado vivia com o contrato do dia em que nasceu: `legado:padroes` pedia a
    # vaga pesada da VM-1 desde 26/11 (o yaml já dizia `remoto`) e esperava atrás do backup. Só quando quem chama declara o recurso.
    contrato = ("recursos = EXCLUDED.recursos, volta = EXCLUDED.volta, no_preferido = COALESCE(EXCLUDED.no_preferido, jobs.no_preferido), "
                if recursos else "")
    recursos = list(recursos) if recursos else ["cpu_leve"]
    if tipo == "arvore":            # a porta por onde o número vai ao SEI; as etapas seguintes nascem dela
        bruto = str((payload or {}).get("processo") or chave.partition(":")[2])
        numero = chave_para_pedir(bruto)
        if numero is None:
            log.warning("pedido recusado: %r não é número de processo do SEI-RJ (origem %s)", bruto, correlation_id)
            return None
        # «080002/011492/3/2024» e «080002/011492-3/2024» eram dois pedidos do mesmo processo, fora da chave que a etapa seguinte procura
        payload, chave = {**(payload or {}), "processo": numero}, f"arvore:{numero}" if chave == f"arvore:{bruto}" else chave
    conflito = ("DO UPDATE SET " + contrato + "estado = 'fila', tentativas = 0, payload = EXCLUDED.payload, "
                "disponivel_em = EXCLUDED.disponivel_em, erro_tipo = NULL, erro_resumo = NULL, efeito = NULL, "
                "dono = NULL, prazo = NULL, concluido_em = NULL, correlation_id = EXCLUDED.correlation_id, "
                "prioridade = LEAST(jobs.prioridade, EXCLUDED.prioridade) "
                "WHERE jobs.estado IN ('feito', 'falhou_efeito')") if reabrir else "DO NOTHING"
    proc = (payload or {}).get("processo") if tipo in HERDA_DO_PROCESSO and prioridade > PASSADO_A_FRENTE else None
    if proc and (m := con.execute("SELECT prioridade FROM jobs WHERE chave = %s AND prioridade <= %s",
                                  (f"arvore:{proc}", PASSADO_A_FRENTE)).fetchone()):
        if m[0] <= SO_PARA_PROVA and _burocratica(con, tipo, chave, payload):
            m = None
    if proc and m:
        # a captura nasce um degrau à frente: no empate a árvore, mais antiga, tomava as vagas de navegador (45 paradas)
        # a confirmação também: sem o it-campo ela divide com o OCR a única vaga pesada da VM-2, e no empate o OCR, mais
        # antigo, levava todas (25/12/2026: de 10 a 37 por hora para 1 ou 2, com 23 mil na fila)
        prioridade = max(1, m[0] - 1) if tipo in ("capturar", "confirmar_ocr") else m[0]
    r = con.execute(
        "INSERT INTO jobs(tipo, chave, payload, prioridade, recursos, volta, no_preferido, correlation_id, "
        "max_tentativas, disponivel_em) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, "
        f"now() + make_interval(secs => %s)) ON CONFLICT (chave) {conflito} RETURNING id",
        (tipo, chave, json.dumps(dict(payload or {})), prioridade, recursos,
         json.dumps(dict(volta)) if volta is not None else None, no_preferido, correlation_id, max_tentativas,
         float(atraso_s))).fetchone()
    if r is None and prioridade <= PASSADO_A_FRENTE:
        # 27/12/2026: pedir à frente um processo que JÁ esperava não fazia nada, e calado: 21 capturas pedidas com 1 ficaram em
        # 44–50, atrás de 26 mil. SKIP LOCKED: quem está sendo reservado agora não precisa subir, e esperar por ele daria impasse
        con.execute("UPDATE jobs SET prioridade = %s WHERE id IN (SELECT id FROM jobs WHERE chave = %s AND estado = 'fila' "
                    "AND prioridade > %s FOR UPDATE SKIP LOCKED)", (prioridade, chave, prioridade))
    return r[0] if r else None


def estado_de(con, chave: str) -> str | None:
    r = con.execute("SELECT estado FROM jobs WHERE chave = %s", (chave,)).fetchone()
    return r[0] if r else None


LOTE_MAX = 12                       # iguais levados numa ida à trava global (reservar_lote)


def reservar(con, no: str, recursos_livres: Mapping[str, int] | Iterable[str], prazo_s: float = 300.0,
             tipos: Iterable[str] | None = None, *, tetos: Mapping[str, int] | None = None,
             ritmo_bloqueado: Iterable[str] | None = None, liberacao: bool = False,
             restritos: Mapping[str, Iterable[str]] | None = None) -> Job | None:
    """Um job só: `reservar_lote` com maximo=1."""
    r = reservar_lote(con, no, recursos_livres, prazo_s, tipos, tetos=tetos, ritmo_bloqueado=ritmo_bloqueado,
                      liberacao=liberacao, restritos=restritos, maximo=1)
    return r[0] if r else None


def reservar_lote(con, no: str, recursos_livres: Mapping[str, int] | Iterable[str], prazo_s: float = 300.0,
                  tipos: Iterable[str] | None = None, *, tetos: Mapping[str, int] | None = None,
                  ritmo_bloqueado: Iterable[str] | None = None, liberacao: bool = False,
                  restritos: Mapping[str, Iterable[str]] | None = None, maximo: int = LOTE_MAX,
                  fora: Iterable[str] = ()) -> list[Job]:
    """Reserva, numa operação atômica, o job em fila de maior prioridade cujos recursos estão TODOS livres neste nó
    e que passa nas restrições da reserva (O2.2 — o que a sombra de 24/11 mediu que faltava):
      · NÓ (`payload.nos`): restrição dura — só um nó da lista reserva; os de `volta.nos` só quando NENHUM nó da
        lista tem heartbeat nos últimos 5 min (§3.5), pedindo `volta.recursos` quando declarados (GPU → CPU: o E5
        roda devagar na VM-2, nunca parado) — o `Job.recursos` devolvido é o que o nó gasta. Sem `payload.nos`,
        qualquer nó;
      · TETO por fonte/provedor (`payload.concorrencia` × `tetos`): a etiqueta já com N jobs RESERVADOS no mundo
        todo não reserva mais; `por_fonte:<rotina>` lê o teto de `por_fonte`;
      · RITMO da assinatura: job com `payload.ritmo` na lista `ritmo_bloqueado` fica na fila;
      · MONTANTE (`payload.montante`): espera o derivado a montante que está RODANDO ou PRONTO (elegível há menos de
        ESPERA_MONTANTE_MAX_S) — o que ainda junta eventos, ou está barrado há muito, não segura ninguém. «Um juízo
        por processo» (fluxo.yaml): segura o montante do MESMO `payload.processo` e o montante global (sem processo).
        4/12/2026: a espera era por TIPO no mundo todo — com 2.607 `fatos` de outros processos sempre rodando ou
        prontos, o E11 ficou 24 h sem uma perícia (771 de 817 não tinham fatos pendente do próprio processo). E o
        montante do MESMO processo segura enquanto estiver na fila, em qualquer idade: a janela ESPERA_MONTANTE_MAX_S
        («barrado há muito») vale só para o global — com ela, 10 de 17 perícias saíram INCERTO sem texto, antes dos
        fatos do próprio processo, que esperavam vaga havia horas.
      · LIBERAÇÃO (`liberacao=True`, o supervisor sempre): job com `payload.estagio` só sai se o estágio estiver em
        `liberacao`, ou se o próprio TIPO estiver (28/12: `fatos` sem as outras rotinas de IA do E8) (O9.0: o planejador libera estágio por estágio; antes disso o job espera na fila, nada se perde);
      · RESTRITOS (`restritos` = recurso → tipos permitidos): o slot TRANSITÓRIO declarado no yaml (D1: navegador
        na VM-1) só serve aos tipos da lista — rotina nova não usa o slot.
    A reserva é serializada por advisory lock de transação (senão dois nós contariam o mesmo teto ao mesmo tempo).
    Empate de prioridade: o job que prefere este nó vem antes; depois o mais antigo.
    FORA: tipos que este nó não pega agora (o texto avulso, enquanto a corrente lê os mesmos textos nele).
    LOTE (21/12/2026): se o escolhido é simples (_simples), leva junto até `maximo` iguais, no limite das vagas livres.
    Custo (O2.3, 10 mil jobs em fila): os conjuntos que não dependem do candidato — etiquetas de teto cheias, tipos
    a montante que seguram, nós vivos, estágios liberados — são calculados UMA vez por reserva (CTE) e o candidato
    só testa `?|` no payload; a versão com subconsulta por linha media p95 96 ms."""
    if isinstance(recursos_livres, Mapping):
        livres = sorted(k for k, n in recursos_livres.items() if n > 0)
    else:
        livres = sorted(set(recursos_livres))
    if not livres:
        return []
    params = {"no": no, "prazo": float(prazo_s), "livres": livres, "tetos": json.dumps(dict(tetos or {})),
              "ritmo": sorted(set(ritmo_bloqueado or ())), "sem_hb": NO_SEM_HEARTBEAT_S,
              "espera": ESPERA_MONTANTE_MAX_S, "tipos": list(tipos) if tipos is not None else None, "fora": sorted(set(fora)),
              "liberacao": bool(liberacao), "janela_volta": JANELA_VOLTA}
    restritos = {r: sorted(set(t)) for r, t in (restritos or {}).items()}
    if len(restritos) > 1:
        raise ValueError("um recurso transitório por nó (o yaml só declara um)")
    params.update(rec_restrito=list(restritos), tipos_permitidos=next(iter(restritos.values()), []))
    with con.transaction():
        # 15/12/2026 (medido no PG da VM-2, fila 138 mil): o custo estimado passa do jit_above_cost e o PG COMPILAVA a
        # consulta a cada reserva — 490 de 696 ms eram JIT (a consulta mesmo, 26 ms), com a trava global presa: as 4
        # máquinas reservavam ~1 job a cada 10 s no total. Sem JIT: 0,47–0,56 s → 0,021–0,027 s. Só nesta transação.
        con.execute("SET LOCAL jit = off")
        con.execute("SELECT pg_advisory_xact_lock(%s)", (CHAVE_RESERVA,))
        r = con.execute(_SQL_RESERVAR, params).fetchone()
        jobs = [Job(*r)] if r else []
        if jobs and maximo > 1 and isinstance(recursos_livres, Mapping) and _simples(jobs[0]):
            n = min([maximo, *(int(recursos_livres.get(x, 0)) for x in jobs[0].recursos)]) - 1
            if n > 0:
                a = jobs[0]
                pref, prio = con.execute("SELECT coalesce(no_preferido, ''), prioridade FROM jobs WHERE id = %s",
                                         (a.id,)).fetchone()
                jobs += [Job(*x) for x in con.execute(_SQL_IRMAOS, {
                    "no": no, "prazo": float(prazo_s), "n": n, "pref": pref, "prioridade": prio, "tipo": a.tipo,
                    "recursos": list(a.recursos), "nos": json.dumps((a.payload or {}).get("nos")),
                    "estagio": (a.payload or {}).get("estagio")}).fetchall()]
    return jobs


NO_SEM_HEARTBEAT_S = 300            # = planejador.NO_SEM_HEARTBEAT_S (§3.5)
ESPERA_MONTANTE_MAX_S = 1800        # montante elegível há mais que isto está barrado por fora: não segura o dependente
CHAVE_RESERVA = 4243                # advisory lock da reserva (≠ 42 da liderança)
# 15/12/2026 (medido no PG da VM-2): a ordem do candidato tem a preferência de nó no 2º lugar —
# (no_preferido IS DISTINCT FROM no) —, que nenhum índice serve. Para a VM-2 com só `cpu_leve` livre o PG lia os 100.729
# textos elegíveis (todos preferem o it-campo), avaliava os filtros em cada um e só então ordenava: 26 s por reserva,
# SOB a trava global que serializa as 4 máquinas. Viraram duas buscas que paravam no 1º elegível — o melhor PREFERIDO
# (índice jobs_fila_pref_ix, fluxo_006) e o melhor de TODOS (jobs_fila_ix) — e vence o menor pela MESMA ordem de
# antes. Mesma escolha: se o vencedor antigo é preferido, ele é o melhor preferido; se não é, tem prioridade menor que
# qualquer preferido (senão um preferido o venceria) e é o melhor de todos. Testes: tests/test_fluxo_fila_pg.py.
_SQL_FILTROS = """    AND NOT (j.payload ? 'ritmo' AND j.payload->>'ritmo' = ANY(%(ritmo)s::text[]))
    AND NOT (coalesce(j.payload->'concorrencia', '[]'::jsonb) ?| cheias.tags)
    AND NOT (ARRAY(SELECT m || '|' || x FROM jsonb_array_elements_text(coalesce(j.payload->'montante', '[]'::jsonb)) m,
                   unnest(ARRAY['', coalesce(j.payload->>'processo', '')]) x) && seguram.chaves)
    AND NOT (j.payload ? 'processo' AND jsonb_typeof(j.payload->'montante') = 'array' AND EXISTS (
          SELECT 1 FROM jobs u WHERE u.estado = 'fila' AND u.payload->>'processo' = j.payload->>'processo'
             AND u.tipo IN (SELECT jsonb_array_elements_text(j.payload->'montante'))))
    AND (NOT %(liberacao)s OR NOT (j.payload ? 'estagio') OR j.payload->>'estagio' = ANY(liberados.estagios) OR j.tipo = ANY(liberados.estagios))
    AND (NOT (j.recursos && %(rec_restrito)s::text[]) OR j.tipo = ANY(%(tipos_permitidos)s::text[]))
"""
# 29/12/2026 (medido: fila de 1,5 milhão): `seguram` lia os ~9.300 jobs em fila há menos de 30 min a cada reserva, 50 dos 58 ms
# dela, sob a trava global. Da fila só valem os SEM processo (os globais): o montante do mesmo processo o EXISTS de
# _SQL_FILTROS já barra, em qualquer idade. O OFFSET 0 leva a busca pelo índice de processo (~500 linhas), não pelo de data.
_SQL_CONJUNTOS = """ocupadas AS (
  SELECT t.tag, count(*) AS n FROM jobs r, jsonb_array_elements_text(r.payload->'concorrencia') t(tag)
  WHERE r.estado = 'reservado' AND jsonb_typeof(r.payload->'concorrencia') = 'array' GROUP BY t.tag),
cheias AS (
  SELECT coalesce(array_agg(tag), '{}') AS tags FROM ocupadas
  WHERE n >= coalesce((%(tetos)s::jsonb ->> split_part(tag, ':', 1))::int, 2147483647)),
seguram AS (
  SELECT coalesce(array_agg(DISTINCT s.chave), '{}') AS chaves FROM (
    SELECT u.tipo || '|' || coalesce(u.payload->>'processo', '') AS chave FROM jobs u WHERE u.estado = 'reservado'
    UNION ALL
    SELECT u.tipo || '|' FROM (SELECT tipo, disponivel_em FROM jobs WHERE estado = 'fila'
        AND (payload->>'processo' IS NULL OR payload->>'processo' = '') OFFSET 0) u
    WHERE u.disponivel_em <= now() AND u.disponivel_em > now() - make_interval(secs => %(espera)s)) s),
vivos AS (
  SELECT coalesce(array_agg(x.no), '{}') AS nos FROM nos x
  WHERE x.heartbeat_em > now() - make_interval(secs => %(sem_hb)s)),
liberados AS (SELECT coalesce(array_agg(l.estagio), '{}') AS estagios FROM liberacao l),
"""
# 21/12/2026 (medido no PG da VM-2, fila de 497 mil): com só `cpu_leve` livre a consulta acima leva 3,6 s, porque percorre
# por prioridade dezenas de milhares de jobs que não cabem (navegador, GPU, cpu_pesado) até achar o 1º que cabe — sob a
# trava global. As 4 máquinas passavam o tempo esperando a trava, com 18 de 22 vagas cpu_leve livres no it-campo. Aqui a
# busca é por GRUPO (nó preferido, recursos, tipo, nós): os grupos distintos saem de saltos no índice jobs_fila_grupo_ix
# (fluxo_009) e só os que CABEM nas vagas são abertos. A ordem final é a MESMA.
# 25/12/2026: vale também para a VOLTA (§3.5). Com um nó fora ainda se usava a consulta antiga; medida com o it-campo
# excluído e 1,1 milhão de jobs, ela levou 34 s sob a trava global quando nada cabia na vaga (VM-3, `cpu_pesado`). A volta
# não está no índice: sem a janela, o nó fora da volta abria o grupo inteiro (86 s na VM-3, `cpu_leve`).
# 23/12/2026: 450 textos pedidos com prioridade 20 deixaram 20 rotinas da VM-1 (25) paradas por 75 min, entre elas a ponte que
# leva o código aos nós e a ronda que acusaria o atraso. Rotina de manutenção que espera demais passa à frente de volume.
ROTINA_ESPERA_S = 600
# 28/12/2026: a leitura e a conferência do OCR nunca zeram a fila (800 mil), e os elos que viram achado, sem IA e de segundos, não
# rodavam desde 09/12 (10 detectores, 520 casos). Depois de 1 h eles passam à frente do volume, e atrás da rotina que esperou.
ELOS_CURTOS = ("elegibilidade", "detectar", "caso")
ELO_ESPERA_S = 3600
_ROTINA_ESPEROU = (f"(CASE WHEN c.tipo LIKE 'legado:%%' AND c.prioridade <= 30 AND c.disponivel_em < now() - interval '{ROTINA_ESPERA_S} s' "
                   f"THEN 2 WHEN c.tipo IN {ELOS_CURTOS} AND c.disponivel_em < now() - interval '{ELO_ESPERA_S} s' THEN 1 ELSE 0 END)")
JANELA_VOLTA = 200                  # a volta é do contrato (tipo + nós): os primeiros do grupo já dizem se este nó está nela
_SQL_DO_GRUPO = """    WHERE j.estado = 'fila' AND coalesce(j.no_preferido, '') = g.pref AND j.recursos = g.recursos AND j.tipo = g.tipo
    AND coalesce(j.payload->'nos', 'null'::jsonb) = g.nos AND j.disponivel_em <= now()
"""
_SQL_RESERVAR = """
WITH RECURSIVE """ + _SQL_CONJUNTOS + """grupos(pref, recursos, tipo, nos) AS (
  (SELECT coalesce(j.no_preferido, ''), j.recursos, j.tipo, coalesce(j.payload->'nos', 'null'::jsonb) FROM jobs j WHERE j.estado = 'fila'
   ORDER BY coalesce(j.no_preferido, ''), j.recursos, j.tipo, coalesce(j.payload->'nos', 'null'::jsonb) LIMIT 1)
  UNION ALL
  SELECT p.* FROM grupos g, LATERAL (
    SELECT coalesce(j.no_preferido, ''), j.recursos, j.tipo, coalesce(j.payload->'nos', 'null'::jsonb) FROM jobs j
    WHERE j.estado = 'fila' AND (coalesce(j.no_preferido, ''), j.recursos, j.tipo, coalesce(j.payload->'nos', 'null'::jsonb))
          > (g.pref, g.recursos, g.tipo, g.nos)
    ORDER BY coalesce(j.no_preferido, ''), j.recursos, j.tipo, coalesce(j.payload->'nos', 'null'::jsonb) LIMIT 1) p),
cabem AS MATERIALIZED (
  SELECT g.* FROM grupos g WHERE g.recursos <@ %(livres)s::text[] AND (g.nos = 'null'::jsonb OR g.nos ? %(no)s)
    AND (%(tipos)s::text[] IS NULL OR g.tipo = ANY(%(tipos)s::text[])) AND g.tipo <> ALL(%(fora)s::text[])),
na_volta AS MATERIALIZED (
  SELECT g.* FROM grupos g, vivos WHERE g.nos <> 'null'::jsonb AND NOT g.nos ?| vivos.nos
    AND (%(tipos)s::text[] IS NULL OR g.tipo = ANY(%(tipos)s::text[])) AND g.tipo <> ALL(%(fora)s::text[])),
cand AS (
  (SELECT c.* FROM cabem g, cheias, seguram, liberados, LATERAL (
    SELECT j.id, j.prioridade, j.no_preferido, j.disponivel_em, j.tipo FROM jobs j
""" + _SQL_DO_GRUPO + _SQL_FILTROS + """    ORDER BY j.prioridade, j.disponivel_em, j.id LIMIT 1) c)
  UNION ALL
  (SELECT c.* FROM na_volta g, cheias, seguram, liberados, LATERAL (
    SELECT j.id, j.prioridade, j.no_preferido, j.disponivel_em, j.tipo FROM (SELECT j.* FROM jobs j
""" + _SQL_DO_GRUPO + """    ORDER BY j.prioridade, j.disponivel_em, j.id LIMIT %(janela_volta)s) j
    WHERE coalesce(j.volta->'nos' ? %(no)s, false)
    AND (CASE WHEN jsonb_typeof(j.volta->'recursos') = 'array'
              THEN ARRAY(SELECT jsonb_array_elements_text(j.volta->'recursos')) ELSE j.recursos END) <@ %(livres)s::text[]
""" + _SQL_FILTROS + """    ORDER BY j.prioridade, j.disponivel_em, j.id LIMIT 1) c))
UPDATE jobs SET estado = 'reservado', dono = %(no)s, ficha = nextval('fichas'), tentativas = tentativas + 1,
       prazo = now() + make_interval(secs => %(prazo)s), heartbeat_em = now(), iniciado_em = now()
WHERE estado = 'fila' AND id = (
  SELECT c.id FROM cand c ORDER BY """ + _ROTINA_ESPEROU + """ DESC, c.prioridade,
         (c.no_preferido IS DISTINCT FROM %(no)s), c.disponivel_em, c.id LIMIT 1)
RETURNING id, tipo, chave, ficha, payload,
  CASE WHEN payload ? 'nos' AND NOT (payload->'nos' ? %(no)s) AND jsonb_typeof(volta->'recursos') = 'array'
       THEN ARRAY(SELECT jsonb_array_elements_text(volta->'recursos')) ELSE recursos END,
  tentativas, max_tentativas, correlation_id, volta"""

# Os IGUAIS ao job recém-reservado (mesmo grupo e MESMA prioridade), na mesma ida à trava. Só jobs sem restrição que
# mude a cada reserva: sem teto por fonte (`concorrencia`), sem ritmo da assinatura e sem montante — esses seguem um a um.
_SQL_IRMAOS = """
UPDATE jobs SET estado = 'reservado', dono = %(no)s, ficha = nextval('fichas'), tentativas = tentativas + 1,
       prazo = now() + make_interval(secs => %(prazo)s), heartbeat_em = now(), iniciado_em = now()
WHERE id IN (
  SELECT j.id FROM jobs j
  WHERE j.estado = 'fila' AND coalesce(j.no_preferido, '') = %(pref)s AND j.recursos = %(recursos)s::text[]
     AND j.tipo = %(tipo)s AND coalesce(j.payload->'nos', 'null'::jsonb) = %(nos)s::jsonb AND j.prioridade = %(prioridade)s
     AND j.disponivel_em <= now()
     AND j.payload->>'estagio' IS NOT DISTINCT FROM %(estagio)s::text AND NOT (j.payload ? 'ritmo')
     AND coalesce(j.payload->'concorrencia', '[]'::jsonb) = '[]'::jsonb
     AND coalesce(j.payload->'montante', '[]'::jsonb) = '[]'::jsonb
  ORDER BY j.disponivel_em, j.id LIMIT %(n)s FOR UPDATE OF j SKIP LOCKED)
RETURNING id, tipo, chave, ficha, payload, recursos, tentativas, max_tentativas, correlation_id, volta"""


def _simples(job: Job) -> bool:
    p = job.payload or {}
    return not (p.get("ritmo") or p.get("concorrencia") or p.get("montante"))


def heartbeat(con, ficha: int, prazo_s: float = 300.0) -> bool:
    """Renova o lease. False = a reserva não é mais desta ficha (venceu e foi recuperada, ou outro nó a tem): o
    supervisor tem de matar o filho — o trabalho dele não vale mais."""
    cur = con.execute("UPDATE jobs SET heartbeat_em = now(), prazo = now() + make_interval(secs => %s) "
                      "WHERE ficha = %s AND estado = 'reservado' AND prazo >= now()", (float(prazo_s), ficha))
    return cur.rowcount == 1


def heartbeats(con, fichas: Iterable[int], prazo_s: float = 300.0) -> set[int]:
    """`heartbeat` de várias fichas numa ida só; devolve as que seguem desta posse (as outras foram perdidas).
    21/12/2026: uma gravação por filho a cada volta custava ~1 s por volta ao it-campo (40 filhos × 20 ms de rede)."""
    fichas = sorted(set(fichas))
    if not fichas:
        return set()
    return {r[0] for r in con.execute(
        "UPDATE jobs SET heartbeat_em = now(), prazo = now() + make_interval(secs => %s) "
        "WHERE ficha = ANY(%s) AND estado = 'reservado' AND prazo >= now() RETURNING ficha",
        (float(prazo_s), fichas)).fetchall()}


def retomar(con, no: str, fichas: Iterable[int], prazo_s: float = 300.0) -> set[int]:
    """Devolve a posse a quem a perdeu SÓ pelo prazo: a ficha é a mesma (ninguém reservou depois) e nada mais mexeu no job.
    26/12/2026, it-campo: a máquina congelou 3 min sem memória, as posses de 120 s venceram e, ao voltar, o supervisor matou
    ~35 filhos vivos cujos jobs ainda estavam parados na fila."""
    fichas = sorted(set(fichas))
    if not fichas:
        return set()
    return {r[0] for r in con.execute(
        "UPDATE jobs SET estado = 'reservado', dono = %s, heartbeat_em = now(), prazo = now() + make_interval(secs => %s), "
        "concluido_em = NULL, erro_tipo = NULL, erro_resumo = NULL WHERE ficha = ANY(%s) AND ("
        "(estado = 'reservado' AND dono = %s AND prazo < now()) OR (estado IN ('fila', 'quarentena') AND "
        "erro_tipo = 'lease_vencido' AND erro_resumo = 'lease vencido com ' || %s)) RETURNING ficha",
        (no, float(prazo_s), fichas, no, no)).fetchall()}


_POSSE = "ficha = %s AND estado = 'reservado' AND prazo >= now()"


def concluir(con, ficha: int, resultado: Resultado, motivo: str | None = None) -> str | None:
    """Fecha a reserva vigente: 'feito' SÓ se o efeito foi conferido. Sem conferência o job VOLTA à fila com backoff
    (a tentativa já foi gasta na reserva) e, esgotadas as tentativas, fica em 'falhou_efeito' — o estágio que conta
    com "o job volta" (E3 com omitido, E5 com página pendente) volta de fato. `motivo` (a conferência que reprovou)
    vai ao `erro_resumo`. Os eventos só são gravados no 'feito', na mesma transação. Devolve 'feito' / 'fila' /
    'falhou_efeito'; None = ficha velha/lease vencido: recusado, nada é gravado.
    29/12/2026: ROTINA (`legado:`) que terminou sem o resultado repete UMA vez, não 5: ela roda inteira de novo (consulta a
    fonte, abre sessão, envia), e a segunda falha já avisa no pulso."""
    ok = bool(resultado.efeito_conferido)
    resta = "tentativas < CASE WHEN tipo LIKE 'legado:%%' THEN least(2, max_tentativas) ELSE max_tentativas END"
    volta = f"NOT %(ok)s AND {resta}"
    with con.transaction():
        r = con.execute(
            f"UPDATE jobs SET estado = CASE WHEN %(ok)s THEN 'feito' WHEN {resta} THEN 'fila' "
            "ELSE 'falhou_efeito' END, efeito = %(efeito)s, prazo = NULL, "
            f"concluido_em = CASE WHEN {volta} THEN NULL ELSE now() END, "
            f"disponivel_em = CASE WHEN {volta} THEN now() + make_interval(secs => least(%(teto)s, %(base)s * "
            "power(2, greatest(0, tentativas - 1)))) ELSE disponivel_em END, "
            f"dono = CASE WHEN {volta} THEN NULL ELSE dono END, "
            "erro_tipo = CASE WHEN %(ok)s THEN NULL ELSE 'efeito' END, "
            "erro_resumo = CASE WHEN %(ok)s THEN NULL ELSE left(%(motivo)s, 2000) END "
            "WHERE ficha = %(ficha)s AND estado = 'reservado' AND prazo >= now() RETURNING estado, chave, correlation_id",
            {"ok": ok, "efeito": json.dumps(resultado.efeito or {}, default=str), "teto": BACKOFF_TETO_S,
             "base": BACKOFF_BASE_S, "motivo": str(motivo or "efeito declarado não conferido"),
             "ficha": ficha}).fetchone()
        if r is None:
            return None
        if r[0] == "feito":
            for ev in resultado.eventos:
                emitir(con, ev["fonte"], ev["tipo"], ev.get("chave", r[1]),
                       {**(ev.get("detalhe") or {}), "correlation_id": r[2]})
    return r[0]


def concluir_muitos(con, efeitos: list[tuple[int, dict]]) -> set[int]:
    """`concluir` de um lote já CONFERIDO e sem eventos, numa ida ao banco. Devolve as fichas aceitas; ficha velha ou lease vencido
    fica de fora, como lá."""
    if not efeitos:
        return set()
    return {r[0] for r in con.execute(
        "UPDATE jobs j SET estado = 'feito', efeito = v.efeito::jsonb, prazo = NULL, concluido_em = now(), erro_tipo = NULL, "
        "erro_resumo = NULL FROM unnest(%s::bigint[], %s::text[]) AS v(ficha, efeito) "
        "WHERE j.ficha = v.ficha AND j.estado = 'reservado' AND j.prazo >= now() RETURNING j.ficha",
        ([f for f, _ in efeitos], [json.dumps(e, default=str) for _, e in efeitos]))}


def falhar(con, ficha: int, erro: str, transitorio: bool = True, erro_tipo: str = "erro") -> str | None:
    """Devolve à fila com backoff exponencial (transitório e com tentativas sobrando) ou manda à quarentena
    (dead-letter). None = recusado (ficha velha)."""
    r = con.execute(
        "UPDATE jobs SET estado = CASE WHEN %s::boolean AND tentativas < max_tentativas THEN 'fila' "
        "ELSE 'quarentena' END, "
        "concluido_em = CASE WHEN %s::boolean AND tentativas < max_tentativas THEN NULL ELSE now() END, "
        f"disponivel_em = now() + {_BACKOFF_SQL}, prazo = NULL, dono = NULL, erro_tipo = %s, "
        f"erro_resumo = left(%s, 2000) WHERE {_POSSE} RETURNING estado",
        (bool(transitorio), bool(transitorio), BACKOFF_TETO_S, BACKOFF_BASE_S, erro_tipo, str(erro),
         ficha)).fetchone()
    return r[0] if r else None


def devolver_parada(con, ficha: int, motivo: str) -> str | None:
    """Interrupção da infraestrutura (supervisor parado por deploy/reinício): devolve à fila JÁ e DEVOLVE a tentativa
    gasta na reserva (26/11/2026: 5 reinícios de deploy mandaram 2 jobs do E6 à quarentena). None = ficha velha."""
    r = con.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = greatest(tentativas - 1, 0), prazo = NULL, dono = NULL, "
        "concluido_em = NULL, erro_tipo = 'parada', erro_resumo = left(%s, 2000), disponivel_em = now() "
        f"WHERE {_POSSE} RETURNING estado", (str(motivo), ficha)).fetchone()
    return r[0] if r else None


def devolver_do_no(con, no: str, motivo: str) -> int:
    """O supervisor deste nó parou e matou TODOS os filhos: o que as correntes tinham reservado volta já, sem gastar tentativa.
    29/12/2026: só o job da corrente voltava; os documentos dela esperavam o lease vencer e perdiam uma a cada publicação."""
    return con.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = greatest(tentativas - 1, 0), prazo = NULL, dono = NULL, "
        "erro_tipo = 'parada', erro_resumo = left(%s, 2000), disponivel_em = now() WHERE estado = 'reservado' AND dono = %s",
        (motivo, no)).rowcount


def adiar(con, ficha: int, motivo: str, reabre_em=None, no: str | None = None) -> str | None:
    """Espera conhecida (`Adiado`): devolve à fila com `disponivel_em` = reabertura (entre 30 s e 7 dias; sem ela,
    15 min) e DEVOLVE a tentativa gasta na reserva — esperar o ritmo da assinatura não leva à quarentena.
    `no`: passa a ser o nó preferido, também quando o contrato é reaplicado (payload.no_certo).
    None = recusado (ficha velha)."""
    if no:
        con.execute("UPDATE jobs SET no_preferido = %s, payload = coalesce(payload, '{}'::jsonb) || "
                    f"jsonb_build_object('no_certo', %s::text) WHERE {_POSSE}", (no, no, ficha))
    r = con.execute(
        "UPDATE jobs SET estado = 'fila', tentativas = greatest(tentativas - 1, 0), prazo = NULL, dono = NULL, "
        "concluido_em = NULL, erro_tipo = 'adiado', erro_resumo = left(%s, 2000), "
        "disponivel_em = greatest(now() + make_interval(secs => %s), least(now() + make_interval(secs => %s), "
        "coalesce(%s::timestamptz, now() + make_interval(secs => %s)))) "
        f"WHERE {_POSSE} RETURNING estado",
        (str(motivo), ADIADO_MIN_S, ADIADO_MAX_S, reabre_em, ADIADO_PADRAO_S, ficha)).fetchone()
    return r[0] if r else None


def subir_teto_memoria(con, ficha: int, teto: str) -> None:
    """O job morreu no próprio teto de memória: a volta roda com este (lido por `supervisor.limites_do_job`)."""
    con.execute("UPDATE jobs SET payload = coalesce(payload, '{}'::jsonb) || jsonb_build_object('teto_memoria', %s::text) "
                f"WHERE {_POSSE}", (teto, ficha))


MORTES_ESPERA_LONGA = 5


def adiar_morte(con, ficha: int, motivo: str) -> str | None:
    """A MÁQUINA ficou sem memória e o governador matou o job: devolve a tentativa (`adiar`) e conta a morte à parte, em
    payload.mortes_memoria. Espera 30 e depois 60 min; da 5ª em diante, 6 h. 24/12/2026: 33 leituras de arquivos comuns
    gastaram as tentativas em ~10 min de máquina cheia e foram à quarentena."""
    from datetime import datetime, timedelta, timezone
    r = con.execute("UPDATE jobs SET payload = jsonb_set(payload, '{mortes_memoria}', to_jsonb(coalesce("
                    f"(payload->>'mortes_memoria')::int, 0) + 1)) WHERE {_POSSE} RETURNING (payload->>'mortes_memoria')::int",
                    (ficha,)).fetchone()
    if r is None:
        return None
    espera = 360 if r[0] >= MORTES_ESPERA_LONGA else min(60, 30 * r[0])
    return adiar(con, ficha, f"{motivo} ({r[0]}ª vez; volta em {espera} min)",
                 datetime.now(timezone.utc) + timedelta(minutes=espera))


# o mesmo backoff_s() em SQL, sobre as tentativas já gastas (parâmetros: teto, base)
_BACKOFF_SQL = "make_interval(secs => least(%s, %s * power(2, greatest(0, tentativas - 1))))"


def recuperar_vencidos(con) -> int:
    """Reserva com lease vencido (o nó morreu ou travou) volta à fila com backoff — ou à quarentena, se já gastou
    as tentativas. A ficha antiga perde a posse (o estado deixa de ser 'reservado'). Devolve quantos."""
    cur = con.execute(
        "UPDATE jobs SET estado = CASE WHEN tentativas >= max_tentativas THEN 'quarentena' ELSE 'fila' END, "
        "concluido_em = CASE WHEN tentativas >= max_tentativas THEN now() END, "
        "erro_tipo = 'lease_vencido', erro_resumo = 'lease vencido com ' || coalesce(dono, '?'), dono = NULL, "
        f"prazo = NULL, disponivel_em = now() + {_BACKOFF_SQL} WHERE estado = 'reservado' AND prazo < now()",
        (BACKOFF_TETO_S, BACKOFF_BASE_S))
    return cur.rowcount


def emitir(con, fonte: str, tipo: str, chave: str | None = None, detalhe: Mapping | None = None) -> int:
    """Grava um evento no outbox (`eventos`). O planejador o transforma em jobs dos dependentes."""
    return con.execute("INSERT INTO eventos(fonte, tipo, chave, detalhe) VALUES (%s, %s, %s, %s) RETURNING id",
                       (fonte, tipo, chave, json.dumps(dict(detalhe or {})))).fetchone()[0]
