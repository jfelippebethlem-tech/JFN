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


def test_peneira_de_fracionamento_nao_esconde_empresa_nem_entidade_privada():
    """25/12/2026: 36 credores privados, R$ 462.835.411,79 em OB paga, fora da fila pela palavra «Estado do», «Pessoal» ou «Assembleia»."""
    from compliance_agent.fracionamento_siafe import credor_nao_licitavel
    for nome in ("Centro De Integr.emp.escola Do Estado Do R.j.", "Seres Serv.de Recrut.e Sel.de Pessoal Ltda.",
                 "Poly Defensor Produtos Defesa Pessoal Ltda.", "IGREJA EVANGELICA ASSEMBLEIA DE DEUS"):
        assert not credor_nao_licitavel(nome), nome
    for nome in ("FOLHA DE PAGAMENTOS", "INSS - RETENCAO FULANO LTDA", "Light Servicos De Eletricidade S/a", "Pasep/banco Do Brasil S/A",
                 "Secretaria de Estado de Saude", "Tribunal de Contas do Estado do Rio de Janeiro", "Aae Ce Ezequiel Freire", "CENTRO INTEGRADO DE EDUCACAO DO ESTADO DO RIO"):
        assert credor_nao_licitavel(nome), nome


def test_peneira_do_painel_camara_so_a_legislativa():
    """«câmara» solto escondia a Câmara Costa Engenharia (R$ 27.279.628,99 em OB paga)."""
    from compliance_agent.cruzamentos_intel import _RX_BANCO_OU_PUBLICO_LEGADO as RX
    for nome in ("Camara Costa Eng. Integr. E Projetos Ltda", "CAMARA DE COMERCIO E INDUSTRIA DO ESTADO DO RIO DE JANEIRO", "IGREJA ASSEMBLEIA DE DEUS",
                 "Banco Da Providencia"):
        assert not RX.search(nome), nome
    for nome in ("Camara Municipal De Niteroi", "Câmara dos Deputados", "CAMARA DE VEREADORES DE MAGE", "Assembleia Legislativa", "Banco Do Brasil"):
        assert RX.search(nome), nome
