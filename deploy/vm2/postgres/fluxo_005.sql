-- fluxo_005.sql — autovacuum agressivo nas tabelas quentes do fluxo (15/12/2026).
--
-- Medido em 15/12: `jobs` com 474 mil linhas mortas para 490 mil vivas e `nos` com 29.746 mortas para 5 vivas (cada
-- heartbeat é um UPDATE). A reserva (fila._SQL_RESERVAR, sob a trava global) varria o índice inchado: 8–14 s por
-- reserva, e as 4 máquinas pegavam ~1 job a cada 10 s no total. O padrão do PG (20% da tabela) espera 98 mil
-- linhas mortas em `jobs`; aqui 2% (e `nos` a cada 200 mortas), sem pausa de custo — tabela pequena, vacuum curto.
-- O que ainda pode segurar o vacuum (snapshot velho) é o SLO pg_snapshot_velho (config/slos.yaml).
--
-- IDEMPOTENTE: ALTER TABLE SET só grava o parâmetro; nenhuma linha muda.

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

ALTER TABLE jobs SET (autovacuum_vacuum_scale_factor = 0.02, autovacuum_analyze_scale_factor = 0.02,
                      autovacuum_vacuum_cost_delay = 0);
ALTER TABLE nos SET (autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 200,
                     autovacuum_vacuum_cost_delay = 0);

INSERT INTO migracoes(versao) VALUES ('fluxo_005') ON CONFLICT DO NOTHING;
COMMIT;
