-- captura_013.sql — quem assina contrato, aditivo ou credenciamento PELA EMPRESA (24/12/2026).
--
-- IDEMPOTENTE. Do CPF ficam só os dígitos 4–9, os mesmos que a folha do Estado publica.
--   Python: compliance_agent/assina_pela_empresa.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS contrato_assina (
    processo  text NOT NULL,
    doc_id    text NOT NULL,
    cnpj      text NOT NULL CHECK (cnpj ~ '^[0-9]{14}$'),
    cpf6      text NOT NULL CHECK (cpf6 ~ '^[0-9]{6}$'),
    contexto  text NOT NULL CHECK (contexto !~ '[0-9]'),  -- só letras entre «representada por» e o CPF: é onde está o nome
    em        date,                                       -- da assinatura dele ou, sem ela, da última do documento
    externo   boolean NOT NULL,                           -- ele mesmo assinou no SEI como «Usuário Externo»
    PRIMARY KEY (processo, doc_id, cnpj, cpf6)
);
CREATE TABLE IF NOT EXISTS contrato_lido (
    processo    text NOT NULL,
    doc_id      text NOT NULL,
    lateral_sha text NOT NULL,
    regra       integer NOT NULL,                         -- com que leitura foi lido; subir a regra relê
    PRIMARY KEY (processo, doc_id)
);

INSERT INTO migracoes(versao) VALUES ('captura_013') ON CONFLICT DO NOTHING;
COMMIT;
