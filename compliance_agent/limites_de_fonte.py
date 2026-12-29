# -*- coding: utf-8 -*-
"""LIMITES DE FONTE — o que a fonte NÃO tem, e o que já foi tentado e não vai funcionar.

POR QUE ESTE MÓDULO EXISTE. Este conhecimento — caríssimo, comprado com sessões inteiras de tentativa
— morava só em PROSA de handoff (`docs/HANDOFF-2026-07-29.md §4.2`, `§4.3`, os "não repetir" das
retomadas). Quem não leu o handoff certo retenta pelo mesmo caminho e queima o dia de novo. Pior:
quando uma fonte falha calada, o relatório recebe `[]` e escreve "nada encontrado" — que é uma
afirmação FALSA por omissão, e é o oposto do que um laudo deve fazer.

Aqui o limite vira DADO consultável: pelo painel (`/api/fontes/limites`), pelo gerador de peça (para
emitir LACUNA nomeada em vez de silêncio) e por quem for programar a próxima coleta.

REGRA DE OURO desta casa, que este arquivo materializa: **INDISPONÍVEL ≠ 0**. "Não existe ata de
sessão para este certame" e "o PNCP não publica ata de sessão" são frases diferentes, e só a segunda
é verdadeira.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class LimiteDeFonte:
    fonte: str
    tipo: str            # "bloqueio" (dá para contornar um dia) | "limite_de_dado" (a fonte não tem)
    o_que_acontece: str
    caminho_alternativo: str
    medido_em: str


# Ordem: os que mais enganam primeiro (falham com aparência de sucesso).
LIMITES: tuple[LimiteDeFonte, ...] = (
    LimiteDeFonte(
        fonte="Receita/QSA — NÃO há data de abertura da empresa, e `socios_receita` não serve de proxy",
        tipo="limite_de_dado",
        o_que_acontece=(
            "`empresas_cadastro` tem porte, capital, natureza e razão social — **não tem data de "
            "início de atividade**. A tentação é usar a entrada do sócio MAIS ANTIGO como limite "
            "superior da idade da empresa ('empresa recém-criada que já fatura milhões'). NÃO "
            "FUNCIONA: `socios_receita` é snapshot de quem está HOJE, não de quem fundou. Medido "
            "em 2026-08-26 sobre 1.330 empresas acima de R$ 5 mi: o corte de 'primeiro pagamento "
            "até 12 meses após a entrada do sócio mais antigo' marca **330 (24,8%)** — um em "
            "quatro, que não ordena fila — e o topo é Banco do Brasil, Light, Vibra e Ampla, com "
            "diferença NEGATIVA de até 2.460 dias (o sócio 'mais antigo' entrou anos DEPOIS do "
            "primeiro pagamento). O proxy mede rotatividade de QSA, não idade da empresa."),
        caminho_alternativo=(
            "Idade de empresa exige o campo `data_inicio_atividade` da base de Estabelecimentos da "
            "Receita, que a casa não ingeriu. Enquanto isso, o que existe e É confiável é a SÉRIE "
            "`socio_historico` (41 meses, com `saiu_entre` datado) — ela mede MUDANÇA de controle, "
            "que é outra pergunta, e está em `tools/troca_de_controle.py`."),
        medido_em="2026-08-26",
    ),
    LimiteDeFonte(
        fonte="PNCP — `ordem_classificacao` NÃO diz quem venceu apesar de não ser o primeiro",
        tipo="limite_de_dado",
        o_que_acontece=(
            "O campo parece prometer uma lente boa — 'fornecedor que homologa sistematicamente sem "
            "ser o 1º colocado' seria indício de desclassificação seletiva. NÃO É ISSO. Medido em "
            "2026-08-23: o MESMO fornecedor aparece com ordem 1, 2 e 3 **dentro do mesmo certame** "
            "(`36507127000149-1-000110/2026`, YPMED: ord=1 R$ 238.392,00 · ord=2 R$ 308.880,00 · "
            "ord=3 R$ 117.803,00). A ordem é por ITEM/lote, não a posição do licitante na disputa. "
            "Some-se que 45% das linhas com ordem>1 são cadastro de reserva de registro de preços, "
            "que é legítimo. Um ranking construído sobre isso teria 31 'suspeitos' e nenhum sinal."),
        caminho_alternativo=(
            "Desclassificação do primeiro colocado mora na ATA DA SESSÃO, que o PNCP não publica "
            "(ver o limite de ata neste mesmo módulo). Sem a ata, a pergunta não se responde por "
            "dado estruturado — só abrindo o processo. O que o PNCP sustenta com segurança é o "
            "`porte_fornecedor` (domínio oficial conferido na API), usado em "
            "`tools/porte_declarado_certame.py`."),
        medido_em="2026-08-23",
    ),
    LimiteDeFonte(
        fonte="SIAFE-Rio — OBs que a tela NÃO devolve mais (resíduo de coleta antiga)",
        tipo="limite_de_dado",
        o_que_acontece=(
            "Recoletar um par (UG, exercício) **substitui** o que a tela devolve hoje — e só isso. "
            "Linhas gravadas numa coleta anterior cujos números a consulta não retorna mais ficam "
            "no banco para sempre, com o conteúdo que tinham. Medido em 2026-08-10 ao reparar o "
            "deslocamento de colunas da UG 010100: no prefixo `2017OB02` o banco tem **639** linhas "
            "e a tela devolveu **628** — as 11 restantes seguiram deslocadas depois de uma recoleta "
            "bem-sucedida. Não é falha do reparo: é a fonte que mudou entre junho e agosto "
            "(anulação, expurgo ou filtro diferente). O efeito é um resíduo pequeno e PERMANENTE de "
            "linhas cujo `nome_credor` é um número — invisível em somas (o `valor` delas é 0,00), "
            "mas poluente em qualquer listagem por credor."),
        caminho_alternativo=(
            "Contar o resíduo em vez de esperar zero: a invariante `colunas_deslocadas` da "
            "`sentinela_integridade` usa piso de 1% justamente por isso. Apagar as linhas é decisão "
            "do dono — elas são comprovadamente erradas E não confirmáveis na fonte, mas apagar "
            "dado de pagamento não é chamada de quem repara. Enquanto não se decide, quem lista "
            "credor deve filtrar `nome_credor GLOB '*[0-9],[0-9][0-9]'`."),
        medido_em="2026-08-10",
    ),
    LimiteDeFonte(
        fonte="PNCP — termos aditivos (`contrato_aditivo`), os campos que decidem o art. 125",
        tipo="limite_de_dado",
        o_que_acontece=(
            "A linha do termo aditivo VEM, e por isso parece dado. O que decide a legalidade do "
            "acréscimo, não: medido em 2026-08-10 sobre 1.770 termos, **82,8% trazem "
            "`valorAcrescido` zero ou nulo** e **1.045 (59%) repetem no `objetoTermoContrato` o "
            "objeto do CONTRATO**, não o do termo — e é do objeto que a régua única "
            "(`limites_aditivo.classificar_natureza`) tira a natureza. Some-se a cobertura: dos "
            "6.761 contratos que o próprio PNCP declara TER aditivo, só **1.165 (17,2%)** têm o "
            "termo granular coletado. O efeito prático é que a casa consegue AFIRMAR estouro do "
            "teto em **3 contratos de 64.746** — o resto é `valor_global − valor_inicial`, que "
            "mistura reajuste e prorrogação e por isso é indício, nunca conclusão. Na Secretaria "
            "das Cidades (o caso da CGE), os 28 termos coletados têm valor zero e natureza "
            "indeterminada em 28/28: sobre aditivo dali não há o que afirmar pelo PNCP."),
        caminho_alternativo=(
            "Para afirmar percentual de acréscimo, o termo aditivo ASSINADO nos autos (SEI) é a "
            "única fonte — `tools/sei_consultar.py`. `tipo_termo` (do `tipoTermoContratoNome`) "
            "serve como veto grosso: Apostilamento (art. 136) e Rescisão nunca consomem o teto do "
            "art. 125. E `data_assinatura` habilita o aditivo precoce "
            "(`tools/screen_aditivo_precoce.py`), que não depende do valor."),
        medido_em="2026-08-10",
    ),
    LimiteDeFonte(
        fonte="SIAFE-Rio 2 — tela de OB Orçamentária (a NOSSA fonte canônica de pagamento)",
        tipo="bloqueio",
        o_que_acontece=(
            "A consulta devolve no máximo **1.000 registros**. Uma varredura feita só com "
            "`--por-ug` numa UG grande para exatamente nesse número, sem erro e sem aviso: a "
            "tabela fica truncada e toda soma por UG mente para baixo. Medido em 2026-08-04, "
            "**23 pares (UG, ano) de 642** estavam parados em 1.000 — R$ 8,46 bi no SIAFE contra "
            "R$ 19,26 bi no espelho TFE nesses mesmos pares (137.654 OBs a menos). Apareceu ao "
            "perseguir um fornecedor da UG 294200 (Fundação Saúde) que o espelho mostrava com "
            "5,5× mais pagamento que a fonte canônica."),
        caminho_alternativo=(
            "`siafe_ob_orcamentaria` já fura o teto por três caminhos: `chkRemoveLimit` (checkbox "
            "da tela), `--por-numero` (prefixo do Número, com subdivisão) e `--por-ug X "
            "--ug-grande` (UG + prefixo). Quem está truncado, e o comando de cada um, sai em "
            "`reporting.cobertura_siafe.medir()` e em `/api/siafe/truncamento`. Rodar só na "
            "máquina autorizada (`host_siafe.exigir_autorizacao`), uma sessão por IP."),
        medido_em="2026-08-04",
    ),
    LimiteDeFonte(
        fonte="LexML (lexml.gov.br)",
        tipo="bloqueio",
        o_que_acontece=(
            "HTTP **200** com corpo HTML de 'Verificação de segurança — Senado Federal'. Não é 403 "
            "nem 503: `raise_for_status()` não protege e o `except` devolvia lista vazia, que chegava "
            "ao parecer como 'nenhuma jurisprudência encontrada'. Reconfirmado em 2026-07-30."),
        caminho_alternativo=(
            "Base curada (`knowledge/jurisprudencia.py`) + índice de existência do TCU "
            "(`tools/tcu_indice_existencia`). `collectors.lexml_fetcher.status_lexml()` agora diz se a "
            "consulta ACONTECEU — use para emitir LACUNA."),
        medido_em="2026-07-30",
    ),
    LimiteDeFonte(
        fonte="TCU — acórdãos (contas.tcu.gov.br)",
        tipo="bloqueio",
        o_que_acontece=(
            "HTTP **200** com corpo HTML 'Requisição rejeitada' (WAF). Mesma armadilha do LexML: "
            "sucesso aparente, conteúdo de erro."),
        caminho_alternativo="`tools/tcu_indice_existencia` — já resolvido, 521.090 acórdãos indexados.",
        medido_em="2026-07-29",
    ),
    LimiteDeFonte(
        fonte="Folha do Estado (GESPERJ / rj.gov.br/remuneracao)",
        tipo="limite_de_dado",
        o_que_acontece=(
            "A API **congela a paginação na página 10.000**: dali em diante devolve HTTP 200 com a "
            "MESMA fatia de 50, para sempre. Numa varredura global isso limita a 500.000 dos "
            "909.916 registros da competência (55%) — e a falha se disfarça de sucesso. "
            "**CONTORNADO EM PARTE em 01/08/2026**: o teto era do PARÂMETRO, não da fonte. "
            "`orgao`, `orgaoId`, `vinculo`, `funcaoCargo`, `cargo`, `lotacao` e `folhaRef` são "
            "ignorados (o total não muda), mas **`codCargo` filtra** — `codCargo=403` → 17.000 "
            "registros em 340 páginas, abaixo da janela. Somando os 1.136 códigos: **681.876 de "
            "909.916 = 74,9%**. O que sobra **não tem cargo**: são PENSIONISTAS (`funcaoCargo` "
            "nulo, vínculo PENSÃO, RIOPREVIDÊNCIA PENSÕES) e não há balde de cargo nulo "
            "(`codCargo=0` → total 0). Eles só existem na listagem global, onde a janela de 10.000 "
            "páginas volta a valer: medido por amostra, ~42% deles (≈96.750) caberiam numa passada "
            "global complementar; **~131 mil (14,4% do universo) ficam fora dos dois eixos**. "
            "Permanece: `size` ≤ 50 (>50 → HTTP 400) e `nome` só com o nome completo exato. "
            "**SUPERADO em 4/12/2026:** o `/v3/api-docs` da própria API lista os filtros OFICIAIS "
            "(`empCodigo`, `subempCodigo`, `situacao`, `codCargo`, `codTipoVinculo`, `matricula`, `cpf`); "
            "`codTipoVinculo` filtra (PENSÃO = 22: 91.243 em 2020-01; códigos 19–24 são pensão). "
            "`/remuneracoes/csv` sem filtro estoura (HTTP 504 em 60 s). A ordem da listagem global "
            "NÃO é estável entre chamadas (a página 0 alterna o 1º registro) — paginar o global é inseguro. "
            "**9/12/2026 — regra medida: a API (JSON e `/csv`) só entrega INTEIRA a consulta de até 1.000 "
            "linhas**; acima disso troca as que faltam por cópias — o `totalElements` (contagem verdadeira) bate "
            "e as distintas não (cargo 418, 2026-09: 25.396 linhas, 4.756 distintas; nome=CARLOS 991→991, "
            "nome=PEREIRA 1.087→1.002). Por isso a base tinha 19–66 % da folha e nenhum pensionista. O CSV não "
            "traz CPF; `nome` exige ≥ 5 letras e casa por «contém»; matrícula só exata; `sort` ignorado."),
        caminho_alternativo=(
            "RESOLVIDO em 22/12/2026: com o órgão no filtro (`empCodigo`+`subempCodigo`, de `/hades/empresas`; contrato em "
            "`/v3/api-docs`) a mesma API entrega a consulta INTEIRA de qualquer tamanho e a paginação é estável "
            "(2026-09 e 2020-01: 494.158 e 512.527 linhas, iguais ao total do mês, ~80 s). "
            "`collectors/folha_estado.particoes`/`ler` só aceitam o mês cuja soma dos órgãos é o total da API."),
        medido_em="2026-12-22",
    ),
    LimiteDeFonte(
        fonte="Folha do TJRJ (Anexo VIII CNJ) e Câmara Municipal do Rio",
        tipo="limite_de_dado",
        o_que_acontece=(
            "**Nenhuma das duas publica CPF** — nem mascarado. Medido: 21.767 linhas do TJRJ e "
            "2.286 da Câmara, 100% sem CPF. Cruzar por NOME contra os 78.071 nomes com CPF "
            "conhecidos recupera só **3,2% (764 de 24.053)**; 96,6% não têm correspondência alguma "
            "e 0,2% são homônimos ambíguos. Servidor de tribunal e de câmara em geral não é "
            "favorecido de OB, então o corpus simplesmente não os contém."),
        caminho_alternativo=(
            "Cruzamento por NOME com o contrato honesto de `pcrj/cruzamento` "
            "(`indicio_nome_unico` × `homonimo_ambiguo`) — nunca CPF presumido."),
        medido_em="2026-07-31",
    ),
    LimiteDeFonte(
        fonte="Câmara Municipal do Rio — competência",
        tipo="limite_de_dado",
        o_que_acontece=(
            "O endpoint é uma RELAÇÃO DE SERVIDORES por `ANOINGRESSO`, não uma folha mensal: a "
            "coluna `competencia` recebe um ANO de 4 dígitos ('1978'..'2026') onde as outras fontes "
            "gravam AAAA-MM. Misturar os dois formatos na mesma coluna quebra `MAX()` e qualquer "
            "ordenação — hoje só não quebra por sorte (uma string de 7 chars vence uma de 4)."),
        caminho_alternativo="Não há folha mensal publicada pela Câmara; é outra natureza de dado.",
        medido_em="2026-07-31",
    ),
    LimiteDeFonte(
        fonte="PNCP — ata de sessão",
        tipo="limite_de_dado",
        o_que_acontece=(
            "**Não existe o tipo 'Ata de Sessão' na taxonomia do PNCP.** Ata aparece em ~8,7% dos "
            "certames e, quando aparece, em geral é MINUTA. Não é falha de coletor: é a fonte."),
        caminho_alternativo="Autos do SEI (a ata está no processo), quando o processo é capturável.",
        medido_em="2026-07-29",
    ),
    LimiteDeFonte(
        fonte="PNCP — propostas dos perdedores",
        tipo="limite_de_dado",
        o_que_acontece=(
            "O PNCP expõe o **VENCEDOR**. Sem a lista de propostas com valor e classificação não há "
            "screen de cobertura (J2) nem comparação de planilha (J9) — e isso é ausência de DADO, "
            "não ausência de conluio."),
        caminho_alternativo="Autos do SEI: as propostas estão anexadas ao processo.",
        medido_em="2026-07-29",
    ),
    LimiteDeFonte(
        fonte="PNCP — preço por licitante",
        tipo="limite_de_dado",
        o_que_acontece="A fonte traz o valor do CERTAME, não o lance de cada licitante (inviabiliza E.1).",
        caminho_alternativo="Ata/planilha nos autos.",
        medido_em="2026-07-29",
    ),
    LimiteDeFonte(
        fonte="PNCP — consulta de contratos por FORNECEDOR",
        tipo="limite_de_dado",
        o_que_acontece=(
            "A consulta `/contratos` **ignora silenciosamente** o parâmetro `cnpjFornecedor`: "
            "medido em 2026-08-09, pedindo o CNPJ 00801512000157 a API devolveu contrato de "
            "`niFornecedor` 45769285000168, sem erro. Não dá para perguntar 'quais contratos esta "
            "empresa tem no PNCP' — e, portanto, **não dá para afirmar que ela não tem nenhum**. "
            "Um detector da casa criava alerta de severidade ALTA ('pagamento sem amparo "
            "contratual', art. 94) exatamente a partir dessa ausência; nunca chegou a rodar."),
        caminho_alternativo=(
            "Varrer por ÓRGÃO (`cnpjOrgao`, que funciona) e filtrar por `niFornecedor` do lado do "
            "cliente — é o que `buscar_contratos_fornecedor` passou a fazer, devolvendo AMOSTRA da "
            "janela, nunca a lista completa. Ausência continua sendo INDISPONÍVEL, não zero."),
        medido_em="2026-08-09",
    ),
    LimiteDeFonte(
        fonte="TCE-RJ — valor_homologacao dos licitantes",
        tipo="limite_de_dado",
        o_que_acontece=(
            "O campo `valor_homologacao` de `tcerj_licitante` carrega outliers impossíveis: o "
            "máximo é **R$ 990 bilhões**, e uma compra de gaze em Macaé traz R$ 2,21 bi "
            "homologados contra R$ 2,95 mi estimados (750×). Medido em 2026-08-09: **1,10% das "
            "125.060 linhas** com os dois campos passam de 10× o estimado e carregam **87,4% da "
            "soma** (R$ 2,43 tri brutos → R$ 306 bi podados). Somar o campo cru publica número "
            "~8× inflado; calcular desconto com ele dá −75.000%."),
        caminho_alternativo=(
            "Usar `MAX_HOMOLOGADO_SOBRE_ESTIMADO` de `collectors/tcerj_licitantes` — acima do "
            "múltiplo o valor é INDISPONÍVEL, nunca zero nem número impossível. O certame "
            "continua contando; só o valor sai."),
        medido_em="2026-08-09",
    ),
    LimiteDeFonte(
        fonte="TCE-RJ — jurisprudência",
        tipo="limite_de_dado",
        o_que_acontece=(
            "A API de dados abertos do TCE-RJ **não tem endpoint de jurisprudência** (tem contratos, "
            "compras diretas e penalidades). O portal de jurisprudência é Angular."),
        caminho_alternativo="Scraping por Chrome CDP, quando valer o custo. A API aberta segue ótima p/ contratos.",
        medido_em="2026-07-29",
    ),
    LimiteDeFonte(
        fonte="SINAPI (dados.gov.br)",
        tipo="bloqueio",
        o_que_acontece="HTTP 401 — exige credencial.",
        caminho_alternativo="Tabela de referência local, quando houver.",
        medido_em="2026-07-29",
    ),
    LimiteDeFonte(
        fonte="EMOP",
        tipo="bloqueio",
        o_que_acontece="Redireciona; exige sessão. `GET` simples não resolve.",
        caminho_alternativo="Scraping com sessão, se e quando compensar.",
        medido_em="2026-07-29",
    ),
    LimiteDeFonte(
        fonte="DataJud/CNJ",
        tipo="limite_de_dado",
        o_que_acontece=(
            "Responde 200 sem WAF, mas os documentos trazem **só metadados** (número, classe, assunto, "
            "órgão julgador, movimentos). **Não há nome de parte, CPF/CNPJ nem teor de decisão** "
            "(Portaria CNJ 160/2020). Logo NÃO serve para 'achar processo do fornecedor X pelo CNPJ' — "
            "essa promessa aparece em doc de terceiro e é falsa."),
        caminho_alternativo=(
            "Usar quando o NÚMERO CNJ já é conhecido (veio do SEI, do TCE ou do D.O.), e para medir "
            "judicialização por órgão/classe."),
        medido_em="2026-07-27",
    ),
    LimiteDeFonte(
        fonte="Querido Diário",
        tipo="bloqueio",
        o_que_acontece="Morreu em silêncio; a assinatura é HTTP 200 com `content-type: text/html`.",
        caminho_alternativo="D.O. do RJ pelo coletor próprio (`collectors/doerj.py`).",
        medido_em="2026-07-17",
    ),
    LimiteDeFonte(
        fonte="PNCP — itens do Estado do RJ SEM código de catálogo (CATMAT/CATSER/NCM)",
        tipo="limite_de_dado",
        o_que_acontece=(
            "O Estado compra pelo SIGA, com catálogo próprio, e no PNCP o item chega com "
            "`catalogoCodigoItem`, `catalogo` e `ncmNbsCodigo` NULOS (medido 12/11/2026 em "
            "42498600000171-1-002036/2025, API /orgaos/{cnpj}/compras/{ano}/{seq}/itens). Por isso o E3 "
            "('nenhum item com classe CATMAT/CATSER', 470 certames) é limite da fonte. O P3 também não "
            "se mede por descrição solta: 4.108 itens têm ≥3 preços, mas máx/mín ≥ 2× marca 70% e '≥ 2× a mediana dos "
            "outros' 24% — descrição genérica cobre produtos distintos e a unidade vem trocada."),
        caminho_alternativo=(
            "Código do item no catálogo do SIGA (siga.rj.gov.br) por certame, ou o Termo de Referência com "
            "a especificação; com o código, P3 compara o MESMO item. Até lá, desde 25/12/2026 o P3 usa só a "
            "régua do `comparador_precos` (mesma unidade, item equivalente): 791 certames comparáveis, 17 pontuam."),
        medido_em="2026-11-12",
    ),
    LimiteDeFonte(
        fonte="Dotação ATUALIZADA por órgão — só o TFE dos dados abertos tem, e ele parou em 14/07/2025",
        tipo="limite_de_dado",
        o_que_acontece=(
            "O conjunto `tfe-despesa` de dadosabertos.rj.gov.br traz dotação inicial e atualizada por unidade "
            "orçamentária, órgão e UG — mas é posição ANUAL e os 12 arquivos foram publicados pela última vez em "
            "14/07/2025 (conferido na API do portal em 14/11/2026): 2016–2024 fechados, 2025 parado num dia de "
            "julho, 2026 inexistente. O painel da CGE (`cge_execucao_despesa`, só Executivo) tem a coluna "
            "`dotacao_atualizada`, mas ela REPETE a inicial: em 2024 soma R$ 97,26 bi nas duas, contra "
            "R$ 113,56 bi de dotação atualizada do Executivo no TFE. Usá-la como atualizada faria toda UG que "
            "recebeu crédito adicional parecer executar mais de 100%. O SICONFI só publica por Poder. Duas "
            "armadilhas do próprio TFE: a dotação mora na UNIDADE ORÇAMENTÁRIA e qualquer UG executa o crédito "
            "dela (UG 293100 em 2024: R$ 57,75 mi empenhados sobre R$ 654 mil de dotação 'própria' = 8.827%), e "
            "posição fora de dezembro é a do dia da publicação, não a do fim do mês."),
        caminho_alternativo=(
            "SIAFE-Rio 2, menu Execução › Execução Orçamentária: telas 'Detalhamento de Dotação', 'Nota de "
            "Dotação' e 'Nota de Crédito' (mapeadas em vault/notas/siafe-mapa-do-conhecimento.md, não coletadas) — "
            "um coletor ali daria a dotação atualizada do exercício corrente por UG. Sem login: os decretos de "
            "crédito adicional no DOERJ (o valor está na ementa) permitiriam reconstruir a atualização a partir da "
            "inicial — extração ainda não feita. Até lá, `compliance_agent/orcamento_orgao.py` devolve "
            "INDISPONÍVEL — nunca a inicial."),
        medido_em="2026-11-14",
    ),
    LimiteDeFonte(
        fonte="Processo da OB do SIAFE — vazio em 2021–2023 na base (SIAFE 1 não trouxe o campo)",
        tipo="limite_de_dado",
        o_que_acontece=(
            "Em `ob_orcamentaria_siafe` (status Contabilizado) o campo `processo` está vazio em praticamente todas as "
            "OBs de 2021 (182.472 de 182.472), 2022 (217.698 de 218.292) e 2023 (216.841 de 217.561) — R$ 182,7 bi — "
            "e em ~10% das de 2024–2026 (70.586). O espelho TFE (`ordens_bancarias.numero_processo`) também é vazio "
            "em 2021–2023. Sem o processo, a OB não se liga ao contrato pelo processo nem pelo vínculo dos autos "
            "(`vinculo_ob_contrato` parte do processo de pagamento da OB): na perícia contábil o contrato fica "
            "INDETERMINADO ('OB do credor fora do processo'). Medido em 14/11/2026: 1.131 contratos têm SÓ OB sem "
            "processo como candidata e 4.623 misturam OB sem processo com processos não capturados — nenhuma "
            "captura do SEI os fecha. Também: o número do processo vem em forma não canônica em ~29 mil OBs "
            "(sem 'SEI', sem zeros à esquerda, prefixo digitado errado) — tratado por `pericia_contabil."
            "chave_processo_ob`."),
        caminho_alternativo=(
            "SIAFE 1 (www5) foi desativado em 10/11/2026 e o SIAFE 2 só oferece 2023–2027: 2021–2022 não têm mais "
            "fonte para o processo da OB. 2023: o SIAFE 2 tem o exercício na tela de login, mas responde \"O SIAFE-Rio "
            "2023 está bloqueado. Somente usuários com permissão podem acessá-lo\" para a conta do JFN (medido em "
            "14/11/2026, build 202611091117) — a recoleta (`tools/siafe_recoleta_2023_processo.py`, pronta e "
            "retomável) depende de a SEFAZ liberar o exercício à conta. Dos 1.070 contratos deste motivo, 894 têm OB "
            "2023 candidata e 804 só OB 2023. Sem recoleta, o caminho é o inverso: o número da OB citado nos "
            "autos do processo do contrato (medido em 14/11/2026 nos 600 processos de contrato do acervo: 2 casos) "
            "— hoje irrelevante."),
        medido_em="2026-11-14",
    ),
    LimiteDeFonte(
        fonte="Receita — caminhos oficiais do dump de CNPJ (dados abertos)",
        tipo="bloqueio",
        o_que_acontece=(
            "Os caminhos que a casa usava não servem mais. Medido em 15/12/2026: "
            "`arquivos.receitafederal.gov.br/dados/cnpj/dados_abertos_cnpj/` → **404**, a pasta WebDAV pública → "
            "**401** e `dadosabertos.rfb.gov.br/CNPJ/` sem resposta (já 404 desde janeiro de 2026, catálogo §9)."),
        caminho_alternativo=(
            "Espelho `dados-abertos-rf-cnpj.casadosdados.com.br` (200 em 15/12/2026). Conferir o mês do arquivo "
            "antes de ingerir: espelho atrasado não acusa."),
        medido_em="2026-12-15",
    ),
    LimiteDeFonte(
        fonte="OpenCorporates / Aleph (OCCRP) / OpenSanctions — APIs de busca",
        tipo="bloqueio",
        o_que_acontece=(
            "Medido em 15/12/2026 sem chave: `api.opencorporates.com/v0.4/companies/search`, "
            "`aleph.occrp.org/api/2/entities` e `api.opensanctions.org/search/default` respondem **401**. "
            "Resposta vazia de quem chama sem chave NÃO é «não consta»: é INDISPONÍVEL."),
        caminho_alternativo=(
            "Só com chave registrada (decisão do dono; nenhuma API paga sem prova de gratuidade, §4.1). "
            "Quadro societário brasileiro: QSA da Receita pelo espelho acima."),
        medido_em="2026-12-15",
    ),
    LimiteDeFonte(
        fonte="Registro Civil e nome da mãe — vínculo familiar individual",
        tipo="limite_de_dado",
        o_que_acontece=(
            "O Portal da Transparência do Registro Civil só publica AGREGADO por UF (nascimentos, óbitos, "
            "casamentos), e o nome da mãe não sai em nenhuma base federal aberta (catálogo §9). Parentesco "
            "não se prova por elas; sobrenome igual é só hipótese."),
        caminho_alternativo=(
            "Parentesco só com prova primária nos autos (declaração, certidão juntada ao processo) ou pelo "
            "eixo de prevalência do sobrenome no recorte (memória `parentesco-prevalencia-decide-o-eixo`); "
            "nunca como afirmação."),
        medido_em="2026-12-15",
    ),
    LimiteDeFonte(
        fonte="CCON da Prefeitura do Rio — anexo que o servidor não entrega",
        tipo="limite_de_dado",
        o_que_acontece=(
            "195 anexos de 44 contratos respondem **HTTP 500** com corpo vazio, enquanto os outros anexos do mesmo contrato baixam "
            "(refeito em 28/12/2026 nos contratos 2403818 e 2508478). A página lista nome e tamanho do arquivo. É recusa do servidor, "
            "não ausência do documento."),
        caminho_alternativo="Mesmo contrato no PNCP (`contrato_integra`) ou pedido por LAI com o número do anexo.",
        medido_em="2026-12-28",
    ),
    LimiteDeFonte(
        fonte="PNCP — contrato da Prefeitura do Rio com PDF corrompido",
        tipo="limite_de_dado",
        o_que_acontece=(
            "8 contratos de 2026 (nº 333, 334, 335, 337, 341, 344, 347 e 348) foram publicados com os bytes trocados por «\\ufffd» "
            "(de 6.763 a 769.570 trocas por arquivo): o PDF abre com páginas em branco. OCR não resolve."),
        caminho_alternativo="CCON do mesmo contrato (o 337 está lá, contrato 2515740); os outros sete, LAI ou republicação.",
        medido_em="2026-12-28",
    ),
)


def limites(fonte: str = "") -> list[dict]:
    """Todos os limites, ou os de uma fonte (casamento por substring, sem diferenciar maiúscula)."""
    f = (fonte or "").strip().lower()
    return [asdict(x) for x in LIMITES if not f or f in x.fonte.lower()]
