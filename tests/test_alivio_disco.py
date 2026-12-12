# -*- coding: utf-8 -*-
"""Alívio de disco: só sai o PDF com cópia conferida (md5 + tamanho); controle negativo em cada regra."""
import json
import os
import time

from tools import alivio_disco as AD


class _Con:
    def __init__(self, linhas):
        self.linhas = linhas

    def execute(self, *_):
        return list(self.linhas)


def _pdf(pasta, nome, conteudo, idade_h=48):
    pasta.mkdir(parents=True, exist_ok=True)
    p = pasta / nome
    p.write_bytes(conteudo)
    t = time.time() - idade_h * 3600
    os.utime(p, (t, t))
    return p


def test_so_apaga_o_que_tem_copia_conferida(tmp_path):
    cache = tmp_path / "sei_cache"
    com = _pdf(cache / "integra_1", "000.pdf", b"copia conferida")
    sem = _pdf(cache / "integra_1", "001.pdf", b"sem copia alguma")
    parcial = _pdf(cache / "integra_2", "000.pdf", b"copia nao conferida")
    novo = _pdf(cache / "integra_2", "001.pdf", b"copia conferida", idade_h=1)        # captura em curso: não é candidato
    con = _Con([(AD.md5_arquivo(com), com.stat().st_size, "itcampo/x/000.pdf", {"hd2": "ok"}),
                (AD.md5_arquivo(parcial), parcial.stat().st_size, "itcampo/y/000.pdf", {"hd2": "ok", "gdrive": "falhou"})])
    diario = tmp_path / "diario.jsonl"
    ens = AD.rodar(con, cache, aplicar=False, ate_pct=None, diario=diario)
    assert ens["com_copia"] == 1 and ens["apagados"] == 0 and com.exists()             # ensaio não apaga
    r = AD.rodar(con, cache, aplicar=True, ate_pct=None, diario=diario)
    assert r["apagados"] == 1 and not com.exists()
    assert sem.exists() and parcial.exists() and novo.exists()
    linha = json.loads(diario.read_text().strip())
    assert linha["copia"] == "itcampo/x/000.pdf" and linha["arquivo"].endswith("integra_1/000.pdf")


def test_para_quando_o_disco_chega_ao_alvo(tmp_path):
    cache = tmp_path / "sei_cache"
    a = _pdf(cache / "integra_1", "000.pdf", b"um")
    con = _Con([(AD.md5_arquivo(a), a.stat().st_size, "k", {"hd2": "ok"})])
    r = AD.rodar(con, cache, aplicar=True, ate_pct=70, diario=tmp_path / "d.jsonl", pct=lambda _: 60.0)
    assert r["apagados"] == 0 and a.exists()                                           # já abaixo do alvo: não toca
