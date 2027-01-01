# -*- coding: utf-8 -*-
"""pacotes_processos — nome de pacote sem número → processos que estão dentro, pelo índice ou pela lista do próprio tar."""
import sqlite3

from tools import pacotes_processos as P

LOTE = "vm3/JFN-worker/data/sei_cache__lote_aaaaaaaaaaaa__bbbbbbbbbbbb.tar"
ORFAO = "vm3/JFN-worker/data/sei_cache__lote_cccccccccccc__dddddddddddd.tar"
SHA = "0" * 63 + "a"


def _indice(tmp_path):
    db = tmp_path / "vm3.db"
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE membros(chave TEXT, processo TEXT); CREATE TABLE remotos(remoto TEXT, caminho TEXT);"
                      "CREATE TABLE externos(origem TEXT, caminho_original TEXT)")
    con.executemany("INSERT INTO membros VALUES(?,?)", [(LOTE, "080002/000001/2026"), (LOTE, "080002/000001/2026"), (LOTE, "080002/000002/2026"), (LOTE, None)])
    con.executemany("INSERT INTO remotos VALUES(?,?)", [
        ("hd2", "frio/" + LOTE), ("hd2", "frio/" + ORFAO + ".a7d56709.partial"), ("gdrive", "frio/vm1/JFN/data/backups/snapshot-20261001.tar.zst"),
        ("hd2", "frio/vm1/x/integra_080002_000009_2026.tar"), ("hd2", f"frio/vm3/binario_cache/{SHA}.pdf"), ("dropbox", "frio/outro.tar")])
    con.commit()
    return db


def test_mapa_pelo_indice_pela_lista_do_pacote_e_pelo_sha(tmp_path):
    listas = tmp_path / "listas"
    listas.mkdir()
    (listas / (ORFAO.split("/")[-1] + ".a7d56709.partial.lst")).write_text("integra_260006_049003_2026/002.pdf\nintegra_260006_049003_2026__de_vm3/003.pdf\n")
    linhas = {x["nome"]: x for x in P.mapear([_indice(tmp_path)], listas, lambda shas: {s: {"150001/005675/2026"} for s in shas if s == SHA})}
    assert (linhas[LOTE]["fonte"], linhas[LOTE]["processos"]) == ("indice", {"080002/000001/2026": 2, "080002/000002/2026": 1})
    assert linhas[ORFAO + ".a7d56709.partial"]["processos"] == {"260006/049003/2026": 2} and linhas[ORFAO + ".a7d56709.partial"]["fonte"] == "lista do pacote"
    assert linhas[f"vm3/binario_cache/{SHA}.pdf"]["processos"] == {"150001/005675/2026": 1}
    resto = linhas["vm1/JFN/data/backups/snapshot-20261001.tar.zst"]
    assert resto["processos"] == {} and resto["fonte"] == "não é pacote de processo"
    assert len(linhas) == 4                                     # o que já tem número no nome e o que está noutra nuvem ficam fora


def test_lote_sem_prova_sai_declarado(tmp_path):
    (x,) = [x for x in P.mapear([_indice(tmp_path)], tmp_path / "nada", lambda s: {}) if "cccc" in x["nome"]]
    assert x["processos"] == {} and x["fonte"] == "sem prova: listar o pacote"
