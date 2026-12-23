-- fluxo_014.sql — evento descartado das últimas 24 h (23/12/2026): a saúde lia os 1,7 mi de `eventos` duas vezes por ciclo
-- (6 s e 4 s na VM-2). Em produção: CONCURRENTLY em 23/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS eventos_descartado_ix ON eventos (processado_em) WHERE detalhe ? 'descartado';

INSERT INTO migracoes(versao) VALUES ('fluxo_014') ON CONFLICT DO NOTHING;
COMMIT;
