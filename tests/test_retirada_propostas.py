# -*- coding: utf-8 -*-
"""Propostas retiradas em sequência no chat do SIGA. Trechos reais, encurtados."""
from compliance_agent import retirada_propostas as R

SEHIS = """28/05/2025 14:09:02 - Pregoeiro : Prezados licitantes, considerando ausência de manifesto por parte da licitante LIDER CONSTRUÇÃO E SERVIÇOS LTDA, fica a mesma DESCLASSIFICADA.
28/05/2025 14:09:10 - Sistema : Proponente LIDER CONSTRUÇÃO E SERVIÇOS LTDA (01.274.719/0001-83) Desclassificado para o Lote 1.
13/06/2025 13:20:07 - Sistema : Proponente CONSTRUTORA SERGIO PORTO LTDA ME Inabilitado para o(s) Lote(s) 1 . Justificativa: ausência de documentação completa para analise.
13/06/2025 13:29:00 - FABMIX CONCRETOS LTDA : Prezado Pregoeiro, boa tarde. Iremos abrir mão desse lote.
13/06/2025 13:30:51 - Sistema : Proponente FABMIX CONCRETOS LTDA Inabilitado para o(s) Lote(s) 1 . Justificativa: declínio do licitante .
16/06/2025 11:34:35 - Sistema : Declarado Vencedor para o Lote 1: Proponente CONSTRUTORA AUGUSTO VELLOSO S.A.."""


def test_uma_pede_e_duas_calam():
    (x,) = R.em_sequencia(SEHIS)
    assert (x["lote"], x["pediu"], len(x["calou"]), x["vencedor"]) == (1, ["FABMIX CONCRETOS LTDA"], 2, "CONSTRUTORA AUGUSTO VELLOSO S.A")


def test_uma_so_desistencia_nao_dispara():
    """CE 003/2024 da SECID: a Lytorânea saiu sozinha e venceu a dona do menor lance."""
    t = """18/02/2025 11:05:44 - Pregoeiro : informar a DESISTÊNCIA da CONSTRUTORA LYTORANEA S.A (07.792.269/0001-05), conforme e-mail enviado.
18/02/2025 11:06:09 - Sistema : Proponente CONSTRUTORA LYTORANEA S.A (07.792.269/0001-05) Desclassificado para o Item 1."""
    assert R.ler(t)[1]["saidas"][0][2] == "pediu" and R.em_sequencia(t) == []


def test_corte_antes_dos_lances_e_reprovacao_nao_contam():
    t = """29/11/2023 09:19:17 - Sistema : Proponente 14 Desclassificado para o Lote 1.
22/10/2025 10:11:00 - VIXNU COMERCIO LTDA-EPP : nosso atestado não tem os 20% que e solicitado no edital, já fomos desclassificado em outro item.
22/10/2025 10:12:00 - Sistema : Proponente VIXNU COMERCIO LTDA-EPP (12.890.886/0001-75) Desclassificado para o Lote 1."""
    assert [m for _, _, m in R.ler(t)[1]["saidas"]] == ["outro"] and R.em_sequencia(t) == []


def test_varios_itens_numa_linha():
    t = "".join(f"0{i}/09/2022 10:00:00 - Sistema : Proponente {n} Inabilitado para o(s) Item(ns) 1, 2 . Justificativa: Empresa solicitou desclassificação.. "
                for i, n in ((1, "ALFA LTDA"), (2, "BETA LTDA")))
    assert [x["lote"] for x in R.em_sequencia(t)] == [1, 2]
