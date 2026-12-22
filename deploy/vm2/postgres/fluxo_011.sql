-- fluxo_011.sql — índice dos jobs concluídos por data (22/12/2026).
--
-- «Feitos na última hora» (sensores, teto adaptativo, planejador) lia a tabela de jobs inteira a cada ciclo.
-- Medido na VM-2: a leitura do sensor caiu de 1,51 s para 0,16 s. Em produção foi criado CONCURRENTLY em 22/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_concluido_ix ON jobs (concluido_em) WHERE estado = 'feito';

INSERT INTO migracoes(versao) VALUES ('fluxo_011') ON CONFLICT DO NOTHING;
COMMIT;
