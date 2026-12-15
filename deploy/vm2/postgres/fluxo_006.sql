-- fluxo_006.sql — índice da busca do candidato PREFERIDO na reserva (15/12/2026).
--
-- A reserva (fila._SQL_RESERVAR) agora busca em duas partes que param no 1º elegível: o melhor preferido deste nó
-- (este índice) e o melhor de todos (jobs_fila_ix). Antes, a preferência no 2º lugar do ORDER BY obrigava o PG a ler
-- toda a faixa de prioridade (100.729 textos para a VM-2: 26 s sob a trava global). Em produção foi criado
-- CONCURRENTLY em 15/12; aqui é o registro para restauração e esquema novo (IF NOT EXISTS: nada muda onde já existe).

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_fila_pref_ix ON jobs (no_preferido, prioridade, disponivel_em, id) WHERE estado = 'fila';

INSERT INTO migracoes(versao) VALUES ('fluxo_006') ON CONFLICT DO NOTHING;
COMMIT;
