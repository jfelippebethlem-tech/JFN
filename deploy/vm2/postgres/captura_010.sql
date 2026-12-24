-- captura_010.sql — QUEM TRABALHA pela contratada paga sem contrato (24/12/2026).
--
-- IDEMPOTENTE. `tac_alvo` é a lista dos termos de ajuste pagos (sai do compliance.db, na VM-1); `tac_pessoa`, quem as folhas e
-- escalas desses processos nomeiam (sai do texto, no it-campo); `tac_lido`, o que já foi lido, com o hash do texto.
-- O CPF inteiro NUNCA entra aqui: só os dígitos 4 a 9, os mesmos que o Estado publica na folha.
--   Python: compliance_agent/pessoas_tac.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS tac_alvo (
    processo  text    PRIMARY KEY,
    cnpj_raiz text    NOT NULL,
    empresa   text    NOT NULL,
    de        text,                          -- mês do serviço, AAAA-MM
    ate       text,
    pago      numeric NOT NULL
);

CREATE TABLE IF NOT EXISTS tac_pessoa (
    processo  text NOT NULL,
    doc_id    text NOT NULL,
    cpf6      text NOT NULL CHECK (cpf6 ~ '^[0-9]{6}$'),
    contexto  text NOT NULL CHECK (contexto !~ '[0-9]'),   -- só letras em volta do CPF: é onde está o nome
    peca      text NOT NULL,                                -- folha | escala | lista
    mes       text NOT NULL DEFAULT '',                     -- mês escrito ao lado do CPF, AAAA-MM; vazio = o documento não diz
    PRIMARY KEY (processo, doc_id, cpf6, mes)
);
CREATE INDEX IF NOT EXISTS tac_pessoa_cpf6 ON tac_pessoa(cpf6);

-- quem assinou o atesto do serviço ou a autorização do pagamento (nome e cargo como o SEI imprime)
CREATE TABLE IF NOT EXISTS tac_atesto (
    processo  text NOT NULL,
    doc_id    text NOT NULL,
    nome      text NOT NULL,
    cargo     text NOT NULL,
    em        date NOT NULL,
    papel     text NOT NULL,                                -- atestou | autorizou
    PRIMARY KEY (processo, doc_id, nome)
);

CREATE TABLE IF NOT EXISTS tac_lido (
    processo    text NOT NULL,
    doc_id      text NOT NULL,
    lateral_sha text NOT NULL,
    PRIMARY KEY (processo, doc_id)
);

INSERT INTO migracoes(versao) VALUES ('captura_010') ON CONFLICT DO NOTHING;
COMMIT;
