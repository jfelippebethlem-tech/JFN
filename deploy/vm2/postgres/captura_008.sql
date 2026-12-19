-- captura_008.sql — índice de versoes.aquisicao_id (19/12/2026, medido).
--
-- IDEMPOTENTE. O sensor `g_captura` (fluxo/sensores.py) pergunta, por aquisição do E3 nas últimas 24 h, se ela trouxe
-- versão nova (`NOT EXISTS ... versoes v WHERE v.aquisicao_id = a.id`). Sem índice, o plano lia as 1,67 mi de versões
-- UMA VEZ POR AQUISIÇÃO (2.225): a consulta passava de 1 h, empilhava a cada volta do sensor (4 vivas, a mais velha
-- com 68 min) e o PG sufocado atrasava a trava da reserva — o it-campo ficava >120 s sem renovar e perdia os leases
-- (fatos ~4 por minuto de volta à fila; perícia parada atrás deles pela regra de montante).
--   aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);
SET LOCAL lock_timeout = '10s';

SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS versoes_aquisicao_ix ON versoes (aquisicao_id) WHERE aquisicao_id IS NOT NULL;

INSERT INTO migracoes(versao) VALUES ('captura_008') ON CONFLICT DO NOTHING;
COMMIT;
