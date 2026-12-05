"""5/12/2026 (dono: «imagens antigas de página… pode mandar pra lá [HD2]; pode ensinar a ler as fotos do hd2 agora»).
As `sei_arquivo/<proc>/fotos/` saem pelo zelador (pacote por pasta, porta única); quem lê foto (`foto_medicao`, dossiê)
recebe a pasta inteira da porta num download só — nunca um download por arquivo."""
import os

from compliance_agent import armazenamento as A
from compliance_agent import foto_medicao as FM
from tests.test_armazenamento_zelador import NuvemFalsa, amb  # noqa: F401 — fixture
from tools.zelador import zelador as Z


def _fotos(tmp):
    proc = tmp / "JFN" / "data" / "sei_arquivo" / "070002_021988_2025"
    (proc / "fotos").mkdir(parents=True)
    conteudo = {}
    for n in ("001_p01.jpg", "002_p03.jpg"):
        conteudo[n] = os.urandom(3000)
        (proc / "fotos" / n).write_bytes(conteudo[n])
    (proc / "texto.txt").write_text("fica")
    return proc, conteudo


def test_zelador_leva_a_pasta_e_a_porta_devolve_inteira_num_download(amb, monkeypatch):  # noqa: F811
    tmp, _ = amb
    proc, conteudo = _fotos(tmp)
    nuvem = NuvemFalsa(tmp / "nuvem")
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(proc.parent, "sei_foto", idade_dias=1, subpastas="*/fotos")],
                      aviso_disco_pct=101)
    con = A.conectar()
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)       # 1ª rodada: ensaio
    Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert not (proc / "fotos").exists() and (proc / "texto.txt").exists()
    baixou = []
    orig = nuvem.baixar
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: baixou.append(a[0]) or orig(*a, **k))
    obtidos = A.obter_pasta(proc / "fotos", rc=nuvem)
    assert sorted(p.name for p in obtidos) == ["001_p01.jpg", "002_p03.jpg"] and len(baixou) == 1
    assert {p.name: p.read_bytes() for p in obtidos} == conteudo
    assert sorted(p.name for p in A.obter_pasta(proc / "fotos", rc=nuvem)) == ["001_p01.jpg", "002_p03.jpg"]
    assert len(baixou) == 1                                        # já no cache: não baixa de novo
    monkeypatch.setattr(A, "Rclone", lambda: nuvem)
    assert sorted(p.name for p in FM._fotos_do_processo(proc)) == ["001_p01.jpg", "002_p03.jpg"]
    assert FM.foto_local(proc, "fotos/002_p03.jpg").read_bytes() == conteudo["002_p03.jpg"]


def test_pasta_sem_nada_na_porta_e_vazia_sem_erro(amb):  # noqa: F811
    tmp, _ = amb
    assert A.obter_pasta(tmp / "JFN" / "data" / "sei_arquivo" / "999999_999999_2025" / "fotos",
                         rc=NuvemFalsa(tmp / "nuvem")) == []


def test_foto_nova_no_disco_soma_com_a_arquivada(amb, monkeypatch):  # noqa: F811
    tmp, _ = amb
    proc, _c = _fotos(tmp)
    nuvem = NuvemFalsa(tmp / "nuvem")
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(proc.parent, "sei_foto", idade_dias=1, subpastas="*/fotos")],
                      aviso_disco_pct=101)
    con = A.conectar()
    for aplicar in (False, True):
        Z.rodar(perfil, aplicar=aplicar, rc=nuvem, con=con, avisar_fn=lambda t: True)
    (proc / "fotos").mkdir()
    (proc / "fotos" / "003_p05.jpg").write_bytes(b"nova")             # recaptura depois do arquivamento
    monkeypatch.setattr(A, "Rclone", lambda: nuvem)
    assert sorted(p.name for p in FM._fotos_do_processo(proc)) == ["001_p01.jpg", "002_p03.jpg", "003_p05.jpg"]


def test_pacote_com_varias_pastas_devolve_so_a_pedida(amb, monkeypatch):  # noqa: F811
    tmp, _ = amb
    proc, conteudo = _fotos(tmp)
    outro = proc.parent / "070002_999999_2025"
    (outro / "fotos").mkdir(parents=True)
    (outro / "fotos" / "009_p01.jpg").write_bytes(b"de outro processo")
    nuvem = NuvemFalsa(tmp / "nuvem")
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(proc.parent, "sei_foto", idade_dias=1, subpastas="*/fotos",
                                              lote_mb=300)], aviso_disco_pct=101)
    con = A.conectar()
    for aplicar in (False, True):
        Z.rodar(perfil, aplicar=aplicar, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert not (proc / "fotos").exists() and not (outro / "fotos").exists()
    assert con.execute("SELECT count(*) FROM unidades").fetchone()[0] == 1           # um pacote só
    obtidos = A.obter_pasta(proc / "fotos", rc=nuvem)
    assert {p.name: p.read_bytes() for p in obtidos} == conteudo
