"""Radar de modelos e programas (dono 1º/01/2027): só licença aberta, que cabe na placa, e nunca apaga a nota por falta de rede."""
from datetime import date

from tools import novidades as N

HOJE = date(2027, 1, 1)


def _m(i, **k):
    return {"id": i, "likes": 500, "createdAt": "2026-11-01T00:00:00Z", "tags": ["license:mit"], "safetensors": {"total": 10**9}} | k


def test_modelo_so_aberto_recente_e_que_cabe(monkeypatch):
    monkeypatch.setattr(N, "_json", lambda url: [
        _m("a/bom"), _m("a/fechado", tags=["license:other"]), _m("a/gigante", safetensors={"total": 35 * 10**9}),
        _m("a/velho", createdAt="2024-01-01T00:00:00Z"), _m("a/sem-procura", likes=3), _m("a/x-NSFW"), _m("a/trancado", gated="auto")])
    assert [x["id"] for x in N.modelos("q", HOJE)] == ["a/bom"]


def test_marca_so_o_que_e_novo_nesta_semana():
    item = {"url": "u", "desde": "2026-11-01", "procura": 1, "licenca": "mit", "tamanho": "t"}
    t = N.nota({"OCR · modelo": [item | {"id": "a/novo"}, item | {"id": "a/velho"}]}, {"a/novo": "2027-01-01", "a/velho": "2026-12-25"}, HOJE)
    assert "| 🆕 | [a/novo]" in t and "|  | [a/velho]" in t


def test_sem_rede_a_nota_anterior_fica_e_o_erro_aparece(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(N, "NOTA", tmp_path / "n.md")
    monkeypatch.setattr(N, "VISTOS", tmp_path / "v.json")
    monkeypatch.setattr(N.time, "sleep", lambda s: None)
    (tmp_path / "n.md").write_text("anterior")

    def cai(url):
        raise OSError("sem rede")
    monkeypatch.setattr(N, "_json", cai)
    assert N.main([]) == 1
    assert (tmp_path / "n.md").read_text() == "anterior"
    assert "sem rede" in capsys.readouterr().out
