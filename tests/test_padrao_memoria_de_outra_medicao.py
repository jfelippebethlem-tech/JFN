# -*- coding: utf-8 -*-
"""memoria_de_outra_medicao — Seappa × Gouvêa (70778736 e 96974545); a memória por posto do DEGASE é o controle regular."""
from compliance_agent.padroes import memoria_de_outra_medicao as M

_ITENS = " ".join(f"2.{i} {h},36 {v}.457,58 R$ DIA HORA/DIA JORNADA DE HORA PRODUTIVA" for i, (h, v) in enumerate(zip(range(110, 125), range(21, 36)), 1))
GOUVEA = "MEMÓRIA DE CÁLCULO 4ª MEDIÇÃO - PORCIÚNCULA " + _ITENS
POSTOS = "FUNÇÃO Nº DE POSTOS VALOR UNITÁRIO MENSAL 02.006.0050-0 " + _ITENS


def _m(proc, sei, texto=GOUVEA):
    return {"processo": proc, "sei": sei, "doc": f"doc 1 ({sei})", "numeros": M.assinatura(texto), "todos": M.todos_os_numeros(texto)}


def test_positivo_memoria_de_2024_na_medicao_de_2025():
    r, = M.repetidas([_m("SEI-020001/001534/2025", 96974545), _m("SEI-020001/000893/2024", 70778736)])
    assert (r["grau"], r["depois"]["processo"], r["antes"]["sei"]) == ("forte", "SEI-020001/001534/2025", 70778736)


def test_juntadas_proximas_ficam_em_medio():
    r, = M.repetidas([_m("SEI-020001/000001/2026", 120000000), _m("SEI-020001/000002/2026", 120500000)])
    assert r["grau"] == "medio"


def test_texto_editado_com_as_mesmas_quantidades_fica_em_medio():
    """RPS, 124368761 × 120283070: 480 horas viram 416 e as quantidades não mudam."""
    r, = M.repetidas([_m("SEI-020001/001022/2025", 120283070, GOUVEA + " x 480 horas"), _m("SEI-020001/000570/2026", 124368761, GOUVEA + " x 416 horas")])
    assert (r["grau"], r["copia"]) == ("medio", False)


def test_negativo_memoria_do_mes_seguinte_com_outras_horas():
    """SEI-020001/001534/2025: 99203259 é de outra medição e tem outras horas."""
    outra = GOUVEA.replace("110,36", "123,20").replace("111,36", "104,72")
    assert M.repetidas([_m("SEI-020001/000893/2024", 70778736), _m("SEI-020001/001534/2025", 99203259, outra)]) == []


def test_negativo_rejuntada_no_mesmo_processo_posto_fixo_e_poucos_numeros():
    assert M.repetidas([_m("SEI-330001/000650/2026", 131067238), _m("SEI-330001/000650/2026", 135556391)]) == []
    assert M.assinatura(POSTOS) is None, "SEI-030002/000316/2025: memória por posto, igual todo mês"
    assert M.assinatura("02.006.0050-0 1,00 2,00 3,00") is None


def test_negativos_lidos_nos_autos_reajuste_da_medicao_e_quadro_com_todas_as_medicoes():
    assert M._TIT_FORA.search("Documento Memória de Cálculo - 38 Reaj (141968041)")
    assert not M._TIT_FORA.search("Memória de Cálculo (96974545)")
    assert M.assinatura("RESUMO MEDIÇÕES CONTRATO MEDIÇÃO 1 MEDIÇÃO 2 MEDIÇÃO 3 " + _ITENS) is None and M.assinatura(GOUVEA)
