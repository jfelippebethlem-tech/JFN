# -*- coding: utf-8 -*-
"""Lex — CONHECIMENTO estático dos red flags + helpers puros (zero I/O).

Catálogo _RF/_MATRIZ, ramos de objeto, grau 🟢🟡🔴, passo exculpatório,
destinatários e elemento subjetivo. Extraído de lex.py (split 2026-07-06);
comportamento idêntico, coberto por tests/test_lex_snapshot.py.
"""
from __future__ import annotations

import re


# Red flags (resumo operacional; detalhe em docs/LEX-BASE-JURIDICA.md)
_RF = {
    # Inconsistências de REGISTRO provadas pelo código no próprio SIAFE (lex_fatos.achados_contabeis, 20/11/2026).
    "C-PAGO>NL": ("Pagamento acima do valor liquidado na mesma nota de liquidação",
                  "Arts. 62-64 Lei 4.320/64 (pagamento só após a regular liquidação e no valor liquidado)"),
    # Escalada do pago entre exercícios (OB SIAFE). Era emitida como R12 ("planejamento de fachada"), cujo nome,
    # defesa e vício do catálogo falam de DFD/ETP genéricos — o parecer chamava um salto de pagamento de
    # "planejamento de fachada" sem ter lido o planejamento (20/11/2026).
    "F-ESCALADA": ("Escalada abrupta do valor pago entre exercícios",
                   "Arts. 5º, 18 e 125 Lei 14.133/2021 (planejamento e limites de acréscimo); arts. 62-63 Lei 4.320/64"),
    "C-OB<NL": ("Ordem bancária emitida antes da liquidação que a fundamenta",
                "Arts. 62-63 Lei 4.320/64 (a liquidação precede o pagamento)"),
    # Achados ESTRUTURAIS da DD (prefixo DD/) com identidade própria — sem entrada aqui o parecer imprimia o
    # código duas vezes e aplicava a defesa de FACHADA a um Termo de Ajuste de Contas (visto em 10/09/2026).
    "DD/TAC-RECORRENTE": ("Pagamento por Termo de Ajuste de Contas como rotina (serviço contínuo sem contrato)",
                          "Decreto RJ 47.283/2020 (art. 4º, III — apuração de responsabilidade a cada termo); Lei 14.133/2021 arts. 147-149 (nulidade e dever de indenizar) e 72-75 (contratação direta exige processo); Lei 8.666/93 art. 59, p. ún. (fatos até 2023)"),
    "DD/RF-TAC": ("Pagamento por Termo de Ajuste de Contas (sinal nas OBs)",
                  "Decreto RJ 47.283/2020; Lei 14.133/2021 arts. 147-149"),
    "DD/LISTA-SUJA": ("Empregador no Cadastro do MTE por trabalho análogo ao de escravo",
                      "Portaria MTE 671/2021 (Cadastro de Empregadores); art. 7º, XXXIII CF/88; art. 14, IV e art. 156 Lei 14.133/2021 (idoneidade/sanções)"),
    "DD/EMERGENCIA-SIGA": ("Emergência como regime de contratação (Portal SIGA)",
                           "Art. 75, VIII e §6º Lei 14.133/2021; art. 24, IV Lei 8.666/93 (revogada — fatos até 2023); vedação de emergência por falta de planejamento"),
    "DD/DIRETA-PCRJ": ("Contratação direta como regime na Prefeitura do Rio (ContasRio)",
                       "Arts. 72, 74 e 75 Lei 14.133/2021 (inexigibilidade/dispensa: motivação e excepcionalidade); art. 25 Lei 8.666/93 (revogada — fatos até 2023)"),
    "DD/SANCAO-SIGA": ("Sanção administrativa/judicial VIGENTE no registro estadual (Portal SIGA)",
                       "Art. 156, III-IV e §§ Lei 14.133/2021; art. 7º Lei 10.520/02 (revogada — fatos até 2023); art. 87, III-IV Lei 8.666/93 (revogada — fatos até 2023); art. 12 Lei 8.429/92 (sanção judicial; dolo específico exigido pós-Lei 14.230/2021)"),
    "DD/SOCIO-AGENTE": ("Sócio da contratada é agente público (folha pública × QSA)",
                        "Lei 14.133/2021 art. 14, IV e art. 9º, §1º; Lei 8.429/92 arts. 9º e 11 (dolo específico, pós-14.230)"),
    "R2": ("Fracionamento de despesa", "Art. 75, §1º, I e II, e §2º Lei 14.133/2021; Art. 23 §§1º-5º Lei 8.666/93 (revogada — fatos até 2023)"),
    # O4.9: pagamento recorrente de valor idêntico é SINAL de série de contrato contínuo, não fracionamento (R2) — o
    # art. 75 §1º soma CONTRATAÇÕES distintas por objeto, UG e exercício, não pagamentos ao mesmo credor
    "S/VALORES-IDENTICOS": ("Pagamentos recorrentes de valor idêntico (sinal, não achado)",
                            "Lei 4.320/64 arts. 62-63 (liquidação por competência); não é o art. 75 §1º da Lei "
                            "14.133/2021 (fracionamento soma contratações, não pagamentos)"),
    "R3": ("Pesquisa de preços frágil / possível sobrepreço", "Art. 23 Lei 14.133; Acórdão 1875/2021-TCU (cesta de preços)"),
    "R4": ("Sobrepreço / superfaturamento (valores fora de referência)", "Art. 11 III Lei 14.133; Acórdão 2622/2013-TCU (BDI)"),
    "R5": ("Inexigibilidade/dispensa possivelmente indevida", "Art. 74 Lei 14.133 / Art. 25 Lei 8.666 (revogada — fatos até 2023); art. 337-E CP (contratação direta ilegal)"),
    "R6": ("Alteração de controle societário após receita pública relevante", "Art. 14 Lei 14.133/2021 (idoneidade); art. 11 Lei 8.429/92 (dolo específico e rol taxativo — Lei 14.230/2021); ACFE — change-of-control/nominee"),
    "R7": ("Restrição de competitividade", "Art. 9º, I, Lei 14.133; Art. 3º §1º Lei 8.666 (revogada — fatos até 2023)"),
    "R8": ("Concentração de fornecedor / risco de captura (bid rigging)", "Art. 37 CF/88; Art. 36 §3º I 'd' Lei 12.529; ACFE/OCDE"),
    "R9": ("Aditivos sucessivos acima dos limites", "Arts. 125-126 Lei 14.133 (25%; 50% p/ reforma de edifício ou equipamento); Art. 65 §1º Lei 8.666 (revogada — fatos até 2023)"),
    "R10": ("Liquidação irregular / pagamento atípico (estornos)", "Arts. 62-63 Lei 4.320/64; Decreto 93.872/86 art. 38"),
    "R11": ("Atividade-fim (CNAE) incompatível com o objeto contratado", "Art. 62, II c/c art. 67 Lei 14.133 (qualificação técnica); art. 337-L CP (fraude em licitação ou contrato) SE comprovados dolo e entrega diversa; ACFE — shell company"),
    "R12": ("Planejamento de fachada (DFD/ETP/TR genéricos)", "Art. 5º e Art. 18 Lei 14.133"),
    "R13": ("Jogo de planilha (sobrepreço recuperado por aditivo após mergulho na licitação)",
            "Arts. 125-126 Lei 14.133/2021; Acórdãos TCU 1.755/2004 e 2.714/2015-Plenário"),
    "R14": ("Conluio entre licitantes (rodízio/cobertura/supressão — OCDE)",
            "Art. 337-F CP (frustração do caráter competitivo — tipo inserido pelo art. 178 da Lei 14.133/2021; o antigo art. 90 da Lei 8.666/93 foi revogado); Art. 36 Lei 12.529/2011 (CADE)"),
    "R-RAPP": ("Pesquisa de preços (RAPP) frágil: menos de 3 fontes, fonte única ou referências não independentes",
               "Art. 23, §§1º e 4º, e art. 72, II, Lei 14.133/2021 (estimativa por pesquisa com fontes diversas; "
               "inexigibilidade justifica o preço por contratações da própria contratada com terceiros); Decreto RJ "
               "48.816/2023 (pesquisa de preços); Acórdão 1875/2021-TCU (cesta de preços)"),
    "R15": ("Parecer jurídico/controle prévio não acatado sem motivação",
            "Art. 53 Lei 14.133/2021 (controle prévio de legalidade); LINDB art. 22; art. 11 Lei 8.429/92 (dolo específico — Lei 14.230/2021)"),
    # Investigação de Due Diligence (fachada/laranja) — motor investigacao_dd; detalhe na seção II-E.
    "DD/H-END-RESID": ("Sede em endereço de natureza residencial", "indício de fachada — tipificação depende de DOLO e resultado (art. 337-L CP; Lei 8.429 art. 11, rol taxativo e dolo específico desde a Lei 14.230/2021)"),
    "DD/H-END-EXISTE": ("Endereço não confirmado fisicamente (geocodificação)", "indício de fachada — não tipifica por si; art. 337-L CP se comprovados dolo e fraude na execução"),
    "DD/H-COEND": ("Outros fornecedores do Estado na mesma sede", "indício de fachada — tipificação depende de DOLO e resultado (art. 337-L CP; Lei 8.429 art. 11, rol taxativo e dolo específico desde a Lei 14.230/2021)"),
    "DD/H-CAPITAL": ("Capital social ínfimo frente ao recebido", "art. 11 Lei 8.429/92 (exige dolo — Lei 14.230/2021); Art. 69 Lei 14.133 (qualificação econômico-financeira)"),
    "DD/H-RECENTE": ("Empresa recém-aberta antes do 1º recebimento", "indício de fachada — não tipifica por si; art. 337-L CP se comprovados dolo e fraude na execução"),
    "DD/H-SITUACAO": ("Situação cadastral irregular na Receita", "Art. 14 Lei 14.133; Art. 87 Lei 8.666/93 (revogada — fatos até 2023)"),
    "DD/H-PORTE": ("Volume recebido acima do teto do porte declarado", "LC 123/2006; Art. 4º Lei 14.133"),
    "DD/H-SOCIO-UNICO": ("Sócio único com sinais de fachada", "indício de fachada — tipificação depende de DOLO e resultado (art. 337-L CP; Lei 8.429 art. 11, rol taxativo e dolo específico desde a Lei 14.230/2021)"),
    "DD/H-PEP": ("Sócio politicamente exposto (PEP) — relação política", "Art. 9º Lei 14.133; Lei 12.813/13 (conflito de interesses); art. 11 Lei 8.429/92 (exige dolo — Lei 14.230/2021)"),
    "DD/H-BENEFICIO": ("Beneficiário de programa social de subsistência (laranja)", "indício de fachada — tipificação depende de DOLO e resultado (art. 337-L CP; Lei 8.429 art. 11, rol taxativo e dolo específico desde a Lei 14.230/2021)"),
}


# Anatomia do achado (modelo TCU/ISSAI/CGU — ver docs/PESQUISA-DIREITO-ADMIN-CGE.md e
# docs/PESQUISA-DIREITO-ADMIN-DOUTRINA-RJ.md): critério × condição → causa → efeito, com evidência e
# recomendação. Causa/efeito/recomendação por red flag. Base citável (doutrina/improbidade/controle/RJ) no 2º doc.

# Serviços CONTÍNUOS (Lei 14.133 art. 6º XV; contratos de até 10 anos, arts. 106-107): pluralidade de contratos
# por órgão é NORMAL e NÃO é fracionamento. Usado p/ calibrar o red flag R2 (fracionamento × serviço contínuo).
_SERV_CONTINUO_KW = (
    "limpeza", "conserva", "higieniz", "asseio", "zeladoria", "vigilanc", "vigilânc", "seguranca patrimon",
    "segurança patrimon", "manutenc", "manutenç", "mao de obra", "mão de obra", "mao-de-obra", "posto de trabalho",
    "postos de trabalho", "apoio administrativo", "apoio operacional", "recepc", "recepç", "copeir", "brigad",
    "facilit", "terceiriz", "servico continuad", "serviço continuad", "servicos continu", "serviços contínu",
    "jardinagem", "portaria", "dedetiz", "transporte", "lavanderia", "nutric", "alimentac", "alimentaç",
)


def _eh_servico_continuo(objetos) -> bool:
    """True se os objetos contratuais indicam serviço CONTÍNUO (calibra o R2: não acusar fracionamento)."""
    txt = " ".join((o or "") for o in objetos).lower()
    return any(k in txt for k in _SERV_CONTINUO_KW)


# Classificação grosseira de "ramo/natureza" do objeto — núcleo do teste de fracionamento (mesma natureza).
_RAMOS = {
    "limpeza/conservação": ("limpeza", "conserva", "higieniz", "asseio", "zeladoria", "jardinagem", "dedetiz"),
    "vigilância/segurança": ("vigilanc", "vigilânc", "seguranca", "segurança", "portaria", "brigad"),
    "manutenção/reparo": ("manutenc", "manutenç", "reparo", "reforma", "predial"),
    "obras/engenharia": ("obra", "engenharia", "construç", "construc", "paviment", "infraestrutura"),
    "informática/TI": ("informat", "software", "computad", "notebook", "licenç", "tecnologia da inf"),
    "veículos/transporte": ("veicul", "frota", "transporte", "combustiv", "locaç de veic", "locacao de veic"),
    "material/insumos": ("material", "insumo", "aquisic", "aquisiç", "gênero", "genero", "aliment", "medicament"),
    "mão de obra/apoio": ("mao de obra", "mão de obra", "apoio administrativo", "apoio operacional",
                          "terceiriz", "posto de trabalho", "recepc", "recepç", "copeir"),
    "saúde/serviços médicos": ("hospital", "médic", "medic", "saude", "saúde", "leito", "exame"),
}


def _ramo_objeto(obj) -> str:
    """Natureza grosseira do objeto (p/ agrupar 'mesma natureza' no teste de fracionamento)."""
    t = (obj or "").lower()
    for ramo, kws in _RAMOS.items():
        if any(k in t for k in kws):
            return ramo
    palavras = [w for w in re.findall(r"[a-zçãõáéíóúâêô]+", t) if len(w) > 4][:2]
    return " ".join(palavras) or "objeto"
_MATRIZ = {
    "C-PAGO>NL": ("OB emitida sobre NL já esgotada, reemissão sem baixa ou NL corrigida a menor após o pagamento",
                  "pagamento sem liquidação correspondente (dano potencial no excedente)",
                  "requisitar os espelhos das NL e OB citadas e a Guia de Devolução, se houver"),
    "F-ESCALADA": ("novos contratos/aditivos, demanda nova ou pagamento acumulado de exercício anterior",
                   "acréscimo sem lastro contratual ou acima do limite do art. 125",
                   "confrontar o salto com os contratos e aditivos vigentes em cada exercício"),
    "C-OB<NL": ("lançamento contábil retroativo (regularização) ou pagamento antecipado à liquidação",
                "pagamento sem prévia verificação do direito do credor",
                "requisitar o atesto/medição e o espelho da NL; conferir a data do atesto × data da OB"),
    "R2": ("possível divisão da despesa para fugir da modalidade/teto de dispensa",
           "elisão do dever de licitar; restrição à competição e risco de sobrepreço",
           "consolidar a demanda e licitar; apurar o planejamento (DFD/ETP)"),
    "R3": ("instrução deficiente do valor estimado (sem cesta de preços)",
           "risco de sobrepreço não detectado na contratação",
           "exigir pesquisa/cesta de preços (Acórdão 1875/2021-TCU)"),
    "R4": ("ausência de referência de mercado / BDI fora de parâmetro",
           "potencial dano ao erário por preço acima do mercado",
           "recompor preços e, se confirmado, glosar a diferença"),
    "R5": ("enquadramento possivelmente indevido de contratação direta",
           "afastamento da licitação sem amparo legal robusto",
           "verificar a fundamentação (art. 74/75 Lei 14.133); se indevida, anular"),
    "R6": ("controle/administração alterado após a empresa já receber vulto do Estado",
           "possível sucessão/interposição de pessoas (laranja) ou aquisição de empresa 'com contratos'",
           "levantar o histórico de controle (QSA pretérito) e cotejar a troca com a escalada de pagamentos"),
    "R7": ("especificação/habilitação restritiva ou direcionada",
           "redução da competitividade; possível direcionamento",
           "revisar o edital; admitir 'ou equivalente' (art. 9º Lei 14.133)"),
    "R8": ("baixa rotatividade/captura de fornecedor por um órgão",
           "risco de cartel/sobrepreço e dependência do prestador",
           "ampliar a competição; cruzar sócios/endereços dos licitantes"),
    "R9": ("execução além do valor contratado (aditivos sucessivos)",
           "elisão do limite de aditivo (25%/50%) e burla à licitação",
           "auditar os aditivos e os limites (arts. 125-126 Lei 14.133)"),
    "R10": ("falha de liquidação/regularização (estornos, OB R$ 0,00)",
            "risco de pagamento sem liquidação regular",
            "conferir ateste e NL (arts. 62-63 Lei 4.320/64)"),
    "R11": ("atividade econômica de registro (CNAE) diversa do objeto efetivamente contratado",
            "habilitação técnica frágil / empresa de prateleira ou fachada para fim diverso",
            "exigir comprovação de qualificação técnica para o objeto (arts. 62-63 Lei 14.133); "
            "verificar adequação do CNAE e a aptidão operacional real"),
    "R12": ("planejamento de fachada (DFD/ETP/TR genéricos) ou crescimento sem lastro",
            "contratação sem planejamento real; sobre/subdimensionamento",
            "exigir ETP robusto e justificativa da demanda (art. 18 Lei 14.133)"),
    "R13": ("proposta com itens mergulhados na licitação e recuperados por aditivo (jogo de planilha)",
            "vantagem indevida: o desconto do certame é devolvido na execução; dano ao erário "
            "manter o desconto inicial (Ac. TCU 1.755/2004 e 2.714/2015-P)",
            "periciar planilha inicial × aditivos item a item; glosar a recomposição do sobrepreço "
            "(arts. 125-126 Lei 14.133)"),
    "R14": ("padrão de rodízio/cobertura/supressão de propostas entre os mesmos licitantes",
            "competição de fachada: preço de reserva capturado pelo grupo (bid rigging OCDE)",
            "cruzar QSA/vínculos dos licitantes e representar ao MP-RJ e ao CADE "
            "(art. 90 Lei 14.133; art. 36 Lei 12.529)"),
    "R-RAPP": ("valor estimado sem cesta de preços independente (fonte única, < 3 fontes ou referências "
               "negociadas por interessados)",
               "preço de referência sem lastro de mercado: sobrepreço não detectável na contratação",
               "refazer a pesquisa com ≥ 3 fontes independentes (painel de preços, PNCP, contratações similares) "
               "e tratar outliers; na inexigibilidade, comparar com contratos da contratada com terceiros"),
    "R15": ("ressalva de parecer (PGE/CGE/jurídico) aparentemente sem resposta da autoridade",
            "instrução viciada: decisão sem enfrentar o controle prévio de legalidade",
            "localizar o despacho decisório; sem acolhimento nem divergência motivada, representar "
            "(art. 53 Lei 14.133; LINDB art. 22)"),
}


def _fmt_proc(s: str) -> str:
    """Encurta nº de processo concatenado (a base TCE-RJ às vezes junta vários numa célula)."""
    s = (s or "").strip()
    partes = [p.strip() for p in s.split(",") if p.strip()]
    if len(partes) <= 1:
        return s or "—"
    return f"{partes[0]} (+{len(partes)-1})"


def _anatomia(a: dict) -> dict:
    """Decompõe um indício na anatomia do achado de auditoria (critério/condição/causa/efeito/recomendação)."""
    nome, criterio = _RF.get(a["rf"], (a["rf"], "—"))
    causa, efeito, recom = _MATRIZ.get(a["rf"], ("a apurar", "a apurar", "diligência documental"))
    return {"rf": a["rf"], "nome": nome, "criterio": criterio, "condicao": a["obs"],
            "causa": causa, "efeito": efeito, "recomendacao": recom, "grav": a["grav"]}


def _grau(achados: list) -> tuple:
    """(emoji, rótulo, justificativa) conforme convergência + gravidade dos indícios."""
    n = len(achados)
    gmax = max((a["grav"] for a in achados), default=0)
    if n >= 3 and gmax >= 4:
        return "🔴", "VERMELHO", "convergência de 3+ indícios, ao menos um grave — recomenda-se controle externo"
    if n >= 1 and (gmax >= 4 or n >= 2):
        return "🟡", "AMARELO", "indícios pontuais a esclarecer mediante diligência"
    if n >= 1:
        return "🟡", "AMARELO", "indício isolado de baixa gravidade"
    return "🟢", "VERDE", "sem indícios relevantes nos dados disponíveis — presunção de regularidade mantida"


# ── Passo EXCULPATÓRIO (defesa contra si mesmo) ───────────────────────────────────────────────────
# Para CADA indício, a explicação inocente mais plausível + se os DADOS a refutam. Achado cuja própria
# defesa NÃO é refutada pelos dados (a explicação inocente sobrevive) → rebaixado a "monitoramento" (não
# representação). Protege a credibilidade: indício ≠ acusação; presunção de regularidade. Por família de RF.
_EXCULPATORIO = {
    "C-PAGO>NL": "A NL pode ter sido reduzida (anulação parcial) depois do pagamento, com a diferença devolvida por "
                 "Guia de Devolução não ingerida, ou a OB pode ser reemissão de outra devolvida pelo banco.",
    "F-ESCALADA": "O salto pode decorrer de contrato novo vencido em licitação regular, de aditivo dentro do limite legal "
                  "ou do pagamento, num exercício, de serviço prestado em exercício anterior (restos a pagar).",
    "C-OB<NL": "A NL pode ser lançamento de regularização emitido depois para formalizar um pagamento cuja liquidação "
               "material (atesto) ocorreu antes — falha de registro, não pagamento sem direito do credor.",
    "R2": "Em serviços contínuos, dispensas emergenciais sucessivas podem cobrir o intervalo entre o fim de "
          "um contrato e a conclusão de novo pregão — fracionamento só se confirma com mesmo objeto/local sob o teto.",
    "R3": "A pesquisa de preços pode existir no processo SEI e apenas não ter sido lida nesta varredura "
          "(documento ausente do recorte ≠ ausência do documento).",
    "R4": "O preço pode refletir composição de custo legítima (BDI, encargos, logística regional) — só há "
          "sobrepreço frente a uma referência de mercado efetivamente apurada.",
    "R5": "A contratação direta pode ter amparo legal robusto e justificado (urgência real documentada, "
          "exclusividade de fato do objeto/marca) — afastamento da licitação nem sempre é irregular.",
    "R6": "A troca de controle societário pode ser sucessão empresarial legítima (herança, venda regular) "
          "sem qualquer interposição de pessoas.",
    "R7": "A especificação restritiva pode decorrer de exigência técnica real do objeto, não de direcionamento.",
    "R8": "A concentração/co-ocorrência pode refletir um mercado regional naturalmente concentrado ou um "
          "ramo de poucos players (ex.: engenharia/consórcio legítimo), sem qualquer conluio.",
    "R9": "Aditivos podem decorrer de fato superveniente legítimo dentro dos limites legais (25%/50%).",
    "R10": "OBs de R$ 0,00 e estornos são, em regra, regularizações contábeis ordinárias, não pagamento irregular.",
    "R11": "O CNAE pode estar desatualizado no cadastro sem que a empresa careça de aptidão operacional real "
           "para o objeto.",
    "R12": "DFD/ETP genéricos podem refletir padronização administrativa, não ausência de planejamento real.",
    "R13": "A variação de quantitativos pode decorrer de reequilíbrio econômico-financeiro legítimo, comprovado "
           "por planilha de custos e fato superveniente documentado — não de recomposição do desconto.",
    "R14": "Preços próximos entre licitantes podem refletir tabela referencial pública ou mercado de margem "
           "estreita, sem qualquer coordenação entre os concorrentes.",
    "R-RAPP": "Mercado restrito pode ter poucas fontes de fato, e a pesquisa pode ter justificado a impossibilidade de "
              "três cotações (art. 23 §1º admite combinação de parâmetros); na inexigibilidade, a nota fiscal da "
              "própria contratada com terceiros é o método legal (art. 23 §4º).",
    "R15": "A autoridade pode ter acolhido a ressalva em despacho posterior não capturado na leitura, ou "
           "divergido com motivação idônea registrada em documento apartado (LINDB art. 22).",
    "DD": "Sinais cadastrais isolados (endereço residencial, capital baixo, empresa recente) são comuns em "
          "microempresas legítimas e, sozinhos, não caracterizam fachada/laranja.",
    "DD/H-END-HUMANO": "A imagem de rua pode estar desatualizada ou mostrar só a fachada de um imóvel que abriga a "
                       "empresa em andar superior ou fundos; empresas de obra operam sobretudo nos canteiros. O "
                       "veredito visual precisa de vistoria in loco e de prova de operação (RAIS, contratos, ART).",
    "DD/TAC-RECORRENTE": "O Termo de Ajuste de Contas é o instrumento legítimo para indenizar serviço já prestado quando "
                         "a nova licitação atrasou; um ou dois termos podem refletir transição contratual regular, e a "
                         "responsabilidade pela lacuna pode ter sido apurada em processo apartado.",
    "DD/RF-TAC": "Um ajuste de contas isolado pode fechar uma transição contratual regular, com serviço comprovado.",
    "DD/LISTA-SUJA": "A inclusão pode ser posterior aos pagamentos, estar suspensa por decisão judicial ou referir-se a "
                     "estabelecimento distinto do que contratou com o Estado; a lista é semestral e comporta exclusão.",
    "DD/EMERGENCIA-SIGA": "Serviços essenciais de saúde admitem emergência sucessiva quando a licitação regular foi tentada e "
                          "frustrou-se (deserta/fracassada) ou quando há calamidade declarada; o SIGA não registra o motivo.",
    "DD/DIRETA-PCRJ": "Incentivo à cultura, patrocínio e serviços singulares (art. 74, III) são inexigíveis por natureza; a "
                      "recorrência pode refletir exclusividade real (representante único) ou registro de preços regular.",
    "DD/SANCAO-SIGA": "A sanção pode estar suspensa por liminar, limitada ao órgão apenador (suspensão do art. 87, III) ou ter "
                      "sido cumprida sem baixa no registro; pagamento após a data pode ser de contrato anterior à sanção.",
    "DD/SOCIO-AGENTE": "O casamento é por NOME (homônimo possível), o vínculo pode ter cessado antes do ato, e agente de "
                       "OUTRO ente não é impedimento por si (o art. 14, IV alcança o próprio contratante).",
}


def _fam_exculpatorio(rf: str) -> str:
    """Código completo quando ele tem entrada própria; senão a família (DD/… → fachada)."""
    rf = str(rf)
    if rf in _EXCULPATORIO:
        return rf
    return "DD" if rf.startswith("DD/") else rf


def _exculpatorio(achados: list) -> list[dict]:
    """Para cada achado, gera a explicação inocente mais plausível e avalia se os DADOS a refutam.

    A defesa é considerada REFUTADA (achado sobrevive → representação) quando o próprio indício já traz
    convergência/cruzamento confirmatório: gravidade alta (≥3) OU achado de conluio COM sócio em comum.
    Caso contrário a defesa SOBREVIVE → o achado é rebaixado a 'monitoramento' (sobrevive=True). Degrada
    honesto: qualquer falha devolve o achado como representação (não silencia indício). Honestidade: a
    dúvida sobre a economicidade favorece o gestor (presunção de regularidade)."""
    out = []
    for a in achados or []:
        try:
            rf = a.get("rf", "")
            # achado que traz a PRÓPRIA explicação inocente (padrões da casa registram as inocentes não excluídas)
            defesa = (a.get("inocente") or _EXCULPATORIO.get(_fam_exculpatorio(rf),
                                                           "Pode haver explicação administrativa regular para o fato."))
            grav = int(a.get("grav", 0) or 0)
            obs = (a.get("obs") or "").lower()
            socio_comum = "sócio" in obs and ("comum" in obs or "irmã" in obs or "compartilh" in obs)
            # Refuta a defesa quando há convergência/cruzamento: gravidade alta OU sócio em comum (cartel forte).
            # `defesa_testada=False` (parecer de órgão): nenhum documento foi lido, então nada pode ter sido refutado
            # (SUB-03) — a gravidade sozinha não afasta explicação inocente.
            testada = a.get("defesa_testada", True)
            refuta = testada and (grav >= 3 or socio_comum)
            sobrevive = not refuta  # defesa sobrevive → achado fraco → monitoramento
            out.append({"rf": rf, "grav": grav, "defesa": defesa, "testada": testada,
                        "refuta": ("os dados refutam a defesa (convergência/cruzamento confirmatório) — o "
                                   "indício sobrevive à própria defesa" if refuta else
                                   "os dados NÃO refutam a defesa — a explicação inocente é plausível e não foi "
                                   "afastada"),
                        "sobrevive": sobrevive,
                        "encaminhamento": "monitoramento" if sobrevive else "representação"})
        except Exception:
            out.append({"rf": a.get("rf", ""), "grav": int(a.get("grav", 0) or 0),
                        "defesa": "—", "refuta": "avaliação exculpatória indisponível",
                        "sobrevive": False, "encaminhamento": "representação"})
    return out


# ── Destinatário recomendado por TIPO/família de achado (enquadramento do playbook) ──────────────
# conluio/cartel → MP + CADE · débito/cautelar → TCE-RJ/TCU · improbidade/penal → MP · PAR anticorrupção → CGU/CGE.
_DESTINATARIO_FAMILIA = {
    # família → (rótulo do destinatário, base/motivo). O 'motivo' da família 'improbidade' é DERIVADO dos RFs
    # efetivamente presentes (não cita crime que não disparou) — ver _MOTIVO_IMPROBIDADE_RF e _destinatarios.
    "conluio":     ("MP-RJ + CADE", "conluio/cartel (bid rigging) — atuação simultânea (art. 36 Lei 12.529; art. 337-F CP)"),
    "debito":      ("TCE-RJ / TCU", "débito/medida cautelar — dano ao erário/sobrepreço/liquidação (jurisdição de contas)"),
    "improbidade": ("MP-RJ", "improbidade/penal (Lei 8.429; CP arts. 337-E ss.)"),
    "par":         ("CGU / CGE-RJ", "PAR anticorrupção — fachada/laranja/idoneidade (Lei 12.846; controle interno)"),
}
# Descritor curto por RF para compor o 'motivo' da família 'improbidade' a partir dos achados REAIS (honesto:
# não imputar fracionamento/dispensa/direcionamento se o RF correspondente não disparou). Usa o rótulo de _RF.
_MOTIVO_IMPROBIDADE_RF = {
    "R2": "fracionamento",
    "R5": "dispensa/inexigibilidade indevida",
    "R6": "sucessão/interposição de pessoas (troca de controle)",
    "R7": "direcionamento/restrição à competitividade",
    "R11": "qualificação técnica frágil / empresa de fachada",
    "R12": "planejamento deficiente / escalada de faturamento a justificar",
    "R14": "conluio/fraude à licitação (cartel entre licitantes)",
    "R15": "parecer/controle prévio não acatado",
    "DD": "fachada/laranja",
    "DD/TAC-RECORRENTE": "serviço contínuo sem contrato (TAC em série) e omissão na apuração de responsabilidade",
    "DD/RF-TAC": "pagamento sem cobertura contratual (TAC)",
    "DD/SOCIO-AGENTE": "vínculo de sócio da contratada com agente público (art. 14, IV Lei 14.133)",
    "DD/LISTA-SUJA": "contratação de empregador do Cadastro do MTE (trabalho escravo)",
    "DD/EMERGENCIA-SIGA": "contratação direta emergencial habitual (sem planejamento)",
    "DD/DIRETA-PCRJ": "contratação direta habitual no Município (inexigibilidade/dispensa recorrentes)",
    "DD/SANCAO-SIGA": "contratação/pagamento a sancionado com sanção vigente",
}
# RF → famílias de destinatário (um achado pode disparar mais de uma família).
_RF_DESTINATARIO = {
    "C-PAGO>NL": ("debito",),
    "C-OB<NL": ("debito",),
    "F-ESCALADA": (),
    "R2": ("improbidade",),
    "R3": ("debito",),
    "R4": ("debito",),
    "R5": ("improbidade",),
    "R6": ("improbidade", "par"),
    "R7": ("improbidade",),
    "R8": ("conluio",),
    "R9": ("debito",),
    "R10": ("debito",),
    "R11": ("improbidade", "par"),
    "R12": ("improbidade",),
    "R13": ("debito",),
    "R14": ("conluio", "improbidade"),
    "R15": ("improbidade",),
    "R-RAPP": ("debito",),
    "DD": ("par", "improbidade"),
    "DD/TAC-RECORRENTE": ("debito", "improbidade"),   # dano/gestão (TCE-RJ) + omissão do gestor (MP)
    "DD/RF-TAC": ("debito",),
    "DD/SOCIO-AGENTE": ("improbidade", "par"),
    "DD/LISTA-SUJA": ("par", "improbidade"),
    "DD/EMERGENCIA-SIGA": ("debito", "improbidade"),
    "DD/DIRETA-PCRJ": ("debito", "improbidade"),
    "DD/SANCAO-SIGA": ("par", "improbidade"),
}


# ── Triagem do ELEMENTO SUBJETIVO (ilegalidade × improbidade) — doutrina §5.1 ──────────────────
# Improbidade = ilegalidade QUALIFICADA pelo dolo (Garcia & Pacheco; Medina Osório). Pós-Lei
# 14.230/2021: não há improbidade culposa; exige-se dolo específico; art. 10 exige dano efetivo
# comprovado; art. 11 é rol taxativo. O Lex SÓ aponta indício a apurar — NUNCA afirma dolo. Default =
# irregularidade/erro de gestão (controle de contas/TCE-RJ); só sobe a 'dolo a apurar' quando há SINAL
# de elemento subjetivo desonesto (fachada/laranja/cartel/interposição). NUNCA superdimensiona.
_DOLO_RF = {"R11", "R14"}  # R14 (conluio) é intrinsecamente doloso; R13 (jogo de planilha) NÃO — TCU: independe de dolo
_DOLO_OBS = ("sócio em comum", "socio em comum", "sócios em comum", "irmã", "laranja", "fachada",
             "interposi", "nominee", "cartel", "conluio", "compartilh", "mesma sede", "co-endereço",
             "coendereço", "co-endereco", "testa de ferro")


def _elemento_subjetivo(a: dict) -> tuple[str, str]:
    """Classifica o achado por elemento subjetivo (triagem ilegalidade×improbidade). Conservador:
    só 'dolo a apurar' com sinal desonesto; senão é controle de contas (não improbidade)."""
    rf = a.get("rf", "") or ""
    obs = (a.get("obs") or "").lower()
    # TAC em série é ilegalidade de GESTÃO (deixou vencer o contrato) — dolo só com outro sinal na obs
    dd_sem_dolo = rf in ("DD/TAC-RECORRENTE", "DD/RF-TAC", "DD/EMERGENCIA-SIGA", "DD/DIRETA-PCRJ")
    dolo = rf in _DOLO_RF or (rf.startswith("DD") and not dd_sem_dolo) or rf == "FRAUDE" or any(t in obs for t in _DOLO_OBS)
    if dolo:
        return ("dolo a apurar",
                "há sinal de elemento subjetivo (fachada/laranja/cartel/interposição) — SE confirmados o dolo e "
                "(quando exigível) o dano efetivo, pode tocar improbidade (Lei 8.429 pós-14.230). Apurar antes de afirmar.")
    return ("irregularidade / erro de gestão",
            "sem sinal de dolo → **controle de contas (TCE-RJ), NÃO improbidade**. Improbidade pressupõe elemento "
            "subjetivo desonesto (dolo específico; não há forma culposa pós-Lei 14.230/2021).")


def _destinatarios(achados: list) -> list[dict]:
    """Destinatário(s) recomendado(s) derivado(s) das FAMÍLIAS dos achados presentes (sem duplicar).

    Cartel COM sócio em comum reforça 'conluio'. Degrada honesto: sem achado → lista vazia (presunção
    de regularidade, sem encaminhamento)."""
    fams: list[str] = []
    rfs_por_fam: dict[str, list[str]] = {}
    try:
        for a in achados or []:
            rf = _fam_exculpatorio(a.get("rf", ""))
            for f in _RF_DESTINATARIO.get(rf, ()):
                if f not in fams:
                    fams.append(f)
                if rf not in rfs_por_fam.setdefault(f, []):
                    rfs_por_fam[f].append(rf)
    except Exception:
        fams = []
        rfs_por_fam = {}
    out = []
    for f in fams:
        rotulo, motivo = _DESTINATARIO_FAMILIA.get(f, (f, ""))
        if f == "improbidade":  # motivo DERIVADO dos RFs presentes (honesto: não cita crime que não disparou)
            descr = [d for rf in rfs_por_fam.get(f, []) if (d := _MOTIVO_IMPROBIDADE_RF.get(rf))]
            if descr:
                # de-dup preservando ordem
                vistos: list[str] = []
                for d in descr:
                    if d not in vistos:
                        vistos.append(d)
                motivo = f"improbidade/penal — {'; '.join(vistos)} (Lei 8.429; CP arts. 337-E ss.)"
        out.append({"familia": f, "destinatario": rotulo, "motivo": motivo})
    return out


# ── Jurisdição por ESFERA (federal / estadual-RJ / municipal-Rio) ────────────────────────────────
# Correção de competência: o controle EXTERNO da despesa municipal do Rio é do **TCM-RJ**, não do
# TCE-RJ; o controle interno municipal é a **CGM-Rio** (não a CGE-RJ); o processo administrativo
# sancionador segue o regulamento municipal da Lei 14.133 (e, p/ OS, a Lei Rio 5.026/2019), não a
# Lei estadual 5.427/2009. Default = comportamento estadual atual (não muda parecer de Estado/União).
_JURISDICAO = {
    "municipal-rio": {
        "contas": "TCM-RJ",
        "contas_nome": "Tribunal de Contas do Município do Rio de Janeiro (TCM-RJ)",
        "controle_interno": "CGM-Rio",
        "representacao": "TCM-RJ/MP-RJ",
        "proc_adm": ("regulamento municipal da Lei 14.133/2021 (Decreto Rio) e, p/ organizações "
                     "sociais, a Lei Rio 5.026/2019"),
        "base_competencia": ("art. 31, §1º, CF/88 c/c Lei Orgânica do Município do Rio — controle "
                             "externo da despesa municipal pelo TCM-RJ"),
    },
}
_JURISDICAO_DEFAULT = {   # estadual-rj / federal / indefinido → preserva o comportamento atual
    "contas": "TCE-RJ",
    "contas_nome": "Tribunal de Contas do Estado do Rio de Janeiro (TCE-RJ)",
    "controle_interno": "CGE-RJ",
    "representacao": "TCE-RJ/MP-RJ",
    "proc_adm": "Lei RJ 5.427/2009",
    "base_competencia": "jurisdição de contas sobre a despesa estadual",
}


def jurisdicao(esfera: str) -> dict:
    """Órgão de controle externo/interno e norma sancionatória competentes por esfera.

    ``municipal-rio`` → TCM-RJ / CGM-Rio; demais esferas → TCE-RJ / CGE-RJ (comportamento atual).
    Honestidade: esfera desconhecida cai no default (não chuta competência municipal sem sinal).
    """
    return {"esfera": esfera, **_JURISDICAO.get(esfera, _JURISDICAO_DEFAULT)}


def _primeira_data_pag(p: dict) -> str:
    """Data do PRIMEIRO pagamento (menor `data` entre as linhas das OBs) em ISO, ou '' se indisponível.

    Usada pela investigação de fachada/laranja (H-RECENTE: empresa aberta pouco antes de receber)."""
    import datetime as _dt
    melhor = None
    for ano in (p.get("anos") or []):
        for ln in (p.get("por_ano", {}).get(ano, {}).get("linhas") or []):
            s = str(ln.get("data") or "").strip()
            if not s:
                continue
            d = None
            for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
                try:
                    d = _dt.datetime.strptime(s[:10], fmt).date()
                    break
                except ValueError:
                    continue
            if d and (melhor is None or d < melhor):
                melhor = d
    return melhor.isoformat() if melhor else ""




# ── R-RAPP — pesquisa de preços frágil (confronto CGE × JFN 13/11/2026, lacuna 3) ────────────────────
# O achado MAIS frequente da CGE (LOTERJ A-003 a A-009; ISP Q2; DETRO 004; RIOTRILHOS) e que o Lex só tocava pela
# ausência de palavra-chave (R3). Regra de LEITURA sobre o texto da pesquisa: conta as fontes INDEPENDENTES (painel
# de preços, PNCP/contratações similares, banco de preços, mídia/sítio especializado, cotações de CNPJ fora do grupo
# da contratada) e procura as duas formas de "fonte que não vale": a proposta da própria contratada como única
# referência e referências negociadas por terceiros interessados (o patrocínio "justificado" por cotas negociadas
# pelas emissoras, LOTERJ) ou cotações de empresas do mesmo grupo (mesma raiz de CNPJ).
_RX_RAPP = re.compile(r"pesquisa\s+de\s+pre[çc]|\brapp\b|cesta\s+de\s+pre[çc]|mapa\s+(?:comparativo\s+)?de\s+pre[çc]|"
                      r"cota[çc][ãa]o|cota[çc][õo]es|or[çc]amentos?\b|justificativa\s+de\s+pre[çc]|estimativa\s+de\s+pre[çc]",
                      re.I)
_FONTES_PUBLICAS = {
    "painel_de_precos": re.compile(r"painel\s+de\s+pre[çc]os", re.I),
    "pncp_contratacoes_similares": re.compile(r"\bpncp\b|contrata[çc][õo]es\s+similares|compras\s+p[úu]blicas\s+similares",
                                              re.I),
    "banco_de_precos": re.compile(r"banco\s+de\s+pre[çc]os", re.I),
    "midia_especializada": re.compile(r"m[íi]dia\s+especializada|s[íi]tio\s+eletr[ôo]nico\s+especializado|"
                                      r"tabela\s+de\s+refer[êe]ncia|sinapi|sicro", re.I),
}
_RX_FONTE_UNICA = re.compile(r"proposta\s+d[ae]\s+(?:pr[óo]pria\s+)?contratada|[úu]nica\s+(?:fonte|cota[çc][ãa]o|proposta)|"
                             r"fonte\s+[úu]nica|or[çc]amento\s+[úu]nico", re.I)
_RX_NAO_INDEPENDENTE = re.compile(
    r"negociad[oa]s?\s+(?:por|pel[oa]s?)\s+(?:\w+\s+){0,2}(?:emissora|ag[êe]ncia|intermedi[áa]ri|terceir|patrocinador|"
    r"organizador|representante)", re.I)
_RX_CNPJ_RAPP = re.compile(r"\b(\d{2})\.?(\d{3})\.?(\d{3})/?(\d{4})-?(\d{2})\b")


def avaliar_rapp(texto: str, *, cnpj_contratada: str | None = None, texto_integral: bool = False) -> list[dict]:
    """Achados R-RAPP sobre o TEXTO da pesquisa de preços (ou do processo). Puro, sem I/O.

    `texto_integral=True` só quando o texto é o processo INTEIRO: aí, sem marcador de pesquisa, cabe dizer
    "ausência de RAPP". Num recorte, ausência no texto ≠ ausência no processo (INDISPONÍVEL ≠ 0) e nada sai.
    Devolve [{rf, grav, subtipo, obs}] no formato dos achados do Lex."""
    txt = texto or ""
    if not _RX_RAPP.search(txt):
        if texto_integral and txt.strip():
            return [{"rf": "R-RAPP", "grav": 3, "subtipo": "ausencia_rapp",
                     "obs": "No processo integral **não há** pesquisa de preços (RAPP/cotações) — valor estimado sem "
                            "lastro documentado (art. 23 Lei 14.133/2021)."}]
        return []
    contratada = re.sub(r"\D", "", cnpj_contratada or "")
    publicas = [k for k, rx in _FONTES_PUBLICAS.items() if rx.search(txt)]
    cnpjs = {"".join(m.groups()) for m in _RX_CNPJ_RAPP.finditer(txt)}
    mesma_raiz = {c for c in cnpjs if contratada and c[:8] == contratada[:8]}
    do_grupo = mesma_raiz - {contratada}          # filial/coligada cotando: a própria contratada não é "grupo"
    independentes = cnpjs - mesma_raiz
    n_fontes = len(publicas) + len(independentes)
    achados: list[dict] = []
    if n_fontes < 3:
        achados.append({"rf": "R-RAPP", "grav": 3, "subtipo": "fontes_insuficientes",
                        "obs": f"Pesquisa de preços com **{n_fontes} fonte(s) independente(s)** "
                               f"({', '.join(publicas + sorted(independentes)) or 'nenhuma identificada'}) — "
                               "menos de 3 (art. 23 Lei 14.133/2021; Acórdão 1875/2021-TCU)."})
    if _RX_FONTE_UNICA.search(txt) or (cnpjs and cnpjs == mesma_raiz and not publicas):
        achados.append({"rf": "R-RAPP", "grav": 4, "subtipo": "fonte_unica_contratada",
                        "obs": "A referência de preço é a **proposta da própria contratada** (fonte única) — não "
                               "afere mercado."})
    motivos = []
    if _RX_NAO_INDEPENDENTE.search(txt):
        motivos.append("referências negociadas por terceiros interessados no contrato")
    if do_grupo:
        motivos.append(f"{len(do_grupo)} cotação(ões) de CNPJ do mesmo grupo da contratada (mesma raiz)")
    if motivos:
        achados.append({"rf": "R-RAPP", "grav": 3, "subtipo": "referencias_nao_independentes",
                        "obs": "Referências **não independentes**: " + "; ".join(motivos) + "."})
    return achados
