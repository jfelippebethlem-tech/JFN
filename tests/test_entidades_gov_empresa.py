"""Empresa (forma jurídica no nome) nunca é «não-fornecedor» — medido 29/11/2026: 5 credores, R$ 4,10 mi em OB paga."""
from compliance_agent.entidades_gov import eh_nao_fornecedor


def test_empresa_com_palavra_de_ente_e_fornecedor():
    for nome in ("Tesouro Laser Copias E Comercio Ltda.", "Aae - Metalpartes Produtos E Servicos Ltda",
                 "EMPRESA DE TECNOLOGIA E INFORMACOES DA PREVIDENCIA S.A. - DATAPREV",
                 "Mapfre Vera Cruz Vida E Previdencia S.a", "Previdencia Servicos Eireli", "Fundo X S/A"):
        assert not eh_nao_fornecedor(nome), nome


def test_entes_e_escolas_continuam_fora():
    for nome in ("TESOURO DO ESTADO DO RIO DE JANEIRO", "Aae Ce Ezequiel Freire", "Aae Eees Mem De Sa",
                 "12.1.210 - PROPAG - UNIÃO - SECRETARIA DO TESOURO NACIONAL - STN", "RIOPREV/INATIVOS"):
        assert eh_nao_fornecedor(nome), nome
