-- captura_015.sql — índice ÚNICO do que a porta de armazenamento guardou (28/12/2026).
--
-- IDEMPOTENTE. Dono: «o índice não pode ficar no it-campo». Cada máquina tinha o seu índice em SQLite e lia cópias dos outros;
-- cópia velha = «não existe». Aqui, na VM-2 sempre ligada, fica o de todas. Quem grava continua no índice local (que é o
-- diário da máquina); os gatilhos dele marcam o que mudou e `indice_central.publicar` manda.
--   Python: compliance_agent/indice_central.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS guardado_unidades (
    maquina     text   NOT NULL,          -- de quem é o índice que publicou
    chave       text   NOT NULL,
    unidade     jsonb  NOT NULL,          -- a linha de `unidades`
    copias      jsonb  NOT NULL,          -- as linhas de `copias`
    publicado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (maquina, chave)
);
CREATE INDEX IF NOT EXISTS guardado_unidades_chave_ix ON guardado_unidades (chave);

CREATE TABLE IF NOT EXISTS guardado_membros (
    maquina     text   NOT NULL,
    chave       text   NOT NULL,
    caminho     text   NOT NULL,
    dono        text,                     -- a máquina de onde o arquivo saiu
    nome        text,
    bytes       bigint,
    md5         text,
    processo    text,
    cnpj        text,
    local_apagado_em text
);
CREATE INDEX IF NOT EXISTS guardado_membros_chave_ix ON guardado_membros (chave, maquina);
CREATE INDEX IF NOT EXISTS guardado_membros_processo_ix ON guardado_membros (processo);
CREATE INDEX IF NOT EXISTS guardado_membros_md5_ix ON guardado_membros (md5);

INSERT INTO migracoes(versao) VALUES ('captura_015') ON CONFLICT DO NOTHING;
COMMIT;
