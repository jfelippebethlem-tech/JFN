"""Envio ao Drive com pedaço de 512 MB: o padrão de 8 MB levava o Google ao 429 no backup de 2,9 GB (10/12/2026)."""
from compliance_agent import armazenamento as A


def test_drive_usa_pedaco_grande():
    nomes = [n for n, r in A.NUVENS["remotos"].items() if r.get("tipo") == "drive"]
    assert nomes, "nenhum remoto drive configurado"
    assert A._flags_envio(nomes[0]) == ["--drive-chunk-size", "512M"]


def test_outros_remotos_sem_flag():
    outros = [n for n, r in A.NUVENS["remotos"].items() if r.get("tipo") != "drive"]
    assert all(A._flags_envio(n) == [] for n in outros)
    assert A._flags_envio(None) == []
