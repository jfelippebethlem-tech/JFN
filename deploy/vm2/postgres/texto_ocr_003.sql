-- texto_ocr_003.sql — índice de `arquivamento` por sha256 do que o E7 já apagou (15/12/2026).
--
-- Por quê: `tools/limpar_copias_redundantes` junta cada linha de `binario_onde` do nó com o `arquivamento` apagado do
-- MESMO sha256 (JOIN LATERAL ... WHERE a.sha256 = b.sha256 AND a.apagado). A chave de `arquivamento` começa por
-- (processo, doc_id): sem índice por sha256 cada linha era uma varredura de 171 mil. Medido na VM-2: a consulta da
-- limpar_copias_vm2 passou de 1h49 aberta, segurando um snapshot que impedia o vacuum (jobs do fluxo com 474 mil linhas
-- mortas) e deixava a reserva de todos os nós lenta. Em produção o índice foi criado CONCURRENTLY em 15/12; aqui é o
-- registro para restauração e esquema novo (IF NOT EXISTS: no banco que já o tem, nada muda).
--   Python: compliance_agent/aplicacao/estagios/texto.py `aplicar_schema` (depois do texto_ocr_002)
BEGIN;
SELECT pg_advisory_xact_lock(474752);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS migracoes(versao text PRIMARY KEY, aplicada_em timestamptz NOT NULL DEFAULT now());

CREATE INDEX IF NOT EXISTS arquivamento_sha256_apagado ON arquivamento (sha256) WHERE apagado;

INSERT INTO migracoes(versao) VALUES ('texto_ocr_003') ON CONFLICT DO NOTHING;
COMMIT;
