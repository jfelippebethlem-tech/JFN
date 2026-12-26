-- captura_014.sql — o que cada documento do TAC diz sobre o serviço ser prestado «pelos próprios sócios» (26/12/2026).
--
-- IDEMPOTENTE. É a declaração que dispensa a retenção de 11% do INSS (IN RFB 2.110/2022, art. 115, III).
--   Python: compliance_agent/inss_socios.py, pessoas_tac.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS tac_socios (
    processo  text NOT NULL,
    doc_id    text NOT NULL,
    diz       text NOT NULL CHECK (diz IN ('declara', 'aceite', 'scp')),
    PRIMARY KEY (processo, doc_id)
);

INSERT INTO migracoes(versao) VALUES ('captura_014') ON CONFLICT DO NOTHING;
COMMIT;
