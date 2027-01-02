# -*- coding: utf-8 -*-
"""A razão do segundo pagamento do mês, lida nos autos. Trechos copiados do SEI-030002/011202/2024 (Manutec) e do SEI-210098/000128/2023."""
from compliance_agent.padroes import _razao_segundo_pagamento as R

NL = "Nota de Liquidação - NL ({})"
REG = "Governo do Estado do Rio de Janeiro Nota de Liquidação {} Documentos Comprobatórios Nota Fiscal 25 SEI-030002/011202/24 09/2024 01/10/2024 197.177,55"
SET = (84480211, "Despacho de Formalização de Liquidação de Despesa 84480211", "Nota Fiscal: 25 - Competência: Setembro 2024 - Valor : R$ 197.177,55")
NL1 = (84646883, NL.format(84646883), REG.format("2024NL01368"))
NL2 = (86874719, NL.format(86874719), REG.format("2024NL01653"))


def _r(*meio, antes=(SET,)):
    docs = sorted([*antes, NL1, *meio, NL2])
    return R.razao(docs, docs, "2024NL01368", "2024NL01653", "2024OB02246", "2024OB02591")


def test_a_liquidacao_repetiu_a_nota_mas_o_despacho_diz_outubro():
    z = _r((86714590, "Despacho de Solicitação de Liquidação de Despesa 86714590",
            "(SEFIP), referente ao mês de Setembro de 2024, sendo certo. Limpeza no CENSE NOVA FRIBURGO no período de Outubro 2024, autorizo a emissão da PD"))
    assert z["explica"] is True and z["razao"] == "mês diferente (09/2024 e 10/2024)" and "86714590" in z["prova"]


def test_notas_diferentes_explicam():
    z = _r((86000000, "Despacho 86000000", "através da nota fiscal nº 28 - 88099620. Total geral a ser liquidado"))
    assert z["explica"] is True and z["razao"].startswith("nota fiscal diferente (25 e 28)")


def test_a_mesma_nota_nas_duas_nao_explica():
    z = _r((86000000, "Despacho 86000000", "Nota Fiscal: 25 - Competência: Setembro 2024 - Valor : R$ 197.177,55"))
    assert z["explica"] is False and "mesma nota fiscal 25" in z["razao"]


def test_tela_do_siafe_e_certidao_nao_sao_razao():
    z = _r((86000000, "Anexo 86000000", "Domicílio Bancário Destino 237 - 2507 Competência 10/2024 Processo"),
           (86000001, "Certidão (86000001)", "competência: outubro de 2024"))
    assert z["explica"] is None and z["razao"].startswith("INDISPONÍVEL")


def test_reajuste_citado_nao_basta_e_duplicidade_so_desta_conta():
    z = _r((86000000, "Despacho 86000000", "esse instrumento ampara apenas a diferença de reajuste, não justificando a integralidade"))
    assert z["explica"] is None and "reajuste" in z["razao"]
    z = _r((86000000, "Despacho 86000000", "pagamentos realizados em duplicidade para determinados colaboradores"))
    assert z["explica"] is None
    z = _r((86000000, "Despacho 86000000", "houve pagamento em duplicidade na 2024OB02591"))
    assert z["explica"] is False


def test_orgao_reconhece_a_duplicidade_citando_so_a_nota():
    """SEI-310001/000021/2026, doc 132164793: nota 2017 paga na 2026OB00525 e na 2026OB00724."""
    depois = (132164793, "Despacho de Encaminhamento de Processo 132164793", "devendo ser efetuada a compensação/abatimento do valor de R$ 12.017,50, "
              "em razão de pagamento realizado em duplicidade referente à Nota Fiscal nº {}, do contrato")
    docs = [SET, NL1, NL2]
    def r(nota):
        d = [*docs, (*depois[:2], depois[2].format(nota))]
        return R.razao(d, d, "2024NL01368", "2024NL01653")
    assert r(25)["explica"] is False and "manda descontar" in r(25)["razao"]
    assert r(99)["explica"] is None                                    # a duplicidade é de outra nota


def test_sem_autos_ou_sem_a_liquidacao_diz_o_que_falta():
    assert "não foi capturado" in R.razao(None, [SET], "a", "b")["razao"]
    assert "falta nos autos lidos a liquidação 2024NL01653" in R.razao([SET, NL1], [SET, NL1], "2024NL01368", "2024NL01653")["razao"]


def test_numero_de_processo_nao_vira_nota():
    assert not R._ditos([(1, "Carta", "o número da Nota Nota: ALFA - Processo: SEI - 080017/002673/2022 Empenho: 2024NE05008")])["nota fiscal"]


def test_regra_pede_ao_sei_so_o_que_nunca_foi_pedido(tmp_path, monkeypatch):
    import json

    from compliance_agent import sinais_regras as S
    from compliance_agent.fluxo import fila
    (tmp_path / "x.json").write_text(json.dumps({"id": "x", "achados": [], "capturar": [
        {"processo": "SEI-350005/010030/2024", "achado": True}, {"processo": "SEI-350005/000001/2024"}, {"processo": "número antigo"}]}), encoding="utf-8")
    pedidos = []
    monkeypatch.setattr(fila, "enfileirar", lambda con, t, chave, *a, **k: pedidos.append((chave, k["prioridade"])) or 1)

    class Con:
        autocommit = True

        def execute(self, sql, *a):
            return self

        def fetchall(self):
            return [("arvore:350005/000001/2024",)]
    assert S.pedir_captura(tmp_path, Con()) == 1 and pedidos == [("arvore:350005/010030/2024", 12)]


def test_processo_fora_do_padrao_nao_abre_pasta():
    assert R.papeis("..") == [] and R.papeis("") == [] and R.papeis("001.131-8/25") == []


def test_resolvedor_so_afasta_quando_os_autos_distinguem_todos_os_pares(monkeypatch):
    from tools import resolver_duplicidade_nf as D
    obs = [{"numero_ob": f"2024OB0000{i}", "nl": f"2024NL0000{i}", "processo": "SEI-030002/011202/2024"} for i in (1, 2, 3)]
    monkeypatch.setattr(D.RZ, "papeis", lambda n: [(1, "x", "x")])
    def dita(*rs):
        fila = iter(rs)
        monkeypatch.setattr(D.RZ, "razao", lambda *a: next(fila))
    sim = {"razao": "mês diferente", "explica": True, "prova": "p"}
    dita(sim, sim, sim)
    assert D.pela_razao(obs)["veredito"] == "AFASTADO"
    dita(sim, {"razao": "INDISPONÍVEL", "explica": None, "prova": ""}, sim)
    assert D.pela_razao(obs) is None
    dita({"razao": "a mesma nota fiscal 25 instrui as duas liquidações", "explica": False, "prova": "p"})
    assert D.pela_razao(obs[:2]) is None                               # fica INDETERMINADO: a nota pode ter duas parcelas
    dita({"razao": "o órgão reconhece nos autos o pagamento em duplicidade", "explica": False, "prova": "p"})
    assert D.pela_razao(obs[:2])["veredito"] == "CONFIRMADO"
    assert D.pela_razao([{**obs[0], "processo": ""}, obs[1]]) is None


def test_texto_de_ocr_por_ia_nao_serve_para_tirar_achado(monkeypatch, tmp_path):
    monkeypatch.setattr(R.C, "pastas", lambda so: [tmp_path])
    monkeypatch.setattr(R.C, "manifesto", lambda p: {"docs": [{"titulo": "Despacho 84480211", "texto": "a", "ocr_motor": "surya"}, {"titulo": "Despacho 84480212", "texto": "b"}]})
    monkeypatch.setattr(R.C, "ler", lambda *a, **k: "x")
    monkeypatch.setattr(R, "TEXTO", tmp_path / "nada")
    assert [d[0] for d in R.papeis("SEI-030002/011202/2024")] == [84480212]


def test_mes_da_guia_de_tributo_nao_e_o_mes_do_servico():
    guia = [(89893790, "Guia", "11. INFORMAÇÕES COMPLEMENTARES 04, COMPETÊNCIA 10/2024 CNPJ 18.468.285/0001-16 (05. GUIA (PARA USO DO INSS)")]
    aluguel = [(89859869, "Despacho", "para o pagamento do aluguel referente ao período de Dezembro/2024, no valor de R$ 1.153.450,00")]
    assert R._ditos(guia)["mês"] == {} and list(R._ditos(aluguel)["mês"]) == ["12/2024"]
