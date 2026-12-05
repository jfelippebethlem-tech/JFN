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
