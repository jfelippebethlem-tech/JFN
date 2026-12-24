-- captura_011.sql — quem cumpre HORÁRIO pela contratada, pelo nome (24/12/2026).
--
-- IDEMPOTENTE. Escala e relatório diário trazem nome e hora de entrada e saída, sem CPF: `tac_pessoa` não os via.
-- Caso de origem: diretora de unidade com 12 plantões no mês, pagos pela empresa de que é sócia.
--   Python: compliance_agent/pessoas_tac.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS tac_horario (
    processo  text    NOT NULL,
    doc_id    text    NOT NULL,
    nome      text    NOT NULL CHECK (nome !~ '[0-9]'),      -- normalizado; pode trazer a função colada antes do nome
    vezes     integer NOT NULL,                              -- linhas com entrada e saída
    PRIMARY KEY (processo, doc_id, nome)
);

INSERT INTO migracoes(versao) VALUES ('captura_011') ON CONFLICT DO NOTHING;
COMMIT;
