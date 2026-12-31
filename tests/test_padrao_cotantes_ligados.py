"""Cotantes do mesmo dono (31/12/2026): CNPJ, endereço e documento dos autos; telefone, e-mail e sócio são inventados."""
from compliance_agent.padroes import cotantes_ligados as M

NADA = {"telefone": "", "email": "", "endereco": "", "contador": ""}


def _c(cnpj, evidencia, caderno=False, razao="", **contato):
    return {"cnpj": cnpj, "razao": razao, "contato": {**NADA, **contato}, "cadastro": dict(NADA), "contador": "", "evidencia": evidencia,
            "fora_de_atividade": None, "linhas_mapa": [], **({"de_caderno": True} if caderno else {})}


def test_positivo_mundial_de_ginastica():
    r = M.avaliar("SEI-300001/001837/2025", [
        _c("52349225000151", "Orçamento (105285846)", True, endereco="R DR BARROS PIMENTEL 35 SALA 01"),
        _c("52384399000155", "Orçamento (105434935)", True, endereco="R DR BARROS PIMENTEL 35 SALA 01")])
    assert r["grau"] == "medio" and r["cnpjs"] == ["52349225000151", "52384399000155"] and r["docs"] == ["105285846", "105434935"]


def test_o_contato_nao_sai_no_resultado():
    r = M.avaliar("SEI-180002/003708/2025", [_c("12087240000154", "Proposta (124781654)", telefone="21900000001", email="pessoa@exemplo.com"),
                                             _c("14840570000102", "Proposta (124781285)", telefone="21900000001", email="pessoa@exemplo.com")])
    assert r["grau"] == "forte" and "telefone idêntico" in r["vinculos"][0]
    assert "21900000001" not in str(r) and "exemplo.com" not in str(r)


def test_caderno_de_um_proponente_e_preco_publico_nao_sao_cotacao():
    def par(ev, caderno, **k):
        return M.avaliar("SEI-260007/002118/2026", [_c("54931179000120", ev, caderno, telefone="21900000001", **k),
                                                    _c("32350180000209", ev, caderno, telefone="21900000001")])
    assert par("Proposta (1000001)", False)                                               # os mesmos dados acendem em documentos próprios
    assert par("Original das Propostas e dos Documentos (133851422)", True) is None
    assert par("Proposta (133851422)", True) is None
    assert par("Pesquisa de Preços Contrato 209/2025 SIMILAR (133922490)", False) is None         # 080002/015831/2026
    assert par("Proposta Comercial (119018118)", False, razao="CONSORCIO LPM-7LAN") is None       # 350003/002731/2025


def test_mesma_marca_em_itens_nao_demonstrados_e_socio_que_entrou_depois():
    lothar = [_c("49924530000115", "Anexo Cotações_Parte 1 (133663281)", True, "LOTHAR FACILITIES LTDA", telefone="21900000001"),
              _c("36434156000128", "Anexo Cotações_Parte 3 (133663837)", True, "LOTHAR SEGURANCA E VIGILANCIA LTDA", telefone="21900000001")]
    assert M.avaliar("SEI-300001/002012/2026", lothar) is None
    lothar[1]["razao"] = "OUTRA SEGURANCA LTDA"
    assert M.avaliar("SEI-300001/002012/2026", lothar)
    a, b = _c("39660454000124", "Proposta (60394334)"), _c("38404574000106", "Proposta (60576308)")
    a["socios"], b["socios"] = {"p": "20231213"}, {"p": "20231109"}
    assert M.avaliar("SEI-080007/012862/2023", [a, b])["grau"] == "forte"
    a["dia"] = b["dia"] = "20230925"
    assert M.avaliar("SEI-080007/012862/2023", [a, b]) is None


def test_quem_pediu_a_cotacao_nao_e_cotante():
    """310003/003519/2022 (85663580): a OSC que compra aparece com CNPJ no orçamento do fornecedor."""
    t = "ALIMENTOS XIS LTDA CNPJ: 30.753.074/0002-40 COTAÇÃO DE PREÇOS PARA DESAFIO JOVEM EBENEZER DO ESTADO DO RIO DE JANEIRO CNPJ – 08.872.893/0003-39"
    assert M._pediram([t]) == {"08872893"}
    assert M._pediram(["segue proposta para fornecimento. A empresa RBV CONSTRUTORA LTDA, CNPJ N° 04.110.184/0001-01"]) == set()


def test_orcamentos_de_epocas_diferentes_e_painel_de_pregao_antigo():
    """150001/007740/2025 (116425081 e 148849022) e 270006/010411/2025 (97627877)."""
    a, b = (_c(c, f"Anexo Orçamento ({n})", True, telefone="21900000001") for c, n in (("60915706000105", 116425081), ("55418566000120", 148849022)))
    a["dia"], b["dia"] = "20250923", "20251016"
    assert M.avaliar("SEI-150001/007740/2025", [a, b])
    b["dia"] = "20261116"
    assert M.avaliar("SEI-150001/007740/2025", [a, b]) is None
    assert M._PAINEL.search("Preço (Compras Governamentais) 2: Preço do Fornecedor Vencedor CNPJ Valor da Proposta Inicial")


def test_diz_onde_esta_o_dado_comum():
    """100005/007407/2025: e-mail igual só no cadastro; as propostas trazem outros."""
    a, b = "32907831000138", "47225019000108"
    t = f"e-mail idêntico entre {a} e {b}"

    def onde(pa, ca, pb, cb):
        return M._onde(t, {a: {"contato": {"email": pa}, "cadastro": {"email": ca}}, b: {"contato": {"email": pb}, "cadastro": {"email": cb}}})
    assert onde("x@a", "z@z", "y@b", "z@z") == t + " (no cadastro da Receita)"
    assert onde("x@a", "p@p", "x@a", "q@q") == t + " (nas próprias propostas)"
    assert onde("x@a", "p@p", "y@b", "x@a").endswith("(na proposta de uma e no cadastro da Receita da outra)")
    assert onde("", "", "", "") == t and M._onde("sócio em comum", {}) == "sócio em comum"
