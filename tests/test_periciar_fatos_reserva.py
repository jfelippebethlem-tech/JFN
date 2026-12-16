"""Ideia 6 da cota (16/12/2026): a linha do tempo enchia o teto do bloco de fatos e, em 39% das fatias, nenhum fato
dos documentos da própria fatia entrava. Com a reserva, a linha do tempo para em `teto − reserva` (o mesmo corte em
toda fatia) e os fatos da fatia têm o resto. O total não passa do teto."""
from compliance_agent.aplicacao.estagios import periciar as P


def _fatos():
    datas = [{"tipo": "data", "valor": f"{d:02d}/01/2026", "doc_id": f"d{d}", "descricao": "ato " + "x" * 80,
              "citacao": f"em {d:02d}/01/2026"} for d in range(1, 29)]
    proprios = [{"tipo": "valor", "valor": f"R$ {k},00", "doc_id": "alvo", "descricao": "pago " + "y" * 150, "citacao": f"R$ {k},00"}
                for k in range(1, 6)]
    return datas + proprios


def test_sem_a_reserva_a_linha_do_tempo_expulsa_os_fatos_da_fatia(monkeypatch):
    monkeypatch.delenv(P.ENV_FATOS_RESERVA, raising=False)
    linha, resto, fora = P.partes_fatos(_fatos(), {"alvo"}, teto=2000)
    assert not any("[alvo]" in x for x in resto) and fora > 0


def test_com_a_reserva_os_fatos_da_fatia_entram_e_o_total_cabe_no_teto(monkeypatch):
    monkeypatch.setenv(P.ENV_FATOS_RESERVA, "1")
    monkeypatch.setattr(P, "RESERVA_FATOS_FATIA", 1100)
    linha, resto, _ = P.partes_fatos(_fatos(), {"alvo"}, teto=2000)
    assert sum("[alvo]" in x for x in resto) == 5
    assert sum(len(x) + 1 for x in linha + resto) <= 2000
    # a linha do tempo é a mesma em qualquer fatia (o prefixo cacheável não muda)
    assert P.partes_fatos(_fatos(), {"d3"}, teto=2000)[0] == linha == P.partes_fatos(_fatos(), set(), teto=2000)[0]
