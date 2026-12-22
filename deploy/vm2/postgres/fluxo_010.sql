-- fluxo_010.sql — índice por estado (21/12/2026).
--
-- A saúde do planejador (contagem por estado) e a triagem da quarentena liam a tabela de jobs inteira (1,8 GB) e
-- expulsavam do cache o que a reserva usa. Em produção foi criado CONCURRENTLY em 21/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_estado_ix ON jobs (estado);

INSERT INTO migracoes(versao) VALUES ('fluxo_010') ON CONFLICT DO NOTHING;
COMMIT;
