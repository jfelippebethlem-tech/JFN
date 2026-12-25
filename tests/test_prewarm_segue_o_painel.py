# -*- coding: utf-8 -*-
"""O pré-aquecimento pede os MESMOS endereços que as listas do painel (25/12/2026: `?limite=150` não aquecia a rota pura)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROTEIRO = Path(__file__).resolve().parent.parent / "tools" / "prewarm_painel.sh"


def test_rotas_do_inventario_entram_sem_repetir_e_as_vivas_ficam_fora(tmp_path):
    inv = tmp_path / "colunas.json"
    inv.write_text(json.dumps({"abas": {
        "a": {"rotas": [{"rota": "/api/intel/leve", "seg": 0.1}, {"rota": "/api/ao-vivo/estado", "seg": 9}]},
        "b": {"rotas": [{"rota": "/api/intel/pesada", "seg": 40}, {"rota": "/api/intel/leve", "seg": 0.2}]}, "c": {}}}))
    # trava própria: na VM-1 a rotina real pode estar rodando
    txt = ROTEIRO.read_text().replace("/tmp/prewarm_painel.lock", str(tmp_path / "t.lock"))
    r = subprocess.run(["bash", "-c", txt, "prewarm", "--listar"], capture_output=True, text=True,
                       env={**os.environ, "JFN_PAINEL_INVENTARIO": str(inv)})
    linhas = r.stdout.split()
    assert linhas[-2:] == ["intel/pesada", "intel/leve"], r.stderr
    assert "ao-vivo/estado" not in linhas
