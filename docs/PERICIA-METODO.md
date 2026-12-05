# Perícia (E11) — Como o perito pensa

**Versão:** `e11-2` · prompt `pv3-1` · 04/12/2026
**Código:** `compliance_agent/aplicacao/estagios/periciar.py` (método, eixos, validação) · `pericia_ficha.py` (ficha oficial e sinais)
**Esfera:** controle externo (TCE-RJ). Indício ≠ acusação · presunção de regularidade · INDISPONÍVEL ≠ 0 · nunca qualifica crime, dolo ou improbidade.

---

## 1. Diagnóstico medido antes da mudança (418 laudos julgados, 04/12/2026)

| # | Medida | Valor | Leitura |
|---|---|---:|---|
| 1.1 | Laudos vigentes | 1.672 | — |
| 1.2 | Laudos vazios (nenhuma fatia lida) | 1.254 (75,0%) | falta de texto (1.014 sem acervo); a cadeia E2/E3 trata, não é juízo |
| 1.3 | Laudos com juízo | 418 | base real da perícia |
| 1.4 | Achados ancorados | 1.832 | 99,9% com hipótese inocente declarada |
| 1.5 | Achados de grau 2 | **0** | o modelo nunca propôs grave; a validação rebaixou só 1 |
| 1.6 | Pontos contábeis O2/O3 `indeterminado` | 88–90% | datas e NL de cada OB estão no SIAFE, não na fatia |
| 1.7 | Eixos contratação/preço `indeterminado` | ~85% | o processo lido é o de PAGAMENTO; a contratação mora na família |
| 1.8 | Processos com indício do E10 / com laudo que o viu | 193 / **0** | `periciar(sinais=…)` existia e o handler nunca passava |
| 1.9 | Achados do E10 ligados a vários processos | 186 | sem `processo` preenchido: invisíveis a qualquer busca por processo |

> **Leitura:** a perícia julgava às cegas o que as fontes oficiais já sabiam. Os detectores e o juiz rodavam em mundos separados.

## 2. Referenciais de pensamento (de onde vem o método)

| Referencial | O que traz para o laudo |
|---|---|
| ACFE — árvore da fraude ocupacional; triângulo da fraude | pensar em **oportunidade** = controle que falhou (M4); esquemas de pagamento e de licitação |
| TCU — Referencial de Combate a Fraude e Corrupção | sinais de alerta por fase da contratação (M5); seguir o dinheiro (M2) |
| NBASP 100/300/400 (ISSAI) — conformidade, operacional, financeira | eixos de conformidade + economicidade (preço) + execução |
| Lei 4.320/1964, MCASP | dotação → empenho → liquidação → OB; só a OB é pagamento (M2, O1–O8) |
| Lei 14.133/2021 e Lei 8.666/1993 | rito, contratação direta, fiscalização, aditivos, pagamento (C, J, X, P) |
| Lei 12.846/2013; Lei RJ 7.753/2017 | integridade do contratado (S7) |
| Lei 8.212/1991 art. 31; LC 116/2003 art. 6º | retenções na liquidação (O8) |
| LC estadual 63/1990 (TCE-RJ) | consequências possíveis na esfera de controle externo (M7) |
| Teste de hipóteses concorrentes (análise de hipóteses — ACH) | o achado só vale pelo **discriminante** entre a explicação regular e a irregular (M1) |

## 3. O método (texto do prompt `pv3-1`)

| Código | Forma de pensar | Pergunta-chave |
|---|---|---|
| **M1** | Hipóteses concorrentes | que documento, data ou valor seria diferente se fosse regular? |
| **M2** | Siga o dinheiro | cada elo (empenho → liquidação → OB → credor) vem antes do seguinte e fecha em valor? |
| **M3** | Quantidade × capacidade × tempo | o medido cabe no período, na equipe e no material? |
| **M4** | Oportunidade | qual controle falhou (segregação, parecer, publicidade, pesquisa de preço)? |
| **M5** | Padrão no tempo | emergência repetida, aditivo encadeado, pico na véspera de marco, rodízio |
| **M6** | Quantifique | quanto está em risco, pela conta mostrada? |
| **M7** | Consequência de controle externo | ressalva · determinação · glosa · débito · multa · representação |

**Regras novas:** **R9** confrontar ficha e sinais com os autos (divergência é achado; sinal é confirmado ou afastado). **R10** grau 2 só com prova **direta**; quando ato, norma e efeito estão provados diretamente, o grau é 2 (a prudência está na prova, não no grau).

**Pontos novos:** C8 processo de origem da contratação · X7 IMR/glosa aplicada · O8 retenções · S7 integridade (Lei RJ 7.753/2017; o limiar de valor e o prazo são conferidos no texto vigente citado nos autos, não fixados no código).

## 4. O que o juiz passa a ver (ficha oficial)

| Bloco | Fonte | Uso |
|---|---|---|
| Contratos do SIGA com classe de vigência e conferência do TCE-RJ | `vigencia.do_processo` | contratação, vigência, valor, objeto, divergência SIGA × TCE |
| OB pagas com data, valor, **NL**, nº e credor | `ob_processo` (régua única) | O2/O3/O6: datas e valores contra empenho, liquidação e atesto |
| Família (quem o processo cita e quem o cita) | `sei_familia` (VM-1: `data/sei_familia.json`; nós: `~/jfn-fonte-coleta/familia.db`, levado pelo `publicar` do backup diário) | C8: onde está a contratação; lacuna nomeando o processo |
| Sinais do E10 (casados pelos dígitos, inclusive vínculo múltiplo) com hipótese inocente | PG do E10 | R9: confirmar ou afastar |

Tudo rotulado **não citável**. Fonte ausente = INDISPONÍVEL declarado. CPF mascarado (CNPJ é público). O laudo grava em `contexto_visto` o resumo do que o juiz viu (fora da chave: OB nova não refaz a perícia sozinha).

## 5. Validação determinística dos campos novos

| Campo | Domínio | Fora do domínio |
|---|---|---|
| `forca_prova` | direta · indireta · inferencia | `null` (não adivinha) |
| `valor_em_risco` | R$ ≥ 0, 2 casas | `null` (texto, negativo, NaN, booleano) |
| `consequencia` | as 6 de controle externo | `null` |
| `discriminante` | texto livre | — |
| grau 2 sem `forca_prova = direta` | — | vira 1 com nota (R10) |

## 6. Os 3 passos antes de religar (pedido do dono, 4–5/12/2026)

| # | Passo | Estado | Commit |
|---|---|---|---|
| 6.1 | Perícia por contrato: peças `[ORIGEM]` da família no laudo (C8) | código pronto; **ganho dependia da captura** → família dos vigentes entra no E2 (cota de 25% do lote, `citado_por` 1 ponto à frente) | `65f5710c`, `e2_semear` 5/12 |
| 6.2 | Contábil por código: 12 regras `pericia_regras` (pr-6) como premissas não citáveis | feito; R_OB_CONTRATO usa o SIGA (BANDEIRA PENDENTE) | `8de8a114` |
| 6.3 | Piloto `pv3-1` × `pv2-1` | feito (§7) | — |

## 7. Piloto pv3-1 × pv2-1 (05/12/2026, VM-2, esquema `ensaio_pv3`, 6 processos, 15 fatias, ~11 min de assinatura)

Amostra: sorteio com semente fixa entre os 418 julgados com ≤ 4 fatias, um por órgão. **Viés declarado:** saíram
pagamentos pequenos (R$ 989 a R$ 25 mil), sem contrato no SIGA e sem família — a ficha e as regras tiveram pouco a usar.

| Medida | pv2-1 | pv3-1 |
|---|---:|---:|
| Achados | 19 | 15 |
| Achados com `forca_prova` | 0 (0%) | 15 (100%) — 8 direta · 6 indireta · 1 inferência |
| Achados com `discriminante` (M1) | 0 | 15 (100%) |
| Achados com `valor_em_risco` | 0 | 3 |
| Grau global igual | — | 6 de 6 |
| Achados de grau 2 | 0 | 0 |
| Pontos `indeterminado` (média dos 6) | 30% | 33% |
| Regras de código por laudo | — | 12 (2–4 VERIFICADO; 8–10 INDISPONÍVEL: sem contrato no SIGA) |

**Leitura.** O pv3 não mudou o grau de nenhum laudo e enxugou achados; o ganho é de **qualidade do raciocínio
exposto** (força da prova e discriminante em 100%), não de volume. Não há sinal de piora.

**Achados que mudam a decisão de religar:**
1. Só **1** dos 418 julgados tem sinal do E10 (e tem 26 fatias): os sinais no laudo não alteram o acervo julgado.
2. Dos 3.255 contratos **vigentes** (prioridade do dono), **102 têm laudo e os 102 estão vazios** (sem texto
   capturado); nenhum vigente foi julgado. Para eles o gargalo é a CAPTURA (E2/E3), não o prompt.
3. Religar o E11 agora re-periciaria os 418 julgados (versão nova, custo de assinatura) com ganho de forma, não de
   conclusão. O que rende é deixar a captura dos vigentes andar e periciar quando o texto chegar.

## 8. Próximos passos

1. Religar o E11/E12 só por decisão do dono (recomendação: religar só para processos SEM laudo julgado — vigentes
   com texto novo —, sem re-periciar em massa os 418).
2. Ouro congelado n ≥ 125 (régua §3.10) quando houver vigentes julgados para estratificar.
