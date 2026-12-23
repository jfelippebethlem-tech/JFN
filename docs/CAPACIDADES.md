# CAPACIDADES (gerado de capabilities.yaml — NÃO editar à mão)

Versão 2.4.0 · base HTTP `http://127.0.0.1:8000` · CLI `cd ~/JFN && PYTHONPATH=. .venv/bin/python -m`

| id | agente | tipo | rota/comando | status | quando usar |
|---|---|---|---|---|---|
| `acervo_buscar` | jfn | http | `/api/acervo/buscar` | PRONTO | 'que processos existem sobre X', 'acha o processo do contrato Y', 'processos desse CNPJ', 'onde aparece esse fornecedor' |
| `acervo_processo` | jfn | http | `/api/acervo/processo` | PRONTO | 'me conta tudo do processo N', 'quem assinou no processo', 'quanto foi pago nesse processo', 'o que ja temos desse processo' |
| `anomalias` | jfn | http | `/api/anomalias` | PRONTO | triagem de risco; 'algo estranho em X' |
| `cartel` | jfn | http | `/api/cartel` | PRONTO | conluio/cartel/combinacao; 'os concorrentes do fornecedor X tem socio em comum?' |
| `certame_indice` | jfn | http | `/api/certame/indice` | PRONTO | risco de um certame/licitacao especifica pelo nº de controle PNCP |
| `concentracao_grupo` | jfn | cli | `compliance_agent.grafo_cartel --vizinhanca <CNPJ>` | PRONTO | 'ha concentracao escondida por grupo na UG X?', 'esses concorrentes sao na verdade o mesmo grupo?', cartel oculto / concorrencia simulada numa UG |
| `conflito_doador_contrato` | lex | http | `/api/conflito` | PRONTO | 'quem me doou ganhou contrato', conflito de interesse |
| `conjunto_orgao` | jfn | http | `/api/conjunto/orgao` | PRONTO | visao de portfolio de um orgao licitante (CNPJ do orgao) |
| `conjunto_portfolio` | jfn | http | `/api/conjunto/portfolio` | PRONTO | quais orgaos tem o pior padrao de licitacao; avaliacao global do conjunto |
| `contratos_parecer` | jfn | cli | `tools/contratos_parecer.py [--max-contratos N] [--telegram]` | PRONTO | 'analise/parecer dos contratos', 'esse contrato tem aditivo/sobrepreco irregular?', 'como um tribunal de contas' |
| `cruzamento` | jfn | http | `/api/cruzamento` | PRONTO | 'cruze os dados da empresa X' |
| `dossie_completo` | jfn | http | `/api/dossie/completo` | PRONTO | dossie completo/tudo sobre uma empresa/fornecedor por CNPJ |
| `dossie_mestre` | jfn | http | `/api/dossie/mestre` | PRONTO | dossie mestre/panorama de licitacoes de um orgao ou do conjunto de orgaos |
| `editais_corpus` | jfn | cli | `tools/editais_corpus.py [--limite N]` | PRONTO | 'atualizar editais', 'baixar editais da prefeitura' |
| `editais_direcionamento` | jfn | cli | `tools/editais_direcionamento.py [--clausulas] [--clusters] [--max-candidatas N]` | PRONTO | 'ha direcionamento nos editais?', 'compare os editais de X', 'quais exigencias reduzem competitividade' |
| `emendas_coletar` | jfn | cli | `tools/emendas_coletar.py [--anos 2019 ... 2026]` | PRONTO | 'atualizar emendas', 'coletar emendas do deputado X / destino Y' |
| `emendas_pericia` | jfn | cli | `tools/emendas_pericia.py [--telegram] [--sem-pdf]` | PRONTO | 'pericia/analise das emendas', 'quais emendas suspeitas' |
| `imprensa_orgaos` | jfn | http | `/api/imprensa/orgaos` | PRONTO | 'o que saiu na imprensa sobre a Fundacao Saude', 'noticias da SEEDUC', 'escandalo', 'operacao' |
| `lai_prazos` | jfn | http | `/api/lai/prazos` | PRONTO | 'quais LAI estao vencendo', 'cobrar resposta do e-SIC' |
| `lai_requerimento` | jfn | http | `/api/lai/gerar` | PRONTO | 'pede a integra do processo X', 'faz um pedido LAI', 'requerimento de informacao', 'e-SIC', 'quero os documentos desse contrato' |
| `lentes_cruzadas` | jfn | http | `/api/lentes` | PRONTO | priorizar fila de apuracao; 'quais empresas acendem em mais de um detector' |
| `lentes_municipais` | jfn | http | `/api/lentes` | PRONTO | risco na contratacao MUNICIPAL do Rio; 'o que a Prefeitura pagou fora da curva'; competencia TCM-RJ |
| `listar_ugs` | jfn | http | `/api/ugs` | PRONTO | '/ug', 'quais os codigos/nomes dos orgaos/UGs', 'listar UGs', 'qual o codigo da SEEDUC', 'que orgaos existem', ANTES de pedir o /orgao quando nao se sabe o codigo |
| `missao_autonoma` | jfn | http | `/api/hermes/missao` | PRONTO | pedido complexo/aberto |
| `missao_estado` | jfn | http | `/api/hermes/estado` | PRONTO | 'qual a missao', 'como esta o hermes/auditor', antes de trabalhar/parar |
| `missao_parar` | jfn | http | `/api/hermes/parar` | PRONTO | 'para/pare a missao', 'cancela a auditoria autonoma' |
| `missao_trabalhar` | jfn | http | `/api/hermes/trabalhar` | PRONTO | 'trabalha na missao', 'continua a auditoria' (pedido EXPLICITO do dono) |
| `nucleo_pericia` | jfn | http | `/api/nucleo/comando` | PRONTO | 'pericia a empresa X / OB Y', 'veredito confirmado/descartado', 'placar do nucleo', 'essa empresa e fantasma/laranja?', 'fantasma cnpj X', 'fases da contratacao', 'como foi o certame <n PNCP>?' |
| `pcrj_dossie_comissionados` | jfn | cli | `tools/pcrj_finalizar.py` | PRONTO | 'dossie dos comissionados', 'relatorio completo dos gabinetes', 'finaliza o sweep da camara' |
| `pcrj_emergencias` | jfn | http | `/api/pcrj/emergencias` | PRONTO | 'emergencias da prefeitura', 'dispensa emergencial para o mesmo fornecedor', 'quem ganhou emergencia sendo incumbente' |
| `pcrj_fantasmas` | jfn | http | `/api/pcrj/fantasmas` | PRONTO | 'servidores fantasmas na prefeitura/camara', 'quem tem sinal de fantasma', 'faixa forte de fantasma' |
| `pcrj_gastos_achados` | jfn | http | `/api/pcrj/gastos_achados` | PRONTO | 'quais os achados de gastos da prefeitura', 'me mostra o fracionamento da PCRJ agora' |
| `pcrj_gastos_coletar` | jfn | cli | `tools/pcrj_gastos_coletar.py [--ini AAAAMMDD --fim AAAAMMDD]` | PRONTO | 'atualizar gastos/contratos da prefeitura do Rio' |
| `pcrj_pericia_gastos` | jfn | cli | `tools/pcrj_pericia_gastos.py [--telegram] [--sem-pdf]` | PRONTO | 'pericia dos gastos da prefeitura', 'fracionamento na PCRJ' |
| `pericia_bateria` | jfn | http | `/api/pericia/bateria` | PRONTO | 'a pericia esta funcionando?'; decidir QUAL captura priorizar; entender por que o placar nao confirma nada |
| `pericia_beneficios` | jfn | cli | `tools/pericia_beneficios_run.py [--doc camara|prefeitura|consolidado|socios|todos] [--telegram]` | PRONTO | 'pericia de beneficios', 'nomeado/servidor recebendo bolsa familia/BPC', 'quem do gabinete/da prefeitura recebe beneficio', 'socio de fornecedor com beneficio', 'quem e nomeado nesses cruzamentos' |
| `ppp_dossie` | jfn | http | `/api/ppp` | PRONTO | 'dossie/pericia da PPP X', 'a PPP do Souza Aguiar', 'concessao/parceria publico-privada da prefeitura' |
| `ppp_triagem` | jfn | http | `/api/ppp/triagem` | PRONTO | 'triagem das PPPs', 'quais PPPs/concessoes da prefeitura tem risco', 'lista as PPPs em lote' |
| `processo_360` | jfn | http | `/api/processo` | PRONTO | 'avalie o processo X inteiro', 'o que ha de errado no processo SEI Y', 'cada fase e despacho do processo' |
| `processo_360_avaliar` | jfn | http | `/api/processo/avaliar` | PRONTO | quando GET /api/processo devolver 404 (ainda nao avaliado) |
| `quadro_ilicito` | jfn | http | `/api/pericia/ilicitos` | PRONTO | 'quais casos tem indicio de improbidade?', 'casos de corrupcao', 'casos mais fortes', 'o que falta provar no processo X', 'irregularidades graves da empresa Y' |
| `reincidencia_fornecedor` | jfn | http | `/api/pericia/reincidencia` | PRONTO | 'a empresa X repete problema?', 'quem repete irregularidade', 'fornecedores reincidentes', 'mesmo erro em varios processos' |
| `relacoes` | jfn | cli | `compliance_agent.relacoes "<CNPJ | nome do socio | UG>"` | PRONTO | 'onde a empresa/socio X se relaciona', 'que empresas tem socio em comum com Y', 'quem sao os fornecedores ligados na UG Z', rede societaria de um alvo |
| `relatorio_inteligencia` | jfn | http | `/api/relatorio/inteligencia` | PRONTO | CNPJ sozinho na mensagem; nome de empresa sozinho; 'relatorio/auditoria/due diligence/dossie de <empresa>'; 'analisa a empresa X'; 'quem e o CNPJ Y' |
| `relatorio_orgao` | jfn | http | `/api/relatorio/orgao` | PRONTO | auditoria de orgao/UG/secretaria |
| `responsaveis_processo` | jfn | http | `/api/responsaveis` | PRONTO | 'quem e o fiscal do processo X', 'quem assinou', 'quem autorizou', 'ordenador de despesas do SEI Y', '/responsaveis' |
| `rodizio` | jfn | http | `/api/rodizio` | PRONTO | rodizio/revezamento de vencedores; 'a UG X tem fornecedores que se alternam no 1o lugar?' |
| `sei_acatamento` | jfn | http | `/api/sei/acatamento` | PRONTO | os pareceres juridicos/controladoria foram atendidos no processo X? |
| `sobrepreco` | lex | http | `/api/sobrepreco` | PRONTO | 'esta caro?', superfaturamento, R4 |
| `sobrepreco_interno` | lex | cli | `compliance_agent.precos_extract` | PRONTO | 'esse item esta caro comparado a outros orgaos?', dispersao de preco unitario do mesmo produto sem precisar de CATMAT/mercado, complemento interno ao /sobrepreco |
| `tac_recorrente` | jfn | http | `/api/doerj/tac_recorrente` | PRONTO | 'quem recebe por TAC', 'ajuste de contas', 'pagamento sem contrato', 'FSERJ paga sem licitacao' |
| `bond_captura` | bond | cli | `desktop: telegram /capturar (poller) ou captura_nodriver.py` | ONDA 0 | ver quem curtiu posts do IG / leaderboard de engajamento do gabinete; SO no desktop residencial, NUNCA na VM (= ban) |
| `cruzador` | jfn | cli | `bash tools/cruzador.sh` | PRONTO | rotina automatica noturna; acionar a mao so p/ recruzar apos coleta grande |
| `enriquecer_socios` | jfn | cli | `tools.enriquecer_socios_ob` | PRONTO | apos novo sweep |
| `siafe_atualizar` | jfn | http | `/api/siafe/atualizar` | PRONTO | 'atualize o SIAFE' |
| `siafe_codigo_mfa` | yoda | cli | `compliance_agent.siafe_coord mfa <CODIGO> | livre | ocupado | pedido` | PRONTO | 'siafe codigo XXXX', código sozinho logo após o pedido do coletor, 'liberei o siafe', 'vou usar o siafe' |
| `siafe_coletar_ug` | jfn | cli | `compliance_agent.siafe_runner ug <UG> [ANO]` | PRONTO | backfill de UG |
| `siafe_stats` | jfn | http | `/api/siafe/stats` | PRONTO | 'quantas OBs temos', 'status/cobertura da coleta SIAFE', 'quanto ja coletamos', 'o SIAFE esta em dia' |
| `siafe_status` | jfn | http | `/api/siafe/status` | PRONTO | 'o SIAFE esta coletando agora?', 'tem sweep rodando?', 'a coleta esta ativa?' |
| `sweeps_status` | jfn | http | `/api/sweeps/status` | PRONTO | 'como esta o sweep', 'o sweep do SEI/dados esta funcionando', 'a coleta continua esta rodando', 'quantos processos SEI ja foram lidos' |
| `beneficiario_final` | jfn | http | `/api/osint/beneficiario_final` | PRONTO | 'quem esta por tras da empresa X', 'quem e o dono real', 'beneficiario final do CNPJ Y', 'o socio e outra empresa, sobe mais' |
| `consultar_diario` | jfn | http | `/api/diario` | PRONTO | 'saiu no diario oficial de X?', publicacao/extrato de contrato municipal |
| `consultar_empresa` | jfn | http | `/api/empresa` | PRONTO | 'dados da empresa X', socios de um CNPJ |
| `consultar_idoneidade` | lex | http | `/api/idoneidade` | PRONTO | 'a empresa X esta sancionada?', PEP |
| `consultar_leaks` | jfn | http | `/api/leaks` | PRONTO | 'aparece nos Panama/Pandora Papers?' |
| `consultar_links` | jfn | http | `/api/links` | PRONTO | 'onde mais pesquisar sobre X', aprofundar DD |
| `consultar_ownership` | jfn | http | `/api/ownership` | PRONTO | vinculo societario cross-jurisdicao |
| `doador_contrato_qsa` | lex | http | `/api/doador_contrato` | PRONTO | 'algum socio do fornecedor X financiou campanha?', conflito doador-fornecedor pela via QSA |
| `dossie` | jfn | http | `/api/dossie` | PRONTO | 'monte um dossie sobre X', 'dossie do CNPJ Y' (pacote completo: painel 360 + due diligence + Lex) |
| `grafo_ftm` | jfn | http | `/api/grafo/ftm` | PRONTO | 'exporte a rede de X p/ FtM/Aleph' |
| `grafo_poder` | jfn | http | `/api/grafo` | PRONTO | 'quem esta ligado a X', 'a N saltos do deputado Y com contrato' |
| `historico_socio` | jfn | http | `/api/osint/historico_socio` | PRONTO | 'de quais empresas fulano e/foi socio', 'historico societario da pessoa X' |
| `investigar_web` | jfn | http | `/api/compliance/investigar` | PRONTO | 'pesquise na web sobre X', 'noticias recentes de X', 'atividade publica/aparicoes na midia de X', 'o que saiu sobre X', monitoramento diario de uma pessoa |
| `parentesco_qsa` | jfn | http | `/api/osint/parentesco` | PRONTO | 'os socios sao parentes?', 'tem familia no quadro da empresa X', 'nepotismo societario' |
| `trocas_societarias` | jfn | http | `/api/osint/trocas_societarias` | PRONTO | 'trocaram de socio depois de ganhar a licitacao?', 'mudanca no quadro perto do contrato' |
| `vinculo_na_data` | jfn | http | `/api/osint/vinculo_na_data` | PRONTO | 'ele ja era socio na data do certame', 'quando entrou/saiu da sociedade', 'o vinculo existia em <data>' |
| `busca_juridica` | lex | cli | `compliance_agent.collectors.lexml_fetcher --termo "<TERMO>"` | PRONTO | 'qual a lei sobre...', jurisprudencia |
| `buscar_direcionamento` | lex | http | `/api/sei/direcionamento` | PRONTO | 'ache editais restritivos na UG X' |
| `consultar_pncp` | lex | http | `/api/pncp` | PRONTO | analisar licitacao SEM SEI; editais por UF/orgao/fornecedor; preventivo (abertos) |
| `instrumento_mandato` | lex | http | `/api/mandato/minuta` | PRONTO | 'faca um requerimento sobre esse contrato' |
| `ler_processo_sei` | lex | cli | `tools.sei_reader "<NUMERO>"` | PRONTO | ler/analisar um processo SEI especifico. FORMATO do numero: 'SEI-UUUUUU/NNNNNN/AAAA' (ex.: SEI-070002/008633/2022) ou 'E-NN/NNN/AAAA' (ex.: E-12/345/2026) — unidade/sequencial/ano. Aceita com ou sem o prefixo SEI-. |
| `parecer_juridico` | lex | cli | `compliance_agent.lex "<empresa|cnpj>"` | PRONTO | 'tem direcionamento?', parecer |
| `radar_status` | jfn | http | `/api/radar/status` | PRONTO | 'o que voce monitora', 'teve alerta hoje' |
| `vigiar` | jfn | http | `/api/radar/vigiar` | PRONTO | '/vigiar <cnpj|ug|nome>' |
| `agenda_jobs` | jfn | http | `/api/agenda` | PRONTO | 'como estao os jobs/sweeps/agenda', 'o que roda quando', 'algum job falhou/parado' |
| `memoria` | jfn | http | `/api/memoria` | PRONTO | 'o que voce aprendeu', consolidar memoria |
| `pcrj_saude` | jfn | http | `/api/pcrj/saude` | PRONTO | 'os pipelines da prefeitura estao rodando?', 'o que parou', 'saude do SEI municipal', 'por que nao chegou dado novo' |
| `serie_societaria` | jfn | http | `/api/osint/serie_societaria` | PRONTO | 'desde quando temos historico societario', 'a serie cobre 2024?', antes de afirmar que alguem nao era socio |
| `skill_detalhe` | yoda | cli | `telegram /skill <id>` | PRONTO | 'como funciona a skill X', detalhe de uma capacidade |
| `skills` | yoda | cli | `telegram /skills [filtro]` | PRONTO | 'o que voce sabe fazer', 'quais skills', 'capacidades' |
| `skills_reload` | yoda | cli | `telegram /skills_reload` | PRONTO | apos editar o YAML na VM |
| `skills_sync` | yoda | cli | `telegram /skills_sync` | PRONTO | apos git push do repo |
| `skills_validate` | yoda | cli | `telegram /skills_validate` | PRONTO | antes de sync/reload, sanidade do contrato |
| `status_jfn` | jfn | http | `/status` | PRONTO | diagnostico |
| `trace` | jfn | http | `/api/trace/{correlation_id}` | ONDA 0 | debug |

> Regra do roteador: o Yoda só chama `id` com status **PRONTO**. Fora do registro = erro explícito ('não tenho ferramenta para isso'), nunca invenção.
