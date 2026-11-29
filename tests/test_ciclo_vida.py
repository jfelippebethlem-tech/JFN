# -*- coding: utf-8 -*-
"""Ciclo de vida do processo (trilha E): cada estado com controle positivo e negativo; ausência nunca vira encerrado."""
from __future__ import annotations

from datetime import date

from compliance_agent import ciclo_vida as CV

H = date(2026, 11, 29)


def test_vivo_por_contrato_por_vigencia_ou_por_ob_recente():
    assert CV.estado_processo(hoje=H, status_contratos=["em_execucao"]).estado == CV.VIVO
    assert CV.estado_processo(hoje=H, fins_vigencia=[date(2027, 5, 12)]).estado == CV.VIVO
    e = CV.estado_processo(hoje=H, fins_vigencia=[date(2025, 1, 1)], ultima_ob=date(2026, 10, 1))
    assert e.estado == CV.VIVO and "OB paga" in e.motivo
    assert CV.estado_processo(hoje=H, ultima_ob=date(2026, 6, 1)).estado == CV.SEM_VIGENCIA   # OB velha não faz vivo


def test_encerrando_e_encerrado():
    assert CV.estado_processo(hoje=H, fins_vigencia=[date(2026, 8, 1)]).estado == CV.ENCERRANDO           # < 180 dias
    fim = [date(2025, 1, 31)]
    e = CV.estado_processo(hoje=H, fins_vigencia=fim, ultima_ob=date(2025, 3, 1), recebimento_definitivo=True)
    assert e.estado == CV.ENCERRADO and "reabre só por evento" in e.motivo
    # sem o recebimento definitivo nos autos: na dúvida, relê (não encerra)
    assert CV.estado_processo(hoje=H, fins_vigencia=fim, recebimento_definitivo=False).estado == CV.ENCERRANDO
    # OB depois do fim da vigência e há menos de 180 dias: não encerra
    assert CV.estado_processo(hoje=H, fins_vigencia=fim, ultima_ob=date(2026, 7, 1), recebimento_definitivo=True).estado == CV.ENCERRANDO


def test_sem_vigencia_nunca_vira_encerrado():
    e = CV.estado_processo(hoje=H, status_contratos=["sem_vigencia"], recebimento_definitivo=True)
    assert e.estado == CV.SEM_VIGENCIA and "descoberta" in e.motivo


def test_vigencias_do_texto_e_recebimento():
    assert CV.vigencias_do_texto("Vigência: 13/05/2026 a 12/05/2027. Competência") == [(date(2026, 5, 13), date(2027, 5, 12))]
    assert CV.vigencias_do_texto("de 01/01/26 até 31/12/26") == [(date(2026, 1, 1), date(2026, 12, 31))]
    assert CV.vigencias_do_texto("12/05/2027 a 13/05/2026") == []          # faixa invertida não vale
    assert CV.vigencias_do_texto("31/02/2026 a 01/03/2026") == []          # data impossível
    assert CV.tem_recebimento_definitivo(["Termo de Recebimento Definitivo do objeto"])
    assert not CV.tem_recebimento_definitivo(["recebimento provisório"])


def test_fins_do_texto_ate_data_e_sem_aritmetica_de_meses():
    assert CV.fins_do_texto("Prazo contratual até o referido mês: 12 meses (até 01/08/2027)") == [date(2027, 8, 1)]
    assert CV.fins_do_texto("prorrogado o prazo de vigência até 31/12/2026") == [date(2026, 12, 31)]
    assert CV.fins_do_texto("Vigência: 13/05/2026 a 12/05/2027") == [date(2027, 5, 12)]
    assert CV.fins_do_texto("PRAZO DE VIGÊNCIA DO CONTRATO: 36 (trinta e seis) meses") == []     # meses: não chuta
    assert CV.fins_do_texto("pagamento até 10/12/2026") == []                                   # «até» sem vigência/prazo
