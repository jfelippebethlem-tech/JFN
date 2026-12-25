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


def test_entidade_privada_com_ente_no_fim_do_nome_e_fornecedor():
    """25/12/2026: 23 credores privados (R$ 59.494.082,35 em OB paga) sumiam das telas pelo «do Estado do Rio» no fim do nome."""
    for nome in ("CAIXA DE ASSISTENCIA AOS MEMBROS DA DEFENSORIA PUBLICA DO ESTADO DO RIO DE JANEIRO",
                 "FEDERACAO DO ESTADO DO RIO DE JANEIRO DE ESPORTE ELETRONICO", "DESAFIO JOVEM EBENEZER DO ESTADO DO RIO DE JANEIRO",
                 "REDERJ - ASSOCIACAO REDECONOMIA DE SUPERMERCADOS DO ESTADO DO RIO DE JANEIRO", "COOPERATIVA DE ARTESAOS DO MUNICIPIO DE ITAGUAI",
                 "SINDICATO DO COMÉRCIO VAREJISTA DE VEÍCULOS E ACESSÓRIOS DO MUNICÍPIO DO RIO"):
        assert not eh_nao_fornecedor(nome), nome


def test_ente_publico_e_apoio_a_escola_nao_viram_privados():
    for nome in ("CAIXA DE ASSISTÊNCIA PREVIDÊNCIA E PENSÕES DOS SERV. PUB DO MUNICÍPIO DE VARRE SAI",
                 "ASSOCIACAO DE APOIO A ESCOLA DO CIEP MARLENE ABIB DE OLIVEIRA", "FUNDACAO ESCOLA SUPERIOR DA DEFENSORIA PUBLICA DO ESTADO",
                 "Fundo Municipal De Saude De Niteroi", "Assembleia Legislativa do Estado do Rio de Janeiro"):
        assert eh_nao_fornecedor(nome), nome
