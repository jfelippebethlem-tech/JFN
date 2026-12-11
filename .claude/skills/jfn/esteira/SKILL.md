---
name: jfn-esteira
description: "Use ao operar a esteira do JFN (fluxo.jobs no PG): jobs em quarentena/falhou_efeito, reabrir, interruptores (cota da assinatura, vagas), rotina legada que pula ou «feito» suspeito, índices de armazenamento velhos entre nós."
---
# Operar a esteira

**Ler o estado** (esquema `fluxo`; colunas: tipo, chave, estado, dono, tentativas, disponivel_em, erro_resumo,
correlation_id, payload, efeito, concluido_em — não há `atualizado_em`):
```sql
SELECT tipo, estado, count(*) FROM fluxo.jobs WHERE estado IN ('quarentena','falhou_efeito')
  AND coalesce(concluido_em, criado_em) > now() - interval '48 hours' GROUP BY 1,2;
```
`[fora_de_alcance] … RESTRITO` em `arvore` é permanente legítimo (processo restrito), não defeito.

**Interruptores** (valem em ≤ 60 s; conferir pelo bloco `aplicado`):
`python -m compliance_agent.fluxo interruptor status` ·
`python -m compliance_agent.fluxo interruptor definir <chave> <valor> --motivo "dono dd/mm: «…»"`.
Chaves: `faixa_assinatura_pct`, `orcamento_diario_livre`, `sem_assinatura`, `vagas_claude --no X`, `destino_reobtivel`.

**Reabrir** só com causa provada e corrigida, marcando `correlation_id='reabertura-dd-mm-<motivo>'`:
`fila.enfileirar(..., reabrir=True)` reabre feito/falhou_efeito; quarentena = o UPDATE de
`tools/reabrir_ocr_a_conferir.reabrir` (estado fila, tentativas 0, limpa erro/dono). Arquivo só num nó →
`payload.nos=["<nó>"]` e `no_preferido`.

**Rotina legada que decide não trabalhar sai rc 75** (adiado, sem gastar tentativa); rc 0 = «feito» calado
(catraca `tests/test_rotina_adiar_nao_concluir.py`). `timeout_s` da rotina ≥ soma dos `timeout` dos passos.
«feito» em 20 s num job de 1 h → ler o log da rotina (`data/<rotina>.log`).

**Índices de armazenamento** (`arquivar`/`confirmar_ocr` «não achado» com o arquivo arquivado por OUTRO nó):
cópia velha em `~/.zelador/indices/<nó>.db`. Exportar do nó dono:
`python -c "from tools.zelador.zelador import refrescar_indice; print(refrescar_indice())"`; baixar no it-campo:
`A.sincronizar_indices()` (script por `ssh it-campo 'wsl -d Ubuntu -- bash -s' < arq.sh` — o PowerShell quebra aspas).
`python -m compliance_agent.armazenamento onde <rel>` diz onde está cada arquivo.

Uso do it-campo = esteira (`tools/automelhoria_geral.avaliar_itcampo_esteira`); saúde da máquina = skill `itcampo-queda`.
