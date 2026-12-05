"""deploy/itcampo/hd1_esvaziar — só apaga do HD1 o que o manifesto prova estar no HD2 (5/12/2026)."""
import importlib.util
import json
import sys
from pathlib import Path

_D = Path(__file__).resolve().parents[1] / "deploy" / "itcampo"
sys.path.insert(0, str(_D))
_spec = importlib.util.spec_from_file_location("hd1_esvaziar", _D / "hd1_esvaziar.py")
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)


def _cenario(tmp):
    d, f = tmp / "D" / "JFN-Frio", tmp / "F" / "JFN-Frio"
    (d / "sei").mkdir(parents=True)
    (f / "sei").mkdir(parents=True)
    man = {}
    for n, corpo in (("a.pdf", b"aaaa"), ("b.pdf", b"bbbbbb")):
        (d / "sei" / n).write_bytes(corpo)
        (f / "sei" / n).write_bytes(corpo)
        man[(d / "sei" / n).as_posix()] = {"de": (d / "sei" / n).as_posix(), "bytes": len(corpo),
                                           "md5": E.md5_de(d / "sei" / n), "estado": "copiado"}
    return d, f, man


def test_tudo_provado_entra_no_plano(tmp_path):
    d, f, man = _cenario(tmp_path)
    p = E.planejar([(d, f)], man)
    assert len(p["apagar"]) == 2 and p["problemas"] == []
    assert E.amostra_confere(p["apagar"]) == []


def test_arquivo_sem_prova_ou_mudado_ou_sem_hd2_vira_problema(tmp_path):
    d, f, man = _cenario(tmp_path)
    (d / "sei" / "novo.pdf").write_bytes(b"x")                     # fora do manifesto
    (d / "sei" / "a.pdf").write_bytes(b"mudou depois")             # tamanho mudou
    (f / "sei" / "b.pdf").unlink()                                  # sumiu do HD2
    p = E.planejar([(d, f)], man)
    assert p["apagar"] == [] and len(p["problemas"]) == 3


def test_amostra_com_md5_errado_no_hd2_e_pega(tmp_path):
    d, f, man = _cenario(tmp_path)
    (f / "sei" / "a.pdf").write_bytes(b"AAAA")                      # mesmo tamanho, conteúdo outro
    p = E.planejar([(d, f)], man)
    assert len(p["apagar"]) == 2 and E.amostra_confere(p["apagar"]) == [(f / "sei" / "a.pdf").as_posix()]


def test_main_recusa_e_nao_apaga_com_problema(tmp_path, monkeypatch):
    d, f, man = _cenario(tmp_path)
    (d / "sei" / "novo.pdf").write_bytes(b"x")
    mf = tmp_path / "m.jsonl"
    mf.write_text("\n".join(json.dumps(r) for r in man.values()))
    monkeypatch.setattr(E, "PARES", [(d, f)])
    monkeypatch.setattr(E, "MANIF", mf)
    monkeypatch.setattr(E, "RELATORIO", tmp_path / "rel.json")
    monkeypatch.setattr(E, "LEIAME_HD1", tmp_path / "LEIAME.md")
    assert E.main(["--aplicar"]) == 2
    assert (d / "sei" / "a.pdf").exists() and not (tmp_path / "LEIAME.md").exists()
    (d / "sei" / "novo.pdf").unlink()
    assert E.main(["--aplicar"]) == 0
    assert not (d / "sei").exists() and (tmp_path / "LEIAME.md").exists() and (f / "sei" / "a.pdf").exists()


def test_manter_so_deixa_no_hd1_e_nao_vira_exclusao(tmp_path):
    """--manter: o arquivo com problema explicado fica no HD1 e deixa de bloquear o resto; nunca é apagado."""
    d, f, man = _cenario(tmp_path)
    (f / "sei" / "b.pdf").unlink()                                  # sumiu do HD2 (ex.: o E7 arquivou na porta)
    chave = (d / "sei" / "b.pdf").as_posix()
    p = E.planejar([(d, f)], man, {chave: "arquivado na porta do HD2 pelo E7"})
    assert p["problemas"] == [] and [a[0].name for a in p["apagar"]] == ["a.pdf"]
    assert p["mantidos"] == [{"arquivo": chave, "motivo": "arquivado na porta do HD2 pelo E7"}]
