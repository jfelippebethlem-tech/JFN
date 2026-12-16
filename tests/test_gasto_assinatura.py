from datetime import datetime

from tools import gasto_assinatura as G

LOG = [
    "[2026-12-11 18:00:00] tarefa=pericia_integral ok modelo=claude-opus-5-5 10s tok in=2 cw=1000 cr=9000 out=500",
    "[2026-12-11 18:01:00] tarefa=pericia_integral erro prazo: passou do prazo de 600 s",
    "[2026-12-11 12:00:00] tarefa=pericia_integral ok modelo=claude-opus-5-5 10s tok in=2 cw=1 cr=1 out=1",  # fora
]


def test_soma_na_janela_com_fuso_do_no():
    s = G.somar(LOG, datetime(2026, 12, 11, 15, 0), datetime(2026, 12, 11, 16, 0), desconto_h=3)   # VM-2 em UTC
    assert s[("pericia_integral", "opus")][:5] == [1, 2, 1000, 9000, 500]
    assert s[("pericia_integral", "?")][5] == 1                                                    # falha contada


def test_peso_cache_lido_pelo_preco_publicado():
    """15/12/2026: preço publicado da família 5.5 — cache lido = 1/20 da entrada (Opus 0,20 × 4; Sonnet 0,10 × 2)."""
    assert G.peso("opus", [1, 0, 0, 1_000_000, 0, 0]) == 0.2 and G.peso("opus", [1, 1_000_000, 0, 0, 0, 0]) == 4
    assert G.peso("sonnet", [1, 0, 0, 1_000_000, 0, 0]) == 0.1


def test_sessao_conta_cada_resposta_uma_vez_e_converte_utc():
    """16/12/2026: a mesma resposta aparece em várias linhas do .jsonl; o medidor via só o motor."""
    linhas = ["2026-12-16T18:00:00.000Z msg_a claude-opus-5-5 1 100 1000 10",
              "2026-12-16T18:00:01.000Z msg_a claude-opus-5-5 1 100 1000 10",      # mesmo id: bloco seguinte
              "2026-12-16T12:00:00.000Z msg_b claude-opus-5-5 1 1 1 1",            # 09h BRT: fora
              "lixo"]
    s = G.somar_sessoes(linhas, datetime(2026, 12, 16, 14, 0), datetime(2026, 12, 16, 16, 0))
    assert s == {"opus": [1, 1, 100, 1000, 10, 0]}
