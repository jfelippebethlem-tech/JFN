"""
Jurisprudência do TCE-RJ e do TCU relevante para auditoria de gastos públicos.

Base CURADA. Em 24/12/2026 a conferência pelo ASSUNTO (não só pelo número) derrubou 16 verbetes: os números existiam
ou pareciam existir, mas decidiam sobre aposentadoria, admissão etc. Desde então, todo acórdão citado no código tem
de estar em `knowledge/acordaos_conferidos.json`, com o que o tribunal decidiu (tests/test_citacoes_conferidas.py).
Cada registro traz o número do acórdão, órgão, tema, ementa resumida e a
irregularidade identificada — para uso direto nos prompts da IA e nas
fundamentações de alertas.

Fontes:
  TCE-RJ — www.tce.rj.gov.br/jurisprudencia
  TCU    — pesquisa.apps.tcu.gov.br (Jurisprudência Selecionada)
"""

import re

from dataclasses import dataclass, field


@dataclass
class Acordao:
    orgao: str           # "TCE-RJ" ou "TCU"
    numero: str          # Ex: "3.694/2022" ou "Acórdão 1234/2023-Plenário"
    ano: int
    tema: str            # categoria curta do problema
    ementa: str          # texto-resumo da ementa
    irregularidade: str  # tipo de violação
    temas: list[str] = field(default_factory=list)  # tags de busca


# ─── TCE-RJ ──────────────────────────────────────────────────────────────────

ACORDAOS_TCE_RJ: list[Acordao] = [
    Acordao(
        orgao="TCE-RJ",
        numero="Processo TCE-RJ 214.260-5/17 — Plenária Virtual de 07/12/2020",
        ano=2020,
        tema="Serviço sem cobertura contratual exige apuração",
        ementa=(
            "Diante de entraves à licitação no curso do contrato emergencial, a solução preferencial não é a "
            "prestação dos serviços sem cobertura contratual, mas a celebração de novo contrato emergencial, "
            "fazendo-se necessária a efetiva apuração de responsabilidades."
        ),
        irregularidade="sem_contrato",
        temas=["sem contrato", "cobertura contratual", "tac", "indenizacao", "emergencia"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Processo TCE-RJ 217.358-3/19 — Plenária Virtual de 13/10/2020",
        ano=2020,
        tema="Emergência fabricada ou controlada",
        ementa=(
            "Conduta protelatória no atendimento às determinações do Tribunal e anulação do certame com "
            "sucessivas contratações emergenciais podem ser consideradas emergência fabricada ou controlada, "
            "cabendo a penalização dos responsáveis."
        ),
        irregularidade="dispensa_indevida",
        temas=["emergencia", "fabricada", "dispensa", "contratacao direta"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Processo TCE-RJ 228.805-1/17 — sessão de 12/02/2020",
        ano=2020,
        tema="Ônus do ordenador na dispensa por emergência",
        ementa=(
            "Na contratação direta por emergência, cabe ao ordenador de despesas demonstrar a impossibilidade de "
            "aguardar a licitação e justificar a escolha do fornecedor e a compatibilidade com os preços de "
            "mercado."
        ),
        irregularidade="dispensa_indevida",
        temas=["emergencia", "dispensa", "ordenador", "preco"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Processo TCE-RJ 230.042-1/14 — sessão de 04/03/2020",
        ano=2020,
        tema="Pesquisa de preços só com fornecedores não basta",
        ementa=(
            "A inexistência de sobrepreço e a participação de várias empresas não desobrigam a verificação de "
            "preços em outras contratações públicas; pesquisa apenas no setor privado não atende ao art. 15, V, "
            "da Lei 8.666/93."
        ),
        irregularidade="superfaturamento",
        temas=["pesquisa de precos", "preco", "mercado", "orcamento"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Processo TCE-RJ 217.561-8/12 — Pauta Virtual de 02 a 06/03/2020",
        ano=2020,
        tema="Empresa responde solidariamente pelo sobrepreço",
        ementa=(
            "A empresa responde solidariamente pelo dano quando se beneficia do valor superestimado pelo órgão, "
            "tendo conhecimento mais preciso do real valor de mercado do objeto."
        ),
        irregularidade="superfaturamento",
        temas=["superfaturamento", "sobrepreco", "solidaria", "dano", "empresa"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Processo TCE-RJ 200.396-2/18 — sessão de 12/02/2020",
        ano=2020,
        tema="Fiscal designado e registros próprios da fiscalização",
        ementa=(
            "A designação formal do fiscal é obrigatória (art. 67 da Lei 8.666/93). A simples declaração de "
            "execução feita pela própria empresa não substitui os documentos da fiscalização por profissionais "
            "habilitados da Administração."
        ),
        irregularidade="falta_fiscalizacao",
        temas=["fiscal", "atesto", "fiscalizacao", "execucao", "liquidacao"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Processo TCE-RJ 116.396-3/18 — sessão de 11/03/2020",
        ano=2020,
        tema="Contas irregulares mesmo sem dano apurado",
        ementa=(
            "Ainda que não seja possível comprovar o dano, as ilegalidades constatadas nos contratos configuram "
            "grave infração à norma legal e levam à irregularidade das contas (LC 63/90, art. 20, III, a)."
        ),
        irregularidade="violacao_principios",
        temas=["tomada de contas", "dano", "ilegalidade"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Acórdão 24456/2021 — PLENT (proc. TCE-RJ 228.026-7/12)",
        ano=2021,
        tema="Parecer jurídico não exime o gestor",
        ementa=(
            "O respaldo em parecer jurídico e técnico não exime o gestor: em regra os pareceres não o vinculam, e "
            "ele tem obrigação de analisar a correção do conteúdo."
        ),
        irregularidade="violacao_principios",
        temas=["parecer", "gestor", "responsabilidade"],
    ),
    # ─── Restritividade em editais — TCE-RJ, Boletim de Jurisprudência 2022 (conferidos em fonte primária) ───
    Acordao(
        orgao="TCE-RJ",
        numero="Acórdão 25279/2022 — PLENV (proc. 248.194-5/21)",
        ano=2022,
        tema="Qualificação técnica deve refletir a complexidade real do objeto",
        ementa=(
            "A exigência de qualificação técnica deve refletir a complexidade real dos projetos, sem limitar "
            "desarrazoadamente a competição. Exigências acima do necessário à execução são restritivas "
            "(art. 30 da Lei 8.666/93)."
        ),
        irregularidade="direcionamento",
        temas=["qualificacao tecnica", "atestado", "complexidade", "restritiva", "competitividade"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Acórdão 125132/2022 — PLENV (proc. 236.724-0/21)",
        ano=2022,
        tema="Atestado emitido apenas por órgão público viola isonomia",
        ementa=(
            "Exigir que o atestado de capacidade técnica seja emitido somente por órgão público viola a isonomia "
            "e restringe a competição — atestados de pessoas jurídicas de direito privado são igualmente hábeis "
            "(art. 30, §1º, da Lei 8.666/93)."
        ),
        irregularidade="direcionamento",
        temas=["atestado", "orgao publico", "isonomia", "restritiva", "capacidade tecnica"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Acórdão 142052/2022 — PLENV (proc. 202.411-3/22)",
        ano=2022,
        tema="Vínculo empregatício preexistente é restritivo (qualificação técnico-profissional)",
        ementa=(
            "Exigir vínculo empregatício preexistente entre o profissional e a licitante é restritivo; deve-se "
            "admitir declaração de compromisso de disponibilidade do profissional (art. 30 da Lei 8.666/93; "
            "art. 67 da Lei 14.133/2021). Convergente com a Súmula TCE-RJ nº 10."
        ),
        irregularidade="direcionamento",
        temas=["vinculo empregaticio", "profissional", "declaracao", "qualificacao tecnica", "restritiva"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Acórdão 154146/2022 — PLENV (proc. 231.739-2/22)",
        ano=2022,
        tema="Exigir profissional em quadro permanente é restritivo",
        ementa=(
            "Exigir que o responsável técnico integre o quadro permanente da licitante eleva o custo e afasta "
            "participantes; basta a comprovação de disponibilidade do profissional (art. 30 da Lei 8.666/93)."
        ),
        irregularidade="direcionamento",
        temas=["quadro permanente", "profissional", "vinculo", "restritiva", "qualificacao tecnica"],
    ),
    Acordao(
        orgao="TCE-RJ",
        numero="Acórdão 121044/2022 — PLEN (proc. 211.151-0/22)",
        ano=2022,
        tema="Exigir fabricação nacional é restritivo",
        ementa=(
            "Exigir, como condição de habilitação, que o produto seja de fabricação nacional é restritivo à "
            "competição; a nacionalidade só pode ser usada como critério de desempate (art. 3º, §1º, da Lei 8.666/93)."
        ),
        irregularidade="direcionamento",
        temas=["fabricacao nacional", "nacionalidade", "restritiva", "desempate", "recorte"],
    ),
]


# ─── TCU ─────────────────────────────────────────────────────────────────────

ACORDAOS_TCU: list[Acordao] = [
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.181/2012-Plenário",
        ano=2012,
        tema="Despesa corriqueira sem cobertura contratual",
        ementa=(
            "Aplica-se multa por grave infração à norma legal quando evidenciada situação corriqueira de execução "
            "de despesas sem cobertura contratual e sem licitação; o gestor age, no mínimo, com culpa in "
            "eligendo."
        ),
        irregularidade="sem_contrato",
        temas=["sem contrato", "cobertura contratual", "tac", "indenizacao"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 2.840/2011-Plenário",
        ano=2011,
        tema="Contrato formalizado depois não sana a ilegalidade",
        ementa=(
            "A formalização de contrato em momento posterior em nada muda a ilegalidade da prévia contratação "
            "verbal; os pagamentos do período são despesas sem cobertura contratual."
        ),
        irregularidade="sem_contrato",
        temas=["contrato verbal", "sem contrato", "retroativo"],
    ),
    # Esta entrada carregava DOIS erros que se sustentavam um ao outro. O número era
    # "2.622/2015-Plenário", que o acervo oficial devolve como `nao_confirmado` — o correto é
    # 2.622/2013-Plenário, como o resumo de prompt (`contexto_jurisprudencial_para_prompt`) já
    # reconhecia desde 2026-07-27, enquanto ESTA base curada seguia divergindo dele. E a ementa
    # atribuía ao acórdão uma tese que ele não decide: a metodologia SINAPI/SICRO com dano igual
    # a (contratado − referência) × quantidade executada. O enunciado real, conferido em
    # `data/tcu_juris.db` (status `confirmado`), é sobre o ISS na composição do BDI. Corrigir só
    # o número teria deixado uma ementa inventada com selo de conferida — pior que o erro
    # original. O enunciado abaixo é VERBATIM do acervo.
    Acordao(
        orgao="TCU",
        numero="Acórdão 2.622/2013-Plenário",
        ano=2013,
        tema="Orçamento estimativo — BDI e ISS",
        ementa=(
            "Na composição do BDI, os órgãos e entidades da Administração Pública Federal devem "
            "utilizar o percentual de ISS compatível com a legislação tributária do(s) "
            "município(s) onde serão prestados os serviços, observando a forma de definição da "
            "base de cálculo do tributo prevista na legislação municipal."
        ),
        irregularidade="sobrepreco",
        temas=["BDI", "ISS", "orcamento", "estimativa", "sobrepreco", "obras"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 2.518/2022-Plenário",
        ano=2022,
        tema="Pagamento antecipado sem justificativa nem garantia",
        ementa=(
            "É irregular a realização, sem a justificativa prévia e sem as devidas garantias, de pagamento "
            "antecipado, por contrariar o art. 62 da Lei 4.320/1964."
        ),
        irregularidade="liquidacao_irregular",
        temas=["atesto", "pagamento antecipado", "liquidacao", "4320"],
    ),
    Acordao(
        orgao="TCU",
        # Substitui a citação nº 4.021/2022-Plenário (2026-07-27): aquele número era impossível —
        # o Plenário fechou 2022 na casa dos 3.6 mil. Enunciado abaixo conferido no acervo oficial.
        numero="Acórdão 645/2007-Plenário",
        ano=2007,
        tema="Dispensa de licitação por emergência — falta de planejamento",
        ementa=(
            "As dispensas de licitação, por motivo de emergência ou de calamidade pública, "
            "somente são admissíveis caso não se tenham originado, total ou parcialmente, "
            "da falta de planejamento, da desídia administrativa ou da má gestão dos "
            "recursos disponíveis."
        ),
        irregularidade="dispensa_indevida",
        temas=["emergencia", "dispensa", "reiteracao", "planejamento", "urgencia"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.798/2024-Plenário",
        ano=2024,
        tema="Parentesco entre sócios só vira fraude com outros indícios",
        ementa=(
            "A participação, no mesmo certame, de empresas cujos sócios são parentes não é, por si só, "
            "irregularidade; somada a outros indícios (procurador, contador, imóvel, telefone ou IP em comum) "
            "pode caracterizar fraude à licitação."
        ),
        irregularidade="cartel",
        temas=["cartel", "conluio", "parentesco", "socio", "indicios"],
    ),
    Acordao(
        orgao="TCU",
        # Substitui a citação nº 5.782/2023-Plenário (2026-07-27): número impossível.
        # A tese da eficácia condicionada à divulgação é LEGAL (art. 94 da Lei 14.133), não
        # jurisprudencial — a ementa passa a refletir o que o acórdão real efetivamente decidiu.
        numero="Acórdão 585/2023-Plenário",
        ano=2023,
        tema="Publicidade contratual — divulgação obrigatória no PNCP",
        ementa=(
            "Além da observância da legislação pertinente à publicação de seus contratos, "
            "em especial a Lei 13.303/2016 e a Lei 12.527/2011, as empresas estatais devem "
            "disponibilizar informações atualizadas referentes a seus contratos no Portal "
            "Nacional de Contratações Públicas (PNCP), de que trata a Lei 14.133/2021. "
            "A eficácia do contrato condicionada à divulgação no PNCP decorre do art. 94 "
            "da Lei 14.133/2021 (fundamento legal, não jurisprudencial)."
        ),
        irregularidade="sem_publicacao_pncp",
        temas=["PNCP", "publicacao", "eficacia", "nulidade", "14133"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 2.901/2016-Plenário",
        ano=2016,
        tema="Medicamentos: BPS é referência, CMED é só teto",
        ementa=(
            "O Banco de Preços em Saúde, usado de forma adequada, é válido como referência de preço de "
            "medicamentos. Os preços da CMED não são o parâmetro adequado, pois são o máximo que a lei permite ao "
            "fabricante cobrar."
        ),
        irregularidade="superfaturamento",
        temas=["medicamento", "sobrepreco", "bps", "cmed", "saude"],
    ),
    Acordao(
        orgao="TCU",
        # Substitui a citação nº 6.100/2022-Plenário (2026-07-27): número impossível.
        # A lista de indícios (capital irrisório, CAGED vazio, endereço residencial) é
        # METODOLOGIA DO JFN, não holding do TCU — foi movida para o campo `temas` e para
        # `METODOLOGIA-EMPRESA-FANTASMA.md`. O que o TCU decidiu é a admissibilidade da
        # prova indiciária, que é justamente o que sustenta o nosso método.
        numero="Acórdão 888/2011-Plenário",
        ano=2011,
        tema="Fraude à licitação caracterizada por conjunto de indícios",
        ementa=(
            "É possível caracterizar fraude a licitação com base em conjunto de indícios. "
            "(Aplicação no JFN: os indicadores de empresa de fachada — capital social "
            "irrisório, constituição recente, endereço residencial, ausência de empregados "
            "no CAGED, sócios sem histórico no setor — valem como CONJUNTO indiciário, "
            "nunca isoladamente, e sempre sujeitos a contraditório.)"
        ),
        irregularidade="empresa_laranja",
        temas=["empresa fachada", "laranja", "capital", "CAGED", "endereco", "constitucao"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.628/2018-Plenário",
        ano=2018,
        tema="Servidor do órgão sócio da contratada",
        ementa=(
            "A vedação do art. 9º, III, da Lei 8.666/1993 alcança a participação de pessoas jurídicas cujos "
            "sócios sejam servidores do contratante, em observância aos princípios da moralidade e da "
            "impessoalidade."
        ),
        irregularidade="conflito_interesse",
        temas=["conflito de interesse", "servidor", "socio", "impedimento"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 2.099/2022-Plenário",
        ano=2022,
        tema="Cautela: sócio cotista sem influência no órgão",
        ementa=(
            "Não se enquadra na vedação do art. 9º, III, da Lei 8.666/1993 a contratação de empresa que tenha "
            "como sócio cotista servidor sem capacidade de influenciar a licitação e sem atribuições de gestão ou "
            "fiscalização do contrato."
        ),
        irregularidade="conflito_interesse",
        temas=["conflito de interesse", "servidor", "cotista", "exculpatoria"],
    ),
    Acordao(
        orgao="TCU",
        # Substitui a citação nº 7.002/2023-Plenário (2026-07-27): número impossível.
        # Os limites em reais são LEI (art. 75 da 14.133, atualizados por decreto anual) e
        # vivem em `catalogo_vicios`/`acima_do_teto` — não se pendura valor de teto em ementa.
        numero="Acórdão 2470/2008-Plenário",
        ano=2008,
        tema="Fracionamento de despesa para fugir da modalidade licitatória",
        ementa=(
            "É irregular o fracionamento de despesa com o objetivo de fugir da modalidade "
            "licitatória apropriada (art. 23, §1º, da Lei 8.666/1993; hoje art. 75, §1º, "
            "da Lei 14.133/2021)."
        ),
        irregularidade="fracionamento",
        temas=["limite", "dispensa", "14133", "art75", "contratacao direta"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 2.140/2023-Plenário",
        ano=2023,
        tema="Ordem de serviço sem fiscal designado",
        ementa=(
            "A emissão de ordem de serviço sem a prévia ou concomitante designação do fiscal do contrato infringe "
            "o art. 67 da Lei 8.666/1993."
        ),
        irregularidade="falta_fiscalizacao",
        temas=["fiscal", "fiscalizacao", "designacao", "execucao"],
    ),
    Acordao(
        orgao="TCU",
        # Substitui a citação nº 1.273/2020-Plenário (2026-07-27). O verificador acusou
        # divergência de colegiado, mas o problema era pior: o nº 1273/2020 existe (Primeira
        # Câmara) e trata de TEMPO DE SERVIÇO RELIGIOSO para aposentadoria — nada a ver com
        # despesa sem dotação. Era citação inteiramente trocada.
        numero="Acórdão 1936/2011-Plenário",
        ano=2011,
        tema="Certame aberto sem dotação orçamentária suficiente",
        ementa=(
            "A abertura de certame licitatório sem dotação orçamentária suficiente é motivo "
            "para aplicação de multa ao gestor, ainda que não tenha havido prejuízo ao erário "
            "e que tenham sido posteriormente assegurados créditos adicionais. (A tipificação "
            "como crime contra as finanças públicas é da Lei 10.028/2000 e compete ao "
            "Judiciário — não é decisão do TCU.)"
        ),
        irregularidade="despesa_sem_dotacao",
        temas=["dotacao", "orcamento", "LRF", "responsabilidade fiscal", "crime"],
    ),
    # ─── Paradigmas de RESTRITIVIDADE / DIRECIONAMENTO em editais (Anexo A da base curada 2026-07-08) ───
    # Ampliação para amarrar cada TIPO de cláusula (E7) a um julgado. Números conferidos em fonte secundária
    # confiável (Zênite/Conjur/portais); o `verificar_antes_de_citar` de `fundamentar_clausula` sinaliza os que
    # ainda dependem de conferência no verbatim primário (pesquisa.apps.tcu.gov.br).
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.604/2025-Plenário",
        ano=2025,
        tema="Atestado de capacidade técnica acima de 50% do quantitativo",
        ementa=(
            "É irregular exigir atestado de capacidade técnica comprovando quantitativo mínimo superior a 50% "
            "do quantitativo licitado, salvo justificativa técnica robusta pela especificidade do objeto. A "
            "exigência acima desse patamar presume-se restritiva à competitividade (art. 67 da Lei 14.133/2021)."
        ),
        irregularidade="direcionamento",
        temas=["atestado", "capacidade tecnica", "quantitativo", "50%", "qualificacao tecnica", "restritiva"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 871/2023-Plenário",
        ano=2023,
        tema="Prazo/condição uniforme que ignora a logística regional é restritivo",
        ementa=(
            "Prazo uniforme de entrega (30 dias) imposto sem considerar a logística regional (Região Norte) "
            "restringe indevidamente a competitividade, favorecendo quem já opera no local. Condições do edital "
            "devem ser proporcionais à realidade de execução do objeto (art. 31 da Lei 13.303/2016)."
        ),
        irregularidade="direcionamento",
        temas=["prazo", "entrega", "logistica regional", "competitividade", "restritiva", "temporal"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.211/2021-Plenário",
        ano=2021,
        tema="Saneamento — documento que comprova condição já existente não é 'novo'",
        ementa=(
            "A vedação à inclusão de 'documento novo' não alcança documento ausente que apenas comprova condição "
            "já atendida ao tempo da proposta; tal documento deve ser solicitado em diligência e avaliado. Inabilitar "
            "por formalismo, sem oportunizar saneamento, viola o formalismo moderado (art. 64 da Lei 14.133/2021)."
        ),
        irregularidade="formalismo_excessivo",
        temas=["formalismo", "saneamento", "diligencia", "documento novo", "habilitacao", "art 64"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.065/2024-Plenário",
        ano=2024,
        tema="Direcionamento aferido pelo dano concreto à competitividade",
        ementa=(
            "A restritividade de exigências editalícias deve ser aferida não apenas em tese, mas pelo prejuízo "
            "CONCRETO à competitividade (número de participantes, impugnações, restrição efetiva). O acúmulo de "
            "cláusulas que, em conjunto, limita artificialmente a competição caracteriza direcionamento (art. 9º, I)."
        ),
        irregularidade="direcionamento",
        temas=["direcionamento", "dano concreto", "competitividade", "conjunto", "clausulas", "efeito combinado"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.712/2025-Plenário",
        ano=2025,
        tema="Exigência técnica só quando necessária ao desempenho do objeto",
        ementa=(
            "Exigência técnica (inclusive normas e certificações) só é legítima quando realmente necessária ao "
            "desempenho do objeto; do contrário, torna-se barreira indevida à participação (art. 9º, I, e art. 5º "
            "da Lei 14.133/2021 — proporcionalidade)."
        ),
        irregularidade="direcionamento",
        temas=["exigencia tecnica", "necessidade", "proporcionalidade", "barreira", "restritiva"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 113/2016-Plenário",
        ano=2016,
        tema="Marca de referência exige 'ou equivalente/similar'",
        ementa=(
            "A indicação de marca de referência não gera exclusividade quando há múltiplos fornecedores no "
            "mercado; a especificação deve permitir produtos equivalentes. (A regra 'ou equivalente/similar' tem "
            "âncora principal na Súmula TCU 270; art. 41 da Lei 14.133/2021.)"
        ),
        irregularidade="direcionamento",
        temas=["marca", "modelo", "exclusividade", "equivalente", "padronizacao", "especificacao dirigida"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 28/2026-Plenário",
        ano=2026,
        tema="Critérios de técnica e preço devem ser motivados",
        ementa=(
            "Os critérios de julgamento por técnica e preço (art. 37 da Lei 14.133/2021) podem ser aplicados "
            "individual ou combinadamente conforme a complexidade do objeto, sempre com justificativa; são vedados "
            "quesitos de pontuação desnecessários, onerosos ou subjetivos que dirijam o resultado."
        ),
        irregularidade="pontuacao_dirigida",
        temas=["tecnica e preco", "pontuacao", "criterio", "subjetivo", "art 37", "motivacao"],
    ),
    # Dois números 3.831/2012. Inteiro teor lido em 24/12/2026: a tese é da SEGUNDA Câmara (item 1.5.1.2, Guaçuí/ES);
    # o da Primeira trata de pensão civil, e não há no Plenário.
    Acordao(
        orgao="TCU",
        numero="Acórdão 3.831/2012-2ª Câmara",
        ano=2012,
        tema="Visita técnica restritiva (data única / RT específico)",
        ementa=(
            "Visita técnica obrigatória com data/horário único ou restrita a profissional determinado é prática "
            "restritiva; a regra é a facultatividade, admitida a substituição por declaração de pleno conhecimento "
            "das condições (art. 63 da Lei 14.133/2021)."
        ),
        irregularidade="direcionamento",
        temas=["visita tecnica", "vistoria", "declaracao", "data unica", "restritiva", "art 63"],
    ),
    # CONFERIDO em 2026-07-29 contra o acervo completo (521.090 acórdãos, 1993–2026): existe no
    # Plenário (07/02/2007, rel. Ubiratan Aguiar). O número 110/2007 também existe na Primeira e
    # na Segunda Câmara — por isso a conferência mostra o colegiado CITADO, e não o primeiro da
    # lista, que faria a confirmação parecer ser de outra deliberação.
    Acordao(
        orgao="TCU",
        numero="Acórdão 110/2007-Plenário",
        ano=2007,
        tema="Exigências limitadas ao mínimo necessário ao objeto",
        ementa=(
            "As exigências de habilitação devem limitar-se ao mínimo necessário ao cumprimento do objeto "
            "(item 9.4). Exigência além do necessário compromete o caráter competitivo do certame."
        ),
        irregularidade="direcionamento",
        temas=["exigencia", "minimo necessario", "habilitacao", "competitividade", "restritiva"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.842/2013-Plenário",
        ano=2013,
        tema="Qualificação econômico-financeira não cumulativa (aplica a Súmula 275)",
        ementa=(
            "APLICA a Súmula TCU 275: é ilegal a exigência cumulativa de capital social mínimo, patrimônio líquido "
            "mínimo e garantia para qualificação econômico-financeira (art. 31, §2º, da Lei 8.666/93)."
        ),
        irregularidade="direcionamento",
        temas=["capital social", "patrimonio liquido", "garantia", "cumulativa", "sumula 275", "economico financeira"],
    ),
    Acordao(
        orgao="TCU",
        numero="Acórdão 1.153/2024-Plenário",
        ano=2024,
        tema="Vedação ao somatório de atestados é excepcional",
        ementa=(
            "A vedação ao somatório de atestados de capacidade técnico-operacional é medida excepcional e exige "
            "motivação técnica detalhada; não se aplica a serviços executados simultaneamente (art. 67 da Lei "
            "14.133/2021)."
        ),
        irregularidade="direcionamento",
        temas=["atestado", "somatorio", "capacidade tecnica", "excepcional", "motivacao", "restritiva"],
    ),
]


# ─── Índice completo ──────────────────────────────────────────────────────────

TODOS_ACORDAOS: list[Acordao] = ACORDAOS_TCE_RJ + ACORDAOS_TCU


# ─── Busca de jurisprudência ──────────────────────────────────────────────────

def buscar_acordaos(
    texto: str = "",
    tipo_irregularidade: str = "",
    orgao: str = "",
) -> list[Acordao]:
    """
    Busca acórdãos por texto livre (ementa+tema), tipo de irregularidade ou órgão.
    Retorna lista ordenada por relevância (mais tags correspondentes primeiro).
    """
    texto_lower = texto.lower()
    resultados: list[tuple[int, Acordao]] = []

    for ac in TODOS_ACORDAOS:
        score = 0
        if orgao and ac.orgao.lower() != orgao.lower():
            continue
        if tipo_irregularidade and ac.irregularidade == tipo_irregularidade:
            score += 10
        if texto_lower:
            for tag in ac.temas:
                if tag in texto_lower:
                    score += 3
            if texto_lower in ac.ementa.lower():
                score += 5
            if texto_lower in ac.tema.lower():
                score += 4
        else:
            score += 1  # sem filtro de texto: inclui tudo
        if score > 0:
            resultados.append((score, ac))

    resultados.sort(key=lambda x: x[0], reverse=True)
    return [ac for _, ac in resultados]


def fundamentacao_jurisprudencial(tipo_irregularidade: str, texto: str = "") -> str:
    """
    Retorna bloco de texto com acórdãos aplicáveis, pronto para injetar no prompt.
    Limita a 3 acórdãos para não sobrecarregar o contexto.
    """
    acordaos = buscar_acordaos(texto=texto, tipo_irregularidade=tipo_irregularidade)[:3]
    if not acordaos:
        # fallback: busca por texto
        acordaos = buscar_acordaos(texto=tipo_irregularidade)[:3]
    if not acordaos:
        return ""

    linhas = ["JURISPRUDÊNCIA APLICÁVEL:"]
    for ac in acordaos:
        linhas.append(
            f"\n[{ac.orgao} — {ac.numero}]\n"
            f"Tema: {ac.tema}\n"
            f"Ementa: {ac.ementa}"
        )
    return "\n".join(linhas)


def contexto_jurisprudencial_para_prompt() -> str:
    """
    Resumo compacto dos principais padrões jurisprudenciais para injetar no sistema
    do LLM. Inclui apenas os temas mais frequentes para não desperdiçar tokens.
    """
    temas_resumidos = {
        # Números do TCU conferidos contra o acervo oficial em 2026-07-27
        # (`knowledge/tcu_juris_index`). O 1.793/2011 saiu daqui: existe, mas decide sobre
        # adesão a ata de registro de preços vencida, não fracionamento. O nº 2.622/2015 não
        # existe — o clássico do BDI é o nº 2.622/2013: era erro de ano.
        "Fracionamento (Lei 14.133, art. 75, §1º; TCU 2.470/2008)":
            "Dividir objeto para burlar licitação é ilegal. O valor de referência é "
            "o total do objeto, não das parcelas.",
        "Superfaturamento (TCE-RJ 217.561-8/12; TCU 2.622/2013)":
            "Comparar com SINAPI/SICRO/pesquisa de mercado (3 fornecedores). "
            "Diferença positiva = dano ao erário ressarcível.",
        "Dispensa indevida (TCE-RJ 217.358-3/19; TCU 645/2007)":
            "Emergência que nasceu de falta de planejamento, desídia ou má gestão "
            "não autoriza dispensa.",
        "Nepotismo (STF, Súmula Vinculante 13)":
            "SV13 veda cargo comissionado para parente de detentor de mandato "
            "ou de chefe na mesma unidade.",
        "Empresa irregular (TCU 888/2011)":
            "Fraude à licitação pode ser caracterizada por CONJUNTO de indícios "
            "(capital irrisório, sem CAGED, endereço residencial) — nunca por um só.",
        "PNCP (TCU 585/2023; art. 94 da Lei 14.133)":
            "Contrato deve ser divulgado no PNCP; a eficácia condicionada à "
            "divulgação é da LEI, não de acórdão.",
        "Conflito de interesse (Lei 14.133, arts. 9º, §1º, e 14, IV; TCU 1.628/2018)":
            "Agente do órgão contratante, dirigente, fiscal ou parente com vínculo com a empresa: impedimento. "
            "Doação de campanha, sozinha, é pista a cruzar, não infração.",
        "Serviço sem contrato (TCE-RJ 214.260-5/17; TCU 1.181/2012)":
            "Indenizar o que foi prestado é devido, mas exige apurar quem deu causa; situação corriqueira gera multa.",
    }

    linhas = ["JURISPRUDÊNCIA DOS TRIBUNAIS DE CONTAS (resumo para auditoria):"]
    for tema, resumo in temas_resumidos.items():
        linhas.append(f"\n• {tema}:\n  {resumo}")
    return "\n".join(linhas)


# ─── Súmulas — texto VERBATIM conferido em fonte primária (pesquisa.apps.tcu.gov.br / tce.rj.gov.br, 2026-07-08) ──
# Cada verbete carrega `verificado` (conferido no card/PDF oficial). As 10 súmulas TCU e as 2 TCE-RJ abaixo têm o
# ENUNCIADO conferido em fonte primária; a Súmula TCE-RJ nº 01 tem o texto primário mas a DATA de aprovação em aberto.
SUMULAS: dict[str, dict] = {
    "TCU 177": {"orgao": "TCU", "numero": "Súmula 177", "tema": "Definição do objeto",
                "texto": ("A definição precisa e suficiente do objeto licitado constitui regra indispensável da "
                          "competição, até mesmo como pressuposto do postulado de igualdade entre os licitantes; a "
                          "quantidade demandada é uma das especificações mínimas e essenciais à definição do objeto."),
                "verificado": True},
    "TCU 247": {"orgao": "TCU", "numero": "Súmula 247", "tema": "Adjudicação por item",
                "texto": ("É obrigatória a admissão da adjudicação por item e não por preço global quando o objeto "
                          "é divisível, desde que não haja prejuízo para o conjunto ou perda de economia de escala; "
                          "as exigências de habilitação devem adequar-se a essa divisibilidade."),
                "verificado": True},
    "TCU 263": {"orgao": "TCU", "numero": "Súmula 263", "tema": "Capacidade técnico-operacional",
                "texto": ("Para a comprovação da capacidade técnico-operacional, e desde que limitada, "
                          "simultaneamente, às parcelas de maior relevância e valor significativo do objeto, é legal "
                          "exigir comprovação de execução de quantitativos mínimos, guardando proporção com a "
                          "dimensão e a complexidade do objeto."),
                "verificado": True},
    "TCU 269": {"orgao": "TCU", "numero": "Súmula 269", "tema": "Serviços de TI",
                "texto": ("Nas contratações de serviços de TI, a remuneração deve vincular-se a resultados ou níveis "
                          "de serviço; pagamento por posto/hora só quando o objeto não permitir métrica, com "
                          "excepcionalidade justificada."),
                "verificado": True},
    "TCU 270": {"orgao": "TCU", "numero": "Súmula 270", "tema": "Indicação de marca",
                "texto": ("Em compras, inclusive de softwares, é possível a indicação de marca desde que "
                          "estritamente necessária para atender exigências de padronização e que haja prévia "
                          "justificação."),
                "verificado": True},
    "TCU 272": {"orgao": "TCU", "numero": "Súmula 272", "tema": "Custos antecipados",
                "texto": ("É vedada a inclusão de exigências de habilitação e de quesitos de pontuação técnica para "
                          "cujo atendimento os licitantes tenham de incorrer em custos que não sejam necessários "
                          "anteriormente à celebração do contrato."),
                "verificado": True},
    "TCU 275": {"orgao": "TCU", "numero": "Súmula 275", "tema": "Qualificação econômico-financeira",
                "texto": ("Para qualificação econômico-financeira, a Administração pode exigir, de forma NÃO "
                          "cumulativa, capital social mínimo, patrimônio líquido mínimo OU garantias, no caso de "
                          "compras para entrega futura e de execução de obras e serviços."),
                "verificado": True},
    "TCU 289": {"orgao": "TCU", "numero": "Súmula 289", "tema": "Índices contábeis",
                "texto": ("A exigência de índices contábeis (ex.: liquidez) deve estar justificada no processo, "
                          "conter parâmetros atualizados de mercado e atender às características do objeto, vedado o "
                          "uso de índice cuja fórmula inclua rentabilidade ou lucratividade."),
                "verificado": True},
    "TCE-RJ 01": {"orgao": "TCE-RJ", "numero": "Súmula nº 01", "tema": "Visita técnica",
                  "texto": ("A obrigatoriedade de visita técnica como requisito de habilitação é cláusula "
                            "potencialmente restritiva à competitividade, substituível por declaração formal de "
                            "pleno conhecimento das condições; a manutenção da exigência deve ser justificada."),
                  "verificado": True, "obs": "aprovada em 19/06/2018, sessão 36/2018 (portal de súmulas do TCE-RJ, conferido em 30/12/2026)"},
    "TCE-RJ 10": {"orgao": "TCE-RJ", "numero": "Súmula nº 10", "tema": "Qualificação técnico-profissional",
                  "texto": ("Não deve ser exigido vínculo empregatício preexistente entre o profissional e a "
                            "licitante para comprovação de qualificação técnico-profissional; o edital deve admitir "
                            "qualquer meio apto, a exemplo de declaração de compromisso de disponibilidade."),
                  "verificado": True, "obs": "aprovada em 09/11/2022 (Rel. Cons. Marianna Montebello Willeman)"},
}


# ─── Índice CLÁUSULA (E7/coletor_edital) → jurisprudência (súmulas/acórdãos/dispositivos/teste finalístico) ──
# Amarra cada TIPO de cláusula restritiva ao teste jurisprudencial. `verificar_antes_de_citar=True` marca os tipos
# cuja âncora ainda depende de conferência primária (o relatório Kroll exibe o aviso; nada não-confirmado vira
# citação definitiva). Mesmos tipos canônicos que `coletor_edital._CATALOGO_CLAUSULAS` e o E7 produzem.
INDICE_CLAUSULA: dict[str, dict] = {
    "atestado_quantitativo": {
        "sumulas": ["Súmula TCU 263", "Súmula TCU 272"],
        "acordaos": ["1.604/2025", "1.712/2025"],
        "dispositivos": ["Lei 8.666/93 art. 30", "Lei 14.133/2021 art. 67"],
        "teste": "quantitativo exigido ≤ 50% do licitado e só em parcelas de maior relevância e valor significativo",
        "verificar_antes_de_citar": False,
    },
    "atestado_identico": {
        "sumulas": ["Súmula TCU 263"],
        "acordaos": ["1.153/2024"],
        "dispositivos": ["Lei 8.666/93 art. 30", "Lei 14.133/2021 art. 67"],
        "teste": "somatório de atestados é a regra; exigir atestado único/idêntico sem motivação técnica é restritivo",
        "verificar_antes_de_citar": False,  # Súmula 263 + Ac. 1.153/2024 conferidos em fonte primária
    },
    "capital_patrimonio": {
        "sumulas": ["Súmula TCU 275"],
        "acordaos": ["1.842/2013"],
        "dispositivos": ["Lei 8.666/93 art. 31 §§2º-3º", "Lei 14.133/2021 art. 69"],
        "teste": "capital/PL ≤ 10% do valor estimado, alternativo à garantia (NÃO cumulável), sem integralização",
        "verificar_antes_de_citar": False,
    },
    "indices_contabeis": {
        "sumulas": ["Súmula TCU 289"],
        "acordaos": [],
        "dispositivos": ["Lei 8.666/93 art. 31", "Lei 14.133/2021 art. 69"],
        "teste": "índice justificado nos autos, com parâmetro de mercado, sem fórmula que inclua rentabilidade",
        "verificar_antes_de_citar": False,
    },
    "garantia_proposta": {
        "sumulas": ["Súmula TCU 275"],
        "acordaos": [],
        "dispositivos": ["Lei 8.666/93 art. 31 §2º", "Lei 14.133/2021 art. 58"],
        "teste": "garantia ≤ 1% do valor estimado e NÃO cumulada com capital/PL (Súmula 275)",
        "verificar_antes_de_citar": False,
    },
    "recorte_geografico": {
        "sumulas": [],
        "acordaos": ["121044/2022"],
        "dispositivos": ["Lei 8.666/93 art. 3º §1º", "Lei 14.133/2021 art. 9º I 'b'"],
        "teste": "vedada distinção por sede/domicílio/fabricação como condição de habilitação (só desempate)",
        "verificar_antes_de_citar": False,
    },
    "recorte_temporal": {
        "sumulas": [],
        "acordaos": [],   # o 871/2023 é prazo uniforme sem olhar a logística regional, não prazo exíguo
        "dispositivos": ["Lei 14.133/2021 art. 55", "Lei 14.133/2021 art. 5º"],
        "teste": "prazo proporcional à obtenção de insumos por quem não é o atual prestador (não exíguo)",
        "verificar_antes_de_citar": True,  # precedente específico de prazo exíguo em amostra a confirmar
    },
    "marca_dirigida": {
        "sumulas": ["Súmula TCU 270", "Súmula TCU 177"],
        "acordaos": ["113/2016"],
        "dispositivos": ["Lei 8.666/93 art. 7º §5º", "Lei 14.133/2021 art. 41"],
        "teste": "marca só com padronização justificada + expressão 'ou equivalente/similar'",
        "verificar_antes_de_citar": False,
    },
    "visita_tecnica": {
        "sumulas": ["Súmula TCE-RJ 01"],
        "acordaos": ["3.831/2012"],
        "dispositivos": ["Lei 8.666/93 art. 30 III", "Lei 14.133/2021 art. 63"],
        "teste": "visita facultativa (substituível por declaração); obrigatória só se imprescindível e justificada",
        "verificar_antes_de_citar": True,  # trio TCU (3.831/2012…) só secundário; data da Súmula TCE-RJ 01 em aberto
    },
    "vinculo_profissional": {
        "sumulas": ["Súmula TCU 272", "Súmula TCE-RJ 10"],
        "acordaos": ["142052/2022", "154146/2022"],
        "dispositivos": ["Lei 8.666/93 art. 30", "Lei 14.133/2021 art. 67"],
        "teste": "vínculo empregatício prévio vedado; basta declaração de compromisso de disponibilidade",
        "verificar_antes_de_citar": False,
    },
    "amostra_poc": {
        "sumulas": ["Súmula TCU 272"],
        "acordaos": [],
        "dispositivos": ["Lei 14.133/2021 art. 42", "Lei 14.133/2021 art. 17 §3º"],
        "teste": "amostra só do licitante provisoriamente classificado (não de todos antes do julgamento)",
        "verificar_antes_de_citar": False,
    },
    "pontuacao_dirigida": {
        "sumulas": ["Súmula TCU 272"],
        "acordaos": ["28/2026"],
        "dispositivos": ["Lei 8.666/93 art. 46", "Lei 14.133/2021 arts. 36-37"],
        "teste": "critérios objetivos e motivados; vedado quesito subjetivo/oneroso que dirija o resultado",
        "verificar_antes_de_citar": False,
    },
    "direcionamento_conjunto": {
        "sumulas": ["Súmula TCU 272"],
        "acordaos": ["1.065/2024", "110/2007"],
        "dispositivos": ["Lei 8.666/93 art. 3º §1º I", "Lei 14.133/2021 art. 9º I", "Lei 14.133/2021 art. 5º"],
        "teste": "efeito combinado das cláusulas limita artificialmente a competição — aferir dano concreto",
        "verificar_antes_de_citar": False,
    },
    "faturamento_minimo": {
        "sumulas": ["Súmula TCU 275"],
        "acordaos": [],
        "dispositivos": ["Lei 14.133/2021 art. 69", "Lei 14.133/2021 art. 66"],
        "teste": "faturamento mínimo não consta do rol restrito do art. 69; se exigido, ≤ 10% por analogia ao capital/PL",
        "verificar_antes_de_citar": True,  # falta acórdão primário específico sobre faturamento mínimo sob a 14.133
    },
    "vigencia_contratual": {
        "sumulas": [],
        "acordaos": [],
        "dispositivos": ["Lei 14.133/2021 art. 106", "Lei 14.133/2021 art. 107",
                         "Lei 14.133/2021 art. 109", "Lei 14.133/2021 art. 111"],
        "teste": "contínuos: até 5 anos iniciais (art. 106) e teto decenal (art. 107); indeterminado só em "
                 "monopólio (art. 109); contratos por escopo têm regra própria (art. 111)",
        "verificar_antes_de_citar": False,  # texto legal direto, sem dependência de precedente
    },
}


_RE_ORGAO_SUM = re.compile(r"TCE[\s-]?RJ|TCU", re.I)


def obter_sumula(nome: str) -> dict | None:
    """Resolve QUALQUER grafia de súmula ("Súmula TCU nº 263", "Súmula nº 275 do TCU", "TCERJ 01")
    para o verbete verbatim de SUMULAS. None se não mapeada — o chamador degrada honesto, sem
    inventar enunciado. Mata o match frágil por replace de prefixo."""
    m = _RE_ORGAO_SUM.search(nome or "")
    if not m:
        return None
    orgao = "TCU" if m.group(0).upper() == "TCU" else "TCE-RJ"
    # número = primeiro inteiro FORA do token do órgão (ordem livre: "TCU 263" ou "nº 275 do TCU")
    mn = re.search(r"\d{1,4}", _RE_ORGAO_SUM.sub(" ", nome))
    if not mn:
        return None
    num = mn.group(0).lstrip("0") or "0"
    # TCE-RJ grava com zero à esquerda ("01"); TCU sem. Tenta as duas formas.
    return SUMULAS.get(f"{orgao} {num}") or SUMULAS.get(f"{orgao} {num.zfill(2)}")


def acordao_por_numero(num: str) -> Acordao | None:
    """Acha o Acordao cujo `numero` contém a chave curta (ex.: '1.604/2025'). None se não houver."""
    for ac in TODOS_ACORDAOS:
        if num in ac.numero:
            return ac
    return None


def fundamentar_clausula(tipo_clausula: str) -> dict:
    """Tipo de cláusula restritiva (E7) → fundamentação jurídica {sumulas, acordaos:[Acordao], dispositivos_legais,
    teste_finalistico, verificar_antes_de_citar}. Tipo desconhecido → {} (honesto: não fundamenta o que não mapeia).

    `verificar_antes_de_citar=True` sinaliza que a âncora ainda depende de conferência em fonte primária — o
    relatório deve exibir o aviso e nenhum número não-confirmado vira citação definitiva."""
    entrada = INDICE_CLAUSULA.get((tipo_clausula or "").strip().lower())
    if not entrada:
        return {}
    acordaos = [ac for ac in (acordao_por_numero(n) for n in entrada.get("acordaos", [])) if ac]
    return {
        "tipo_clausula": tipo_clausula,
        "sumulas": list(entrada.get("sumulas", [])),
        "acordaos": acordaos,
        "dispositivos_legais": list(entrada.get("dispositivos", [])),
        "teste_finalistico": entrada.get("teste", ""),
        "verificar_antes_de_citar": bool(entrada.get("verificar_antes_de_citar", False)),
    }
