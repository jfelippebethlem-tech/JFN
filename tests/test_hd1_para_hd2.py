"""deploy/itcampo/hd1_para_hd2.py — cópia conferida HD1 → HD2 (5/12/2026)."""
import importlib.util
import json
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "hd1_para_hd2", Path(__file__).resolve().parents[1] / "deploy/itcampo/hd1_para_hd2.py")
M = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(M)


def _cenario(tmp_path):
    de, para = tmp_path / "hd1", tmp_path / "hd2"
    (de / "sei/a").mkdir(parents=True)
    (de / "sei/a/1.pdf").write_bytes(b"x" * 100)
    (de / "porta/k.gz").parent.mkdir(parents=True)
    (de / "porta/k.gz").write_bytes(b"igual")
    (de / "porta/c.gz").write_bytes(b"origem")
    (para / "porta").mkdir(parents=True)
    (para / "porta/k.gz").write_bytes(b"igual")            # já está no HD2, igual
    (para / "porta/c.gz").write_bytes(b"outro conteudo")   # conflito: tamanho diferente
    return de, para


def test_copia_confere_e_nao_sobrescreve_conflito(tmp_path):
    de, para = _cenario(tmp_path)
    manif, log = tmp_path / "m.jsonl", tmp_path / "l.log"
    cont = M.rodar([(de, para)], manif, log)
    assert (cont["copiado"], cont["ja_igual"], cont["conflito"]) == (1, 1, 1)
    assert (para / "sei/a/1.pdf").read_bytes() == b"x" * 100
    assert (para / "porta/c.gz").read_bytes() == b"outro conteudo"      # nunca sobrescreve
    assert (de / "porta/c.gz").exists() and (de / "sei/a/1.pdf").exists()  # nunca apaga do HD1
    regs = [json.loads(ln) for ln in manif.read_text().splitlines()]
    assert {r["estado"] for r in regs} == {"copiado", "ja_igual", "conflito"}
    assert all(r.get("md5") for r in regs if r["estado"] != "conflito")
    assert not list(para.rglob("*.parcial"))


def test_retoma_sem_refazer(tmp_path):
    de, para = _cenario(tmp_path)
    manif, log = tmp_path / "m.jsonl", tmp_path / "l.log"
    M.rodar([(de, para)], manif, log)
    cont = M.rodar([(de, para)], manif, log)
    assert cont["pulado"] == 2 and cont["copiado"] == 0      # o conflito é reavaliado; os ok, não


def test_releitura_divergente_nao_vira_arquivo(tmp_path, monkeypatch):
    de, para = tmp_path / "hd1", tmp_path / "hd2"
    de.mkdir()
    (de / "f.bin").write_bytes(b"abc")
    monkeypatch.setattr(M, "md5_de", lambda p: "0" * 32)
    cont = M.rodar([(de, para)], tmp_path / "m.jsonl", tmp_path / "l.log")
    assert cont["divergente"] == 1
    assert not (para / "f.bin").exists() and not (para / "f.bin.parcial").exists()
