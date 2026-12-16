-- fluxo_008.sql — índice do «já tem job pendente deste tipo?» do planejador (16/12/2026).
--
-- planejador._pendente / _pendente_linha perguntam, para cada linha da agenda a cada ciclo do líder,
-- `max(estado) ... WHERE tipo = ? AND estado IN ('fila','reservado')`. Sem índice por tipo o PG varria a tabela
-- inteira (720 mil linhas, 1,5 s cada): o ciclo do líder (VM-3) passou de ~12 s a ~2 min, a volta dele renovava os
-- leases tarde («lease perdido — filho morto») e o planejador do motor inteiro andava a cada 2 min. Com o índice:
-- 2 ms. Em produção foi criado CONCURRENTLY em 16/12; aqui é o registro (IF NOT EXISTS: nada muda onde já existe).

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_pendente_tipo_ix ON jobs (tipo, estado) WHERE estado IN ('fila', 'reservado');

INSERT INTO migracoes(versao) VALUES ('fluxo_008') ON CONFLICT DO NOTHING;
COMMIT;
