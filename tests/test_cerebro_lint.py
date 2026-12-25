# -*- coding: utf-8 -*-
from tools import cerebro_lint as L


def _v(tmp_path, **notas):
    for nome, texto in notas.items():
        p = tmp_path / (nome.replace("__", "/") + ".md")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texto, encoding="utf-8")
    return tmp_path


def test_separa_quebrado_de_memoria_e_de_codigo(tmp_path):
    v = _v(tmp_path, RETOMADA="[[casos/a|caso]] [[nao-existe]] [[lembranca]] `[[exemplo]]`", casos__a="x")
    r = L.conferir(v, mem={"lembranca"})
    assert r["quebrados"] == [("RETOMADA.md", "nao-existe")] and r["para_memoria"] == 1 and r["soltas"] == []


def test_solta_entra_no_mapa_e_o_mapa_nao_a_esconde(tmp_path):
    v = _v(tmp_path, RETOMADA="oi", notas__b="---\nresumo: fala de TAC\n---\n# B", diario__c="x")
    r = L.conferir(v, mem=set())
    assert r["soltas"] == ["notas/b.md"] and "[[notas/b]] · fala de TAC" in L.mapa(r)
    _v(tmp_path, **{"indices__MAPA-DAS-NOTAS": L.mapa(r)})
    assert L.conferir(v, mem=set())["soltas"] == ["notas/b.md"]          # estável: a próxima rodada não a perde


def test_segunda_retomada_fora_do_arquivo_aparece(tmp_path):
    v = _v(tmp_path, **{"RETOMADA": "x", "RETOMADA-velha": "y", "arquivo__RETOMADA-antiga": "z"})
    assert len(L.conferir(v, mem=set())["retomadas"]) == 2
