-- captura_007.sql — INVENTÁRIO de TODO arquivo de cada nó (dono 29/11/2026: «faça índices de tudo pra não se perder»).
--
-- IDEMPOTENTE. O índice da porta de armazenamento só conhece o que foi para a nuvem e o `binario_onde` só os PDFs
-- capturados: backup de banco, snapshot, base SQLite, log e planilha que vivem SÓ num nó não estavam em índice
-- nenhum (29/11: três cópias antigas da fila de conferência na VM-1 guardavam 428 entradas dadas por perdidas).
-- Uma linha por (nó, caminho); sha256 dos bancos/backups/compactados; arquivo que sumiu ganha `sumido_em` (não sai).
--   Python: tools/inventario.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS inventario_arquivo (
    no        text        NOT NULL,          -- vm1 | vm2 | itcampo | itcampo-hd
    caminho   text        NOT NULL,          -- absoluto NAQUELE nó
    bytes     bigint      NOT NULL,
    mtime     timestamptz NOT NULL,
    sha256    text,                          -- só bancos, backups e compactados (os PDFs estão em binario_onde)
    visto_em  timestamptz NOT NULL DEFAULT now(),
    sumido_em timestamptz,                   -- a varredura não o achou mais
    PRIMARY KEY (no, caminho)
);
CREATE INDEX IF NOT EXISTS inventario_arquivo_sha ON inventario_arquivo (sha256) WHERE sha256 IS NOT NULL;
-- 31/12/2026: o índice pelo nome do arquivo saiu: 706 MB e nenhuma consulta em um mês (a busca é por trecho do caminho).
DROP INDEX IF EXISTS inventario_arquivo_nome;

INSERT INTO migracoes(versao) VALUES ('captura_007') ON CONFLICT DO NOTHING;
COMMIT;
