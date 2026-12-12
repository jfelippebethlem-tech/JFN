---
name: jfn-cota
description: "Use ao medir, cortar ou destravar o gasto da assinatura do Claude no JFN: cota da semana subindo rápido, motor parado sem motivo, perícia cara, cache que não pega, troca de modelo (Opus/Sonnet/Haiku/grátis) ou formato de saída."
---
# Cota da assinatura — medir antes, cortar sem perder qualidade

Medido 11/12/2026 (7 dias, 3 máquinas): **perícia = 85–99% do PESO da cota**; leitura de fatos (Haiku) <1–3%;
conferências Opus ~5%. Medir sempre por PESO (tokens × preço), nunca por número de chamadas.

## 1. Medir
- Janela qualquer, 3 nós: `python -m tools.gasto_assinatura --desde "AAAA-MM-DD HH:MM" --horas 2`
  (VM-2 loga em UTC; o script desconta). Uso da semana: `data/claude_assinatura_uso.json(l)` (a cada ~10 min:
  `semana_pct`, `linha_pct`, `ritmo_h`, `nivel`).
- Uma medição sem LLM: não chame o motor para medir o motor.

## 2. Quem segura a semana (e o que NÃO deve segurar)
- **Ritmo semanal** (`llm/ritmo_assinatura`): linha até a faixa do dono (`faixa_assinatura_pct`) na virada de sábado
  19h + **freio de velocidade** (ritmo da última hora > 2× o sustentável ⇒ economia). Os nós leem a medição do PG
  (`fluxo.ritmo.publicar`) — campo novo que o freio usa tem de estar em `CAMPOS`, senão só vale na VM-1 (11/12).
- **Teto diário** (`llm/orcamento`, interruptor `orcamento_diario_livre`): com 0, parou os 3 nós às 15h com a semana
  abaixo da linha. Padrão = 1; o sensor `plataforma:teto_diario_parou_motor` acusa.
- Conferir a porta: `ritmo.motivo(fila.conectar(), "pericia_integral")` (None = pode).

## 3. Cortar
- **Cache**: tarefa com sistema repetido fica COM cache (`claude_motor.SEM_CACHE_PADRAO` só p/ prompt único). O fixo
  vai ANTES do variável (`periciar.prefixo_do_processo`). Prova: `cr` alto e constante no log a partir da 2ª fatia
  do mesmo processo. Sensor `cache_<tarefa>` na automelhoria.
- **Cache de 5 min + proxy** (12/12): o CLI da assinatura grava cache de 1 h (2× a entrada) — `FORCE_PROMPT_CACHING_5M=1`;
  e `llm/proxy_cache.py` tira o `cache_control` da última mensagem ⇒ documentos da fatia como entrada comum (Opus
  5× → 4× nos docs, −12,6%/chamada medido). Log do motor: `w1h=` (tem de ser 0) e `px=tirados/pedidos`;
  `px=-(motivo)` = foi direto. Furos já vistos: filtro de saída da fatia `jfn-coletor.slice` (porta fixa 18740–18779
  e `sport` no `nftables-egress.nft`; VM-2 usa CÓPIA em `~/.local/share/jfn-egress` — copiar e `egress.sh carregar`)
  e WSL do it-campo (CLI do Windows só vê o que está em `WSLENV`). Testar dentro da fatia:
  `systemd-run --user --scope --slice=jfn-coletor.slice …`, nunca só avulso.
- **Formato de saída**: NUNCA mexer sem A/B da RESPOSTA REAL (mesmas fatias, antes × depois: pontos decididos,
  achados, grau). O fs-2 («só pontos decididos») passou no teste do parser e derrubou 146/155 → 0/40 (revertido
  b15e60ae). Fatias julgadas com formato ruim são reaproveitadas por `fatia_salva` — apagar e re-enfileirar.
- **Nunca trocar `PROMPT_VERSION` da perícia por ajuste de formato**: compõe `chave_laudo` ⇒ re-perícia do acervo.
- **Modelo**: Opus vê o que o Sonnet perde em anticorrupção e orçamentário e gradua melhor o 🔴 (bancada Sonnet×Opus; skill jfn/pericia §3);
  «Sonnet filtra, Opus só no marcado» não é seguro. Grátis (Gemini, Nemotron, OVH, Qwen no Kaggle) reprovados
  para julgar e para ler fatos (recall 17–52% vs Haiku).

## 4. Depois de mudar
Deploy fora de hora com `prioridade=15` (skill jfn/publicar); conferir por efeito no log do nó (`cr`, `out`) e na
qualidade (`laudo_fatias`), não pelo «feito» do job.
