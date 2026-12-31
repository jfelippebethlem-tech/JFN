# -*- coding: utf-8 -*-
"""cotacoes_diferenca_fixa — Quattuor no CPRJ (SEI-080002/026142/2026, mapa 146415960) e Nutrivita (SEI-080002/024798/2026)."""
import json
import re

from compliance_agent.padroes import cotacoes_diferenca_fixa as P

# mapa 146415960: cobrado, RC, Solutions, Biollogus, VJV, Cayres, DS Rio, CV, estimativa
CPRJ = ("Eng. Civil 0,25 220 136,58 R$ 7.511,90 R$ 120,02 R$ 6.601,10 R$ 107,61 R$ 5.918,55 R$ 154,59 R$ 8.502,45 R$ 195,36 R$ 10.744,80 R$ "
        "202,48 R$ 11.136,40 R$ 195,19 R$ 10.735,45 R$ 26% 174,89 R$ 9.618,95 Engenheiro Eletricista 0,25 220 136,58 R$ 7.511,90 R$ 153,99 R$ "
        "8.469,45 R$ 135,10 R$ 7.430,50 R$ 154,59 R$ 8.502,45 R$ 215,75 R$ 11.866,25 R$ 225,85 R$ 12.421,75 R$ 218,56 R$ 12.020,80 R$ 22% 183,97 "
        "R$ 10.118,53 Encarregado 1 220 62,16 R$ 13.675,20 R$ 45,22 R$ 9.948,40 R$ 40,04 R$ 8.808,80 R$ 46,22 R$ 10.168,40 R$ 71,50 R$ 15.730,00 "
        "R$ 76,76 R$ 16.887,20 R$ 80,03 R$ 17.606,60 R$ 30% 58,86 R$ 12.949,20 Mecânico de Refrigeração 1 220 36,36 R$ 7.999,20 R$ - R$ - R$ - "
        "R$ 67,98 R$ 14.955,60 R$ 71,40 R$ 15.708,00 R$ 66,13 R$ 14.548,60 R$ 4% 68,50 R$ 15.070,73 Auxiliar de Manutenção 1 220 34,04 R$ 7.488,80 "
        "R$ 30,70 R$ 6.754,00 R$ 35,70 R$ 7.854,00 R$ 37,16 R$ 8.175,20 R$ 51,36 R$ 11.299,20 R$ 58,28 R$ 12.821,60 R$ 61,55 R$ 13.541,00 R$ 28% "
        "44,26 R$ 9.737,20 Eletricista Média Tensão Dia 2 180 49,27 R$ 17.737,20 R$ 43,95 R$ 15.822,00 R$ 36,30 R$ 13.068,00 R$ 44,99 R$ 16.196,40 "
        "R$ 75,99 R$ 27.356,40 R$ 79,10 R$ 28.476,00 R$ 75,86 R$ 27.309,60 R$ 33% 60,43 R$ 21.753,00 Eletricista Média Tensão Noite 2 180 56,68 R$ "
        "20.404,80 R$ 43,95 R$ 15.822,00 R$ 36,30 R$ 13.068,00 R$ 44,99 R$ 16.196,40 R$ 79,21 R$ 28.515,60 R$ 82,32 R$ 29.635,20 R$ 79,08 R$ "
        "28.468,80 R$ 35% 62,04 R$ 22.332,60 Bombeiro Gasista Dia 2 180 49,27 R$ 17.737,20 R$ 36,35 R$ 13.086,00 R$ 32,47 R$ 11.689,20 R$ 40,15 R$ "
        "14.454,00 R$ 66,04 R$ 23.774,40 R$ 67,24 R$ 24.206,40 R$ 69,26 R$ 24.933,60 R$ 33% 53,10 R$ 19.114,20 Bombeiro Gasista Noite 2 180 56,68 R$ "
        "20.404,80 R$ 34,89 R$ 12.560,40 R$ 35,58 R$ 12.808,80 R$ 42,30 R$ 15.228,00 R$ 69,23 R$ 24.922,80 R$ 70,43 R$ 25.354,80 R$ 72,45 R$ "
        "26.082,00 R$ 34% 55,77 R$ 20.075,40 Soma")


def _mapa(colunas):
    """Mapa sintético: cada linha com quantidade 10."""
    return " ".join("Cargo alfa 10 " + " ".join(f"R$ {v:.2f} R$ {v * 10:.2f}" for v in c) for c in colunas) + " TOTAL"


def test_positivo_diferenca_muda_por_bloco():
    m = P.matriz(CPRJ)
    assert len(m) == 8 and {len(x) for x in m} == {8}, "a linha sem as três cotações antigas sai, para não desalinhar"
    r = P.comparar(m)
    assert r["colunas"] == (6, 7) and (r["itens"], r["repetidos"]) == (8, 8)
    assert dict(r["diferencas"]) == {-7.29: 2, 3.27: 2, -3.24: 2, 2.02: 2}
    assert P.graduar(8, 8) == "forte" and P.graduar(7, 7) == "medio"


def test_negativo_diferenca_proporcional_ao_salario():
    base = [101.37, 57.41, 48.93, 66.13, 80.03, 39.45, 51.17, 72.45]
    r = P.comparar(P.matriz(_mapa([(x, round(x * 1.07, 2), round(x * 0.93, 2)) for x in base])))
    assert P.graduar(r["itens"], r["repetidos"]) is None


def test_negativo_cotacoes_iguais_e_preco_redondo_nao_contam():
    base = [101.37, 57.41, 48.93, 66.13, 80.03, 39.45, 51.17, 72.45]
    r = P.comparar(P.matriz(_mapa([(x, x, round(x * 1.11, 2)) for x in base])))
    assert P.graduar(r["itens"], r["repetidos"]) is None
    assert P.comparar(P.matriz(_mapa([(x, x + 5, x + 10) for x in (10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0)]))) is None


def test_negativo_planilha_de_medicao_quantidade_nao_e_preco():
    # SEI-070002/006565/2024, medição 89369617: preço unitário único, quantidades contratada, do mês, acumulada e saldo
    m = ("ARQUITETO MES 4,00 17.108,20 68.432,80 1,00 17.108,20 0,35 5.987,87 1,35 23.096,07 2,65 45.336,73 "
         "TECNICO MES 4,00 8.040,40 32.161,60 1,00 8.040,40 0,35 2.814,14 1,35 10.854,54 2,65 21.307,06 "
         "AJUDANTE H 704,00 48,42 34.087,68 176,00 8.521,92 61,60 2.982,67 237,60 11.504,59 466,40 22.583,09 FIM")
    assert P.comparar(P.matriz(m)) is None


def test_item_repetido_vale_uma_comparacao():
    assert P.comparar(P.matriz(_mapa([(50.31, 53.42, 61.7)] * 15))) is None


def test_numero_em_formato_americano_e_cpf():
    assert [P._num(x) for x in ("7,392.60", "7.392,60", "141,20", "141.2")] == [7392.6, 7392.6, 141.2, 141.2]
    assert P.matriz("CPF 075.657.467.62 e 12.345.678/0001-90") == []


def test_varrer_leva_a_prova_e_a_ob(tmp_path, monkeypatch):
    pasta = tmp_path / "080002_026142_2026"
    (pasta / "texto").mkdir(parents=True)
    (pasta / "texto" / "000_x.txt").write_text(CPRJ + " DS RIO CNPJ: 49.550.453/0001-80", encoding="utf-8")
    (pasta / "manifest.json").write_text(json.dumps({"processo": "x", "docs": [
        {"i": 0, "titulo": "Planilha de Custos (146415960)", "texto": "texto/000_x.txt"}]}), encoding="utf-8")
    monkeypatch.setattr(P.C, "ACERVO", tmp_path)
    monkeypatch.setattr(P.C, "con_ro", lambda: type("X", (), {"close": lambda s: None})())
    ob = [{"numero_ob": "2026OB42539", "credor": "28747577000180", "nome_credor": "QUATTUOR", "valor": 218490.37}]
    monkeypatch.setattr(P.C, "obs_pagas", lambda con, ps: {p: ob for p in ps})
    a, = P.varrer()["achados"]
    assert (a["processo"], a["grau"], a["valor_pago_ob"]) == ("SEI-080002/026142/2026", "forte", 218490.37)
    assert "146415960" in a["prova"] and "8 de 8" in a["prova"] and a["cnpjs_no_mapa"] == ["49550453000180"]


def test_negativo_preco_redondo_de_um_dos_lados():
    # 4ID (SEI-080002/018626/2026): proposta em reais inteiros contra preço único quebrado
    redondo = [120.0, 130.0, 140.0, 150.0, 160.0, 170.0, 180.0, 190.0]
    m = P.matriz(_mapa([(x, round(x + 12.37, 2), round(x * 1.09, 2)) for x in redondo]))
    r = P.comparar(m)
    assert not r or P.graduar(r["itens"], r["repetidos"]) is None


# HECC, dezembro de 2023 (SEI-080007/021971/2023, mapa 64853427): Eco Rio, Avelar e Bravo; a Bravo é a Avelar × 1,08 nos oito cargos
_HECC = [(1, 14534.77, 13892.74, 15004.16), (8, 9606.59, 9175.65, 9909.70), (18, 9302.94, 8624.53, 9314.49),
         (18, 11033.83, 10287.80, 11110.82), (6, 6555.50, 6258.09, 6758.74), (102, 6251.85, 6635.62, 7166.47),
         (6, 4570.43, 4085.52, 4412.36), (6, 5322.02, 4732.48, 5111.08)]


def test_proporcao_fixa_entre_duas_propostas_do_hecc():
    r = P.proporcional([list(x[1:]) for x in _HECC])
    assert (r["colunas"], r["itens"], r["repetidos"], round(r["fator"], 4)) == ((2, 3), 8, 8, 1.08)
    assert P.graduar(r["itens"], r["repetidos"]) == "forte"


def test_proporcao_fixa_nao_acende_em_precos_independentes():
    r = P.proporcional([[a, b] for _, a, b, _c in _HECC])
    assert r is None or P.graduar(r["itens"], r["repetidos"]) is None


def test_coluna_corrigida_por_indice_pelo_orgao_nao_e_proposta_espelhada():
    linhas = " ".join(f"ENFERMEIRO POSTO {'ABCDEFGH'[i]} R$ {a:.2f} R$ {a * 2:.2f} R$ {b:.2f} R$ {b * 2:.2f} R$ {c:.2f} R$ {c * 2:.2f}"
                      for i, (_q, a, b, c) in enumerate(_HECC))
    assert P.espelhadas(linhas)["fator"]
    assert "fator" not in P.espelhadas("INSTITUTO X (ATUALIZADO IPCA) " + linhas)
    for motivo in ("PREÇO COM BDI ", "VALOR UNITÁRIO APÓS DESCONTO ", "DIFERENÇA UNITÁRIA IDENTIFICADA "):
        assert "fator" not in P.espelhadas(motivo + linhas)


def test_hora_medica_de_valor_unico_nao_e_proporcao():
    # 080002/007164/2026: horas × R$ 137,00 contra horas × R$ 228,33: a proporção é do preço único, não da planilha
    horas = [120, 240, 360, 480, 600, 720, 840, 960]
    assert P.proporcional([[h * 137.0, h * 228.0] for h in horas]) is None


# SEI-300002/000486/2025, mapa 127614237: menor, +5% e +8% em toda meta, mas a ordem das empresas muda entre metas
_ESCADA = """MAPA ESTIMATIVO Coordenador Geral 9 R$ 9.001,23 R$ 81.011,07 R$ 9.451,29 R$ 85.061,61 R$ 9.721,33 R$ 87.491,97
Gerente 9 R$ 7.989,63 R$ 71.906,67 R$ 8.389,11 R$ 75.501,99 R$ 8.628,80 R$ 77.659,20
Supervisor 9 R$ 5.808,12 R$ 52.273,08 R$ 6.098,53 R$ 54.886,77 R$ 6.272,77 R$ 56.454,93
Assistente 9 R$ 3.464,72 R$ 31.182,48 R$ 3.637,95 R$ 32.741,55 R$ 3.741,89 R$ 33.677,01
Colchonetes 1000 78,80 R$ 78.800,00 85,10 R$ 85.100,00 R$ 82,74 R$ 82.740,00
Halteres 600 73,76 R$ 44.256,00 79,66 R$ 47.796,00 R$ 77,45 R$ 46.470,00
Bola de Pilates 600 99,28 R$ 59.568,00 107,22 R$ 64.332,00 R$ 104,24 R$ 62.544,00
Banner 30 R$ 289,34 R$ 8.680,20 R$ 275,63 R$ 8.268,90 R$ 297,60 R$ 8.928,00
Cartaz 30 R$ 101,87 R$ 3.056,10 R$ 97,02 R$ 2.910,60 R$ 104,78 R$ 3.143,40"""


def test_escada_fixa_mesmo_com_a_ordem_das_empresas_trocada_entre_metas():
    r = P.espelhadas(_ESCADA)
    assert P.graduar(r["itens"], r["repetidos"]) == "forte"
    assert [round(f, 2) for f in r["escada"]] == [1.05, 1.08]


def test_tres_precos_sem_escada_nao_graduam():
    solto = re.sub(r"9\.721,33 R\$ 87\.491,97", "9.980,10 R$ 89.820,90", _ESCADA)
    solto = solto.replace("8.628,80 R$ 77.659,20", "9.100,40 R$ 81.903,60").replace("6.272,77 R$ 56.454,93", "7.015,31 R$ 63.137,79")
    solto = solto.replace("85,10 R$ 85.100,00", "93,37 R$ 93.370,00").replace("107,22 R$ 64.332,00", "121,45 R$ 72.870,00")
    r = P.espelhadas(solto)
    assert r is None or P.graduar(r["itens"], r["repetidos"]) is None


def test_escada_com_indice_declarado_pelo_orgao_fica_fora():
    assert "escada" not in (P.espelhadas("VALORES CORRIGIDOS PELO IPCA " + _ESCADA) or {})


def test_prova_da_escada_diz_os_dois_degraus(monkeypatch):
    bruto = [{"processo": "SEI-300002/000486/2025", "itens": 9, "repetidos": 9, "escada": (1.05, 1.08), "doc": "127614237", "cnpjs": []}]
    monkeypatch.setattr(P.C, "varrer_acervo", lambda *a: (bruto, {}, None))
    monkeypatch.setattr(P.C, "obs_pagas", lambda con, ps: {})
    monkeypatch.setattr(P.C, "con_ro", lambda: __import__("sqlite3").connect(":memory:"))
    a, = P.varrer()["achados"]
    assert a["grau"] == "forte" and "9 de 9 itens" in a["prova"] and "+5,0% e +8,0%" in a["prova"]


_SUS = (4.11, 1.85, 3.70, 15.24, 15.65, 12.54, 10.15, 8.96, 9.25, 13.35)


def _mapa_sus(fatores, rodape):
    linhas = []
    for k, sus in enumerate(_SUS):
        q = 37 + k
        us = [round(sus * 10 * f, 2) for f in fatores]
        linhas.append(f"EXAME CLINICO {q} " + " ".join(f"R$ {u:.2f} R$ {u * q:.2f}".replace(".", ",") for u in us))
    return " ".join(linhas) + " FIM " + rodape


def test_laboratorio_multiplo_da_tabela_sus_fica_fraco():
    # SEI-080002/026574/2026, planilha 142287066: todas as cotações são tabela SUS × multiplicador
    r = P.espelhadas(_mapa_sus((2.683, 2.656, 1.8156, 2.6965), "LABORATÓRIO PALMAR"))
    assert r["tabela_comum"] and P.grau(r) == "fraco"


def test_proporcao_fora_de_laboratorio_mantem_o_grau():
    r = P.espelhadas(_mapa_sus((2.683, 2.656, 1.8156, 2.6965), "SERVIÇO DE APOIO"))
    assert not r.get("tabela_comum") and P.grau(r) == "forte"


def test_total_errado_numa_coluna_nao_apaga_a_linha():
    """310001/002250/2025, sei:124072985: 80 × 16,83 = «183,20» no próprio mapa. A coluna errada continua sendo cotação."""
    base = [("AGUA SANITARIA", 80, 16.73), ("BOMBRIL PCT", 11, 3.73), ("CLORO LITRO", 38, 4.33), ("CONDICIONADOR", 4, 18.82),
            ("CREME DENTAL", 5, 4.82), ("DESINFETANTE", 100, 15.76), ("DESODORANTE", 2, 9.82), ("DETERGENTE", 40, 4.59),
            ("TALCO", 20, 8.82)]
    br = lambda v: f"{v:.2f}".replace(".", ",")  # noqa: E731
    texto = " ".join(f"{i} {n} {q} R$ {br(p)} RS {br(p * q)} {q} RS {br(p + .1)} R$ {br(p + 7)} {q} R$ {br(p - .83)} R$ {br((p - .83) * q)}"
                     for i, (n, q, p) in enumerate(base, 1))
    r = P.espelhadas(texto)
    assert r and P.graduar(r["itens"], r["repetidos"]) == "forte"
    # sem dois totais certos na linha não há prova de que as colunas são quantidade, unitário e total
    ruim = " ".join(f"{i} {n} {q} R$ {br(p)} R$ 1,11 {q} R$ {br(p + .1)} R$ 2,22 {q} R$ {br(p - .83)} R$ 3,33" for i, (n, q, p) in enumerate(base, 1))
    assert P.espelhadas(ruim) is None


def test_titulo_do_anexo_sem_a_palavra_mapa():
    for t in ("Material de Limpeza_merged_page-0001 (124072985)", "Orçamento ORCAMENTO MEDICAMENTOS MARÇO 2023 (124072571)"):
        assert P._TIT.search(t)


# Fundação Saúde, 2026 (SEI-080002/022451/2026, planilha 140112172): IDESI, Prosaúde, Tuise e Mais Clean
_TRIO_2026 = [(4276.25, 4714.75, 5532.98, 5571.32), (5612.68, 5695.33, 6573.73, 6611.70), (5992.80, 6496.71, 7679.39, 7716.95),
              (7147.88, 7053.24, 8269.64, 8306.99), (7726.12, 7581.97, 8897.44, 8934.57), (7800.02, 8403.86, 9911.69, 9948.44),
              (9594.75, 11269.61, 11008.81, 11045.17), (9600.02, 9555.04, 11250.92, 11287.19), (9890.55, 10609.62, 12485.83, 12521.66),
              (11747.22, 11563.82, 13545.03, 13580.48), (12131.28, 11921.97, 13964.79, 14000.09), (14798.55, 12544.79, 16952.77, 16986.99)]


def test_reta_mesma_planilha_com_percentual_e_parcela_trocados():
    r = P.reta([list(x) for x in _TRIO_2026])
    assert (r["colunas"], r["itens"], r["repetidos"]) == ((3, 4), 12, 12)
    assert (round(r["fator"], 4), round(r["parcela"], 1)) == (0.9996, 40.3)
    assert P.graduar(P.comparar([list(x) for x in _TRIO_2026])["itens"], P.comparar([list(x) for x in _TRIO_2026])["repetidos"]) is None


def test_reta_nao_acende_entre_propostas_independentes():
    r = P.reta([list(x[:3]) for x in _TRIO_2026])
    assert r is None or P.graduar(r["itens"], r["repetidos"]) is None


def test_reta_pede_precos_afastados():
    perto = [[100.11 + i, round((100.11 + i) * 1.01 + 3.5, 2)] for i in range(10)]
    assert P.reta(perto) is None


def test_o_mesmo_mapa_em_varios_processos_e_um_indicio_so():
    def a(proc, conta, pago, cnpjs=("11111111000191", "22222222000191")):
        return {"processo": proc, "prova": f"mapa de preços doc 9 ({proc[-4:]}): {conta}", "valor_pago_ob": pago, "cnpjs_no_mapa": list(cnpjs)}
    conta = "as colunas de preço 1 e 2 diferem por valor fixo em reais em 33 de 40 itens (R$ +12,12 em 30)"
    x = [a("SEI-080002/000002/2024", conta, 1000.5), a("SEI-080002/000001/2024", conta, None),
         a("SEI-080002/000003/2024", conta, 7.0, ("33333333000191",)), a("SEI-080002/000004/2024", conta + " x", 9.0)]
    P.marcar_series(x)
    assert len({z["fato"] for z in x}) == 3
    assert x[0]["mapa_em_processos"] == 2 and "2 processos, com R$ 1.000,50 em OBs localizadas (o primeiro é SEI-080002/000001/2024)" in x[1]["prova"]
    assert "mapa_em_processos" not in x[2] and "mesmo mapa" not in x[2]["prova"] + x[3]["prova"], "outros CNPJ ou outra conta = outro mapa"


def test_negativo_parcela_mais_parcela_igual_ao_total():
    """080002/001526/2024 (90066212): composição de custo de um proponente; a 2ª coluna é 2/3 da 1ª, e a 3ª é a soma das duas."""
    linhas = [(round(b * 3, 2), round(b * 2, 2)) for b in (141.21, 98.17, 205.33, 77.71, 310.09, 164.57, 52.43, 88.89, 121.31)]
    def mapa(terceira):
        return " ".join(f"CARGO{'ABCDEFGHI'[i]} NOTURNO " + " ".join(f"R$ {C.fmt(v)} R$ {C.fmt(v * 7)}" for v in (a, b, terceira(a, b)))
                        for i, (a, b) in enumerate(linhas))
    from compliance_agent.padroes import _pagamento_comum as C
    from compliance_agent.padroes import cotacoes_diferenca_fixa as M
    assert M.espelhadas(mapa(lambda a, b: a * 1.137 + len(str(b))))        # com três preços, a mesma proporção acende
    assert M.espelhadas(mapa(lambda a, b: a + b)) is None


def test_negativo_medicao_so_no_titulo(monkeypatch):
    from compliance_agent.padroes import cotacoes_diferenca_fixa as M
    monkeypatch.setattr(M.C, "ler", lambda *a, **k: (_ for _ in ()).throw(AssertionError("planilha de medição não é lida")))
    pasta = type("P", (), {"name": "490001_001056_2025"})()
    assert M._do_processo(pasta, {}, [{"titulo": "Planilha - Medição de reajuste 25ª (105927976)"}]) == ([], {"mapas_comparaveis": 0})
