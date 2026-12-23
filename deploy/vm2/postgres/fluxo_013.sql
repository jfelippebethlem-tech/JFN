-- fluxo_013.sql — índices das varreduras repetidas da fila (23/12/2026).
--
-- Medido na VM-2 (2 núcleos, carga 37): três nós liam a tabela `jobs` inteira (1,7 mi de linhas, 2,1 GB) a cada ciclo de
-- saúde (20 s), no socorro às rotinas (45 s) e no sensor da fila (14 s); a contagem de `metricas` por coleta, 11 s. Com o
-- banco assim, o laço do it-campo parou 108 s e 31 trabalhos vivos perderam o prazo. Em produção: CONCURRENTLY em 23/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_pendente_tipo_disp_ix ON jobs (tipo, disponivel_em) INCLUDE (estado, criado_em)
    WHERE estado IN ('fila', 'reservado');
CREATE INDEX IF NOT EXISTS jobs_fila_legado_ix ON jobs (prioridade, disponivel_em) WHERE estado = 'fila' AND tipo LIKE 'legado:%';
CREATE INDEX IF NOT EXISTS metricas_coleta_ix ON metricas ((rotulos->>'coleta')) WHERE (rotulos->>'coleta') IS NOT NULL;

INSERT INTO migracoes(versao) VALUES ('fluxo_013') ON CONFLICT DO NOTHING;
COMMIT;
