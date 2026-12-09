"""Sonda do disjuntor do SEI (9/12/2026): a recusa de 6/12 era flap e E2/E3 ficaram 2 dias fora da liberação."""
from datetime import datetime, timedelta, timezone

from tools import sei_disjuntor_sonda as S

AGORA = datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)
RECUSA = AGORA - timedelta(days=2)


def test_nada_a_fazer_com_e2_e3_liberados():
    assert S.decidir({"E1", "E2", "E3", "E4"}, RECUSA, None) == "liberados"


def test_sistema_parado_por_inteiro_nao_e_do_disjuntor():
    # religar_o90 apaga a liberação toda: a sonda não religa SEI no meio de uma parada do dono
    assert S.decidir(set(), RECUSA, None) == "parada_geral"
    assert S.decidir({"E17"}, RECUSA, None) == "parada_geral"


def test_suspenso_sem_recusa_registrada_nao_e_do_disjuntor():
    assert S.decidir({"E1", "E4", "E17"}, None, None) == "fora_do_disjuntor"


def test_suspenso_pelo_disjuntor_testa_login():
    assert S.decidir({"E1", "E4", "E17"}, RECUSA, None) == "testar"
    # religado pela sonda DEPOIS da recusa e suspenso de novo por recusa mais nova → testa de novo
    assert S.decidir({"E1", "E4"}, RECUSA, RECUSA - timedelta(hours=1)) == "testar"


def test_suspenso_a_mao_depois_da_sonda_religar_nao_e_do_disjuntor():
    # a última religação da sonda é MAIS NOVA que a última recusa → alguém tirou E2/E3 por outro motivo
    assert S.decidir({"E1", "E4"}, RECUSA, RECUSA + timedelta(hours=1)) == "fora_do_disjuntor"
