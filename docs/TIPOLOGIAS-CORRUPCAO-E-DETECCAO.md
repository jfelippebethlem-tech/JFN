# Tipologias de corrupção e irregularidade × como o JFN detecta

**Versão:** 1.0 · 05/12/2026 · pedido do dono (5/12): «pesquise as principais formas de corrupção e irregularidades nos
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
| Orçamento de fachada | cotações do mesmo grupo, mesmas datas/formatos (R016) | SEI (mapa de preços), QSA | ✅ | `p2_cotacoes_combinadas`, `preco_de_fonte_unica_interessada` |
| Sobrepreço na estimativa | preço unitário × PNCP/painel de preços (R017) | PNCP, SIGA | ✅ | `p3_sobrepreco`, `verificar_precos_pncp` |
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
