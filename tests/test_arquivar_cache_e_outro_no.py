"""E7 (5/12/2026): 134 `arquivar` em laço — o it-campo achava no CACHE da porta a cópia que o OCR baixou (o original já
arquivado e apagado pela VM-2), arquivava de novo, e a conferência só olhava o índice local (a chave era da VM-2)."""
from pathlib import Path

from compliance_agent import armazenamento as AR
from compliance_agent.aplicacao.estagios import arquivar as E7


def test_copia_do_cache_da_porta_nao_e_original(tmp_path, monkeypatch):
    monkeypatch.setattr(AR, "cache_frio", lambda: tmp_path / "cache")
    cache = tmp_path / "cache" / "home" / "x" / "data" / "sei_cache" / "integra_1_2_2026" / "001.pdf"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"%PDF")
    monkeypatch.setattr(E7.T, "localizar_binario", lambda *a, **k: cache)
    monkeypatch.setattr(E7.BO, "copias", lambda con, sha: [("itcampo", str(cache))])      # o índice só conhece a do cache
    monkeypatch.setattr(E7.BO, "no_atual", lambda: "itcampo")
    assert E7.localizar(None, "p", "sei:1", "abc", {}) is None
    original = tmp_path / "data" / "001.pdf"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"%PDF")
    monkeypatch.setattr(E7.T, "localizar_binario", lambda *a, **k: original)
    assert E7.localizar(None, "p", "sei:1", "abc", {}) == original


def test_conferir_acha_a_chave_no_indice_de_outro_no(tmp_path, monkeypatch):
    local, outro = tmp_path / "local.db", tmp_path / "vm2.db"
    for db in (local, outro):
        AR.conectar(db).close()
    con = AR.conectar(outro)
    con.execute("INSERT INTO unidades(chave, md5, natureza) VALUES('vm2/x.pdf', 'm1', 'reobtivel')")
    con.execute("INSERT INTO copias(chave, destino, url, status) VALUES('vm2/x.pdf', 'hd2', 'hd2:frio/vm2/x.pdf', 'ok')")
    con.commit()
    con.close()
    monkeypatch.setattr(AR, "bancos", lambda: [local, outro])
    assert E7.PortaUnica().conferir("vm2/x.pdf", "m1")
    assert not E7.PortaUnica().conferir("vm2/x.pdf", "outro-md5")
    assert not E7.PortaUnica().conferir("vm2/y.pdf", "m1")
