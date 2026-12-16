"""Captura sem espelho na VM-2 (15/12/2026): o E3 do it-campo guarda só lá; texto/OCR/arquivo trazem da origem."""
from pathlib import Path

from compliance_agent.aplicacao.estagios import binario_onde as BO, capturar as C, texto as T


def test_espelho_desligado_pelo_interruptor_nao_copia(monkeypatch, tmp_path):
    chamadas = []
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    monkeypatch.setenv("JFN_E3_ESPELHAR", "0")
    monkeypatch.setattr(C.subprocess, "run", lambda *a, **k: chamadas.append(a))
    assert C.espelhar(tmp_path, "itcampo") is None and chamadas == []


def _rsync_falso(sucesso_em: set[str], chamadas: list):
    def run(cmd, **k):
        origem = cmd[-2]
        chamadas.append(origem)
        if any(origem.startswith(h) for h in sucesso_em):
            Path(cmd[-1]).mkdir(parents=True, exist_ok=True)
            (Path(cmd[-1]) / "manifest.json").write_text("{}")
        return type("R", (), {"returncode": 0 if any(origem.startswith(h) for h in sucesso_em) else 23})()
    return run


def test_traz_da_origem_primeiro_e_cai_na_vm2_se_a_origem_falha(monkeypatch, tmp_path):
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    monkeypatch.setattr(BO, "no_atual", lambda: "vm3")
    ch: list = []
    monkeypatch.setattr(T.subprocess, "run", _rsync_falso({"it-campo:"}, ch))
    assert T.trazer_captura(tmp_path / "integra_x", "itcampo") is True
    assert ch == ["it-campo:/home/iterj/JFN-worker/data/sei_cache/integra_x/"]
    ch.clear()
    monkeypatch.setattr(T.subprocess, "run", _rsync_falso({"vm2-ts:"}, ch))
    assert T.trazer_captura(tmp_path / "integra_y", "itcampo") is True
    assert [c.split(":")[0] for c in ch] == ["it-campo", "vm2-ts"]


def test_sem_origem_conhecida_usa_so_a_vm2(monkeypatch, tmp_path):
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    monkeypatch.setattr(BO, "no_atual", lambda: "vm1")
    ch: list = []
    monkeypatch.setattr(T.subprocess, "run", _rsync_falso({"vm2-ts:"}, ch))
    assert T.trazer_captura(tmp_path / "integra_z", "vm2") is True
    assert [c.split(":")[0] for c in ch] == ["vm2-ts"]


def test_so_do_documento_traz_o_manifesto_e_so_os_arquivos_dele(monkeypatch, tmp_path):
    """16/12/2026: a pasta inteira (955 arquivos, 1,4 GB) estourava os 900 s do rsync e o texto de UM documento ficava
    em laço de TimeoutExpired. Com `so_do`, vem o manifesto e só o arquivo do documento."""
    import json
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    monkeypatch.setattr(BO, "no_atual", lambda: "itcampo")
    out = tmp_path / "integra_q"
    chamadas: list = []

    def run(cmd, **k):
        chamadas.append(cmd)
        if cmd[-2].endswith("manifest.json"):
            Path(cmd[-1]).mkdir(parents=True, exist_ok=True)
            (Path(cmd[-1]) / "manifest.json").write_text(json.dumps({"docs": [
                {"titulo": "Ofício 1 (90000001)", "i": 0, "arquivo": "000.pdf"},
                {"titulo": "Despacho (90000002)", "i": 1, "arquivo": "001.pdf"}]}))
        else:
            lista = next(a for a in cmd if a.startswith("--files-from="))
            chamadas.append(Path(lista.split("=", 1)[1]).read_text().split())
        return type("R", (), {"returncode": 0})()
    monkeypatch.setattr(T.subprocess, "run", run)
    doc = T.DI.ids_documentos([{"titulo": "Despacho (90000002)", "i": 1}])[0]
    assert T.trazer_captura(out, None, ("1/1/2026", doc)) is True
    assert chamadas[0][-2] == "vm2-ts:JFN-worker/data/sei_cache/integra_q/manifest.json"
    assert chamadas[1][-2] == "vm2-ts:JFN-worker/data/sei_cache/integra_q/" and chamadas[2] == ["001.pdf"]
