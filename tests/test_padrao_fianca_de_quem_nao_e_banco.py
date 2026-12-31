"""Carta de fiança de quem não é banco (31/12/2026). Textos reduzidos das peças; CNPJ e razão social são de empresas, como nos autos."""
import pytest

from compliance_agent.padroes import fianca_de_quem_nao_e_banco as M

EST = "Beneficiário: SECRETARIA DE ESTADO DE EDUCACAO CNPJ nº: 42.498.659/0001-60 "


@pytest.mark.parametrize("texto,cnpj", [
    # 330002/037442/2026 (148163686), 220005/003320/2025 (116657302), 030001/011607/2025 (114141214), 070002/007913/2022 (65372072)
    (f"CARTA FIANÇA {EST}A EURO BANK GARANTIAS, inscrita no CNPJ/MF sob o nº 22.763.384/0001-37, por seu representante, declara-se fiadora", "22763384000137"),
    (f"CARTA FIANÇA Nº SA-1 {EST}SULAMERICANA AFIANÇADORA, inscrita no CNPJ/MF sob o n° 12.115.678/0001-07, por seu representante, na qualidade de "
     "Fiador (a), declara responsabilizar-se", "12115678000107"),
    (f"Carta de Fiança {EST}a empresa DISLIV, inscrita no CNPJ sob o nº 16.721.754/0001-70, daqui por diante denominada CONTRATADA, " + "x" * 170 + " e RBM Merchand "
     "Bank, sob CNPJ nº 20.461.956/0001-06 afirmamos que somos Fiador e responsáveis", "20461956000106"),
    (f"Frontispício de Carta Fiança A Aupol Bank, empresa devidamente escrita no CNPJ: 34.249.744/0001-66, com sede em SP. {EST}", "34249744000166")])
def test_positivo_le_o_fiador_e_nao_o_beneficiario(texto, cnpj):
    f = M.fiador(texto)
    assert f["cnpj"] == cnpj and not f["banco"]


@pytest.mark.parametrize("texto", [
    # 150016/166585/2024 (103023310), 270131/000238/2023 (64818421), 030001/103373/2024 (93007510)
    "CARTA DE FIANÇA na Av. Paulista, nº 1.111, inscrito no C.N.P.J. sob nº 33.479.023/0001-80 (doravante “FIADOR”), obriga-se como fiador",
    "CARTA DE FIANÇA na Av. Juscelino, inscrito no CNPJ/ME sob nº 01.522.368/0001-82, por seus representantes, declara-se FIADOR",
    f"Carta Fiança Fiadora: DANK, com sede em Jaraguá do Sul/SC CNPJ nº: 48.430.050/0001-35 {EST}"])
def test_banco_e_sociedade_de_credito_nao_acendem(texto):
    assert M.fiador(texto)["banco"]


def test_contrato_que_so_cita_a_fianca_e_carta_sem_fiador_legivel():
    assert M.fiador("CONTRATO. A garantia poderá ser prestada em seguro-garantia ou títulos. CNPJ 42.498.659/0001-60") is None
    assert M.fiador(f"CARTA FIANÇA {EST}") is None


def _varre(monkeypatch, texto, atividade):
    monkeypatch.setattr(M.C, "ler", lambda *a, **k: texto)
    monkeypatch.setattr(M, "_atividade", lambda c: atividade)
    monkeypatch.setattr(M.C, "completar_com_ob", lambda bs: [b.update(valor_pago_ob=None, credor=None) for b in bs])
    monkeypatch.setattr(M.C, "varrer_acervo", lambda t, f, so, lim: (*f(type("P", (), {"name": "330001_000247_2025"})(), {}, [{"titulo": "Garantia (143250845)"}]), None))
    return M.varrer()["achados"]


def test_grau_pela_atividade_na_receita(monkeypatch):
    t = f"CARTA DE FIANÇA {EST}SEVEN GARANTIDORA, inscrita no CNPJ: 39.369.370/0001-36, declara-se fiadora. Valor R$ 621.623,80"
    a = _varre(monkeypatch, t, "7490104")
    assert a[0]["grau"] == "forte" and "143250845" in a[0]["prova"] and "R$ 621.623,80" in a[0]["prova"]
    assert _varre(monkeypatch, t, None)[0]["grau"] == "medio"
    assert _varre(monkeypatch, t, "6422100") == []
