-- captura_016.sql — de quem é hoje o arquivo que está num caminho (01/01/2027).
--
-- IDEMPOTENTE. Recaptura grava `030.pdf` por cima de outro `030.pdf`; a linha antiga de `binario_onde` segue apontando para lá.
-- O alívio de disco precisa saber se o endereço da origem ainda é o do mesmo conteúdo antes de apagar a cópia trazida.
--   Python: tools/alivio_disco.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS binario_onde_caminho_ix ON binario_onde (caminho, no);

INSERT INTO migracoes(versao) VALUES ('captura_016') ON CONFLICT DO NOTHING;
COMMIT;
