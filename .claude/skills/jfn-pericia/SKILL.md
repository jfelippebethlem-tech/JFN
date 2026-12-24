---
name: jfn-pericia
description: "Use ao mexer na perícia do JFN (E11 periciar, E12 conferir, laudo v2, fatias): mudar prompt/formato/modelo, refazer a perícia de um processo, laudo vazio ou INCERTO, fatia que não julga, triagem Opus×Sonnet, custo da perícia na cota."
---
# Perícia (E11/E12) — um laudo por processo, julgado fatia a fatia

Custo e medição: skill `jfn-cota`. Código: `compliance_agent/aplicacao/estagios/periciar.py`
(E11), `conferir.py` (E12, Opus confere), `pericia_funil.py`/`pericia_ficha.py`, `compliance_agent/pericia_regras`
(camada determinística), `llm/claude_motor.py` (CLI da assinatura). Legado de 1 chamada/processo:
`compliance_agent/pericia_integral.py` (pi-3, só bancada).

## 1. Como corre
- Um job `periciar:<processo>` (E11) espera o E8 (fatos) e o E10; julga o TEXTO INTEGRAL em fatias de 8–16k tokens
  (`leitura_integral.fatiar`), cada documento em UMA fatia. Contexto do processo vai no FIM do sistema
  (`prefixo_do_processo`) = prefixo cacheado e relido em todas as fatias.
- Modelo: `modelo_da_triagem` — conta recorrente, repasse público e contrato < R$ 1 mi → Sonnet; resto → Opus
  (`JFN_INTEGRAL_TRIAGEM=0` = tudo Opus). Com `pericia_dupla`=1 (dono, 23/12/2026) o Sonnet lê toda fatia e o Opus relê as
  de nota 2 ou fato de peso (`sobe_ao_revisor`); nos processos simples, só as de nota 2. Pela assinatura, nunca pela API.
- Grava em PG `jfn_evidencias` (esquema `JFN_E11_ESQUEMA`, padrão `sombra`): `laudos_v2` (laudo versionado),
  `laudo_fatias` (contribuição por fatia), `pericia_textos_lidos` (texto já julgado → reaproveitado).
- Efeito do job: `fatias_julgadas_agora`, `docs_reaproveitados`, `achados`, `grau_global`, `conferencia`.

## 2. Refazer a perícia de um processo
Apagar AS TRÊS coisas do processo — `laudo_fatias`, `laudos_v2` e `pericia_textos_lidos` — e re-enfileirar.
Faltou a terceira em 11/12: os 4 jobs saíram VAZIOS (`fatias: []`, laudo INCERTO). Conferir por efeito:
`fatias_julgadas_agora > 0` e pontos decididos no laudo, não pelo «feito».

## 3. O que NÃO mudar sem medir
- **`PROMPT_VERSION`** (hoje `pv3-1`) compõe `chave_laudo` ⇒ trocar re-pericia o acervo (~750 proc./dia). Ajuste de
  formato não troca versão.
- **Formato de saída**: só com A/B da RESPOSTA REAL (mesmas fatias: pontos, achados, graus × versão atual). fs-2
  («só o decidido») derrubou pontos 146/155 → 0/40 (revertido b15e60ae). A prosa dos achados é o que o dono lê no
  painel — não encurtar.
- **Bloco de fatos**: tirar reprovou no A/B de 11/12 (graus 15/18, −9 pontos). Docs de base no prefixo: +16% custo,
  +4 achados (decisão do dono). `effort` medium não muda nada no Sonnet.
- **Modelo**: Opus vê o que o Sonnet perde em anticorrupção e orçamentário e gradua melhor o 🔴; bancada
  Sonnet×Opus em `~/.local/state/jfn-bancada-sonnet-20261129/` (`bancada2.py pericia_integral N`, retomável,
  `TETO_SEMANA=<pct>`). Grátis reprovados para julgar.

- **Bancada fechada em 125 (12/12)**: grau global igual 96,8%, 0 grave (IC95 ≤ 3%), mas o Sonnet rebaixou 4 dos 6 🔴
  do Opus: o Sonnet só julga processo complexo com o revisor Opus relendo a fatia inteira (`pericia_dupla`, §1; números em `jfn-cota` §3).
- **A/B por braço**: `python -m tools.ab_pericia_bracos selecionar|rodar|relatorio` — referência = resposta já gravada
  da mesma fatia (`laudo_fatias`, custo zero) + braço `ruido` (o mesmo modelo de novo: o Opus repete só ~92–97% dos
  graus e perde/ganha achado grau 1). Na VM-1: `JFN_FATOS_FONTE=~/JFN/data/compliance.db` e
  `JFN_ASSINATURA_FAIXA_PCT=<faixa>` (fora do supervisor o interruptor não vira ambiente). Braço novo = uma linha
  em `BRACOS` + interruptor. Critério: graus ≥ 95%, zero grave, achados e prosa ≥ ruído.
- **Medido 12/12** (não repetir): Sonnet em fatia de folha/listagem ≥ 500 mil chars acha 1 de 6 achados do Opus
  (mecanismo removido do código em 13/12); `effort` medium no Opus tem o MESMO peso por fatia; rodapé de assinatura do SEI
  = 6% do texto (~3% do custo, não vale); documento volumoso NÃO sai da IA (292 achados vieram de dentro deles).
- **Índice do processo** (`pericia_indice_processo`=1 desde 12/12): lista de peças no contexto cacheado; fatia deixa
  de registrar lacuna/diligência de peça de outra fatia (lacunas 289 → 59 em 29 fatias, achados 23 → 29, peso −3,6%).

## 4. Custo (ver `jfn-cota`)
- Docs da fatia entram como ENTRADA comum pelo proxy (`llm/proxy_cache.py`); log do motor mostra `px=N/N` e `w1h=0`.
  `px=-(motivo)` = foi direto (filtro de saída da fatia, WSL do it-campo — skill `jfn-cota` §3).
- Saída ≈ 60% do custo do Sonnet: é onde sobra peso, e só se mexe com A/B (§3).
- **Marcação compacta** (`pericia_marca_curta`=1 desde 12/12): o marcador de dados por linha tem 2 letras em vez de 10
  (`prompt_seguro.compacta`); abertura e fecho do bloco seguem inteiros. A/B: entrada −32%, peso −17,6% no Opus, graus e
  achados dentro do ruído em 2 tiragens; no Sonnet entrada −25%. É a maior alavanca de entrada medida.
- **Reprovados em 12/12 (não repetir)**: esforço `low` (prosa dos achados −42%, achados 19 × 23); Sonnet achando em
  fatia comum do Opus (17 achados × 23; graus iguais) — «Sonnet acha, Opus classifica» perde ~1/4 dos achados; rodapé
  do SEI: 2 medições (−1% em tokens; peso +2,5% com achados 3 × 4) — reprovado e REMOVIDO do código em 13/12, junto do
  prefixo cacheável na mensagem (redundante com `prefixo_do_processo`; cw=9185 cr=0).
- **Régua de ruído**: sempre 2 tiragens (`ruido`, `ruido2`) — a contagem de achados varia ±3 em 29 fatias entre leituras
  iguais; uma tiragem só já fez um braço bom parecer perda. Amostra separada por arquivo: `JFN_AB_ESTADO`.
- **A/B automático (desde 12/12)**: corte de cota novo entra DESLIGADO e ganha uma linha em
  `tools/ab_pericia_bracos.PENDENTES` (braço, interruptor, amostra). A rotina `ab_pericia_auto` (VM-1, diária 04h20) roda
  `ruido`, `ruido2` e o braço dentro da faixa da assinatura, decide (`decidir`: graus ≥ 95%, zero grave perdido, achados
  ≥ menor ruído − max(1, 10%), prosa ≥ 85% do menor ruído, mínimo 8 fatias) e LIGA o interruptor que passar. Veredito em
  `decisoes` do arquivo da amostra e no cérebro (chave `ab-pericia-<braço>`). Não pedir ao dono para ligar.
