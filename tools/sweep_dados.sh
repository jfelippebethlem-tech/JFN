#!/bin/bash
# Guard de OOM: este sweep morre ANTES da sessão do dono (ver tools/lib/oom_guard.sh).
source "$(dirname "$0")/lib/oom_guard.sh" 2>/dev/null || true
# sweep_dados — GRUPO endereços + benefícios + fachada (DB/rede, sem sessão itkava). LEVE: nice/ionice idle,
# bounded, SINGLE-PASS (cron repete). Escalonado FORA dos horários do SEI (sem overlap).
set -u
cd /home/ubuntu/JFN || exit 1
export PYTHONPATH=.
PY=.venv/bin/python
LOG=data/sweep_dados.log
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

[ -f data/.pause_sweeps ] && { say "pausado (.pause_sweeps) — pulei"; exit 75; }
# 25/12/2026: a mesma pressão que a esteira mede, não a carga (13 adiamentos no dia com a vaga já dada pelo governador)
P=$($PY -m compliance_agent.fluxo.governador 2>&1); RC=$?
[ $RC -eq 75 ] && { say "máquina apertada ($P) — adia"; exit 75; }
[ $RC -ne 0 ] && { say "não medi a pressão: ${P##*$'\n'}"; echo "sweep_dados: não mediu a pressão"; exit 1; }
PRIO="nice -n 10 ionice -c2 -n6"   # qualidade: best-effort, progride sem starvar
OK=data/sweep_dados_ok; mkdir -p "$OK"; FALHAS=""
# passo NOME PAUSA TETO_S LOG COMANDO… — o sucesso fica carimbado: a nova tentativa da esteira refaz só o que falhou, e a
# rotina termina em erro se algum passo falhou. Até 25/12/2026 ela dizia «ok» sempre: o agente reverso estourou o tempo em
# 24 das 32 rodadas de dezembro sem ninguém ver. VALE_MIN = minutos em que o carimbo dispensa a rodada (padrão 3 h).
passo(){
  local nome=$1 pausa=$2 teto=$3 log=$4 rc; shift 4
  [ -f "data/.pause_$pausa" ] && { say "$nome pausado — pulei"; return; }
  [ -n "$(find "$OK/$pausa" -mmin "-${VALE_MIN:-180}" 2>/dev/null)" ] && { say "$nome já feito — pulei"; return; }
  $PRIO timeout "$teto" "$@" >> "data/$log" 2>&1; rc=$?
  [ $rc -eq 75 ] && { say "$nome adiado — fica para a próxima rodada"; return; }
  say "$nome rc=$rc"
  if [ $rc -eq 0 ]; then touch "$OK/$pausa"; else FALHAS="$FALHAS $pausa(rc=$rc)"; fi
}
say "início (best-effort baixa prio)"
passo "endereços novos" enderecos_novos 1500 backfill_enderecos.cron.log $PY -m tools.backfill_enderecos --limite 600
passo "endereço" endereco_sweep 900 endereco_serial.log $PY -m tools.backfill_verificacao_endereco --limite 100 --pausa 0.4
passo "benefícios" beneficios_sweep 900 beneficios_serial.log $PY -m tools.beneficios_sweep --limite 800 --pausa 0.3
passo "fachada" fachada_sweep 900 dd_sweep/cron.log bash tools/fachada_sweep_rotativo.sh
# fachada STREET VIEW (Google Maps Embed API, GRÁTIS/ilimitada) — SUBSTITUI o par Mapillary
# (fachada_visual_sweep + fachada_b2_sync, ambos APOSENTADOS em 2026-06-14: cobertura ruim, fotos efêmeras).
# Um único sweep faz tudo por suspeito (verificacao_sede status=INDICIO, maior R$ primeiro): RENDERIZA o
# Street View Embed (iframe + HTTP local, VM-safe: subprocesso com cap de RAM real do cgroup + timeout + gate
# mem/load — UM render por vez), VALIDA (rejeita branca), SOBE p/ R2→B2 (grava visual_img_b2), RECLASSIFICA
# com o VLM (visual_fonte=street_view_embed) e CRUZA foto×Google (coerencia_google). Resumível (pula quem já
# tem a foto SV) + dedup por prédio. Render é mais pesado → time-bound conservador e pausa entre alvos.
# Pausa: data/.pause_fachada_streetview_sweep. (Os flags antigos .pause_fachada_visual_sweep/.pause_fachada_b2_sync
# ficam só como freio dos sweeps Mapillary aposentados, que saíram do caminho ativo.)
passo "fachada street view" fachada_streetview_sweep 1500 fachada_streetview.log $PY -m tools.fachada_streetview_sweep --status INDICIO --limite 0 --max-min 22 --pausa 1.0
# REPARO DE DOCUMENTOS SEM TEOR a partir do PDF já guardado em cache — de graça (não toca o SEI,
# não gasta sessão). A ferramenta existia desde 2026-07-24 com a docstring "por isso esta
# ferramenta roda primeiro" e NUNCA teve caller nem cron. Roda no modo por IDENTIFICADOR (o dono
# é o PDF que exibe o id do título, não o de índice igual) e só grava com prova — o casamento
# posicional está desalinhado e escreveria o teor de uma peça sob o título de outra.
# Pausa: data/.pause_reparar_vazios.
passo "reparar vazios" reparar_vazios 900 reparar_vazios.log $PY -m tools.sei_reparar_vazios --por-identificador --aplicar
# RECAPTURA DO CAP DE 20k — devolve à fila os processos cujo texto foi cortado em 20.000
# caracteres por documento (a assinatura e a data moram no FIM da peça). O alvo é MEDIDO a cada
# rodada, não lido de lista curada. Estava solto no crontab (`40 5 * * *`), e linha solta é o que
# ninguém audita: foi assim que a MESMA linha ficou duplicada, refilando 80 processos por dia com
# duas escritas concorrentes no progresso do sweep. Aqui herda a guarda de carga e a flag de pausa.
# Pausa: data/.pause_recaptura_cap.
# 29/12/2026: 41 rodadas seguidas acharam zero lendo o acervo inteiro (até 30 min de disco): uma vez por semana.
VALE_MIN=10080 passo "recaptura cap" recaptura_cap 1800 reparar_cap21k.log $PY -m tools.sei_reparar_truncados --cap --aplicar --max 40
# RANKING DE TAC POR UNIDADE — pagamento fora de contrato regular, com régua COMPARATIVA (a
# mediana das 56 unidades acima de R$ 300 mi é 0,3%; a Fundação Saúde está em 27,0%). Uma passada
# sobre 1,16 milhão de OBs aplicando a regex canônica do `detector_tac` (não se reescreve a
# definição em SQL) e grava JSON — a rota /api/tac/ranking só LÊ o arquivo, para o cálculo nunca
# cair dentro do request. Pausa: data/.pause_tac_ranking.
# 29/12/2026: com a VM-1 cheia, este passo, a sentinela e o osint passavam do teto (600/300/600 s) e a rotina ia à quarentena.
# Teto pelo pior caso e uma vez por dia (o carimbo vale 20 h), em vez de duas.
VALE_MIN=1200 passo "tac ranking" tac_ranking 1200 tac_ranking.log $PY tools/tac_ranking_ugs.py
# SENTINELA DE INTEGRIDADE — vigia a QUALIDADE do que os pipelines produzem (texto cortado em 20k,
# `anexo_bytes` serializado, leitura devolvendo 0 documentos por corrida), não o prazo, que é do
# `pipelines_slo`. Existia, era testada e NÃO ESTAVA EM LUGAR NENHUM: nem cron, nem sweep, nem
# rota — a família 8 do catálogo pela quarta vez. Barata (só lê), e por isso roda toda passada.
# Pausa: data/.pause_sentinela.
VALE_MIN=1200 passo "sentinela" sentinela 900 sentinela_integridade.log $PY -m tools.sentinela_integridade --alerta
# GRAFO DE VÍNCULOS DOS CREDORES — `pessoas` e `relacionamentos` estavam desenhadas no schema e
# com ZERO linhas: `salvar_grafo` existia, era testada e não tinha caller. O universo vem do SIAFE
# (`status='Contabilizado'`, OB anulada não é pagamento), do maior valor pago para o menor, e a
# retomada é por FATO — o CNPJ processado é gravado mesmo com zero arestas, porque "olhei e não
# achei" não é "nunca olhei". ~1,9 s por credor sobre 5.615: por isso vai em fatias.
# SEM FATIA (25/12/2026): a metade 1/2 era da VM-2 e a colheita de lá parou em 24/11 — 4.148 credores (R$ 8,14 bi pagos)
# ficaram sem grafo e esta metade devolvia «credores 0» todo dia. Agora a VM-1 faz o universo inteiro.
# PARA SOZINHO aos 780 s (26/12/2026): com a VM-1 cheia os 420 não cabem em 900 s; o corte de fora dava rc 124, a rotina inteira
# repetia 5 vezes e ia à quarentena, mesmo com cada credor já gravado.
# Pausa: data/.pause_grafo_persistir.
passo "grafo persistir" grafo_persistir 900 grafo_persistir.log $PY -m tools.grafo_persistir --limite 420 --max-s 780
# AGENTE PÚBLICO NO QUADRO SOCIETÁRIO DO PAÍS — uma passada de streaming sobre as 27,6 milhões de
# linhas do cadastro nacional de sócios (`socios_full.csv.zst`), semeada pelas 251 mil pessoas das
# folhas que conhecemos. Precisa de rotina porque as DUAS pontas mudam: a folha a cada competência
# e o dump da Receita todo mês. ~206 s, streaming puro, nada em memória.
# Pausa: data/.pause_agente_reverso.
# Semanal: folha e dump mudam uma vez por mês; o teto de 900 s não bastava com a VM ocupada.
VALE_MIN=10080 passo "agente reverso" agente_reverso 2400 agente_publico_reverso.log $PY -m tools.agente_publico_reverso
# METRICA QUE MENTE — o verificador CLICA em cada KPI clicavel do painel e confere o numero contra
# as linhas que a gaveta abre. Nenhum teste unitario pega isso: o JS esta certo, a rota esta certa,
# e o erro nasce da COMBINACAO (numero contando o universo, lista contendo a pagina). Ja aconteceu
# duas vezes no mesmo dia: 68 comissionados virando 55, e 647 sem-cadastro virando 0.
# Pausa: data/.pause_drill_check.
passo "drill check" drill_check 600 painel_drill_check.log $PY -m tools.painel_drill_check
# OSINT x PROCESSOS — o sinal sobre a empresa so vira achado quando aponta para AUTOS concretos.
# Roda DEPOIS do agente_publico_reverso, porque le a fila curada que ele grava.
# Pausa: data/.pause_osint_processos.
VALE_MIN=1200 passo "osint x processos" osint_processos 1800 osint_x_processos.log $PY -m tools.osint_x_processos
# ELOS OCULTOS — duas empresas que disputam o mesmo dinheiro publico atendendo pelo mesmo telefone
# ou e-mail. Roda DEPOIS do grafo_persistir, que e quem alimenta as arestas de contato.
# Pausa: data/.pause_elos_ocultos.
passo "elos ocultos" elos_ocultos 600 elos_ocultos.log $PY -m tools.elos_ocultos
# CO-CONTATO EM CERTAME — dois participantes do MESMO certame atendendo pelo mesmo telefone ou
# e-mail. 40 s por passada sobre 4.517 certames e 5.624 CNPJs; a rota so LE o JSON.
# Pausa: data/.pause_cocontato.
passo "cocontato" cocontato 600 cocontato_certame.log $PY -m tools.cocontato_certame
# ASSINATURAS DA PREFEITURA — o SEI-PCRJ publica a MATRICULA de quem assina cada despacho, e a
# folha municipal tem matricula E nome. Le da VM-2 por ssh; falha vira lista vazia.
# Pausa: data/.pause_assin_pcrj.
passo "assinaturas pcrj" assin_pcrj 600 pcrj_assinaturas.log $PY -m tools.pcrj_assinaturas_x_folha
# SIGNATARIO x QSA — o signatario do despacho municipal e socio de quem a Prefeitura paga? Roda
# DEPOIS de `pcrj_assinaturas_x_folha`, que e quem identifica a matricula.
# Pausa: data/.pause_signatario_qsa.
passo "signatario x qsa" signatario_qsa 900 pcrj_signatario_qsa.log $PY -m tools.pcrj_signatario_x_qsa
# A AUTOAUDITORIA **NÃO** ENTRA AQUI. Ela já roda diariamente às 07:10, no `ExecStartPost` de
# `~/.config/systemd/user/jfn-intel-cache.service.d/autoauditoria.conf` — e eu quase a duplicei em
# 2026-08-06 por ter conferido só o crontab e os `*.sh`, sem olhar os drop-ins do systemd. Os
# fingerprints em `data/autoauditoria/` provam que roda (03, 04, 05 e 06/08). Duplicar tarefa
# pesada em VM de 2 vCPU é o oposto do conserto.
if [ -n "$FALHAS" ]; then say "fim com falha:$FALHAS"; echo "sweep_dados: falharam$FALHAS"; exit 1; fi
say "fim"
echo "sweep_dados: fim — todos os passos sem falha"
