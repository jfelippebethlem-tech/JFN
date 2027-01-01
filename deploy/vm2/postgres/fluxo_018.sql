-- fluxo_018.sql: os próximos OCR da fila, por prioridade, sem ler a fila inteira de OCR (1º/01/2027): `ocr_adiantar` pede 60 e lia
-- ~149 mil linhas a cada vez (16 s, 132 GB em 3 dias). Em produção foi criado CONCURRENTLY em 1º/01.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_fila_ocr_ix ON jobs (prioridade, disponivel_em, id) WHERE estado = 'fila' AND tipo = 'ocr';

INSERT INTO migracoes(versao) VALUES ('fluxo_018') ON CONFLICT DO NOTHING;
COMMIT;
