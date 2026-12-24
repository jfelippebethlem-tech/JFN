# -*- coding: utf-8 -*-
"""Toda memória do Claude chega ao cérebro; segredo, CPF e WhatsApp não levam o corpo."""
from compliance_agent import cerebro_compartilhado as C
from tools import memorias_no_cerebro as M


def _mem(p, nome, corpo, desc="descrição comprida o bastante para virar um fato"):
    (p / f"{nome}.md").write_text(f"---\nname: {nome}\ndescription: {desc}\n---\n\n{corpo}\n", encoding="utf-8")


def test_leva_o_corpo_mas_nao_o_que_e_sigiloso(tmp_path):
    _mem(tmp_path, "comum", "O portão roda na VM-3.")
    _mem(tmp_path, "com-segredo", "senha: abc123")
    _mem(tmp_path, "regra-whatsapp", "Não ler o WhatsApp sem pedido.")
    assert M.fato(tmp_path / "comum.md")[1].endswith("— O portão roda na VM-3.")
    assert "abc123" not in M.fato(tmp_path / "com-segredo.md")[1]
    assert "Não ler" not in M.fato(tmp_path / "regra-whatsapp.md")[1]


def test_passada_completa_e_so_reenvia_o_que_mudou(tmp_path):
    con = C.conectar(tmp_path / "r.db")
    _mem(tmp_path, "a", "texto um")
    _mem(tmp_path, "indice-regras", "não é memória")
    (tmp_path / "MEMORY.md").write_text("índice", encoding="utf-8")
    assert dict(M.registrar("vm1", con, tmp_path)) == {"novo": 1}
    assert dict(M.registrar("vm1", con, tmp_path)) == {"igual": 1}
    _mem(tmp_path, "a", "texto dois")
    assert dict(M.registrar("vm1", con, tmp_path)) == {"corrigido": 1}
    assert dict(M.registrar("vm2", con, tmp_path)) == {"novo": 1}          # outra máquina, outra chave
    assert {r[0] for r in con.execute("SELECT chave FROM cerebro")} == {"memoria:a", "memoria:vm2:a"}


def test_nome_de_arquivo_nao_e_segredo_mas_chave_e():
    assert C.recusar("ver [[update-geral-2026-11-15-e-reabrir-claudes]] e agentes-paralelos-portao-na-vm1-2026") is None
    for chave in ("f15576e8-98b7-4186-b944-eafa664402d9", "sk-ant-" + "a1B2c3D4" * 4, "ghp_" + "9f8e7d6c5b4a" * 3):
        assert C.recusar(f"use {chave} aqui"), chave
