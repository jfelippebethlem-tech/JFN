"""Emergência para evento de data conhecida (31/12/2026). Trechos reduzidos das peças dos autos."""
from compliance_agent.padroes import emergencia_para_data_marcada as M

EMERG = "Contratação emergencial, art. 75, inciso VIII, da Lei 14.133/2021. "


def test_positivos_do_carnaval_e_do_reveillon():
    for ev in ("Carnaval", "Réveillon"):        # 150002/000410/2025 (94315984) e 420001/004392/2024 (90028839)
        f = M.frase(f"{EMERG}O curto prazo disponível até a realização do {ev} inviabiliza a tramitação de um processo licitatório regular.")
        assert f and f["evento"] == ev


def test_negativos():
    # 270121/000524/2021: a urgência é a embarcação quebrada; 350169/003706/2023: o despacho cita o Carnaval sem falar em falta de prazo para licitar
    assert M.frase(f"{EMERG}A proximidade do verão e o tempo da licitação exigem o reparo da embarcação.") is None
    assert M.frase(f"{EMERG}Foi feita outra contratação para o Carnaval. O pregão segue.") is None
    assert M.frase("Diante da proximidade do Carnaval, a licitação será por pregão eletrônico.") is None        # sem emergência
