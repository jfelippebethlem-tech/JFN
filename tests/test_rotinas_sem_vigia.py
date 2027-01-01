# -*- coding: utf-8 -*-
"""A lista única do que roda sem conferência própria (pedidos 48 e 68 do dono) sai da configuração, a cada medição."""
from compliance_agent.fluxo import sensores as S


def test_lista_so_as_agendadas_ativas_conferidas_apenas_pelo_codigo_de_saida():
    so_rc = {"descricao": "rodou", "so_rc": "a declarar"}
    rotinas = {"cega": {"agenda": [{"cron": "0 1 * * *"}], "efeito": so_rc},
               "desligada": {"ativa": False, "agenda": [{"cron": "0 1 * * *"}], "efeito": so_rc},
               "sob_demanda": {"efeito": so_rc},
               "conferida": {"agenda": [{"cron": "0 1 * * *"}], "efeito": {"descricao": "linha", "log_contem": "ok"}},
               "sem_efeito": {"agenda": [{"cron": "0 1 * * *"}]}}
    r = S.rotinas_sem_vigia(rotinas)
    assert r.nome == "rotinas.sem_vigia" and r.valor == 2 and r.rotulos["rotinas"] == ["cega", "sem_efeito"]


def test_le_a_configuracao_real():
    r = S.rotinas_sem_vigia()
    assert 0 < r.valor == len(r.rotulos["rotinas"])
