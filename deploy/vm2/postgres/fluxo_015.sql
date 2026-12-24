-- fluxo_015.sql: trabalho segurado pelo ritmo (24/12/2026): o planejador contava-os lendo os 2,1 mi de `jobs` (40 s e 2 GB de
-- disco por volta, na VM-2 de 2 núcleos) para achar ~8 mil linhas. Em produção foi criado CONCURRENTLY em 24/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_fila_ritmo_ix ON jobs ((payload->>'ritmo')) WHERE estado = 'fila' AND payload ? 'ritmo';

INSERT INTO migracoes(versao) VALUES ('fluxo_015') ON CONFLICT DO NOTHING;
COMMIT;
