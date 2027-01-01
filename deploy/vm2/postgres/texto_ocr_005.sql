-- texto_ocr_005.sql — `arquivamento` por sha256 (todas as linhas) e as páginas em branco de `transformacao` (1º/01/2027).
--
-- Por quê: a triagem da quarentena pergunta «este original foi arquivado?» só pelo sha256. A chave começa por processo e o
-- índice do texto_ocr_003 só cobre o que já foi apagado: cada um dos 980 originais varria 85 MB de índice. Medido: 248 s em
-- média num prazo de 300; a rotina que cura a quarentena caía nela 8 vezes. O segundo índice serve a
-- `texto.brancas_antigas`, que varria a tabela inteira (mais de 16 min) atrás de poucas páginas.
-- Em produção foram criados CONCURRENTLY em 1º/01; aqui é o registro para restauração e esquema novo (IF NOT EXISTS).
--   Python: compliance_agent/aplicacao/estagios/texto.py `aplicar_schema` (depois do texto_ocr_004)
BEGIN;
SELECT pg_advisory_xact_lock(474752);

SET LOCAL search_path TO :"esquema";

CREATE INDEX IF NOT EXISTS arquivamento_sha256 ON arquivamento (sha256);
CREATE INDEX IF NOT EXISTS transformacao_branca ON transformacao (processo, doc_id)
  WHERE tipo = 'texto_nativo' AND parametros->>'perfil' = 'branca';

INSERT INTO migracoes(versao) VALUES ('texto_ocr_005') ON CONFLICT DO NOTHING;
COMMIT;
