-- fluxo_004.sql — índice do montante POR PROCESSO (4/12/2026).
--
-- A reserva (fila._SQL_RESERVAR) confere, para cada candidato que declara `montante`, se há job do MESMO processo
-- de um tipo de montante ainda na fila, em qualquer idade. Antes, a janela ESPERA_MONTANTE_MAX_S («barrado há muito»)
-- também soltava o dependente do próprio processo: 10 de 17 perícias saíram INCERTO, sem texto, antes dos `fatos`
-- do processo que esperavam vaga havia horas. Este índice deixa a conferência por candidato em busca pontual.
--
-- IDEMPOTENTE, mesmo esquema de variável do fluxo_001 (:"esquema").

BEGIN;
SELECT pg_advisory_xact_lock(474748);
SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS jobs_fila_processo_ix ON jobs ((payload->>'processo'), tipo) WHERE estado = 'fila';

INSERT INTO migracoes(versao) VALUES ('fluxo_004') ON CONFLICT DO NOTHING;
COMMIT;
