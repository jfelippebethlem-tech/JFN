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


def _viagem(monkeypatch, tmp_path, pesados=()):
    """rsync de mentira que respeita `--max-size` e a lista; devolve (pasta, viagens)."""
    import json
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    monkeypatch.setattr(BO, "no_atual", lambda: "itcampo")
    docs = [{"titulo": f"Despacho (9000000{i})", "i": i, "arquivo": f"00{i}.pdf"} for i in range(5)]
    viagens: list = []

    def run(cmd, **k):
        d = Path(cmd[-1])
        d.mkdir(parents=True, exist_ok=True)
        if cmd[-2].endswith("manifest.json"):
            (d / "manifest.json").write_text(json.dumps({"docs": docs}))
        else:
            nomes = Path(next(a for a in cmd if a.startswith("--files-from=")).split("=", 1)[1]).read_text().split()
            viagens.append(nomes)
            for n in nomes:
                if not (n in pesados and any(a.startswith("--max-size") for a in cmd)):
                    (d / n).write_bytes(b"%PDF " + n.encode())
        return type("R", (), {"returncode": 0, "stderr": ""})()
    monkeypatch.setattr(T.subprocess, "run", run)
    return tmp_path / "integra_v", viagens, [T.DI.ids_documentos([{"titulo": d["titulo"], "i": d["i"]}])[0] for d in docs]


def test_os_proximos_da_arvore_vem_na_mesma_viagem(monkeypatch, tmp_path):
    out, viagens, ids = _viagem(monkeypatch, tmp_path)
    assert T.trazer_captura(out, None, ("1/1/2026", ids[1]), True) is True
    assert viagens == [["001.pdf", "002.pdf", "003.pdf", "004.pdf"]]            # o anterior (000) já passou
    viagens.clear()
    assert T.trazer_captura(out, None, ("1/1/2026", ids[0]), True) is True
    assert viagens == [["000.pdf"]]                                             # o que já está aqui não volta


def test_pedido_pesado_vem_sozinho_sem_o_limite_dos_vizinhos(monkeypatch, tmp_path):
    out, viagens, ids = _viagem(monkeypatch, tmp_path, pesados=("001.pdf",))
    assert T.trazer_captura(out, None, ("1/1/2026", ids[1]), True) is True
    assert viagens[-1] == ["001.pdf"] and (out / "001.pdf").is_file()


def test_na_propria_vm2_nao_pede_a_ela_mesma_pela_rede(monkeypatch, tmp_path):
    """29/12/2026: o nome não resolvia lá dentro, a triagem lia «rede» e a peça sumida nunca era recapturada."""
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    monkeypatch.setattr(BO, "no_atual", lambda: "vm2")
    ch: list = []
    monkeypatch.setattr(T.subprocess, "run", _rsync_falso({"vm2-ts:"}, ch))
    assert T.trazer_captura(tmp_path / "integra_z", "vm2") is False and not ch
