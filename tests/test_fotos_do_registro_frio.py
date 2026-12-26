"""26/12/2026: `foto_local` devolvia None para a página que `sei_fotos_frio`/`sei_compactar` levaram embora. O `destino`
do registro aponta para onde a cópia ESTAVA (C: do it-campo, VM-2, HD1); hoje está no HD2, solta ou dentro de pacote."""
import hashlib
import json
import os
import tarfile

import pytest

from compliance_agent import armazenamento as A
from compliance_agent import foto_medicao as FM
from tests.test_armazenamento_zelador import amb  # noqa: F401 — fixture

PROC = "070002_021988_2025"


def _item(rel, corpo, destino):
    return {"arquivo": rel, "bytes": len(corpo), "sha256": hashlib.sha256(corpo).hexdigest(), "destino": destino}


@pytest.fixture
def frio(amb, monkeypatch):  # noqa: F811
    tmp, _ = amb
    pasta = tmp / "JFN" / "data" / "sei_arquivo" / PROC
    pasta.mkdir(parents=True)
    hd = tmp / "hd2"
    corpos = {f"fotos/00{n}_p01.jpg": os.urandom(2000) for n in (1, 2, 3, 4)}
    a, b, c, d = corpos
    # a: no pacote (era C: do it-campo) · b: solta (era VM-2) · c: original de compactada (era HD1) · d: sem rastro
    (hd / "itcampo_c_tar").mkdir(parents=True)
    solto = tmp / "a.jpg"
    solto.write_bytes(corpos[a])
    with tarfile.open(hd / "itcampo_c_tar" / "x.tar", "w") as t:
        t.add(solto, arcname=f"{PROC}/{a}")
    for rel_hd, k in ((f"sei/fotos/{PROC}/{b}", b), (f"sei/fotos_orig_vm1/{PROC}/003_p01.jpg", c)):
        (hd / rel_hd).parent.mkdir(parents=True)
        (hd / rel_hd).write_bytes(corpos[k])
    (pasta / "fotos_frio.json").write_text(json.dumps({"itens": [
        _item(a, corpos[a], f"it-campo:/mnt/c/JFN-Arquivo/sei_fotos/{PROC}/{a}"),
        _item(b, corpos[b], f"vm2-ts:/home/ubuntu/arquivo_frio/sei_fotos/{PROC}/{b}"),
        _item(d, corpos[d], f"it-campo:/mnt/c/JFN-Arquivo/sei_fotos/{PROC}/{d}")]}))
    (pasta / "compactado.json").write_text(json.dumps({"itens": [
        _item(c, corpos[c], f"it-campo:/mnt/d/JFN-Frio/sei/fotos_orig_vm1/{PROC}/003_p01.jpg")]}))
    con = A.conectar()
    with con:
        con.executemany("INSERT INTO externos VALUES('disco:hd2',?,?,'md5','',0,'','')", [
            (f"it-campo:C:/JFN-Arquivo/sei_fotos/{PROC}/{a}", f"hd2:itcampo_c_tar/x.tar#{PROC}/{a}"),
            (f"vm2:~/arquivo_frio/sei_fotos/{PROC}/{b}", f"hd2:sei/fotos/{PROC}/{b}")])
    con.close()
    monkeypatch.setattr(A, "HD_EXTERNO", hd)
    monkeypatch.setattr(A, "maquina", lambda: "itcampo")            # lê o HD no lugar, sem ssh
    monkeypatch.setattr(FM, "_tentadas", {}, raising=False)
    idas = []
    orig = getattr(FM, "_tar_do_hd", None)
    monkeypatch.setattr(FM, "_tar_do_hd", lambda p: idas.append(len(p)) or orig(p), raising=False)
    return pasta, corpos, hd, idas


def test_acha_no_pacote_solta_e_original_numa_ida_so(frio):
    pasta, corpos, _hd, idas = frio
    a, b, c, d = corpos
    for k in (a, b, c):
        assert (achada := FM.foto_local(pasta, k)) is not None and achada.read_bytes() == corpos[k]
    assert idas == [3]                                             # uma ida ao HD para o processo inteiro
    assert FM.foto_local(pasta, d) is None                          # sem rastro no índice: não inventa
    assert FM.foto_local(pasta, "fotos/999_p01.jpg") is None        # nunca existiu
    assert idas == [3]


def test_copia_trocada_nao_passa(frio):
    pasta, corpos, hd, idas = frio
    _a, b, *_ = corpos
    (hd / "sei" / "fotos" / PROC / b).write_bytes(b"outra coisa")
    assert FM.foto_local(pasta, b) is None and idas == [3]


def test_hd_fora_do_ar_e_none_com_aviso_e_nao_insiste(frio, monkeypatch, caplog):
    pasta, corpos, *_ = frio
    a, b, *_ = corpos
    monkeypatch.setattr(A, "HD_EXTERNO", pasta / "nao-montado")
    vezes = []
    orig = FM._tar_do_hd
    monkeypatch.setattr(FM, "_tar_do_hd", lambda p: vezes.append(1) or orig(p))
    assert FM.foto_local(pasta, a) is None and FM.foto_local(pasta, b) is None
    assert len(vezes) == 1 and "INDISPONÍVEL" in caplog.text


def test_lote_tem_teto_e_a_pagina_pedida_vem_primeiro(frio, monkeypatch):
    pasta, corpos, _hd, idas = frio
    a, b, c, _d = corpos
    monkeypatch.setattr(FM, "_LOTE_BYTES", 2500)                     # cabe uma página de 2.000 bytes por ida
    assert FM.foto_local(pasta, c).read_bytes() == corpos[c] and idas == [1]
    assert FM.foto_local(pasta, b).read_bytes() == corpos[b] and idas == [1, 1]


def test_quem_so_conta_nao_vai_ao_hd(frio):
    pasta, corpos, _hd, idas = frio
    assert FM.foto_local(pasta, next(iter(corpos)), buscar_fria=False) is None and idas == []
