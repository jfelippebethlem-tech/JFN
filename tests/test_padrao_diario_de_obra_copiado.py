# -*- coding: utf-8 -*-
"""diario_de_obra_copiado — Hydra (SEI-070002/026015/2024, docs 381 × 397)."""
from compliance_agent.padroes.diario_de_obra_copiado import contencao, datas_canonicas, dias_iguais, local, preparar

ATIV = ("Escavação manual de vala na margem esquerda trecho {i} com remoção de entulho e lançamento em caçamba "
        "estacionada na rua Euclydes de Oliveira próximo ao número {i}; equipe de {i} ajudantes e um encarregado.")


def _rdo(datas, fmt):
    return "\n".join(f"RELATORIO DIÁRIO DE OBRA (RDO)\nData\n{fmt(d)}\n" + ATIV.format(i=d) for d in datas)


def test_positivo_mesmo_rdo_em_formatos_de_data_diferentes():
    a = preparar(_rdo(range(1, 31), lambda d: f"{d}/11/25"))
    b = preparar(_rdo(range(1, 31), lambda d: f"{d:02d}/11/2025"))
    assert a and b and contencao(a["sh"], b["sh"]) >= 0.95 and a["datas"] == b["datas"]


def test_negativo_diarios_com_atividades_diferentes():
    a = preparar(_rdo(range(1, 31), lambda d: f"{d:02d}/11/2025"))
    outro = "\n".join(f"Data {d:02d}/12/2025 concretagem do muro de contenção bloco {d * 7} com {d + 3} m3 lançados "
                      f"pela betoneira, armação de {d * 11} kg de aço CA-50 e forma de madeira reaproveitada"
                      for d in range(1, 16))
    b = preparar(outro)
    assert b and contencao(a["sh"], b["sh"]) < 0.85


def test_local_ignora_numero_da_medicao():
    assert local("Diário de Obras - 16ª Medição (PETROPOLIS) (121666308)") == \
        local("Diário de Obras - 17ª Medição (PETROPOLIS) (121667861)") == "petropolis"
    assert datas_canonicas("1/11/25") == "01/11/2025"


def _folhas(equipes, atividades):
    """Texto no formato do aplicativo de diário usado pela R2X (sei:89209247): folhas seguidas, uma por dia."""
    return " ".join(f"Relatório n° {196 + k} Data do relatório {k + 1:02d}/12/2024 Dia da semana Segunda-Feira Condição climática Manhã Claro "
                    f"Praticável Mão de obra ({n}) Carpinteiro {n - 4} Engenheiro de Obra 4 Equipamentos (15) Betoneira 2 Atividades (1) "
                    f"{'Iniciada' if k == 0 else 'Em Andamento'} {a}; Aprovado"
                    for k, (n, a) in enumerate(zip(equipes, atividades)))


def test_positivo_dias_iguais_com_equipe_grande():
    r = dias_iguais(_folhas([176] * 11, ["ALVENARIA DO BLOCO 3"] * 11))
    assert r == {"dias": 11, "iguais": 11, "pessoas": 176, "de": "01/12/2024", "ate": "11/12/2024", "grau": "forte"}


def test_medio_quando_parte_dos_dias_varia():
    assert dias_iguais(_folhas([268] * 14 + [269] * 6, ["ALVENARIA"] * 20))["grau"] == "medio"


def test_negativo_dias_iguais():
    assert dias_iguais(_folhas([2] * 22, ["DIVISÓRIA DO SUBSOLO"] * 22)) is None                             # dois operários: normal
    assert dias_iguais(_folhas([176] * 11, [f"ALVENARIA DO BLOCO {k}" for k in range(11)])) is None           # a obra anda
    assert dias_iguais(_folhas([176] * 5, ["ALVENARIA"] * 5)) is None                                          # poucos dias
    sem_atividade = _folhas([176] * 11, ["ALVENARIA"] * 11).replace("Atividades", "?")
    assert dias_iguais(sem_atividade) is None                                                                  # texto que falta não é repetição
