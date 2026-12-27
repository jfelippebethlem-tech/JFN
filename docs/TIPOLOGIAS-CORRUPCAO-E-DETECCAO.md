# Tipologias de corrupção e irregularidade × como o JFN detecta

**Versão:** 1.3 · 05/12/2026 (§10 ideias novas medidas no dado · §6 livros e doutrina · §7 casos do RJ · §8 lei 8.666 × 14.133 · §9 dúvidas abertas) · pedido do dono (5/12): «pesquise as principais formas de corrupção e irregularidades nos
contratos e licitações e no serviço público, depois pense em como nosso sistema pode identificar»
**Esfera:** controle externo (TCE-RJ / ALERJ). Sinal de alerta = **indício**, nunca acusação; presunção de regularidade;
INDISPONÍVEL ≠ 0; CPF mascarado.

> **Leitura rápida.** O JFN cobre bem o **ciclo da contratação** (50 vícios catalogados, ~70 detectores, 12 regras
> de perícia) e boa parte do **pessoal** (folha, parentesco, acúmulo, sócio-servidor). As lacunas reais estão em
> **(i)** sinais de tempo e de lance do certame (R015, R024, R052, R060–R062 da OCP), **(ii)** receita e patrimônio
> (renúncia fiscal, desapropriação, precatório, imóveis), **(iii)** frota/combustível e publicidade, e **(iv)**
> desvio de remuneração de gabinete («rachadinha»), que só tem sinais indiretos e fracos em dado público.

---

## 1. Referenciais usados

| # | Referencial | O que traz |
|---|---|---|
| 1.1 | TCU — *Referencial de Combate a Fraude e Corrupção*, 2ª ed., set/2018 | prevenção → **detecção (sinais de alerta)** → investigação → correção → monitoramento |
| 1.2 | Open Contracting Partnership — *Red flags in public procurement*, 2024 (73 indicadores R001–R073, OCDS) e biblioteca **Cardinal** | sinal calculável por fase, com fórmula |
| 1.3 | ACFE — árvore da fraude ocupacional; triângulo da fraude | corrupção (conflito, propina, extorsão), apropriação de ativos, fraude de demonstrações |
| 1.4 | OCDE — Diretrizes para combater o conluio em licitações (2009/2012); Revisão de Integridade do Brasil (2025) | padrões de cartel: rodízio, cobertura, supressão, divisão de mercado |
| 1.5 | Lei 14.133/2021 (arts. 74, 75, 125, 141, 337-E a 337-P do CP), Lei 8.666/1993, Lei 4.320/1964, Lei 8.429/1992, Lei 12.846/2013, Lei 13.019/2014, SV 13 do STF | tipicidade administrativa e o rito violado |
| 1.6 | CGU — Programa de Fiscalização em Entes Federativos (sorteios), estudos sobre emendas e transferências | padrões de desvio em transferências e municípios |

Fontes: [TCU — Referencial (texto integral, CGU)](https://repositorio.cgu.gov.br/bitstream/1/33149/11/Referencial_integridade_TCU.pdf) ·
[TCU — mecanismos de detecção](https://portal.tcu.gov.br/imprensa/noticias/conheca-os-mecanismos-indicados-pelo-tcu-para-deteccao-de-fraude-e-corrupcao) ·
[OCP — Red flags 2024 (PDF)](https://open-contracting.org/wp-content/uploads/2024/12/OCP2024-RedFlagProcurement-1.pdf) ·
[OCP — Cardinal](https://www.open-contracting.org/2024/06/12/cardinal-an-open-source-library-to-calculate-public-procurement-red-flags/) ·
[OCDE — Revisão de Integridade do Brasil 2025](https://www.oecd.org/pt/publications/2025/10/oecd-integrity-review-of-brazil-2025_4ccf6d1f/full-report/strengthening-a-whole-of-society-approach-to-public-integrity-in-brazil_5763c4ad.html) ·
[DNIT — métodos de detecção de fraude](https://www.gov.br/dnit/pt-br/assuntos/integridade/coordenacao-geral-de-integridade/MetodosDetecodeFraude.pdf)

**Legenda de cobertura** (medida no código em 05/12/2026, não presumida):
✅ detector/regra dedicado · 🟡 parcial (sinal existe mas incompleto, ou só na perícia/LLM) · ⛔ lacuna

---

## 2. Contratação pública — por fase

### 2.1 Planejamento e escolha do procedimento

| Tipologia | Sinal de alerta | Dado | JFN | Onde |
|---|---|---|:-:|---|
| Especificação dirigida / marca | descrição casa com um só fabricante; exigência sem justificativa técnica (OCP R007) | edital, TR | ✅ | `p1_especificacao_dirigida` |
| Orçamento de fachada | cotações do mesmo grupo, mesmas datas/formatos (R016) | SEI (mapa de preços), QSA | ✅ | `p2_cotacoes_combinadas`, `preco_de_fonte_unica_interessada`, `cobrado_igual_a_propria_cotacao`, `cotacoes_diferenca_fixa` |
| Sobrepreço na estimativa | preço unitário × PNCP/painel de preços (R017) | PNCP, SIGA | ✅ | `p3_sobrepreco`, `verificar_precos_pncp`, `item_acima_de_todas_as_cotacoes` |
| Fracionamento | mesmo objeto em contratações distintas abaixo do limite (R002, R011, R055) | SIGA, SIAFE | ✅ | `p4_fracionamento` |
| Emergência fabricada | emergência recorrente, por desídia, para o incumbente | SEI, SIGA | ✅ | `p5_emergencia_fabricada` |
| Contratação direta indevida | dispensa/inexigibilidade sem os requisitos (R010, R013, R049) | SIGA, DOERJ | ✅ | `p6_direta_indevida`, `p7_direta_de_risco`, `inexigibilidade_bem_comum` |
| Shows, eventos, patrocínio | inexigibilidade por «empresário exclusivo» de ocasião | DOERJ, SEI | ✅ | `p7_direta_de_risco` |
| Planejamento de fachada | DFD/ETP/TR genéricos, copiados | SEI | 🟡 | catálogo `planejamento_fachada` (perícia/LLM) |
| **Pé na porta** | compra pequena inicial seguida de compras muito maiores do mesmo fornecedor (R052) | SIAFE (OB por credor/UG), SIGA | ⛔ | — |
| Credenciamento dirigido | credenciamento com 1 credenciado ou requisito sob medida | DOERJ, SEI | ⛔ | — |

### 2.2 Edital e publicidade

| Tipologia | Sinal | Dado | JFN | Onde |
|---|---|---|:-:|---|
| Barreira de habilitação | exigência desproporcional (R006); faturamento mínimo; atestado único; recorte geográfico | edital | ✅ | `e1_barreira`, `e7_clausula_restritiva` |
| Prazo/publicidade mínimos | prazo legal no limite, publicação só no mínimo (R003, R004, R014) | edital, DOERJ, PNCP | ✅ | `e2_prazos` |
| Lote-pacote | agregação anticompetitiva | edital | ✅ | `e3_lote_pacote` |
| Visita técnica como filtro | visita obrigatória, datas únicas | edital | ✅ | `e4_visita_tecnica` |
| Edital iterado / republicação dirigida | republicações até restar um | edital, PNCP | ✅ | `e5_edital_iterado` |
| Pontuação dirigida | critérios subjetivos/peso no que só um tem (R021) | edital | ✅ | `e6_pontuacao_dirigida` |
| Deserto/fracassado → direta | licitação vazia seguida de contratação direta (R054) | PNCP, SIGA | ✅ | `e8_deserto_dirigido` |
| Documento-chave indisponível | edital/ETP/contrato não publicado (R001, R005, R063) | PNCP | 🟡 | captura registra a lacuna; não vira indicador próprio |
| Impugnações e representações | certame com impugnação/representação ao TCE (R020, R039) | PNCP, TCE-RJ | ⛔ | — |

### 2.3 Julgamento (conluio e manipulação)

| Tipologia | Sinal | Dado | JFN | Onde |
|---|---|---|:-:|---|
| Rodízio de vencedores | vitórias alternadas no mesmo nicho (R057) | PNCP, TCE-RJ | ✅ | `j1_cartel` |
| Propostas de cobertura | perdedores sempre acima, por margem fixa (R022, R023, R025) | atas | ✅ | `j2_propostas_cobertura` |
| Desconto irrisório / anômalo | desconto ≈ 0 recorrente; ou inexequível (R031, R058) | atas, PNCP | ✅ | `j3_desconto_anomalo` |
| Supressão de propostas | licitante único recorrente; desistências (R018, R019, R027) | atas | ✅ | `j4_supressao_propostas` |
| Digitais compartilhadas | mesmo IP, e-mail, telefone, endereço, sócio (R032, R033, R042, R044) | atas, QSA, Receita | ✅ | `j5_digitais_compartilhadas`, `rede_fachada` |
| Propostas gêmeas | planilhas derivadas, erros idênticos (R041) | SEI | ✅ | `j9_propostas_gemeas` |
| Subcontratação cruzada | perdedor vira subcontratado (R070, R071, R072) | SEI, contratos | ✅ | `j6_subcontratacao_cruzada` |
| Inabilitação seletiva | só os concorrentes caem; o menor preço inabilitado (R035–R038) | atas | ✅ | `j7_inabilitacao_seletiva` |
| Atestado cruzado | atestado emitido pelo próprio grupo | SEI, QSA | ✅ | `j_atestado_cruzado` |
| Benford nos preços | distribuição anômala de dígitos (R029) | atas, planilhas | ✅ | `x12_benford_quantitativos` |
| **Lances e tempo do pregão** | lance vencedor colado no 2º (R024); mesma ordem de envio (R034); lance tardio vence (R030); preços idênticos (R028) | log de lances do pregão (Compras.gov/SIGA) | ⛔ | dado de lance ainda não coletado |
| **Tempo de decisão** | abertura→julgamento longo (R015); homologação→assinatura longa (R060); decisão relâmpago/eterna (R061, R062) | PNCP (datas) | ⛔ | datas existem; indicador não |

### 2.4 Perfil do contratado

| Tipologia | Sinal | Dado | JFN | Onde |
|---|---|---|:-:|---|
| Empresa de fachada / laranja | sede inexistente, sem funcionários, capital ínfimo, sem rastro na web (R045, R047) | Receita, Street View, web | ✅ | `c_fachada`, `fachada_*`, `verificacao_endereco` |
| Sancionada contratada | CEIS/CNEP/TCE à época do contrato ou do pagamento (R046) | CEIS, CNEP, TCE-RJ | ✅ | `c7_sancionada_contratada`, `pago_a_sancionado`, `sancao_abrangencia` |
| Servidor no QSA | sócio é servidor/comissionado (R043) | QSA × folhas | ✅ | `c8_servidor_socio`, `socio_na_folha` |
| Vínculo político | sócio doador/filiado/candidato ligado à autoridade | TSE, filiação | ✅ | `c6_vinculo_politico`, `nomeados_candidatos` |
| CNAE incompatível / fornecedor «faz-tudo» | objeto fora do CNAE; objetos heterogêneos (R048) | Receita, SIGA | 🟡 | catálogo `cnae_incompativel`; heterogeneidade não medida |
| Concentração de mercado | fatia alta do comprador/nicho (R040, R050, R051) | SIAFE, SIGA | 🟡 | `secid` por grupo econômico; sem HHI por UG/nicho |
| Pagamento por TAC/indenização | contrato vencido pago por TAC | SIAFE, DOERJ | ✅ | `c9_tac_fornecedor` |
| Porta giratória | ex-servidor vira sócio/gestor de contratada logo após sair | folha histórica × QSA série | 🟡 | `socio_na_folha` + `socios_serie_historica` (sem janela temporal dedicada) |

### 2.5 Execução, liquidação e pagamento

| Tipologia | Sinal | Dado | JFN | Onde |
|---|---|---|:-:|---|
| Aditivo excessivo / qualitativo | acréscimo acima de 25/50%; objeto descaracterizado (R064, R066, R069) | SIGA, TCE-RJ, SEI | ✅ | `x1`, `x11`, `x10`, padrões `_aditivos_comum` |
| Prorrogação perpétua | prorrogações além do prazo legal | SIGA | ✅ | `x2_prorrogacao_perpetua` |
| Jogo de planilha | itens subcotados suprimidos, sobrecotados acrescidos (R065, R066) | planilhas, aditivos | ✅ | `x5_jogo_planilha`, `x9_supressao_abusiva` |
| Reequilíbrio indevido | reequilíbrio sem fato imprevisível | SEI | ✅ | `x7_reequilibrio_indevido` |
| Aditivo retroativo | assinado após o fim da vigência | SIGA | ✅ | `x8_aditivo_retroativo` |
| Pagamento acima do contratado | OB > valor do contrato (R068) | SIAFE × SIGA | ✅ | `pericia_regras` R_OB_CONTRATO, `x3_execucao_financeira` |
| Entrega fantasma / atesto de fachada | atesto sem lastro; atesto antes do período; OB antes da entrega (R067, R073) | SEI, SIAFE | ✅ | `x6_entrega_fantasma`, `atesto_antes_do_periodo`, `ob_antes_da_entrega`, `diario_de_obra_copiado`, fotos |
| Pagamento sem empenho / fora do SIAFE | despesa sem prévio empenho | SIAFE | ✅ | `despesa_sem_previo_empenho`, `compra_fora_do_siafe` |
| Quebra da ordem cronológica | credor pago fora da fila (art. 141, L14.133) | SIAFE | ✅ | `ordem_cronologica_siafe` |
| Despesa de exercício anterior recorrente | DEA como rotina (despesa sem cobertura) | SIAFE | ✅ | `dea_recorrente` |
| Pagamento duplicado | mesma competência paga duas vezes (exclui «Erro no Pagamento» reemitido) | SIAFE | ✅ | duplicidade por competência |
| Mesma nota paga em duas prestações de contas | nota, CNPJ e valor iguais em dois processos, com datas diferentes | SEI (relação de pagamentos) | ✅ | `nota_paga_em_dois_processos` |
| Pagamento a CNPJ diferente do contratado | cessão de crédito/sub-rogação não averbada | SIAFE × SIGA | ✅ | `coerencia_valores`, `x13_sub_rogacao` |
| Retenções não feitas | ISS/INSS declarado retido e não retido | NF, SIAFE | ✅ | `detector_iss_retido`, `iss_declarado_retido_nao_retido` |
| Carona abusiva | adesão acima do limite; aderente vedado | ARP, SIGA | ✅ | `x4_carona_abusiva`, padrões de carona |
| Sanção contratual não aplicada | atraso/inexecução sem multa, glosa ou rescisão | SEI | 🟡 | perícia X7 (IMR/glosa) — só pelo LLM |
| Garantia não exigida / não executada | contrato sem garantia; sinistro sem execução | SEI | ⛔ | — |
| Restos a pagar manipulados | inscrição/cancelamento para fechar o exercício | SIAFE | 🟡 | `screen_fim_de_exercicio`; sem indicador de RP processado cancelado |

---

## 3. Serviço público além da contratação

| Tipologia | Sinal | Dado | JFN | Onde |
|---|---|---|:-:|---|
| Nepotismo (SV 13) direto e cruzado | parente da autoridade nomeado na mesma pessoa jurídica | folhas, DOERJ, QSA | ✅ | `parentesco`, `lex_conflito`, `conflito_pessoal_view` (prevalência do sobrenome decide) |
| Acúmulo ilegal de cargos | mesmo CPF em vínculos incompatíveis / carga horária impossível | folhas (Estado, PCRJ, TJ, MP, DP) | ✅ | `acumulo_cargos`, `folha_*` |
| Funcionário fantasma | vínculo sem lastro de exercício | folha × frequência | 🟡 | só sinais indiretos (acúmulo, endereço distante, outra atividade); frequência não é pública |
| Benefício a falecido / inelegível | pagamento após óbito; renda incompatível | benefícios × óbito/QSA | ✅ | `pericia_beneficios`, `beneficios_sociais`, `pericia_socios_beneficio` |
| Comissionado candidato / cabo eleitoral | nomeado em ano eleitoral que é candidato/doador | folha × TSE | ✅ | `comissionados_candidatos`, `candidato_x_folha` |
| **Desvio de remuneração de gabinete («rachadinha»)** | assessor que doa ao titular; saques e depósitos fracionados; patrimônio incompatível | bancário/fiscal (sigiloso); TSE doações (público) | ⛔ | só o recorte público é viável: **assessor × doação ao titular** — indício fraco, nunca conclusivo |
| OS/OSC — contrato de gestão | quarteirização; gestor recebe da OSC; execução = limiar | MROSC, SEI, SIAFE | ✅ | `gestor_recebe_da_osc`, `mrosc_*`, `os_panorama` |
| Emendas parlamentares | destino concentrado; executor ligado ao autor | portal de emendas, SIAFE | 🟡 | `emendas_pericia`, `dossie_emendatio` (cobertura do RJ parcial) |
| Diárias e passagens | volume atípico por servidor; fim de semana | SIAFE (natureza 3390.14/33) | 🟡 | lidas no SIAFE; sem indicador |
| Locação de imóvel | dispensa (art. 74 V) de imóvel de agente/parente; aluguel acima do mercado | DOERJ, SIGA, cartório | 🟡 | menções; sem detector |
| **Renúncia de receita** | incentivo fiscal sem contrapartida; beneficiário ligado | SEFAZ-RJ, TCE-RJ (auditorias de benefícios fiscais) | ⛔ | — |
| **Desapropriação / precatório** | laudo superavaliado; fura-fila de precatório | DOERJ, TJRJ | ⛔ | — |
| **Frota e combustível** | consumo incompatível com a frota; abastecimento fora de rota | SIGA, cartão-combustível (não público) | ⛔ | — |
| **Publicidade institucional** | agência subcontrata veículos ligados; bonificação de volume retida | SIGA, SEI | ⛔ | — |

---

## 4. Plano para as lacunas — ordem por (valor × dado já em casa)

| # | Lacuna | Indicador proposto | Dado | Esforço | Por quê primeiro |
|---|---|---|---|:-:|---|
| 4.1 | Pé na porta (R052) — ✅ **feito 5/12** (`e10.r052_pe_na_porta`) | 2 primeiros contratos do fornecedor na unidade: 2º ≥ 3,66× o 1º (Tukey); INDICIO se o 1º foi direto e o 2º veio em ≤ 365 dias | TCE-RJ + forma do SIGA | baixo | rodado na base: 131 achados (38 INDICIO, 93 INCERTO), conferidos |
| 4.2 | Tempo de decisão (R015, R060–R062) | z-score por modalidade/UG das datas abertura→homologação→assinatura | PNCP (já coletado) | baixo | datas já existem; só falta a régua |
| 4.3 | Concentração (R040, R050, R051) | HHI por UG × nicho (CATMAT/CATSER) por ano | SIAFE, SIGA | baixo | separa o «grande» do «dominante» |
| 4.4 | Fornecedor faz-tudo (R048) | nº de nichos distintos por CNPJ × porte | SIGA | baixo | complementa a fachada |
| 4.5 | Sanção contratual não aplicada | atraso medido (SEI/OB) sem ato de multa/glosa | SEI, SIAFE | médio | tira do LLM o que é regra |
| 4.6 | Porta giratória | saída da folha → entrada no QSA da contratada da mesma UG em ≤ 24 meses | folha histórica, QSA série | médio | dados já em casa |
| 4.7 | Impugnações/representações (R020) | certame com impugnação/representação × resultado | PNCP, TCE-RJ | médio | sinal barato e forte |
| 4.8 | Lances do pregão (R024, R028, R030, R034) | coletar log de lances do SIGA/Compras | SIGA (coleta nova) | alto | o sinal de cartel mais forte da literatura |
| 4.9 | Renúncia de receita | beneficiário × doações/vínculos; contrapartida declarada × medida | SEFAZ-RJ, TCE-RJ | alto | grande valor, dado fora de casa |
| 4.10 | Assessor × doação ao titular | doação de comissionado do gabinete ao titular, por ciclo | TSE × folha ALERJ | médio | **indício fraco**: só como contexto, nunca grau 2 |

**Medido em 5/12/2026 — o que NÃO fecha com o dado de casa (e o que falta):**

| # | Bloqueio medido | O que destrava |
|---|---|---|
| 4.2 | `tcerj_licitante` (datas de homologação) cobre só **91 municípios** — o Estado não está; no SIGA, `data_public_doerj` repete `vig_inicio` em 72% (15.130/20.864): não é data independente de publicação; vigência antes da assinatura só em 9 de 7.989 | coletar do PNCP as datas do certame do Estado (abertura de propostas, encerramento, homologação) — coleta nova. **Coletor pronto 5/12** (`tools/pncp_datas_certame.py`, 3.343 compras do Estado, retomável); PNCP em 503 na madrugada de 5/12, coleta roda quando a fonte voltar |
| 4.4 | o classificador de nicho por palavra-chave deixa **66,6% dos contratos (64,9% do valor) em «OUTROS»**: contar nichos por CNPJ fabricaria o sinal | taxonomia de objeto (CATMAT/CATSER por item, via PNCP/SIGA itens) antes de medir |
| 4.6 | folha do Executivo (`gesperj_estado`) só de **05/2026 a 11/2026**; histórico só Defensoria (2016–2025) e TJ (2024–2026) | série histórica da folha do Executivo (Portal da Transparência RJ) — sem ela «saiu da folha» não é observável |
| 4.7 | `decisoes_tce` está **vazia** (0 linhas); no DOERJ (01–12/2026), 583 atos citam «impugna», 261 perto de termo de licitação, mas quase todos são ruído (delegação de competência «aprovar e impugnar prestações de contas», concurso, auto de infração). Com certame + CNPJ e sem esse ruído, sobram **6 atos** (3 de suspensão de sessão), **nenhum** com nº SEI | impugnações e recursos por compra no PNCP/SIGA (o edital registra, o DOERJ não), ou acórdãos do TCE-RJ coletados — sem isso a taxa seria do que se publica, não do que acontece |
| 4.10 | assunto eleitoral: pela regra da casa, nada de eleição entra no repositório do JFN (que é público) | se o dono pedir, fora do repo, como contexto — nunca grau 2 |

**Regras que valem para todos:** cada indicador novo entra no `catalogo_vicios` (id, fase, norma, hipótese inocente),
com teste de calibração no dado real (taxa de falso positivo medida, não presumida), e só sai do «sombra» com
controle positivo. Indicador agregado nunca vira acusação individual.

---

## 5. Como cada sinal vira prova (o caminho no JFN)

1. **Detector (E10)** marca o sinal com hipótese inocente → 2. **Perícia (E11)** lê os autos com a ficha oficial
(SIGA, TCE-RJ, OB+NL, família) e confirma ou afasta (R9) → 3. **Regras determinísticas** (`pericia_regras`) fecham o
que é conta → 4. **Grau 2 só com prova direta** (R10) → 5. Dossiê/requerimento na esfera de controle externo
(ressalva · determinação · glosa · débito · multa · representação).

---

## 6. Bibliografia brasileira densa (para a perícia e o Lex)

> Levantamento em 05/12/2026. **Existência e edição conferidas em catálogo** (acervo do STJ/TSE, editora ou
> lançamento); **conteúdo não lido** salvo onde dito. Antes de citar trecho numa peça, abrir a obra — nunca citar de
> memória (ver [[citacoes-fabricadas-e-indice-tcu]]).

### 6.1 Fraude em licitação e contrato — método de detecção

| # | Obra | O que traz para o JFN | Conferência |
|---|---|---|---|
| 6.1.1 | **Franklin Brasil Santos e Kleberson Roberto de Souza — *Como combater a corrupção em licitações: detecção e prevenção de fraudes*** (Fórum, 4ª ed. 2024, 447 p.) | a referência prática mais próxima do JFN: tipologia de fraude por fase, com sinais de alerta e casos da CGU. **Prioridade 1 de leitura** | ficha da Fórum; 3ª ed. 2020 no acervo do [STJ](https://bdjur.stj.jus.br/jspui/bitstream/2011/150034/combater_corrupcao_licitacoes_santos_3.ed.pdf) |
| 6.1.2 | **Lucas Rocha Furtado — *Brasil e corrupção: análise de casos (inclusive a Lava Jato)*** (Fórum, 2018) e ***As raízes da corrupção no Brasil*** (Fórum, 2015) | casos decompostos em mecanismo; autor foi procurador-geral do MP junto ao TCU | [STJ](https://bdjur.stj.jus.br/jspui/bitstream/2011/132355/brasil_corrupcao_analise_furtado.pdf) · [STJ](https://bdjur.stj.jus.br/jspui/bitstream/2011/91189/raizes_corrupcao_brasil.pdf) |
| 6.1.3 | **CADE — *Combate a Cartéis em Licitações: Guia Prático para Agentes de Contratação*** | cobertura, supressão, rodízio, divisão de mercado e os indicadores de conluio — base do eixo §2.3 | [PDF oficial](https://cdn.cade.gov.br/Portal/centrais-de-conteudo/publicacoes/guias-do-cade/guia-de-combate-a-carteis-em-licitacao-versao-final-1.pdf) |
| 6.1.4 | **ENAP/CADE — *Prevenção e detecção de cartéis em licitações*** (4 módulos) | curso com exemplos de propostas e padrões de preço | [ENAP](https://repositorio.enap.gov.br/handle/1/6495) |
| 6.1.5 | ***A necessária e complexa relação entre concorrência e corrupção*** (2026) — mapeia **todos os cartéis em licitação condenados pelo CADE desde 1994** | base empírica para calibrar o detector de conluio contra casos condenados (controle positivo) | [Martins Fontes](https://www.martinsfontespaulista.com.br/a-necessaria-e-complexa-relacao-entre-concorrencia-e-corrupcao---2026-1216010/p) — autor: Fernando Antônio de Alencar Alves de Oliveira Júnior (ver §9.6) |
| 6.1.6 | **DNIT — *Métodos de detecção de fraude*** | roteiro de detecção em obra | [PDF](https://www.gov.br/dnit/pt-br/assuntos/integridade/coordenacao-geral-de-integridade/MetodosDetecodeFraude.pdf) |
| 6.1.7 | **TCU — *Medidas para evitar o superfaturamento decorrente dos «jogos de planilha» em obras públicas*** (pós-graduação do TCU) | mecânica do jogo de planilha e como achá-lo na medição | [TCU](https://sites.tcu.gov.br/trabalhos-pos-graduacao/pdfs/Medidas%20para%20evitar%20o%20superfaturamento%20decorrente%20dos%20_jogos%20de%20planilha_%20em%20obras%20p%C3%BAblicas.pdf) |
| 6.1.8 | **TCU — *A corrupção no orçamento: fraudes em licitações e contratos com o emprego de empresas inidôneas*** | empresa inidônea/fachada como veículo | [TCU](https://sites.tcu.gov.br/trabalhos-pos-graduacao/pdfs/A%20corrup%C3%A7%C3%A3o%20no%20or%C3%A7amento_%20fraudes%20em%20licita%C3%A7%C3%B5es%20e%20contratos%20com%20o%20emprego%20de%20empresas%20inid%C3%B4neas.pdf) |

### 6.2 Tipicidade — o que é crime, improbidade ou só falha

| # | Obra | Uso |
|---|---|---|
| 6.2.1 | **Vicente Greco Filho, Ana Márcia Greco e João Daniel Rassi — *Dos crimes em licitações e contratos administrativos*** (Thomson Reuters, 2021; 2ª ed.) — comenta os arts. 337-E a 337-P do CP | enquadramento penal de cada sinal (ex.: 337-E contratação direta ilegal, 4 a 8 anos) — [STJ](https://bdjur.stj.jus.br/jspui/bitstream/2011/157791/crimes_licitacoes_administrativos_greco_2.ed.pdf) |
| 6.2.2 | **Igor Pereira Pinheiro — *Crimes licitatórios*** (Mizuno, 2021) — cap. 1 sobre contratação pública, corrupção e eleições | idem — [lançamento](https://www.migalhas.com.br/agenda/350735/editora-mizuno-lanca-livro-crimes-licitatorios) |
| 6.2.3 | **Fábio Medina Osório — *Direito Administrativo Sancionador*** (RT, 10ª ed. 2024) e ***Teoria da Improbidade Administrativa*** (RT, 6ª ed. 2022) | dolo depois da Lei 14.230/2021: separa má gestão de improbidade — essencial para o grau do achado |
| 6.2.4 | **Emerson Garcia e Rogério Pacheco Alves — *Improbidade Administrativa*** (Saraiva; última edição confirmada: 9ª, 2017 — **anterior à Lei 14.230/2021**) | clássico; usar com a ressalva da reforma |

### 6.3 Ciência política e economia da corrupção (contexto, não prova)

- **Avritzer, Bignotto, Guimarães e Starling (org.) — *Corrupção: ensaios e críticas*** (Ed. UFMG, 2008; 61 autores) — [UFMG](https://www.ufmg.br/online/arquivos/030964.shtml).
- **Avritzer e Filgueiras (org.) — *Corrupção e sistema político no Brasil*** (Civilização Brasileira, 2012) — [editora](https://www.record.com.br/en/products/corrupcao-e-sistema-politico-no-brasil).

### 6.4 Pesquisa empírica que dá para reproduzir com o dado da casa

| Trabalho | Método | Por que interessa |
|---|---|---|
| **UERJ, 2022 — Tainá Ayres Sá**, *Métodos de classificação supervisionados aplicados à identificação de fraudes de fornecedores do Estado do RJ* | classificação sobre licitações e fornecedores do Portal da Transparência do RJ (2017–2021) | **mesmo universo do JFN**: comparar as variáveis dela com as nossas — [UERJ](https://www.bdtd.uerj.br:8443/bitstream/1/19530/2/Disserta%c3%a7%c3%a3o%20-%20Tain%c3%a1%20Ayres%20S%c3%a1%20-%202022%20-%20completa.pdf) |
| **UnB — Nilson Romero Michiles Júnior** | aprendizado de máquina + explicação (SHAP); AUC 0,86 | modelo explicável — exigência da casa (nada de caixa-preta no painel) — [UnB](https://repositorio.unb.br/bitstream/10482/54565/1/NilsonRomeroMichilesJunior_DISSERT.pdf) |
| **UFS — Eduardo Marques Braga Faria** | Lei de Benford + coeficiente de variação em 900 mil registros de preço | sobrepreço/preço de referência (§2.1) — [UFS](https://ri.ufs.br/bitstream/riufs/23180/2/EDUARDO_MARQUES_BRAGA_FARIA.pdf) |
| **UFPB, 2023 — David Pereira Galvão Júnior** | agrupamento por interseção de participantes | conluio por co-participação (§2.3) — [UFPB](https://repositorio.ufpb.br/jspui/bitstream/123456789/29850/1/DavidPereiraGalv%c3%a3oJ%c3%banior_Dissert.pdf) |
| **UFRJ, 2024 — tese (PPED) sobre OS na saúde estadual do RJ em 10 anos** | irregularidades apontadas pelos órgãos de controle | eixo OS/TAC da FSERJ — [UFRJ](https://www.ie.ufrj.br/images/IE/PPED/Teses/2024/Tese%20PPED%20Renata%20Odete.pdf) |

**Ferramentas oficiais equivalentes:** ALICE (CGU 2014, depois TCU; cruza 46 bases e alarma o auditor; o próprio
TCU registra falsos positivos e qualidade de dado — [CGU](https://www.gov.br/compras/pt-br/acesso-a-informacao/perguntas-frequentes/alice)).
É o espelho do E10 do JFN — e a mesma lição: alarme sem perícia não é achado.

---

## 7. Casos concretos do RJ (e paradigmas nacionais) → mecanismo → sinal que o JFN mede

> Fatos como **noticiados pelas fontes indicadas** (MPF, PF, STJ, imprensa); vários processos **não têm trânsito em
> julgado** — a casa trata como **imputação**, nunca como culpa. Valores divergem entre fontes: está dito onde.

| # | Caso | Mecanismo descrito | Sinal mensurável no dado público | Cobertura JFN |
|---|---|---|---|---|
| 7.1 | **Fatura Exposta (2017) / Ressonância (2018)** — próteses do INTO e da SES-RJ | cartel de fornecedores (1996–2017 segundo o MPF) + propina a gestores (R$ 16,4 mi descritos); prejuízo estimado de R$ 300 mi a R$ 1,5 bi conforme a fonte | mesmos fornecedores se revezando em pregões de OPME; preço unitário acima da referência; concentração por item | 🟡 conluio e sobrepreço existem; **falta série de preço unitário de OPME** — [Congresso em Foco](https://congressoemfoco.com.br/noticia/35487/pf-prende-ex-secretario-de-saude-de-cabral-e-dois-empresarios-da-iskin-na-operacao-fratura-exposta) |
| 7.2 | **Quinto do Ouro (2017)** — 5 conselheiros do TCE-RJ presos; AP 897 no STJ (julgamento retomado em 2026) | propina de ~1% dos contratos a conselheiros para «vista grossa» (delação de Jonas Lopes) | **fora do dado**: só se vê pelo efeito — processo de contas parado, ressalvas sem determinação. Uso: não tomar «aprovado pelo TCE» como prova de regularidade | ⛔ (por natureza) — [STJ](https://www.stj.jus.br/sites/portalp/Paginas/Comunicacao/Noticias-antigas/2017/2017-04-07_17-06_Determinado-afastamento-de-seis-conselheiros-do-TCE-do-Rio.aspx) |
| 7.3 | **Ponto Final (2017)** — Fetranspor | «caixinha» paga a cada reajuste de tarifa; MPF estimou R$ 266 mi (2010–2016) | reajuste de tarifa e subsídio × contratos/aditivos dos concessionários; doações e vínculos | ⛔ concessão/tarifa fora do escopo atual (lacuna §3) — [Diário do Transporte](https://diariodotransporte.com.br/2018/08/16/empresarios-de-onibus-pagaram-propinas-de-r-250-milhoes-no-rio-diz-traca/) |
| 7.4 | **Cadeia Velha (2017) → Furna da Onça (2018)** — ALERJ | «mensalinho» de R$ 20 mil a R$ 100 mil a deputados (R$ 54,5 mi no 2º mandato de Cabral, segundo a PF), pago com **sobrepreço** em contratos; **loteamento de cargos do DETRAN** por área de influência | nomeações em comissão concentradas por padrinho/região (DOERJ); contrato com sobrepreço no órgão loteado | 🟡 nomeação e folha existem; **falta o cruzamento «cargo loteado × contrato do mesmo órgão»** — [Jovem Pan](https://jovempan.com.br/brasil/operacao-furna-da-onca-mensalinho-da-alerj-movimentou-ao-menos-r-54-milhoes-diz-pf/) |
| 7.5 | **Placebo → Favorito → Tris in Idem (2020)** — governo Witzel | «caixinha» das **OS de saúde e seus fornecedores** + **percentual sobre restos a pagar** quitados; OS Iabas: R$ 835 mi em contratação **emergencial** para 7 hospitais de campanha | (a) pagamento de restos a pagar fora da ordem cronológica a fornecedores ligados; (b) emergencial de valor alto a OS sem histórico; (c) fornecedor da OS que também é fornecedor do Estado | 🟡 emergência ✅ e **ordem cronológica ✅** (`ordem_cronologica_siafe.py`, pulo PG10 — NL × OB por UG/fonte/ano); **lacuna: quarteirização da OS** (0 ocorrência no código) — [Agência Brasil](https://agenciabrasil.ebc.com.br/justica/noticia/2020-08/mpf-chegou-pedir-prisao-preventiva-do-governador-do-rio-de-janeiro) · [Diário do Poder](https://diariodopoder.com.br/politica/governo-witzel-tinha-caixinha-da-propina-com-repasse-a-governador-via-primeira-dama) |
| 7.6 | **Calvário (RJ, MPRJ 2018)** — Cruz Vermelha/RS | OS de outro estado ganha a gestão de hospitais (Albert Schweitzer, Estadual dos Lagos); R$ 605 mi em contratos desde 2015; desvio pelo repasse | OS sem sede nem histórico no RJ; repasse × despesa comprovada; fornecedores da OS ligados aos dirigentes | 🟡 perfil do contratado ✅; **repasse × prestação de contas da OS não está na casa** — [MPRJ](https://www.mprj.mp.br/web/guest/visualizar?noticiaId=67941) |
| 7.7 | **Antracito / Esculápio (PF-CGU, 2024–2025)** — OS em municípios do RJ (São Gonçalo, Saquarema…) | OS contratada sem seleção objetiva; R$ 1,6 bi pagos (Antracito) | chamamento sem concorrentes; mesma OS em vários municípios | 🟡 (municípios fora do escopo, salvo Capital) — [Agência Gov](https://agenciagov.ebc.com.br/noticias/202403/pf-e-cgu-deflagram-operacao-esculapio-contra-desvios-de-verba-da-saude-de-sao-goncalo-rj) |
| 7.8 | **Sanguessugas (2006)** — Planam, paradigma nacional de **emenda parlamentar** | emenda dirigida à compra de ambulância superfaturada; **fracionamento** para cair em convite; **falsa concorrência** entre empresas ligadas; filantrópicas de fachada | emenda → município → licitação vencida pelo mesmo grupo; sócios comuns entre concorrentes | ✅ fracionamento, sócio comum; 🟡 **rastro emenda → licitação** — [Congresso em Foco](https://www.congressoemfoco.com.br/noticia/97931/como-opera-a-mafia-da-ambulancia) |
| 7.9 | **«Emendas Pix» (TCU 2026, TC 010.856/2025-0, Rede Integrar com 28 TCs)** | transferência especial sem convênio, sem rastro do destino; em uma amostra, 14 de 18 municípios moveram o dinheiro da conta específica | dinheiro saindo da conta da emenda; objeto genérico no plano de trabalho | 🟡 emendas PCRJ ✅; **conta específica não é dado aberto** — [TCU](https://portal.tcu.gov.br/imprensa/noticias/tcu-apresenta-relatorio-consolidado-de-auditorias-em-emendas-parlamentares) |
| 7.10 | **«Rachadinha»** — jurisprudência fragmentada (STF Inq 1926; acordo do STF no caso Silas Câmara, 2023; tipicidade discutida na doutrina — [FGV](https://direitosp.fgv.br/sites/default/files/arquivos/a-adequacao-tipica-no-injusto-da-rachadinha-contornos-da-responsabilidade-penal-do-agente-publico-que-comercializa-a-funcao-e-divide-a-remuneracao-do-nomeado.pdf)) | devolução de parte do salário do nomeado | em dado público só **sinais fracos** (rotatividade, parentes, nomeado sem frequência); a prova está no COAF/quebra de sigilo, fora do controle externo | ⛔ confirma a lacuna §3 |

**Jurisprudência do TCU útil para o grau do achado** (números conferir no portal antes de citar):
jogo de planilha **independe de dolo** (Ac. 1.721/2016-Plenário); acréscimo em item sobrepreçado na execução tende
a configurá-lo (Ac. 3.706/2024-1ª Câmara); aditivo deve preservar o **desconto global** da licitação
(Ac. 2.638/2026-Plenário) — [Zênite](https://zenite.blog.br/tcu-a-caracterizacao-do-jogo-de-planilhas-independe-da-demonstracao-de-dolo-das-partes-envolvidas/) ·
[Mattos Filho](https://www.mattosfilho.com.br/unico/tcu-licitacoes-contratos-2024/).

### 7.11 O que os casos acrescentam ao plano (§4)

1. **Ordem cronológica de pagamento** (Tris in Idem: «% sobre restos a pagar»): **já existe** —
   `compliance_agent/ordem_cronologica_siafe.py` (art. 141 + Decreto RJ 49.134/2024, controle positivo e negativo,
   roda no pulo PG10 e em `/api/intel/ordem_cronologica`). O que os casos acrescentam: o crime do **art. 337-H do CP**
   (4 a 8 anos) e a **Resolução Atricon 03/2022**, que manda os TCs auditar a ordem por amostra e representar ao MP —
   ganchos para o Lex. *(Correção da v1.1: a primeira redação desta seção dava a ordem cronológica como lacuna; medido
   no código, não é.)*
2. **Jogo de planilha / desconto global** (TCU): **já existe** — detector X5 (`detectores/x5_jogo_planilha.py`,
   correlação entre desvio unitário e variação de quantidade). Falta só a regra do **desconto global** do Ac.
   2.638/2026 como critério explícito no texto do achado.
3. **Loteamento × contrato** (Furna da Onça): nomeação em comissão por padrinho no DOERJ cruzada com contrato do mesmo
   órgão. Dado em casa, cruzamento novo.
4. **Série de preço unitário de OPME/saúde** (Fatura Exposta): Painel de Preços/PNCP por item.
5. **Controle positivo do conluio** com os casos condenados pelo CADE (6.1.5) — calibração, não acusação.


---

## 8. Lei antiga × lei nova — o que muda para detectar

> Pesquisa de 05/12/2026; dispositivos conferidos onde indicado. A régua de valores da casa
> (`compliance_agent/limites_dispensa.py`) já separa as duas leis ano a ano — conferida nesta pesquisa contra o
> Decreto 12.807/2025 (2026: **R$ 130.984,20** obras / **R$ 65.492,11** compras — confere).

| Tema | Lei 8.666/1993 | Lei 14.133/2021 | Efeito no detector |
|---|---|---|---|
| **Vigência** | revogada em 30/12/2023 (art. 193 da 14.133) | opção entre as duas até 30/12/2023 (art. 191); contrato firmado pela 8.666 segue regido por ela até o fim (ultratividade) | 2021–2023: o teto certo depende da lei **escolhida no edital** — a régua devolve o da 14.133 (maior, erra para menos achado) e a perícia lê a lei no processo |
| **Modalidades** | concorrência, tomada de preços, convite, concurso, leilão (+ pregão pela Lei 10.520) | pregão, concorrência, concurso, leilão, **diálogo competitivo** (art. 28); convite e tomada de preços extintos | o «convite entre 3 conhecidos» (Sanguessugas) só existe em processo antigo; na lei nova o equivalente é a **dispensa eletrônica** |
| **Dispensa por valor** | art. 24, I e II: 10% do convite — R$ 15.000/8.000 (1998–2018), R$ 33.000/17.600 (Decreto 9.412/2018); R$ 100 mil/50 mil na calamidade de 2020 (Lei 14.065) | art. 75, I e II, corrigido todo ano pelo IPCA-E (art. 182) | ✅ tabela por ano nas duas leis |
| **Fracionamento** | vedado (art. 23, §5º) | o somatório do **exercício** e do **mesmo ramo de atividade** conta para o limite (art. 75, §1º) | ✅ P4/fracionamento; a régua do «ramo» é o ponto frágil (CNAE ≠ objeto) |
| **Emergência** | art. 24, IV: até 180 dias, **vedada prorrogação** | art. 75, VIII: até **1 ano**, vedada a **recontratação da mesma empresa**; o §6º manda apurar quem deu causa à emergência | ✅ emergência recorrente. **STF, ADI 6.890:** a vedação vale para recontratação **pela mesma situação** emergencial — fato novo permite (TCE-PR, Ac. 1.435/2026, aplica). **Emergência fabricada** (desídia/má-fé) segue combatida pelo TCU (Ac. 1.122/2017 citado pela doutrina) → o sinal é emergência + incumbente + processo licitatório parado |
| **Sobrepreço / superfaturamento** | sem definição legal (construção do TCU) | **definidos**: sobrepreço (art. 6º, LVI — fase interna, preço acima do referencial) e superfaturamento (art. 6º, LVII — dano na execução: medição acima do executado, entre outros; rol exemplificativo) | o detector pode citar o inciso; execução de contrato com sobrepreço já é superfaturamento |
| **Aditivo** | art. 65, §1º: 25% (50% em reforma) | art. 125: mesmo teto; **desconto global** preservado (jurisprudência do TCU, Ac. 2.638/2026) | ✅ `limites_aditivo.py` (natureza: valor × prazo × reajuste × reequilíbrio) |
| **Ordem cronológica** | art. 5º: alteração por «relevantes razões de interesse público» (genérico) | art. 141: só nas hipóteses do §1º, com justificativa **prévia** e publicação mensal (§3º); **crime do art. 337-H do CP** | ✅ `ordem_cronologica_siafe.py`; a publicação mensal do §3º é dado a coletar (ausência = achado formal) |
| **Crimes** | arts. 89 a 99 da própria lei | levados ao **Código Penal, arts. 337-E a 337-P**, penas maiores (337-E: 4 a 8 anos) | o Lex cita o tipo pela data do fato (lei penal mais benéfica retroage) |
| **Transparência** | publicação em diário e jornal | **PNCP** obrigatório; ordem cronológica e contratos publicados | ausência no PNCP vira sinal; o PNCP **não publica ata nem proposta do perdedor** (ver `limites_de_fonte.py`) |

**Material de apoio:** Senado, *Lei de licitações e contratos administrativos* (6ª ed. 2026, texto atualizado até
jul/2026) — [PDF](https://www2.senado.leg.br/jspui/bitstream/id/962232/1/Lei_licitacoes_contratos_administrativos_6ed_2026.pdf);
TCU, *Licitações e Contratos — Orientações e Jurisprudência* (emergência:
[5.10.2.19](https://licitacoesecontratos.tcu.gov.br/5-10-2-19-emergencia-ou-calamidade-publica-inciso-viii/);
pagamento: [6.1.7](https://licitacoesecontratos.tcu.gov.br/6-1-7-pagamento/)); TCE-SP, Lei 14.133 comentada
([art. 141](https://www.tce.sp.gov.br/legislacao-comentada/lei-14133-1o-abril-2021/141)); Atricon,
[Resolução 03/2022](https://atricon.org.br/wp-content/uploads/2022/09/Resolucao-no-03-de-30-de-setembro-de-2022-Ordem-Cronologica-de-Pagamentos.pdf);
Decreto 12.807/2025 ([Planalto](https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2025/decreto/d12807.htm)).

## 9. Dúvidas que seguem abertas (próxima rodada de pesquisa)

1. Íntegra da **ADI 6.890** e do **Ac. TCU 1.122/2017** (emergência fabricada) — conferir ementa na base oficial antes de peça.
2. **Ac. 2.638/2026-Plenário** (desconto global) — texto integral; vira critério do X5.
3. **Furna da Onça × DETRAN-RJ**: quais contratos do DETRAN a PF apontou com sobrepreço — testar o cruzamento «cargo loteado × contrato».
4. **TCE-RJ sobre OS de saúde** (quarteirização, taxa de administração) — buscar no portal de jurisprudência do TCE-RJ; nada achado na web aberta.
5. **Situação processual** de Fatura Exposta, Quinto do Ouro (AP 897 no STJ) e Tris in Idem — imputação ≠ condenação.
6. Livro de 6.1.5: autor confirmado — **Fernando Antônio de Alencar Alves de Oliveira Júnior** (tese UnB 2022, [repositório](https://repositorio.unb.br/bitstream/10482/46490/1/2022_FernandoAnt%c3%b4niodeAlencarAlvesdeOliveiraJ%c3%banior_.pdf); 2ª ed. 2026, 478 p.): ler a parte empírica (casos CADE 1994–2019) para o controle positivo do conluio.

## 10. Ideias novas — o que foi implementado e o que a base não sustenta (05/12/2026, 17h40)

| # | Ideia | Estado | Medida no dado real |
|---|---|---|---|
| 4 | Amontoado logo abaixo do teto de dispensa, por UG/exercício | **Implementado** — `compliance_agent/amontoado_teto_ug.py` (tier 3, sem manchete, sob demanda; controles + e − em `tests/test_amontoado_teto_ug.py`) | 1.388.414 OB do SIAFE (2016–2026). 1ª rodada: 16 UG/exercício — as duas do topo eram **valor tabelado** (UG 156100/2026: 109 de 111 OB de R$ 60.000,00 exatos; 150100/2025: 153 de 167). Com a hipótese inocente «mesmo valor exato a ≥ 5 credores» fora: **12 UG/exercício, 8 em 2021–2023** (teto da Lei 8.666, R$ 17.600,00). É SINAL: falta ler as contratações. |
| 1 | Fornecedor que acompanha o servidor | **Implementado (06/12/2026)** — `compliance_agent/fornecedor_segue_servidor.py` (tier 3, sob demanda; 6 testes com os falsos positivos reais) | Ponte = processo SEI: `doerj_agentes_contrato` (19.451 designações, 3.574 processos) × `contratos_siga` (2.666 processos casam). 1ª rodada 97 grupos → 74 eram o mesmo processo em duas UGs (SEAPPA→SEDIPAF); 2ª: 15 → UGs da mesma casa (UERJ central × Hospital Universitário; CGE × FACI); 3ª: 3 → compra corporativa autuada pela casa do servidor (Casa Civil para a SEPLAG; SEGOV para a SEPM). **Resultado com as 5 hipóteses inocentes fora: 0 sinais** no DOERJ 2026. Limite: o DOERJ da casa cobre só 2026 — o deslocamento do servidor entre anos só aparece com o retroativo 2021–2025. |
| 6 | Efeito saída (aceleração de OB antes da exoneração do ordenador) | **Não implementado — mesmo limite** | Precisa da data de saída do ordenador de cada UG; mesma lacuna do item 1. |

**O que destrava 1 e 6:** uma fonte de «ordenador de despesa por UG e período» — candidatos: (a) espelho da OB/NE no SIAFE (a tela traz o responsável pela assinatura quando há assinatura eletrônica; hoje vem «Não Solicitado»); (b) coleta do DOERJ de 2021–2025 + tabela manual órgão→UG conferida; (c) rol de responsáveis da prestação de contas no TCE-RJ. Nenhum é automático hoje. **Decisão do dono (05/12/2026, 18h30): «não precisa colocar quem era o gestor» — ideias 1 e 6 fora do plano.**

