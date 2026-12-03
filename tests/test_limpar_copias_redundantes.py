# -*- coding: utf-8 -*-
"""tools/limpar_copias_redundantes (plano de storage de 3/12/2026, passo 3): só sai a cópia quente cujo sha256 o E7
já guardou no frio; recente fica; arquivo trocado fica; ensaio não apaga; o que sai entra no jsonl e sai do índice."""
import hashlib
import json
import os
import time

from tools import limpar_copias_redundantes as L


def _pdf(p, conteudo: bytes, dias: float):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(conteudo)
    t = time.time() - dias * 86400
    os.utime(p, (t, t))
    os.utime(p.parent, (t, t))
    return hashlib.sha256(conteudo).hexdigest()


def _montar(tmp_path, monkeypatch):
    velho = tmp_path / "integra_a" / "001.pdf"
    novo = tmp_path / "integra_b" / "001.pdf"
    trocado = tmp_path / "integra_c" / "001.pdf"
    s1 = _pdf(velho, b"pdf velho", 10)
    s2 = _pdf(novo, b"pdf em uso", 0)
    _pdf(trocado, b"outro conteudo", 10)
    linhas = [(s1, str(velho), 9, "chave/a"), (s2, str(novo), 10, "chave/b"),
              ("f" * 64, str(trocado), 14, "chave/c"), ("e" * 64, str(tmp_path / "sumiu.pdf"), 1, "chave/d")]
    monkeypatch.setattr(L, "candidatos", lambda con, no: linhas)
    esquecidos = []
    monkeypatch.setattr(L.BO, "esquecer", lambda con, sha, no, cam: esquecidos.append(cam))
    return velho, novo, trocado, esquecidos


def test_ensaio_conta_e_nao_apaga(tmp_path, monkeypatch):
    velho, novo, trocado, esq = _montar(tmp_path, monkeypatch)
    rel = L.rodar(None, "vm1", aplicar=False, saida=tmp_path / "log")
    assert rel["candidatos"] == 4 and rel["recentes"] == 1 and rel["sumidos"] == 1
    assert velho.exists() and trocado.exists() and esq == [] and not (tmp_path / "log").exists()


def test_aplicar_apaga_so_a_copia_conferida_e_registra(tmp_path, monkeypatch):
    velho, novo, trocado, esq = _montar(tmp_path, monkeypatch)
    rel = L.rodar(None, "vm1", aplicar=True, saida=tmp_path / "log")
    assert not velho.exists()                                   # positivo: sha bate e está no frio
    assert novo.exists() and rel["recentes"] == 1               # negativo: pasta em uso fica
    assert trocado.exists() and rel["divergentes"] == 1         # controle: outro arquivo no lugar fica
    assert rel["apagados"] == 1 and rel["sumidos"] == 1
    assert sorted(esq) == sorted([str(velho), str(tmp_path / "sumiu.pdf")])
    linhas = [json.loads(x) for f in (tmp_path / "log").glob("*.jsonl") for x in f.read_text().splitlines()]
    assert [x["caminho"] for x in linhas] == [str(velho)] and linhas[0]["copia_no_frio"] == "chave/a"


def test_teto_para_o_ciclo(tmp_path, monkeypatch):
    _montar(tmp_path, monkeypatch)
    rel = L.rodar(None, "vm1", aplicar=False, teto_gb=1e-9)
    assert rel["teto"] and rel["apagados"] == 0


def test_apagar_o_primeiro_nao_faz_a_pasta_parecer_recente(tmp_path, monkeypatch):
    """3/12: na 1ª rodada real só 647 de 29 mil saíram — o unlink do 1º arquivo muda o mtime da PASTA e os
    seguintes viravam «recentes». A idade da pasta é lida uma vez, antes de apagar."""
    a = tmp_path / "integra_x" / "001.pdf"
    b = tmp_path / "integra_x" / "002.pdf"
    s1, s2 = _pdf(a, b"um", 10), _pdf(b, b"dois", 10)
    t = time.time() - 10 * 86400
    os.utime(a.parent, (t, t))
    monkeypatch.setattr(L, "candidatos", lambda con, no: [(s1, str(a), 2, "k1"), (s2, str(b), 4, "k2")])
    monkeypatch.setattr(L.BO, "esquecer", lambda *x: None)
    rel = L.rodar(None, "vm1", aplicar=True, saida=tmp_path / "log")
    assert rel["apagados"] == 2 and rel["recentes"] == 0 and not a.exists() and not b.exists()


def test_pasta_tocada_por_remocao_anterior_nao_vira_recente(tmp_path, monkeypatch):
    """A 2ª rodada real (3/12) achou 32.600 «recentes»: as pastas tinham mtime novo só por causa das remoções."""
    a = tmp_path / "integra_y" / "002.pdf"
    s1 = _pdf(a, b"resto", 10)
    os.utime(a.parent, None)                                   # a pasta foi «mexida» agora (remoção anterior)
    monkeypatch.setattr(L, "candidatos", lambda con, no: [(s1, str(a), 5, "k")])
    monkeypatch.setattr(L.BO, "esquecer", lambda *x: None)
    assert L.rodar(None, "vm1", aplicar=True, saida=tmp_path / "log")["apagados"] == 1
    novo = tmp_path / "integra_z" / "001.pdf"                  # controle: arquivo novo na pasta segura a pasta
    s2 = _pdf(novo, b"velho", 10)
    _pdf(tmp_path / "integra_z" / "009.pdf", b"chegou agora", 0)
    monkeypatch.setattr(L, "candidatos", lambda con, no: [(s2, str(novo), 5, "k")])
    assert L.rodar(None, "vm1", aplicar=True, saida=tmp_path / "log")["recentes"] == 1 and novo.exists()
