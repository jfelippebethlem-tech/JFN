-- texto_ocr_004.sql — índice de `transformacao` por sha256 da entrada (22/12/2026).
--
-- Por quê: o E4/E5 procura «este mesmo binário já foi lido?» por (tipo, entrada_sha, motor, versão), sem processo nem doc_id;
-- os índices existentes começam por processo. Medido na VM-2: 887 mil varreduras da tabela (658 MB), 15 consultas de até
-- 6,6 s ao mesmo tempo, carga 24 e as 100 conexões tomadas. Em produção foi criado CONCURRENTLY em 22/12; aqui é o
-- registro para restauração e esquema novo (IF NOT EXISTS).
--   Python: compliance_agent/aplicacao/estagios/texto.py `aplicar_schema` (depois do texto_ocr_003)
BEGIN;
SELECT pg_advisory_xact_lock(474752);

SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS transformacao_entrada_ix ON transformacao (entrada_sha, tipo);

INSERT INTO migracoes(versao) VALUES ('texto_ocr_004') ON CONFLICT DO NOTHING;
COMMIT;
