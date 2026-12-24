# CLAUDE.md — JFN (ENXUTO · injetado a cada turno)

**JFN** = motor de auditoria/compliance do Estado do RJ (TCE-RJ/controle externo). Owner:
jfelippebethlem-tech · VM Oracle ARM `jfn-core` (2 vCPU · 11,6 GB · 4 GB swap), `~/JFN`.
**Ramo único: `main`.** Commit fora do `main`, portão e só então `merge --ff-only`: `.claude/skills/jfn-publicar/SKILL.md`.

> **Detalhe vive fora daqui** (leveza — não duplicar): hub **`docs/REFERENCIA-PROJETO.md`**
> (estado/roadmap/lições/§10 log/§11 retomada) · jurídico/orçamentário **`docs/CLAUDE-REFERENCIA-COMPLETA.md`**
> · índice de temas **`docs/INDEX.md`** · ambiente **`AMBIENTE.md`** · falhas conhecidas
> **`~/vault/aprendizados/CATALOGO-DE-FALHAS.md`** · como o sistema funciona **`~/vault/COMO-O-SISTEMA-FUNCIONA.md`**.

## REGRAS ABSOLUTAS
1. **Estética Kroll/Deloitte:** capa, seções numeradas, tabelas alinhadas, rating 🔴🟡🟢+score, R$ milhar+2 casas, fontes citadas.
2. **OB (Ordem Bancária) = pagamento = verdade.** Empenho ≠ pagamento — nunca citar empenho como "total pago".
3. **Credenciais só em `.env`/secrets** (gitignored), nunca em código/log/git; `auth.json` nunca versionar.
4. **Git:** sem force-push sem ok; commit por unidade; msg semântica. Nunca `&&` depois de comando git com pipe (o pipe mascara o exit code — já acertou a branch errada).
5. **Contexto/cota:** cortar DESPERDÍCIO, nunca profundidade. Ler grande em PARTES; grep/tail > dump. Pesado → background. Salvar cedo.
6. **Honestidade:** indício ≠ acusação; **INDISPONÍVEL ≠ 0**; nunca inventar número; presunção de regularidade; score = indício interno; CPF de sócio mascarado (LGPD). Onde a casa corta lista, perguntar **quais** N, nunca só **quantos**.
7. **Portão de pre-push:** `tools/pre_push_gate.sh` (portão v2, `tools/portao.py`) roda catracas e os testes casados com o que muda ANTES do push, repartidos entre as máquinas livres (it-campo, VM-3, VM-2); falhou, bloqueia. Teste que não rodou é dívida, não aprovação. `--no-verify` só com motivo escrito no commit seguinte.
8. **Não crashar a VM:** 1 pesado por vez; suíte SEMPRE em lotes (`tools/ci_lote.py`, nunca monolítica — já caiu 4×); `pgrep`+`kill` por PID, **nunca `pkill -f`**.
9. **Regras de qualidade (projeto de governo, sem margem para erro):** antes de criar/mudar card, rota, detector, perícia, relatório, resposta do Yoda ou peça do Lex, seguir **`docs/REGRAS-DE-QUALIDADE.md`** (70 regras: padrão, conformidade, correção, constância, subjetivas; fonte `config/qualidade_regras.yaml`). Mínimo: proveniência + estado (VERIFICADO/PENDENTE/INDISPONÍVEL) em todo número; 🔴/🟡 só com prova primária citada e conferida por código; detector com controle positivo **e** negativo; superfície nova entra em `config/qualidade_inventario.yaml`. Catracas `tests/test_regra_*.py` barram; estado em `/api/qualidade/conformidade`; juiz só pela assinatura (`backend="cli"`).

## ECOSSISTEMA
**Yoda** (Telegram) → aciona o JFN pela API `127.0.0.1:8000` (`server.py` + `rotas/`).
**Produtos** (md+pdf+xlsx): `/relatorio` fornecedor · `/orgao` · **Dossiê** · **Lex** (parecer 🟢🟡🔴).
Resolvem por nome/CNPJ/UG (ambíguo → `{ambiguo,pergunta,candidatos}`); são **assíncronos** (empurram no Telegram).
Fonte única de capacidades: **`capabilities.yaml`** — derivados (`data/jfn_tools.json`, `docs/CAPACIDADES.md`,
`static/js/caps.js`) são REGENERADOS pelo pre-commit; nunca editar à mão.
> Caminho/callers de qualquer símbolo → `gitnexus_context({name})`. Mecânica do barramento → `docs/REFERENCIA-PROJETO.md` §4.

## LLM (isolamento de qualidade · remontado 09/11/2026 por bench medido)
- **Sweep SEI** (volume) → **nous `MODELOS_SWEEP`** (`sei_ficha`: hy4-flash:free — único grátis vivo da Nous em 29/11; troca sozinha se morrer).
- **Produtos** (/relatorio, /orgao, Lex) → **gemini** 3-flash-preview→3.6→3.5→2.5 (flash-lite fora do parecer) → groq → openrouter:free → nvidia → cohere.
- **Pool free_llm** → gemini → groq qwen3.8 (só curto, 413 >8k) → openrouter:free → nvidia (reserva) → cloudflare → cohere → zai.
- **Claude no limite → contingência** (`llm/contingencia.py`, estado único `data/claude_contingencia.json`; forçar: `JFN_CLAUDE_CONTINGENCIA=1`): os consumidores seguem com a cascata e TUDO o que sair sem o Claude da assinatura entra na fila `llm/conferencia_opus.py` (rotina `conferencia_opus_fila` da esteira, Opus só assinatura; divergiu → vale o Opus). Nunca VERIFICADO antes disso. Sistema › Conferência do Opus.
- **Mortos/pagos fora** (`FREE_LLM_DESLIGADOS`): cerebras, github_models, sambanova, siliconflow, wisdomgate, mistral. Chaves em `.env`/`auth.json`.

## FATOS-CHAVE (invariantes; resto sob demanda)
- **DB principal = `data/compliance.db`** (`ordens_bancarias`=OB TFE; `ob_orcamentaria_siafe`=OB SIAFE rica). **ITERJ = UG `133100`**.
- 🧭 **NÃO REINVENTAR** (gatilhos; detalhe no vault):
  1. **OB/pagamento → SEMPRE SIAFE direto, nunca o espelho TFE** (`siafe_ob_orcamentaria --por-ug`).
  2. **Relatório/dossiê = produto da casa** `reporting/inteligencia.py` + `render_html`/`html_to_pdf` — nunca .txt à mão.
  3. **Processo SEI = ARQUIVO primeiro** — `tools/sei_consultar.py` (texto+fases+fotos em `data/sei_arquivo/`) antes de browser/IA; caminho único `docs/PLAYBOOK-SEI.md`.
  4. **Duplicidade de contrato contínuo = lente de COMPETÊNCIA** (não valor): `duplicidade_competencia.py` — só a NF fecha.
  5. **Vício de licitação → catálogo canônico primeiro** `knowledge/catalogo_vicios.py` + `editais/flags.grau_flag` + `editais/escalada.recomendar()`.
  6. **Pacote completo por CNPJ = `/api/dossie/completo`**. TODO entregável passa pelo gate `reporting/neutralidade.garantir_neutro`.
  7. **Limite de fonte → `compliance_agent/limites_de_fonte.py`** ANTES de reprogramar coleta: diz o que a fonte não tem e o que já falhou (LexML/TCU respondem **200 com HTML de WAF**; PNCP não publica ata nem proposta de perdedor; DataJud só tem metadado).
  8. **Detector novo → conferir se já existe e tem caller.** `grep` por callers + `COUNT(*)` na tabela que ele consome: já houve 6 casos de "construído, testado, nunca rodado".
  9. **Reabrir caso/fornecedor/processo/órgão → segundo cérebro PRIMEIRO**: `python -m compliance_agent.cerebro_compartilhado caso "<termo>"` (ou `brain_search`/`brain_recall` do MCP `jfn-brain`). Fechou algo durável → `… lembrar --chave K --kind <kind> "<um fato>"` (mesma chave com texto novo = `supersedes`; CPF/e-mail/segredo é recusado).
  10. **Derivado velho → não rodar à mão nem criar cron novo**: o mapa é `config/propagacao.yaml`, a rotina `propagacao_ponte` da esteira (a cada 5 min) entrega os eventos e o planejador recalcula o que a fonte sujou; estado em Sistema › Propagação. Mudança que sonda nenhuma vê → `python -m compliance_agent.propagacao emitir <fonte> "<detalhe>"`.
  11. **Armazenamento → nuvem pela porta única** (`docs/ARMAZENAMENTO.md`): a VM não é depósito. Arquivo parado → `python -m compliance_agent.armazenamento guardar <arq> --classe <c>` (re-obtível: 1 cópia no Drive; insubstituível: Drive + B2/R2/MEGA, a que couber; hash conferido antes de apagar; nuvens SÓ no grátis — remotos e limites em `config/armazenamento_nuvens.json`, pré-voo recusa e escala o que estouraria). Achar: `… onde <caminho|processo|CNPJ>`; trazer: `obter()` (leitor que não acha o arquivo chama antes de concluir "não existe"). Índice único `data/armazenamento_indice.db` (cópia em `gdrive:indice/` + 1 remoto grátis). Zelador semanal `tools/zelador/zelador.py --perfil vm1|vm2|itcampo`. it-campo = cache/GPU **e a captura do SEI** (dono 15/12/2026: sem espelho na VM-2; as VMs trazem do it-campo por `texto.trazer_captura`; o zelador leva ao HD2 aos 7 dias). Fora isso, nada que as VMs precisem fica só lá. Nunca `rclone`/`rsync` avulso para "liberar espaço".
- **Enxame** (`editais_direcionamento --so-rj`) **só OFF-HOURS** — escrever no compliance.db TRAVA as rotas de leitura do painel.
- Schema/colunas · dupla numeração de UG · SIAFE-Rio 2/WAF · sweep SEI → `docs/INDEX.md` e `docs/CLAUDE-REFERENCIA-COMPLETA.md` sob demanda.

<!-- O bloco abaixo é GERADO por `npx gitnexus analyze` e regravado a cada índice novo.
     Eu havia escrito uma versão condensada aqui; o analyze acrescentou a dele por baixo e o
     custo DOBROU no arquivo que entra em todo turno. Lição: não competir com bloco gerado —
     `tools/gitnexus_enxugar.sh` (chamado pelo pre-commit) mantém o AGENTS.md como ponteiro. -->
<!-- gitnexus:start -->
# GitNexus: índice do código

O projeto está indexado como **JFN**. O grafo mostra quem chama o quê; a busca de texto não mostra.

- **Antes de editar função, classe ou método:** `impact({target: "simbolo", direction: "upstream"})`, ou
  `node .gitnexus/run.cjs impact "simbolo" --direction upstream --repo .`. Risco HIGH ou CRITICAL: avisar antes de editar.
- **`risk: UNKNOWN` não é risco baixo:** o índice não conseguiu responder. Confirmar por busca de texto antes de mudar ou apagar.
- **Antes de commitar:** `detect_changes({scope: "all"})`, ou `node .gitnexus/run.cjs detect-changes --scope all --repo .`.
  Resposta com `partial: true` ou `truncated: true` não vale como conferência: rodar de novo.
- **Renomear símbolo:** `rename`, que segue o grafo, e não localizar-e-substituir.
- **Entender fluxo ou achar quem usa:** `query({search_query: "conceito"})` e `context({name: "simbolo"})`. Texto literal: busca comum.
- **Índice velho:** `node .gitnexus/run.cjs analyze --index-only`.

Passo a passo de cada tarefa: skills `gitnexus-*` do projeto.

<!-- gitnexus:end -->
