-- captura_006.sql — ÍNDICE de ONDE está cada binário capturado (dono 29/11/2026: «tem que ter índice nisso tudo»).
--
-- IDEMPOTENTE. Uma linha por (sha256, nó, caminho): o PDF de uma versão pode estar na VM-1, na VM-2, no it-campo e no
-- HD externo do it-campo (JFN-Frio), cada um com a sua cópia parcial da pasta de captura. Medido em 29/11: dos 441
-- binários que o it-campo não tinha, 438 estavam na VM-2 e 3 só na VM-1 — e nada dizia onde. Alimentado pelo E3
-- (versão gravada), pelo localizador (arquivo achado com sha conferido) e pela varredura `tools/indice_binarios.py`.
-- Upsert por chave primária: nenhum escritor sobrescreve o que outro registrou.
--   Python: compliance_agent/aplicacao/estagios/binario_onde.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS binario_onde (
    sha256   text        NOT NULL,
    no       text        NOT NULL,          -- vm1 | vm2 | itcampo | itcampo-hd
    caminho  text        NOT NULL,          -- absoluto NAQUELE nó
    bytes    bigint,
    fonte    text        NOT NULL,          -- e3 | localizador | varredura
    visto_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (sha256, no, caminho)
);
CREATE INDEX IF NOT EXISTS binario_onde_no ON binario_onde (no);

INSERT INTO migracoes(versao) VALUES ('captura_006') ON CONFLICT DO NOTHING;
COMMIT;
