# -*- coding: utf-8 -*-
"""Triagem automática da quarentena (remédio `quarentena`): cada regra com controle positivo E negativo, tirados dos
casos reais da triagem manual de 4/12/2026."""
from compliance_agent.fluxo import remedios
from compliance_agent.fluxo.triagem_quarentena import MAX_REABERTURAS, classificar

AG = "legado:e2_semear:agenda:e2_semear:2026-12-04T13:25:00+00:00"


def test_r1_superado_so_rotina_de_agenda_com_feito_posterior():
    assert classificar("legado:e2_semear", AG, "rc=-15 ", 0, True) == "R1_superado"
    assert classificar("legado:vinculo_ob_modelo", "legado:vinculo_ob_modelo:religar:2026-11-24", "rc=[1]", 0, True) \
        == "R1_superado"                                         # disparo único do religar (O9.0), já refeito pela agenda
    # negativo: sem execução posterior boa é defeito VIVO (a folha do Estado: 8 dias, 0/83) — fica para gente
    assert classificar("legado:folha_estado_historico", AG, "rc=[1] (ver log)", 0, False) is None
    # negativo: chave fixa (rotina por evento) não é «superada» por outro job do tipo — ela é que recebe o evento
    assert classificar("legado:siafe_status_releitura", "legado:siafe_status_releitura", "rc=[1]", 0, True) is None


def test_r2_trava_ocupada():
    e = "FalhaTransitoria: trava pcrj_sei_ingest.lock ocupada (a rotina já roda fora deste job)"
    assert classificar("legado:pcrj_sei_ingest", "legado:pcrj_sei_ingest", e, 0, False) == "R2_trava_ocupada"
    assert classificar("legado:x", "legado:x", "trava aberta normalmente", 0, False) is None


def test_r3_transitorio_com_teto_de_reaberturas():
    ch = "texto:030001/070864/2026|sei:145750696|29f323be53f5a218"
    assert classificar("texto", ch, "rc=124 /…/fitz FutureWarning", 0, False) == "R3_transitorio"
    assert classificar("capturar", "capturar:x", "ssh: connect to host N port 22: Connection timed out", 1, False) \
        == "R3_transitorio"
    # teto: na MAX_REABERTURAS-ésima volta à quarentena, fica para gente (nunca laço)
    assert classificar("texto", ch, "rc=124", MAX_REABERTURAS, False) is None
    # negativo: erro de conteúdo não é transitório
    assert classificar("texto", ch, "Traceback … KeyError: 'docs'", 0, False) is None
    # rotina de agenda transitória NÃO reabre: o próximo horário roda e o R1 encerra a linha antiga
    assert classificar("legado:e2_semear", AG, "rc=-15 ", 0, False) is None


def test_nunca_toca_fora_de_alcance_nem_conteudo_nem_decisao_do_dono():
    for e in ("[fora_de_alcance] 350019/034297/2026: SEI respondeu RESTRITO … rc=124",
              "330001/000619/2026 sei:134000311: 161.pdf não é a versão 40fc1b8e08ca",
              "integra_330001_000437_2025/007.pdf: sha256 diferente do declarado na migração",
              "calibrar: fonte de conferidos inexistente (None; use --fonte ou JFN_CALIBRAR_FONTE)"):
        assert classificar("arvore", "arvore:p", e, 0, True) is None, e


def test_registrado_como_remedio_do_e18():
    assert "quarentena" in remedios.REMEDIOS
