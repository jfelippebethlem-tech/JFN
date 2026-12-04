-- fluxo_003.sql — interruptores dos setups (dono 4/12/2026: «crie interruptores pros nossos setups» / «assim não
-- precisa ficar colocando e tirando coisa dos nós. muito mais simples embutir seletores»).
--
-- IDEMPOTENTE, mesmo esquema de variável do fluxo_001 (:"esquema"; produção `fluxo`, testes num temporário).
-- Uma linha por (chave, nó); `no` NULL = vale para todos os nós; a linha do nó vence a global. Quem lê é o
-- supervisor de cada nó (compliance_agent/fluxo/interruptores.py, a cada 60 s), que exporta o valor para o ambiente
-- dos filhos. Sem linha, vale o ambiente do nó (drop-in/.env) e, sem ele, o padrão do código. As chaves e os valores
-- aceitos moram no módulo (CHAVES) — aqui só o armazenamento. Escrita só pela CLI:
--   python -m compliance_agent.fluxo interruptor definir|limpar|status

BEGIN;
SELECT pg_advisory_xact_lock(474748);

CREATE SCHEMA IF NOT EXISTS :"esquema";
SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS interruptores(
  chave   text        NOT NULL,
  no      text,                                           -- NULL = todos os nós
  valor   text        NOT NULL,
  por     text,                                           -- quem definiu
  motivo  text,
  em      timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS interruptores_chave_no_ux ON interruptores (chave, (COALESCE(no, '')));

INSERT INTO migracoes(versao) VALUES ('fluxo_003') ON CONFLICT DO NOTHING;
COMMIT;
