-- fluxo_012.sql — índice do último concluído por tipo (22/12/2026).
--
-- «Há quanto tempo este tipo não termina?» (sensores) e «houve feito depois da quarentena?» liam todos os jobs do tipo.
-- Medido na VM-2 com o tipo `texto`: 14,96 s para 0,14 ms. Em produção foi criado CONCURRENTLY em 22/12.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_tipo_concluido_ix ON jobs (tipo, concluido_em) WHERE estado IN ('feito', 'falhou_efeito');

INSERT INTO migracoes(versao) VALUES ('fluxo_012') ON CONFLICT DO NOTHING;
COMMIT;
