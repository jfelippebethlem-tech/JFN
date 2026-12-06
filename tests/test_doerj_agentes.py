"""doerj_agentes — gestor e fiscal de contrato no DOERJ, ancorado na ID funcional (05/12/2026). Textos reais."""
from compliance_agent.doerj_agentes import extrair

SESP = """no processo n.º SEI-090001/000618/2025,
"Art. 2° - Designar como Gestor do Contrato e o Gestor
Substituto, os servidores abaixo indicados:
- Gestor do Contrato: Gael Ferreira da Silva - ID Funcional
n.º 5148303-3;
- Gestor Substituto do Contrato: Samyra dos Santos Freitas,
ID. Funcional n.º 5162739-6."
"Art. 3º - Designar os servidores abaixo:
- Fiscal: Marlon Yuri de Brito Collaro, ID. Funcional n.º
5005862-2;
- Suplente: William dos Santos Campos, ID. Funcional n.º
5097396-0."
Id: 2703890
SECRETARIA DE ESTADO DE SEGURANÇA PÚBLICA"""

SETRAM = """tendo em vista o que consta do Processo n° SEI-100001/002185/2024.
Art.1º - Designar os servidores, abaixo nominados, para exercerem as funções de Gestor e Fiscal do Contrato n° 002/2026
-Paulo Marques dos Santos - ID Funcional nº 5138815-4 - Gestor do
Contrato;
-Renata da Silva Alves - ID funcional nº 5167157-3 - Fiscal do Con-
trato;
-Dandara Ildefonço Vanelis - ID funcional nº 5157652-0 - Fiscal subs-
tituto do Contrato;
Art.2º- Esta Resolução entrará em vigor"""

UERJ = """Id: 2760932
EXTRATO DE INSTRUMENTO CONTRATUAL I N S T R U M E N TO : Contrato 115/2026. PA R T E S : UERJ e PROLAGOS
NOMEAÇÃO: Portaria nº 113/DAF/2026. GESTOR DO CONTRATO: Pedro Ivo Fuser, mat.:
38.169-9. FISCAL DO CONTRATO: Emanuel Felipe Teixeira da Cruz,
mat.: 42.838-3. DATA DA ASSINATURA: 31/08/2026. F U N D A M E N TO
DO ATO: Processo nº SEI-260006/061035/2025.
Id: 2760973"""


def _tab(t):
    return {(r["papel"], r["nome"], r["id_funcional"], r["processo_sei"]) for r in extrair(t)}


def test_lista_com_rotulo_antes_do_nome():
    assert _tab(SESP) == {
        ("gestor", "Gael Ferreira da Silva", "5148303-3", "SEI-090001/000618/2025"),
        ("gestor_substituto", "Samyra dos Santos Freitas", "5162739-6", "SEI-090001/000618/2025"),
        ("fiscal", "Marlon Yuri de Brito Collaro", "5005862-2", "SEI-090001/000618/2025"),
        ("fiscal_substituto", "William dos Santos Campos", "5097396-0", "SEI-090001/000618/2025")}


def test_lista_com_papel_depois_da_id():
    assert _tab(SETRAM) == {
        ("gestor", "Paulo Marques dos Santos", "5138815-4", "SEI-100001/002185/2024"),
        ("fiscal", "Renata da Silva Alves", "5167157-3", "SEI-100001/002185/2024"),
        ("fiscal_substituto", "Dandara Ildefonço Vanelis", "5157652-0", "SEI-100001/002185/2024")}


def test_extrato_com_matricula_e_ato_isolado():
    assert _tab(UERJ) == {
        ("gestor", "Pedro Ivo Fuser", "38.169-9", "SEI-260006/061035/2025"),
        ("fiscal", "Emanuel Felipe Teixeira da Cruz", "42.838-3", "SEI-260006/061035/2025")}


def test_sem_processo_ou_sem_papel_nao_vira_linha():
    assert extrair("Gestor do Contrato: Fulano de Tal - ID Funcional nº 1234567-8;") == []        # sem SEI
    assert extrair("Processo SEI-100001/000001/2024. Nomear Fulano de Tal, ID Funcional nº 1234567-8, Assessor.") == []


def test_gestora_suplente_substituido_e_sobrenome_minusculo():
    t = ("Processo SEI-040109/000136/2020. Gestora Suplente: Katia Aparecida Abreu Feijó (ID Funcional Nº 4406055-6). "
         "Fiscal: Maria Clara Souza, ID Funcional nº 1111111-1, em substituição ao Juarez Aquino Quintanilha, ID "
         "Funcional nº 2853275-9. Alberto José dos santos - ID. Funcional nº 9900050-4 - Fiscal Titular do Contrato;")
    assert _tab(t) == {
        ("gestor_substituto", "Katia Aparecida Abreu Feijó", "4406055-6", "SEI-040109/000136/2020"),
        ("fiscal", "Maria Clara Souza", "1111111-1", "SEI-040109/000136/2020"),
        ("fiscal", "Alberto José dos santos", "9900050-4", "SEI-040109/000136/2020")}


# ── auditoria de 40 linhas sorteadas (05/12/2026, 60% certas): cada classe de erro vira um caso, com o trecho real ──
P0 = "Processo nº SEI-150001/000317/2026. "


def test_papel_depois_do_nome_com_como_ou_na_condicao_de():
    t = (P0 + "Designar FULANA DE TAL, ID Funcional nº 1111111-1, como gestora, RAFAEL LADISLAU CABRAL, Id. Funcional "
         "nº 5117387-5, como fiscal. Designar Beatriz Lima Souza, ID Funcional nº 2222222-2, na condição de gestor "
         "suplente. FISCAIS TITULARES: ANTONIO CARLOS GOMES SOARES, Assistente, ID Funcional nº 5140929-1.")
    assert {(r["papel"], r["nome"]) for r in extrair(t)} == {
        ("gestor", "Fulana De Tal"), ("fiscal", "Rafael Ladislau Cabral"),
        ("gestor_substituto", "Beatriz Lima Souza"), ("fiscal", "Antonio Carlos Gomes Soares")}


def test_como_gestor_pertence_ao_nome_anterior_nao_ao_seguinte():
    t = (P0 + "designar Fulano Beltrano Silva - matrícula 11111-1, como Gestor e os servidores Andreza de Souza Candido "
         "- matrícula 35105-6 e Rafael Fonseca de Souza - matrícula 42222-2, como Fiscais.")
    tab = {(r["papel"], r["nome"]) for r in extrair(t)}
    assert ("gestor", "Fulano Beltrano Silva") in tab and ("fiscal", "Rafael Fonseca de Souza") in tab
    assert ("gestor", "Andreza de Souza Candido") not in tab            # sem papel próprio: fica fora, não herda


def test_suplente_herda_o_titular_e_rotulo_com_suplente_e_substituto():
    t = (P0 + "GESTOR: Eduardo Vaz Serrinho, Id. Funcional nº 5116149-4; SUPLENTE: Felipe de Lima Matos, Id Funcional "
         "nº 5138194-0; FISCALIZAÇÃO DO CONTRATO: Suplente Fiscal Requisitante e Técnico: Ramon Rodrigo Flores (ID "
         "Funcional Nº 5136841-2); II - suplente do gestor do contrato: Lucia Maria Prado, ID Funcional n.º 3333333-3;")
    assert {(r["papel"], r["nome"]) for r in extrair(t)} == {
        ("gestor", "Eduardo Vaz Serrinho"), ("gestor_substituto", "Felipe de Lima Matos"),
        ("fiscal_substituto", "Ramon Rodrigo Flores"), ("gestor_substituto", "Lucia Maria Prado")}


def test_cargo_e_rotulo_nao_viram_nome_e_nome_inteiro():
    t = (P0 + "FISCAL SUBSTITUTO: José Mathias Silva Rocha - Assessor da Diretoria Técnica - Id. funcional 587934. "
         "Fiscal: Omar da Silva Ferreira (COOENG) - ASSISTENTE II - ID Funcional nº 5160693-3; "
         "/ Fiscal Titular Renata Rodrigues Galdêncio da Silva / Assistente II / Id. Funcional nº 5158283-0 / "
         "comissão de fiscalização: SUBTEN PM 62.179 CLEY LEONARDO OLIVEIRA ESTEVES ID Funcional 2311667-6; "
         "Gestor: Rafael D`Escoffier Pontieri, ID Funcional nº 4444444-4;")
    assert {r["nome"] for r in extrair(t)} == {
        "José Mathias Silva Rocha", "Omar da Silva Ferreira", "Renata Rodrigues Galdêncio da Silva",
        "Cley Leonardo Oliveira Esteves", "Rafael D`Escoffier Pontieri"}


def test_composicao_anterior_e_nomeacao_de_auditor_fiscal_nao_sao_designacao():
    t = (P0 + "COMPOSIÇÃO ANTERIOR: Gestor: Celso Henrique Ferreira da Silva, ID Funcional nº 5129091-0. "
         "COMPOSIÇÃO ATUAL: Gestor: Maria Clara Souza, ID Funcional nº 1111111-1.")
    assert {r["nome"] for r in extrair(t)} == {"Maria Clara Souza"}
    t = (P0 + "NOMEAR WALTER ROZA JUNIOR, Auditor Fiscal da Receita Estadual, ID Funcional nº 1234567-8, para exercer "
         "o cargo em comissão de Assessor.")
    assert extrair(t) == []


def test_processo_e_o_ultimo_sei_antes_do_nome_no_ato():
    t = ("Considerando o Processo SEI-070026/000103/2021. RESOLVE: o que consta no Processo nº SEI-220008/000031/2025, "
         "Gestor do Contrato nº 002/2025: Rafael Barbosa Raymundo, ID Funcional nº 1234567-8.")
    assert [r["processo_sei"] for r in extrair(t)] == ["SEI-220008/000031/2025"]


def test_tabela_de_cabecalhos_revisao_fiscal_e_letras_espacadas():
    t = (P0 + "COMISSÃO DE ACOMPANHAMENTO E FISCALIZAÇÃO G E S TO R FISCAL TÉCNICO FISCAL REQUISITANTE FISCAL "
         "ADMINISTRATIVO JULIANA RIBEIRO DO AMARAL TEIXEIRA, ID FUNCIONAL Nº 4398767-2 DAVID CARVALHO FONSECA, ID "
         "FUNCIONAL Nº 1111111-1")
    assert extrair(t) == []                                   # papel por coluna de tabela: não dá para ler, não chuta
    t = (P0 + "Designar como Assessora da Presidência da Junta de Revisão Fiscal, a Auditora Tributária RENATA "
         "CARNEIRO DA SILVA RIBEIRO, ID. Funcional nº 4385229-7.")
    assert extrair(t) == []
    t = P0 + "FISCAL SUBSTITUTO: 3º SGT BM Q00/08 TACIO FELIPE PANNO S I LV E I R A , RG 44.706, Id Funcional 004346340-1."
    assert [(r["papel"], r["nome"]) for r in extrair(t)] == [("fiscal_substituto", "Tacio Felipe Panno Silveira")]


def test_cessacao_e_gestor_de_bens_nao_sao_designacao_de_contrato():
    t = (P0 + "Coordenadoria de Fiscalização e Inteligência Fiscal, cessando os efeitos da designação JOSÉ CARLOS SOARES "
         "RODRIGUES, identidade funcional nº 4324681-8.")
    assert extrair(t) == []
    t = P0 + "Cabo BM LUCAS GONÇALVES COSTA BITTENCOURT, RG 49.552, Id Funcional 0050346512, como Gestor dos Bens Patrimoniais."
    assert extrair(t) == []


def test_terceira_amostra_anterior_qualidade_como_rotulo_apostrofo_tabela_transporte():
    t = (P0 + "I - COMISSÃO DE ACOMPANHAMENTO E FISCALIZAÇÃO - ANTERIOR: - Gestora: KÁTIA APARECIDA ABREU FEIJÓ (ID "
         "Funcional Nº 4406055-6); II - COMISSÃO ATUALIZADA: - Gestora: Maria Clara Souza (ID Funcional Nº 1111111-1);")
    assert {r["nome"] for r in extrair(t)} == {"Maria Clara Souza"}
    t = (P0 + "os servidores FULANO DE TAL SOUZA, ID Funcional nº 2222222-2, na qualidade de FISCAIS TITULARES e o servidor "
         "EDWILSON SABINO DA SILVA, ID Funcional nº 5090741-7, na qualidade de FISCAL SUPLENTE, para")
    assert ("fiscal_substituto", "Edwilson Sabino Da Silva") in {(r["papel"], r["nome"]) for r in extrair(t)}
    t = (P0 + "Como Gestor Suplente: Amanda Arcanjo Barbosa Briel - Id. Funcional: 5157772-0 Como Fiscais Titulares: "
         "Fábio da Costa Lima - Id. Funcional: 3333333-3")
    assert {(r["papel"], r["nome"]) for r in extrair(t)} == {
        ("gestor_substituto", "Amanda Arcanjo Barbosa Briel"), ("fiscal", "Fábio da Costa Lima")}
    t = P0 + "- Função: Gestor - João Guilherme Meireles Sant`Anna ID Funcional nº 5.156.945-0 Função: Fiscal"
    assert [r["nome"] for r in extrair(t)] == ["João Guilherme Meireles Sant`Anna"]
    t = (P0 + "FISCAL SUPLENTE CELSO HENRIQUE FERREIRA DA SILVA VALDECI PINTO GAMA ISAIAS CORREIA BARBOSA LUCIANA SOARES "
         "MACIEL ID FUNCIONAL Nº 5129091-0")
    assert extrair(t) == []
    t = P0 + "GESTOR DE TRANSPORTE SUPLENTE: - Sérgio de Lima Pereira - Motorista - ID. Funcional nº 2692217-7."
    assert extrair(t) == []


def test_quarta_amostra_ocupado_suplente_tecnico_e_rotulo_no_plural():
    t = P0 + "cargo DAS-6 da Secretaria de Estado de Fazenda, anteriormente ocupado por ALEXANDRE VIMENEY TORRES, ID Funcional nº 19562977/1. Fiscal"
    assert extrair(t) == []
    t = (P0 + "- gestor: Fulano Beltrano Lima (ID Funcional Nº 1111111-1) - suplente técnico: VALDECI PINTO GAMA (ID Funcional "
         "Nº 50827111) - Suplente Administrativo: SIDICLEY CARLOS MANHÃES DE SOUZA (ID Funcional Nº 5075959-0)")
    tab = {(r["papel"], r["nome"]) for r in extrair(t)}
    assert ("fiscal_substituto", "Valdeci Pinto Gama") in tab and ("fiscal_substituto", "Sidicley Carlos Manhães De Souza") in tab
    t = P0 + "Gestores das áreas afins para comporem a Comissão: Gerência de Apoio, Id. Funcional: 2854943-0"
    assert [r["nome"] for r in extrair(t)] == []
