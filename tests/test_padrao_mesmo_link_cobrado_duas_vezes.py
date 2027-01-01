# -*- coding: utf-8 -*-
"""mesmo_link_cobrado_duas_vezes — SEI-080001/036551/2026: youtu.be/WhGz9oU62-4 em dois itens de R$ 7.091,05."""
from compliance_agent.padroes import mesmo_link_cobrado_duas_vezes as L

PLAN = ("Edição de vídeo El Niño https://www.youtube.com/watch?v=AC9wZTPjByY 15,15 R$ 441,81 R$ 6.693,42 Fulano 5099578-2 Edição Apoio RJ Transplantes "
        "https://youtu.be/WhGz9oU62-4 16,05 R$ 441,81 R$ 7.091,05 Fulano 5099578-2 Edição Cirurgia https://youtu.be/WhGz9oU62-4 16,05 R$ 441,81 R$ 7.091,05 Fulano")


def _b(p, doc, texto):
    return {"processo": p, "linhas": [{"link": k, "valor": v, "trecho": x, "doc": doc} for k, v, x in L.cobrancas(texto)]}


def test_positivo_mesmo_video_em_duas_linhas_e_em_dois_processos():
    (a,) = L.montar([_b("SEI-080001/036551/2026", "doc 10", PLAN)], {})
    assert a["valor_repetido"] == 7091.05 and a["grau"] == "forte" and a["conteudos"] == 1
    linha = "https://youtu.be/WhGz9oU62-4 16,05 R$ 441,81 R$ 7.091,05 Fulano"
    (a,) = L.montar([_b("SEI-1/1/2025", "doc 1", linha), _b("SEI-1/2/2026", "doc 2", linha)], {})
    assert a["processo"] == "SEI-1/2/2026" and a["outros_processos"] == ["SEI-1/1/2025"]


def test_negativo_planilha_repetida_valor_diferente_e_canal():
    um, cob = "https://youtu.be/WhGz9oU62-4 16,05 R$ 441,81 R$ 7.091,05 x", {}
    dobro = {"processo": "SEI-1/1/2026", "linhas": _b("", "doc 1", um)["linhas"] + _b("", "doc 2", um)["linhas"]}
    assert L.montar([dobro], cob) == []                                                       # a mesma planilha, juntada de novo
    assert L.montar([_b("SEI-1/1/2026", "doc 1", um + " https://youtu.be/WhGz9oU62-4 R$ 300,00 legenda")], cob) == [] and cob["endereco_repetido_com_outro_valor"] == 1
    assert L.cobrancas("https://www.youtube.com/@canal R$ 10,00") == [] and L.cobrancas("veja https://youtu.be/WhGz9oU62-4 no dia 5 por R$ 10,00") == []
