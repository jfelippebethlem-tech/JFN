-- fluxo_009.sql — índice da reserva por GRUPO (21/12/2026).
--
-- fila._SQL_RESERVAR_GRUPO salta pelos grupos distintos (nó preferido, recursos, tipo, nós) e abre só os que cabem nas vagas
-- livres. Antes: 3,6 s por reserva com só cpu_leve livre (fila de 497 mil), sob a trava global das 4 máquinas.
-- Em produção foi criado CONCURRENTLY em 21/12; aqui é o registro para restauração e esquema novo.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_fila_grupo_ix ON jobs
  ((coalesce(no_preferido, '')), recursos, tipo, (coalesce(payload->'nos', 'null'::jsonb)), prioridade, disponivel_em, id) WHERE estado = 'fila';

INSERT INTO migracoes(versao) VALUES ('fluxo_009') ON CONFLICT DO NOTHING;
COMMIT;
