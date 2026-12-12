# -*- coding: utf-8 -*-
"""O juiz só julga como MANCHETE o que o painel de fato pinta como manchete (gate O7.3).

12/12/2026 — o item "juiz reprovou 36 afirmações em painel" reincidiu 209 rodadas sobre ck-econ, cki-alertas,
cki-com e cki-compras. Os quatro estão BLOQUEADOS na capa desde o O7.3 (detector Tier 2 → `liberada: false` em
`/api/manchetes/estado`; o cockpit mostra "—" e o motivo, nunca o número), mas `_de_manchetes` seguia mandando o
número ao juiz como afirmação pública. Superfície bloqueada sai da fila e a poda (`_podar`) a marca como retirada;
quando o detector chegar ao Tier 1, ela volta a ser candidata e é julgada de novo.
"""
from __future__ import annotations

from datetime import datetime

import yaml

from compliance_agent.qualidade import juiz, sensores

AGORA = datetime(2026, 12, 12, 3, 0)


def _ctx(tmp_path, manchetes: list[dict]):
    cfg = tmp_path / "repo" / "config"
    cfg.mkdir(parents=True)
    (cfg / "qualidade_inventario.yaml").write_text(yaml.safe_dump({"manchetes": manchetes}, allow_unicode=True),
                                                  encoding="utf-8")
    return sensores.Ctx(dados=tmp_path / "dados", vault=tmp_path / "vault", hermes=tmp_path / "h", repo=tmp_path / "repo",
                        api=lambda r: {"total": 7.0}, agora=AGORA)


def _m(id_: str, detector):
    return {"id": id_, "superficie": f"card {id_}", "afirma": "x", "rota": f"/api/{id_}", "detector": detector,
            "campos": {"contagem": "total"}}


def test_superficie_bloqueada_pelo_gate_nao_vai_ao_juiz(tmp_path):
    ctx = _ctx(tmp_path, [_m("medicao", None), _m("bloqueada", "detector.fora_do_registro")])
    ids = [a.id for a in juiz.candidatas(ctx) if a.sistema == "painel"]
    assert ids == ["painel:medicao"]            # medição do sistema (liberada) segue; a bloqueada não é manchete


def test_juizo_antigo_da_bloqueada_e_podado(tmp_path):
    ctx = _ctx(tmp_path, [_m("medicao", None), _m("bloqueada", "detector.fora_do_registro")])
    hist = {"painel:bloqueada": {"id": "painel:bloqueada", "estado": "JULGADA", "veredito": "reprovada"}}
    juiz._podar(hist, juiz.candidatas(ctx))
    assert hist["painel:bloqueada"]["estado"] == "SUPERFICIE_RETIRADA"
