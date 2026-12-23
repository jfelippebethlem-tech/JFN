-- captura_009.sql — versão TROCADA: arquivo de um documento gravado como conteúdo de outro (23/12/2026, medido).
--
-- IDEMPOTENTE. Até 23/12 a captura delta reaproveitava pastas em que a numeração tinha andado: 2.636 ligações em 106
-- processos davam a um documento os bytes de outro («Ordem Bancária 2025OB0347» com o texto de um checklist). A linha
-- errada sai de `versoes` e vem INTEIRA para cá — nada se apaga — e o documento volta à captura se ficou sem versão.
-- A chave também é a memória do conserto: a mesma ligação que voltar por um download novo é aceita (o papel foi juntado
-- duas vezes), sem laço de recaptura.
--   Python: tools/versoes_trocadas.py · aplicado por arvore.py `schema aplicar`

BEGIN;
SELECT pg_advisory_xact_lock(474751);

SET LOCAL search_path TO :"esquema";

CREATE TABLE IF NOT EXISTS versoes_trocadas (
    processo  text        NOT NULL,
    doc_id    text        NOT NULL,
    sha256    text        NOT NULL,
    dono      text        NOT NULL,          -- documento a que o conteúdo pertence
    linha     jsonb       NOT NULL,          -- a linha de `versoes` como estava
    em        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (processo, doc_id, sha256)
);

INSERT INTO migracoes(versao) VALUES ('captura_009') ON CONFLICT DO NOTHING;
COMMIT;
