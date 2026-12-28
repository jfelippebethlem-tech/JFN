"""Envio ao Drive com pedaço de 512 MB: o padrão de 8 MB levava o Google ao 429 no backup de 2,9 GB (10/12/2026)."""
from compliance_agent import armazenamento as A


def test_drive_usa_pedaco_grande():
    nomes = [n for n, r in A.NUVENS["remotos"].items() if r.get("tipo") == "drive"]
    assert nomes, "nenhum remoto drive configurado"
    assert A._flags_envio(nomes[0]) == ["--drive-chunk-size", "256M"]


def test_outros_remotos_sem_flag():
    outros = [n for n, r in A.NUVENS["remotos"].items() if r.get("tipo") != "drive"]
    assert all(A._flags_envio(n) == [] for n in outros)
    assert A._flags_envio(None) == []


def test_o_pedaco_do_envio_vence_o_geral(monkeypatch, tmp_path):
    """25/12/2026: `--drive-chunk-size` ia duas vezes e a última (32M) valia."""
    import subprocess
    linhas = []
    monkeypatch.setattr(A.subprocess, "run", lambda cmd, **k: linhas.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    nome = next(n for n, r in A.NUVENS["remotos"].items() if r.get("tipo") == "drive")
    A.Rclone(binario="rclone")._run(["copyto", *A._flags_envio(nome), "a", f"{nome}:b"])
    cmd = linhas[0]
    valores = [cmd[i + 1] for i, x in enumerate(cmd) if x == "--drive-chunk-size"]
    assert cmd[:2] == ["rclone", "copyto"] and valores[-1] == "256M"


def test_dois_pedacos_cabem_na_memoria_do_job_de_disco():
    """28/12/2026: 2 × 512 MB contra o teto de 1 GB do recurso `disco` matou o backup do dia em 4 tentativas."""
    from compliance_agent.fluxo import supervisor as S
    nome = next(n for n, r in A.NUVENS["remotos"].items() if r.get("tipo") == "drive")
    pedaco = S._bytes(A._flags_envio(nome)[1])
    assert 2 * pedaco <= 0.6 * S._bytes(S.LIMITES["disco"][0])
