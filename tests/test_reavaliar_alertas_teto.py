"""Passada sobre os alertas antigos do teto: ensaio não grava, retoma, repete sem efeito e nunca apaga."""
import json
import sqlite3
from pathlib import Path

import pytest

from tools import reavaliar_alertas_teto as R

CASOS = json.loads((Path(__file__).parent / "fixtures" / "teto_contracheques_202612.json").read_text(encoding="utf-8"))
LISTA = [CASOS["dentro"][0], CASOS["dentro"][1], CASOS["seguem_acima"][0], CASOS["seguem_acima"][3]]   # 2 cabem, 1 a conferir, 1 acima


@pytest.fixture()
def banco(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(R, "PAUSA_S", 0)
    b = tmp_path / "compliance.db"
    c = sqlite3.connect(b)
    c.execute("CREATE TABLE alertas (id INTEGER PRIMARY KEY, titulo, descricao, evidencias, status, severidade)")
    c.execute("CREATE TABLE registros_folha (nome, competencia, fonte, matricula, remuneracao_bruta, remuneracao_liquida)")
    for i, x in enumerate(LISTA):
        c.execute("INSERT INTO registros_folha VALUES (?,?,?,?,?,?)", (f"S{i}", "2026-12", "gesperj_estado", str(i + 1), x["bruto"], x["liquido"]))
        c.execute("INSERT INTO alertas VALUES (?,?,?,?,?,?)", (i, f"Remuneração acima do teto — S{i}", "recebeu em 2026-12; teto",
                  json.dumps({"nome": f"S{i}", "remuneracao": x["liquido"]}), "novo", "média"))
    c.execute("INSERT INTO alertas VALUES (99,'Remuneração acima do teto — S0','em 2026-12','{\"nome\": \"S0\"}','confirmado','alta')")
    c.commit()
    c.close()
    return b


def _le(b):
    c = sqlite3.connect(b)
    try:
        return {r[0]: r[1:] for r in c.execute("SELECT id, titulo, status, evidencias FROM alertas ORDER BY id")}
    finally:
        c.close()


def test_ensaio_aplica_retoma_e_repete_sem_efeito(banco, monkeypatch, capsys):
    pedidos = []
    monkeypatch.setattr(R, "contracheque", lambda a, m, mat, nome, http: pedidos.append(nome) or LISTA[int(mat) - 1]["folhas"])
    antes = _le(banco)
    assert R.main(["--banco", str(banco)]) == 0
    assert _le(banco) == antes and len(pedidos) == 4                       # ensaio não grava
    R.main(["--banco", str(banco), "--aplicar"])
    assert len(pedidos) == 4                                               # retomou das verbas já lidas
    d = _le(banco)
    assert len(d) == 5 and d[99] == antes[99]                              # nada apagado; o que alguém decidiu fica
    assert [d[i][1] for i in range(4)] == ["descartado", "descartado", "novo", "novo"]
    assert d[0][0] == "Remuneração dentro do teto em 2026-12 — S0"         # não cala um excesso de outro mês
    assert d[2][0].startswith("Remuneração a conferir") and d[3][0].startswith("Remuneração acima do teto")
    assert all(json.loads(d[i][2])["contracheque"] == LISTA[i]["folhas"] and json.loads(d[i][2])["reavaliado_teto"] for i in range(4))
    assert len(list((banco.parent / "teto_reavaliacao").glob("alertas_antes_*.json"))) == 1
    R.main(["--banco", str(banco), "--aplicar"])
    assert _le(banco) == d and len(pedidos) == 4 and "aplicado 0 alertas" in capsys.readouterr().out


def test_sem_resposta_nao_descarta_e_fonte_fora_para(banco, monkeypatch):
    monkeypatch.setattr(R, "contracheque", lambda *a: None)
    R.main(["--banco", str(banco), "--aplicar"])
    assert all(_le(banco)[i][1] == "novo" and "a conferir com o teto" in _le(banco)[i][0] for i in range(4))
    monkeypatch.setattr(R, "FALHAS_SEGUIDAS", 1)
    itens = [{"alerta": {"id": 1}, "matricula": "1", "comp": "2026-12", "ev": {"nome": "S1"}}]
    with pytest.raises(SystemExit, match="não respondeu"):
        R.consultar(itens, banco.parent / "outra.jsonl", lambda *a: None, 0)
