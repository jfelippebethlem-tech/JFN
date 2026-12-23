"""Enxugar ANTES de fatiar: o que é texto-modelo sai, o que é fato fica (casos dos autos reais, 23/12/2026)."""
from compliance_agent.aplicacao.estagios import enxugar as X

CNDT = """CERTIDÃO NEGATIVA DE DÉBITOS TRABALHISTAS
Nome: FORNECEDOR LTDA (MATRIZ E FILIAIS)
CNPJ: 19.952.299/0001-02
Validade: 28/09/2026 - 180 (cento e oitenta) dias, contados da data
Certifica-se que FORNECEDOR LTDA, inscrito(a) no CNPJ
sob o nº 19.952.299/0001-02, NÃO CONSTA como inadimplente no Banco
Nacional de Devedores Trabalhistas.
Certidão emitida com base nos arts. 642-A e 883-A da Consolidação
das Leis do Trabalho, acrescentados pelas Leis ns.° 12.440/2011 e
Do Banco Nacional de Devedores Trabalhistas constam os dados
necessários à identificação das pessoas naturais e jurídicas"""

RFB = """CERTIDÃO POSITIVA COM EFEITOS DE NEGATIVA DE DÉBITOS RELATIVOS AOS TRIBUTOS
Ressalvado  o  direito  de  a  Fazenda  Nacional  cobrar  e  inscrever  quaisquer  dívidas  de
constam débitos administrados pela Secretaria da Receita Federal do Brasil (RFB) com
exigibilidade suspensa nos termos do art. 151 da Lei no 5.172, de 25 de outubro de 1966 -
não constam inscrições em Dívida Ativa da União (DAU) na Procuradoria-Geral da Fazenda
Válida até 24/10/2026.
Qualquer rasura ou emenda invalidará este documento."""

SEI = """À Assessoria de Planejamento,
Solicito reserva de R$ 42.170,02 em favor de ÁGUAS DE NITERÓI S/A.
Documento assinado eletronicamente por Irene Fonseca, Diretora de Administração e
Finanças, em 25/08/2026, às 12:17, conforme horário oficial de Brasília, com fundamento nos art. 28º e
29º do Decreto nº 48.209, de 19 de setembro de 2022 e no art. 4º do Decreto nº 48.013, de 04 de abril de
2022.
A autenticidade deste documento pode ser conferida no site
http://sei.rj.gov.br/sei/controlador_externo.php?acao=documento_conferir&id_orgao_acesso_externo=6,
informando o código verificador 139874048 e o código CRC CAF978BC."""

NL = """Governo do Estado do Rio de Janeiro
Nota de Liquidação
2026NL01284
11/12/26
Valor Líquido
487.645,53
Convênio de Receita
000000 - Convênio não identificado
Convênio de Despesa
123456 - Convênio FNDE
Contrato
00000000 - SEM CONTRATO
Identificador Exercício Fonte
2 - Recursos de Exercícios Anteriores
Unidade Gestora Responsável
000000 - UG não identificada"""


def linhas(t):
    return X.enxugar(t).split("\n")


def test_resultado_validade_e_nome_da_certidao_ficam():
    t = X.enxugar(CNDT)
    for fica in ("CERTIDÃO NEGATIVA DE DÉBITOS TRABALHISTAS", "FORNECEDOR LTDA", "NÃO CONSTA como inadimplente", "Validade: 28/09/2026"):
        assert fica in t
    assert "Consolidação" not in t and "pessoas naturais" not in t
    t = X.enxugar(RFB)
    for fica in ("POSITIVA COM EFEITOS DE NEGATIVA", "constam débitos administrados", "exigibilidade suspensa", "não constam inscrições", "Válida até 24/10/2026"):
        assert fica in t
    assert "Ressalvado" not in t and "rasura" not in t


def test_quem_assinou_cargo_data_e_hora_ficam_o_amparo_legal_sai():
    t = X.enxugar(SEI)
    for fica in ("R$ 42.170,02", "Irene Fonseca, Diretora de Administração e", "Finanças, em 25/08/2026, às 12:17"):
        assert fica in t
    for sai in ("48.209", "controlador_externo", "código CRC", "horário oficial"):
        assert sai not in t


def test_campo_nulo_do_siafe_sai_com_o_rotulo_e_o_preenchido_fica():
    ls = linhas(NL)
    for fica in ("2026NL01284", "Valor Líquido", "487.645,53", "Convênio de Despesa", "123456 - Convênio FNDE", "00000000 - SEM CONTRATO",
                 "Identificador Exercício Fonte", "2 - Recursos de Exercícios Anteriores"):
        assert fica in ls
    for sai in ("Convênio de Receita", "000000 - Convênio não identificado", "Unidade Gestora Responsável", "000000 - UG não identificada"):
        assert sai not in ls


def test_repeticao_sem_numero_vira_marca_e_linha_com_numero_nunca():
    t = "SECRETARIA DE ESTADO DE EDUCAÇÃO\nOB 2026OB00010 R$ 500,00\nSECRETARIA DE ESTADO DE EDUCAÇÃO\nOB 2026OB00010 R$ 500,00"
    assert linhas(t)[:4] == ["SECRETARIA DE ESTADO DE EDUCAÇÃO", "OB 2026OB00010 R$ 500,00", X.REPETIDA, "OB 2026OB00010 R$ 500,00"]


def test_o_que_saiu_e_declarado_e_texto_sem_modelo_fica_igual():
    assert X.enxugar(SEI).rstrip().endswith("de texto-modelo oficial omitidas]")
    assert X.enxugar("Parecer\nPela aprovação.") == "Parecer\nPela aprovação."


def test_enxugar_duas_vezes_da_o_mesmo():
    for t in (CNDT, RFB, SEI, NL):
        assert X.enxugar(X.enxugar(t)) == X.enxugar(t)


def test_pedaco_curto_so_sai_como_continuacao():
    nota = "Mês de referência:\nsetembro de 2022\nR$ 10,00"
    assert X.enxugar(nota) == nota
    assert "2022." not in X.enxugar(SEI).split("\n")


def test_citacao_que_pula_a_linha_retirada_ancora_no_original():
    cit = "2026NL01284 11/12/26 Valor Líquido 487.645,53 Convênio de Despesa 123456 - Convênio FNDE"
    a, b = X.localizar(cit, NL)
    assert NL[a:b].startswith("2026NL01284") and NL[a:b].endswith("123456 - Convênio FNDE") and "Convênio de Receita" in NL[a:b]
    assert X.localizar("valor que não está no documento 999,99", NL) is None


def _fatias(tams, janela):
    from pathlib import Path
    from compliance_agent import leitura_integral as LI
    docs = [{"doc_id": f"d{i}", "titulo": f"t{i}", "texto": "palavra solta " * (n // 14), "sha": f"s{i}", "ocr": False} for i, n in enumerate(tams)]
    f, cob = LI.fatiar(Path("/nao/existe"), alvo=1000, docs=docs, janela=janela)
    return [[d["doc_id"] for d in x["docs"]] for x in f], cob


def test_janela_enche_a_fatia_sem_partir_nem_perder_documento():
    tams = [600, 500, 400, 490, 2500, 100]
    antes, c0 = _fatias(tams, 0)
    depois, c1 = _fatias(tams, 3)
    assert len(depois) < len(antes)
    assert sorted({d for f in depois for d in f}) == [f"d{i}" for i in range(6)] == sorted({d for f in antes for d in f})
    assert c0 == c1 and antes[0] == ["d0"]
