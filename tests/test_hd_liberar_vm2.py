# -*- coding: utf-8 -*-
"""2/12/2026: a migração de 23–25/11 conferiu por md5 o frio da VM-2 contra o HD do it-campo, mas o passo de APAGAR
nunca rodou (37,8 GB parados com a VM-2 a 92%). Só sai o que tem as quatro provas."""
import hashlib

from tools import hd_liberar_vm2 as H


def _rec(rel, dado, **kw):
    return {"caminho_hd": f"D:/JFN-Frio/sei/pdfs_escaneados/{rel}", "origem_rel": rel, "bytes": len(dado),
            "md5": hashlib.md5(dado).hexdigest(), "conferido": True, "pendente_ocr": False, "sai_da_vm2": True, **kw}


def test_so_apaga_com_as_quatro_provas(tmp_path):
    dado = b"%PDF-1.4 conteudo"
    f = tmp_path / "integra_x" / "001.pdf"
    f.parent.mkdir()
    f.write_bytes(dado)
    r = _rec("integra_x/001.pdf", dado)
    hd = {"/mnt/d/JFN-Frio/sei/pdfs_escaneados/integra_x/001.pdf": len(dado)}
    assert H.motivo_para_ficar(r, f, hd) is None                                   # positivo
    assert H.motivo_para_ficar({**r, "conferido": False}, f, hd)                    # md5 não conferido no HD
    assert H.motivo_para_ficar({**r, "pendente_ocr": True}, f, hd)                  # OCR pendente fica
    assert "inventário" in H.motivo_para_ficar(r, f, {})                            # HD não tem mais o arquivo
    f.write_bytes(dado + b"x")
    assert "md5" in H.motivo_para_ficar({**r, "bytes": len(dado) + 1}, f, {k: len(dado) + 1 for k in hd})  # mudou
    assert H.motivo_para_ficar(r, tmp_path / "nao_existe.pdf", hd) == "já não está na VM-2"


def test_caminho_do_hd_vira_o_do_wsl():
    assert H.caminho_wsl("D:/JFN-Frio/sei/a.pdf") == "/mnt/d/JFN-Frio/sei/a.pdf"


def test_le_o_indice_da_migracao_e_os_complementos(tmp_path, monkeypatch):
    """2/12/2026: 12.368 PDFs chegaram ao HD depois do índice de 24/11 — o complemento (md5 dos dois lados) entra
    pela mesma porta das quatro provas."""
    monkeypatch.setattr(H, "MIG", tmp_path)
    (tmp_path / "indice_sei_pdfs.jsonl").write_text("{}\n")
    (tmp_path / "indice_sei_pdfs_complemento_20261202.jsonl").write_text("{}\n")
    (tmp_path / "indice_sei_pdfs_outra.jsonl").write_text("{}\n")             # não é complemento: fora
    assert [p.name for p in H.indices("sei_pdfs")] == ["indice_sei_pdfs.jsonl", "indice_sei_pdfs_complemento_20261202.jsonl"]
