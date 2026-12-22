"""Tabela única de nomes das UGs (22/12/2026): o painel mostrava «Casa Civil» para a Loterj, «UG 370300» para os precatórios."""
import re

from compliance_agent import ugs


def test_nomes_unicos_inteiros_e_legiveis():
    t = ugs._curadoria()
    curtos, nomes = [x["curto"] for x in t.values()], [x["nome"] for x in t.values()]
    assert len(t) >= 144 and len(set(curtos)) == len(curtos) and len(set(nomes)) == len(nomes)
    for u, x in t.items():
        assert re.fullmatch(r"\d{6}", u) and 3 <= len(x["curto"]) <= 36
        assert not x["curto"].startswith("UG ") and not re.search(r"\b(Est|Des|Fund|Sec|Transp|Adm)\.?$", x["nome"]), (u, x)


def test_unidade_nao_vira_o_orgao_superior():
    for ug, curto in {"203100": "Loterj", "370300": "Precatórios judiciais", "210700": "Degase", "404310": "Uerj",
                      "404340": "Hospital Pedro Ernesto (Uerj)", "254100": "Santa Cabrini"}.items():
        assert ugs.nome_curto(ug) == curto
    assert "Casa Civil" not in ugs.nome_canonico("203100")
    assert ugs.nome_curto("999999") == "UG 999999"          # fora da tabela: o código, nunca outro órgão


def test_nome_cortado_pelo_tfe_e_completado_so_sem_duvida():
    assert ugs.completar("Secretaria de Estado de Transportes e Mobilid", "31") == "Secretaria de Estado de Transporte e Mobilidade Urbana"
    assert ugs.completar("Secretaria de Estado de Administração Peniten", "25") == "Secretaria de Estado de Administração Penitenciária"
    assert ugs.completar("Secretaria de Estado de Fazenda", "20") == "Secretaria de Estado de Fazenda"      # não foi cortado
    assert ugs.completar("Secretaria de Estado de Desenvolvimento Regio", "45").endswith("Regio")           # órgão antigo, não a SEDIPAF
    assert ugs.completar("Secretaria de Desenvolvimento Econômico, Indú", "22").endswith("Indústria, Comércio e Serviços")
