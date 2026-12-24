-- captura_012.sql — o que cada documento diz sobre apurar quem deu causa ao serviço sem contrato (24/12/2026).
--
-- IDEMPOTENTE. O parecer cobra a sindicância em quase todo TAC; o que falta saber é se ela foi aberta.
-- `tac_lido.regra` diz com que leitura o documento foi lido: sem ela, o já lido pareceria «não fala de apuração».
--   Python: compliance_agent/tac_apuracao.py, pessoas_tac.py · aplicado por arvore.py `schema aplicar`

\set ON_ERROR_STOP on
BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS tac_apuracao (
    processo  text NOT NULL,
    doc_id    text NOT NULL,
    estado    text NOT NULL CHECK (estado IN ('instaurada', 'pedida')),
    trecho    text NOT NULL,                              -- normalizado, sem CPF
    PRIMARY KEY (processo, doc_id)
);
ALTER TABLE tac_lido ADD COLUMN IF NOT EXISTS regra integer NOT NULL DEFAULT 1;   -- 2 = também leu a apuração

INSERT INTO migracoes(versao) VALUES ('captura_012') ON CONFLICT DO NOTHING;
COMMIT;
