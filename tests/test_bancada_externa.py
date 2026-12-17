# -*- coding: utf-8 -*-
"""Bancada congelada (16/12/2026): resultado de dois juízes no mesmo arquivo não se apaga; relatório contra a ref."""
from tools import bancada_externa as B


def _r(graus, achados=1):
    return {"resumo": {"graus": graus, "achados": achados}}


def test_dois_juizes_gravam_sem_apagar_um_ao_outro_e_relatorio_compara(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(B, "PASTA", tmp_path)
    B._gravar_resultado("claude:s", "k1", _r({"preco": 2, "contabil": None}))
    B._gravar_resultado("codex", "k1", _r({"preco": 0, "contabil": None}))       # perdeu o grave
    B._gravar_resultado("gemini", "k1", _r({"preco": 2, "contabil": 1}))
    B._gravar_resultado("gemini", "k2", {"resumo": None})                         # sem ref: não conta
    assert set(B._resultados()) == {"claude:s", "codex", "gemini"}
    B.relatorio("claude:s")
    out = capsys.readouterr().out
    assert "== codex: 1 fatia" in out and "graves PERDIDOS 1" in out
    assert "== gemini: 1 fatia" in out and "graus iguais 1/2" in out and "PERDIDOS 0" in out


def test_juiz_em_lote_envia_uma_vez_e_colhe_depois(tmp_path, monkeypatch):
    """17/12/2026: `claude:<modelo>@lote` — 1ª rodada envia um lote só; a seguinte colhe, grava e não reenvia."""
    import pickle
    from types import SimpleNamespace as NS
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm import claude_api as A
    monkeypatch.setattr(B, "PASTA", tmp_path)
    monkeypatch.setenv("JFN_PERICIA_SO_API", "AUT-TESTE")
    itens = [{"processo": "1/2026", "idx": i, "chave": f"k{i}", "sis": "S", "instr": f"I{i}", "ob_paga": None,
              "p": None, "f": NS(documentos=[])} for i in range(2)]
    (tmp_path / "amostra.pkl").write_bytes(pickle.dumps(itens))
    monkeypatch.setattr(P, "texto_para_api", lambda s, i, d: ("SIS", f"PR-{i}", {}))
    enviados = []
    monkeypatch.setattr(A, "enviar_lote", lambda tarefa, itens, **k: enviados.append((itens, k)) or "lote-1")
    monkeypatch.setattr(A, "colher_lote", lambda lid: None)
    monkeypatch.setattr(P, "interpretar", lambda texto, p, f, ob_paga=None: texto)
    import tools.ab_pericia_bracos as AB
    monkeypatch.setattr(AB, "resumo", lambda r: {"graus": {"preco": int(r[-1])}, "achados": 0})
    juiz = "claude:claude-opus-5-5@lote~low"
    assert B.rodar_lote(juiz, 10) == 0
    assert len(enviados) == 1 and len(enviados[0][0]) == 2
    assert enviados[0][1]["modelo"] == "claude-opus-5-5" and enviados[0][1]["effort"] == "low"
    assert enviados[0][1]["sistema"] == "SIS"
    assert B.rodar_lote(juiz, 10) == 0 and len(enviados) == 1          # em curso: não reenvia
    cids = [c for c, _ in enviados[0][0]]
    monkeypatch.setattr(A, "colher_lote", lambda lid: {cids[0]: "grau 2", cids[1]: None})
    assert B.rodar_lote(juiz, 10) == 0
    res = B._resultados()[juiz]
    assert set(res) == {"k0"} and res["k0"]["resumo"]["graus"] == {"preco": 2}
    assert len(enviados) == 2 and [c for c, _ in enviados[1][0]] == [cids[1]]   # a sem resposta volta a ir
