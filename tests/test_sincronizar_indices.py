# -*- coding: utf-8 -*-
"""O índice alheio vem do provedor principal, e cópia interrompida não fica ocupando disco (25/12/2026)."""
import os
import time

from compliance_agent import armazenamento as A

_SINCRONIZAR = A.sincronizar_indices          # o conftest troca o atributo por um dublê em cada teste


class _RC:
    def __init__(self, tem):
        self.tem, self.pedidos = tem, []

    def baixar(self, remoto, local, *_a, **_k):
        self.pedidos.append(remoto)
        return any(remoto.startswith(t) for t in self.tem), ""


def test_principal_primeiro_e_partial_velho_sai(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path)
    monkeypatch.setattr(A, "maquina", lambda: "vm2")
    velho, novo, bom = (tmp_path / n for n in ("itcampo.db.aa.partial", "itcampo.db.bb.partial", "itcampo.db"))
    for f in (velho, novo, bom):
        f.write_text("x")
    os.utime(velho, (time.time() - 86400,) * 2)
    os.utime(bom, (time.time() - 86400,) * 2)
    rc = _RC(("gdrive:", "hd2:"))
    out = _SINCRONIZAR(rc)
    assert set(out.values()) == {A.INDICE_REMOTO["gdrive"]} and all(p.startswith("gdrive:") for p in rc.pedidos)
    assert not velho.exists() and novo.exists() and bom.exists()


def test_sem_o_principal_usa_a_segunda_copia(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path)
    monkeypatch.setattr(A, "maquina", lambda: "vm2")
    segunda = next(n for n in A.PREFERENCIA_DOWNLOAD if n in A.INDICE_REMOTO and n != A.NUVENS["principal"])     # muda por máquina
    assert set(_SINCRONIZAR(_RC((f"{segunda}:",))).values()) == {A.INDICE_REMOTO[segunda]}
