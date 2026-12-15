-- fluxo_007.sql — pausas de estágio pelo disco de um nó (15/12/2026).
--
-- A VM-2 chegou a 90% (3,8 GB/h de PDF do SEI no cache: a captura dela e o espelho das capturas do it-campo). O
-- governador de cada nó só olha o PRÓPRIO disco, então nada parava o it-campo de encher a VM-2. A trava
-- (fluxo/trava_disco.py, no ciclo do líder) tira o estágio da `liberacao` e guarda aqui a linha original; só ela
-- devolve o que ela mesma pausou — o estágio tirado por outro motivo (disjuntor, dono) não volta por aqui.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS pausas_disco (
    estagio  text PRIMARY KEY,
    no       text NOT NULL,                 -- o nó cujo disco motivou a pausa
    desde    timestamptz NOT NULL DEFAULT now(),
    livre_pct real,                         -- disco livre medido quando pausou
    linha    jsonb NOT NULL                 -- a linha de `liberacao` que existia (devolvida igual)
);

INSERT INTO migracoes(versao) VALUES ('fluxo_007') ON CONFLICT DO NOTHING;
COMMIT;
