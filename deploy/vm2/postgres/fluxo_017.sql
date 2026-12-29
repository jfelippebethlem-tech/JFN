-- fluxo_017.sql: último job de cada rotina e erros recentes sem abrir a tabela da fila (29/12/2026): painel, propagação, teto do SEI e
-- automelhoria liam os 3,8 GB de `jobs` a cada consulta (86 a 206 s cada), com o disco da VM-2 no teto e as filas do it-campo
-- esperando o banco. Em produção os dois foram criados CONCURRENTLY em 29/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_tipo_criado_ix ON jobs (tipo, criado_em DESC, id DESC);
CREATE INDEX IF NOT EXISTS jobs_erro_quando_ix ON jobs ((coalesce(concluido_em, iniciado_em, criado_em))) WHERE erro_resumo IS NOT NULL;

INSERT INTO migracoes(versao) VALUES ('fluxo_017') ON CONFLICT DO NOTHING;
COMMIT;
