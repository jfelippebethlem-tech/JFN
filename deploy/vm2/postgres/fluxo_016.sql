-- fluxo_016.sql: contagem dos concluídos por tipo só pelo índice (29/12/2026): o painel e a automelhoria contavam as últimas 24 h
-- abrindo a tabela (180 s de disco cada, com o disco da VM-2 no teto e as filas do it-campo esperando). O índice novo cobre o que o
-- `jobs_concluido_ix` (011) cobria. Em produção foi criado CONCURRENTLY em 29/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_concluido_tipo_ix ON jobs (concluido_em) INCLUDE (tipo) WHERE estado = 'feito';

INSERT INTO migracoes(versao) VALUES ('fluxo_016') ON CONFLICT DO NOTHING;
COMMIT;
