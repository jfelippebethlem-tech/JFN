# -*- coding: utf-8 -*-
"""Índice de onde está cada binário (captura_006; dono 29/11/2026: «tem que ter índice nisso tudo»). Medido: dos 441
PDFs que o it-campo não tinha, 438 estavam na VM-2 e 3 só na VM-1 — e nada dizia onde."""
import fcntl
import os
import time
import hashlib
import subprocess
from pathlib import Path

import pytest

from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.fluxo.fila import Adiado
from tests.fluxo_pg import precisa_pg
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura


def _pdf(p, corpo=b"%PDF-1.4 teste"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(corpo)
    return hashlib.sha256(corpo).hexdigest()


@precisa_pg
def test_registra_sem_duplicar_e_acha_a_copia_local(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "vm2")
    sha = _pdf(tmp_path / "integra_x" / "001.pdf")
    BO.registrar(con, sha, "vm2", tmp_path / "integra_x" / "001.pdf", "e3", 15)
    BO.registrar(con, sha, "vm2", tmp_path / "integra_x" / "001.pdf", "localizador", 15)
    assert BO.copias(con, sha) == [("vm2", str(tmp_path / "integra_x" / "001.pdf"))]
    assert BO.buscar(con, sha, tmp_path) == tmp_path / "integra_x" / "001.pdf"


@precisa_pg
def test_copia_que_sumiu_sai_do_indice_e_a_de_outro_no_vem_por_rsync(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    corpo = b"%PDF-1.4 documento da VM-2"
    sha = hashlib.sha256(corpo).hexdigest()
    BO.registrar(con, sha, "itcampo", tmp_path / "sumiu.pdf", "varredura")           # não existe mais aqui
    BO.registrar(con, sha, "vm2", "/home/ubuntu/JFN-worker/data/sei_cache/integra_y/615.pdf", "e3")
    pedidos = []

    def rodar(argv, **k):
        pedidos.append(argv)
        open(argv[-1], "wb").write(corpo)                                              # o rsync trouxe o arquivo
        return subprocess.CompletedProcess(argv, 0, "", "")
    achado = BO.buscar(con, sha, tmp_path, rodar=rodar)
    assert achado == tmp_path / "data" / "binario_cache" / f"{sha}.pdf"
    assert pedidos[0][-2] == "vm2-ts:/home/ubuntu/JFN-worker/data/sei_cache/integra_y/615.pdf"
    nos = {n for n, _ in BO.copias(con, sha)}
    assert "itcampo" in nos and str(tmp_path / "sumiu.pdf") not in {c for _, c in BO.copias(con, sha)}


@precisa_pg
def test_rsync_com_outro_conteudo_nao_vale(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    sha = hashlib.sha256(b"o certo").hexdigest()
    BO.registrar(con, sha, "vm1", "/x/y.pdf", "e3")

    def rodar(argv, **k):
        open(argv[-1], "wb").write(b"outro arquivo")
        return subprocess.CompletedProcess(argv, 0, "", "")
    assert BO.buscar(con, sha, tmp_path, rodar=rodar) is None
    assert not (tmp_path / "data" / "binario_cache" / f"{sha}.pdf").exists()


@precisa_pg
def test_no_itcampo_o_hd_montado_e_local(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    sha = _pdf(tmp_path / "hd" / "integra_z" / "003.pdf")
    BO.registrar(con, sha, BO.NO_HD, tmp_path / "hd" / "integra_z" / "003.pdf", "varredura")
    assert BO.buscar(con, sha, tmp_path, rodar=lambda *a, **k: 1 / 0) == tmp_path / "hd" / "integra_z" / "003.pdf"


@precisa_pg
def test_varredura_registra_pelo_sha_so_o_que_e_versao_e_nao_refaz(pg, tmp_path):  # noqa: F811
    import json
    from tools import indice_binarios as IB
    con, _ = pg
    sha = _pdf(tmp_path / "integra_a" / "000.pdf", b"%PDF versao capturada")
    _pdf(tmp_path / "integra_a" / "001.pdf", b"%PDF arquivo sem versao no PG")
    con.execute("INSERT INTO aquisicao(id, fonte, concluida_em, detalhe) VALUES ('aq-t', 'sei:e3', now(), %s)",
                (json.dumps({"processo": "1/1/2025"}),))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, ocr, vista_em, hash_de, aquisicao_id) "
                "VALUES ('1/1/2025','sei:1',%s,0,'sei:e3',NULL,'2026-11-29 10:00:00','binario','aq-t')", (sha,))
    r = IB.varrer(con, "vm2", [tmp_path], log=lambda *_: None)
    assert (r["arquivos"], r["registrados"], r["sem_versao"]) == (2, 1, 1)
    assert BO.copias(con, sha) == [("vm2", str((tmp_path / "integra_a" / "000.pdf").resolve()))]
    assert IB.varrer(con, "vm2", [tmp_path], log=lambda *_: None)["ja_indexados"] == 1
    import os
    import time
    novo = b"%PDF outro documento na mesma posicao"                       # 23/12/2026: a numeracao da captura andou
    sha2 = hashlib.sha256(novo).hexdigest()
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                "('9/9/2026', 'sei:77', %s, 0, 'sei:e3', 'x', 'binario')", (sha2,))
    (tmp_path / "integra_a" / "000.pdf").write_bytes(novo)
    os.utime(tmp_path / "integra_a" / "000.pdf", (time.time() + 60,) * 2)
    assert IB.varrer(con, "vm2", [tmp_path], log=lambda *_: None)["trocados"] == 1
    assert BO.copias(con, sha) == [] and len(BO.copias(con, sha2)) == 1


@precisa_pg
def test_nuvem_pela_porta_unica_quando_nenhum_no_tem(pg, tmp_path, monkeypatch):  # noqa: F811
    """Dono 29/11/2026: «devem estar nas nuvens» — a porta única de armazenamento (Drive/B2/R2/MEGA) é a última via."""
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    corpo = b"%PDF arquivado no frio"
    sha = hashlib.sha256(corpo).hexdigest()
    BO.registrar(con, sha, "vm1", "/home/ubuntu/JFN/data/sei_cache/integra_q/002.pdf", "varredura")
    restaurado = tmp_path / "cache-frio" / "002.pdf"

    def obter(caminho):
        assert str(caminho).endswith("integra_q/002.pdf")
        restaurado.parent.mkdir(parents=True, exist_ok=True)
        restaurado.write_bytes(corpo)
        return restaurado
    falha = lambda argv, **k: subprocess.CompletedProcess(argv, 23, "", "no such file")  # noqa: E731
    assert BO.buscar(con, sha, tmp_path, rodar=falha, obter=obter) == restaurado
    assert ("itcampo", str(restaurado)) in BO.copias(con, sha)
    # hash errado vindo da nuvem não vale
    assert BO.da_nuvem("/x.pdf", "0" * 64, obter=lambda c: restaurado) is None


def test_copia_no_itcampo_vem_pelo_rsync_do_wsl(tmp_path, monkeypatch):
    """16/12/2026: o índice tinha o binário (e3 no it-campo), mas `SSH_DO_NO` não conhecia o it-campo — 507 textos
    na VM-2/VM-3 com «não está no disco». O rsync de lá roda no WSL (`--rsync-path=wsl -e rsync`)."""
    conteudo = b"%PDF itcampo"
    import hashlib
    sha = hashlib.sha256(conteudo).hexdigest()
    monkeypatch.setenv("JFN_NO", "vm3")
    monkeypatch.setattr(BO, "copias", lambda con, s: [("itcampo", "/home/iterj/JFN-worker/data/sei_cache/i/005.pdf")])
    reg = []
    monkeypatch.setattr(BO, "registrar", lambda con, s, no, cam, fonte, b=None: reg.append((no, fonte)))
    chamadas = []

    def rodar(cmd, **k):
        chamadas.append(cmd)
        Path(cmd[-1]).write_bytes(conteudo)
        return type("R", (), {"returncode": 0})()
    achado = BO.buscar(None, sha, tmp_path, rodar=rodar)
    assert achado is not None and achado.read_bytes() == conteudo and reg == [("vm3", "localizador")]
    assert "--rsync-path=wsl -e rsync" in chamadas[0]
    assert chamadas[0][-2] == "it-campo:/home/iterj/JFN-worker/data/sei_cache/i/005.pdf"


def test_todo_no_do_motor_e_alcancavel_pelo_indice():
    """21/12/2026: a VM-3 virou nó de captura e ficou fora das duas listas; 101 textos diziam «não está no disco»."""
    import yaml

    from compliance_agent.aplicacao.estagios import texto as T
    cfg = yaml.safe_load((T.A.RAIZ / "config" / "fluxo.yaml").read_text(encoding="utf-8"))
    assert set(cfg["nos"]) <= set(BO.SSH_DO_NO)
    e3 = next(e for e in cfg["estagios"].values() if e.get("tipo") == "capturar")
    assert set(e3["nos"]) - {"vm2"} <= set(T.ORIGENS_DA_CAPTURA)          # a VM-2 é a cópia canônica (JFN_E3_ESPELHO)


def test_manifesto_vazio_nao_prende_o_documento(tmp_path):
    """23/12/2026: manifesto de 0 byte (disco cheio) prendia 15 PDFs que o índice sabia onde estavam."""
    from compliance_agent.aplicacao.estagios import texto as T
    (tmp_path / "manifest.json").write_bytes(b"")
    assert T._do_manifesto(tmp_path, "P", "sei:1") == []


def test_procura_feita_so_vale_com_o_mesmo_indice_e_a_incompleta_vale_pouco(tmp_path, monkeypatch):
    """28/12/2026: índice velho da VM-3 + marca de 12 h = 190 documentos guardados no HD2 em quarentena."""
    from compliance_agent import armazenamento as ARM
    n = {"v": 10}
    monkeypatch.setattr(ARM, "quantos_guardados", lambda proc: n["v"])
    monkeypatch.setenv("JFN_CACHE_FRIO", str(tmp_path))
    reg, vezes = [], []
    monkeypatch.setattr(BO, "registrar", lambda con, s, *a: reg.append(s))
    f = tmp_path / "a.pdf"
    sha = _pdf(f, b"%PDF a")
    P, marca = "070002/021988/2025", tmp_path / "conteudo" / ".070002_021988_2025.visto"

    def completa(proc):
        vezes.append(1)
        yield f

    def incompleta(proc):
        yield from completa(proc)
        raise ARM.Indisponivel("1 não veio")
    assert BO.do_processo(None, P, "0" * 64, completa) is None and marca.read_text() == "10 completa"
    assert BO.do_processo(None, P, sha, completa) is None and len(vezes) == 1         # já procurado
    n["v"] = 11                                                                      # o índice novo chegou
    assert BO.do_processo(None, P, sha, completa) == f and len(vezes) == 2
    n["v"] = 12
    assert BO.do_processo(None, P, sha, incompleta) == f and marca.read_text() == "12 parcial"
    assert BO.do_processo(None, P, sha, completa) is None and len(vezes) == 3
    os.utime(marca, (0, time.time() - BO.PARCIAL_VALE_S - 1))
    assert BO.do_processo(None, P, sha, completa) == f
    marca.write_text("")                                                             # a marca antiga, vazia, não vale
    assert BO.do_processo(None, P, sha, completa) == f


@precisa_pg
def test_do_processo_acha_pelo_conteudo_e_poe_no_indice(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    monkeypatch.setenv("JFN_CACHE_FRIO", str(tmp_path / "frio"))
    outro = _pdf(tmp_path / "a.pdf", b"%PDF outro")
    sha = _pdf(tmp_path / "b.pdf", b"%PDF certo")
    guardados = lambda proc: iter([tmp_path / "a.pdf", tmp_path / "b.pdf"])  # noqa: E731
    assert BO.do_processo(con, "070002/021988/2025", sha, guardados) == tmp_path / "b.pdf"
    assert BO.copias(con, sha) == [("itcampo", str(tmp_path / "b.pdf"))]
    assert BO.do_processo(con, "070002/021988/2025", "0" * 64, guardados) is None
    assert BO.copias(con, outro)                                  # o vizinho também entrou no índice
    # 24/12/2026: a procura completa já foi feita — o irmão perdido não reabre os pacotes (travava 558 mil textos)
    def reabriu(proc):
        raise AssertionError("reabriu os pacotes do processo")
    assert BO.do_processo(con, "070002/021988/2025", "1" * 64, reabriu) is None
    visto = tmp_path / "frio" / "conteudo" / ".070002_021988_2025.visto"
    os.utime(visto, (0, time.time() - BO.PROCURA_VALE_S - 1))      # passou o prazo: procura de novo
    assert BO.do_processo(con, "070002/021988/2025", sha, guardados) == tmp_path / "b.pdf"
    visto.unlink()

    def cai(proc):
        yield tmp_path / "a.pdf"
        raise OSError("nuvem caiu")
    assert BO.do_processo(con, "070002/021988/2025", "1" * 64, cai) is None and not visto.exists()   # incompleta não vale
    with open(tmp_path / "frio" / "conteudo" / ".070002_021988_2025.trava", "w") as f:     # outro job já procura
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(Adiado):
            BO.do_processo(con, "070002/021988/2025", sha, guardados)


@precisa_pg
def test_primeira_busca_indexa_o_processo_inteiro_e_a_seguinte_nao_toca_a_rede(pg, tmp_path, monkeypatch):  # noqa: F811
    """23/12/2026: 65% do tempo do E4 no it-campo era procurar pela rede um PDF que já estava na máquina."""
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    monkeypatch.setenv("JFN_CACHE_FRIO", str(tmp_path / "frio"))
    primeiro, segundo = _pdf(tmp_path / "a.pdf", b"%PDF um"), _pdf(tmp_path / "b.pdf", b"%PDF dois")
    guardados = lambda proc: iter([tmp_path / "a.pdf", tmp_path / "b.pdf"])  # noqa: E731
    assert BO.do_processo(con, "070002/021988/2025", primeiro, guardados) == tmp_path / "a.pdf"
    assert BO.copias(con, segundo)                                 # antes: parava no achado e o segundo ficava de fora

    def rede(*a, **k):
        raise AssertionError("foi à rede com o PDF nesta máquina")
    from compliance_agent.aplicacao.estagios import texto as T
    monkeypatch.setattr(T, "trazer_captura", rede)
    assert T.localizar_binario(con, "070002/021988/2025", "sei:2", segundo) == tmp_path / "b.pdf"
    (tmp_path / "b.pdf").write_bytes(b"%PDF outro conteudo")       # mudou no disco: não serve e sai do índice
    assert BO.neste_no(con, segundo, tmp_path) is None and BO.copias(con, segundo) == []


@precisa_pg
def test_so_esquece_a_copia_de_outro_no_quando_ele_diz_que_nao_existe(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "itcampo")
    sha, resposta = "a" * 64, {"rc": 255, "err": "ssh: Connection timed out"}
    BO.registrar(con, sha, "vm3", "/home/ubuntu/x/329.pdf", "e3")
    rodar = lambda argv, **k: subprocess.CompletedProcess(argv, resposta["rc"], "", resposta["err"])  # noqa: E731

    def nada(_):
        raise FileNotFoundError
    assert BO.buscar(con, sha, tmp_path, rodar, nada) is None and BO.copias(con, sha)       # rede fora: a linha fica
    resposta.update(rc=23, err='rsync: [sender] link_stat "/home/ubuntu/x/329.pdf" failed: No such file or directory (2)')
    assert BO.buscar(con, sha, tmp_path, rodar, nada) is None and BO.copias(con, sha) == []


@precisa_pg
def test_arquivo_que_foi_para_a_guarda_nao_perde_o_endereco(pg, tmp_path, monkeypatch):  # noqa: F811
    """01/01/2027: a procura apagava a linha do arquivo levado à guarda, e o original ficava sem endereço."""
    from compliance_agent import armazenamento as ARM
    con, _ = pg
    monkeypatch.setenv("JFN_NO", "vm2")
    db = tmp_path / "indice.db"
    c = ARM.conectar(db)
    corpo = b"%PDF guardado"
    sha, aqui, de_la = hashlib.sha256(corpo).hexdigest(), tmp_path / "001.pdf", "/home/ubuntu/x/002.pdf"
    for chave, cam in (("vm2/a.pdf", str(aqui)), ("vm3/b.pdf", de_la)):
        c.execute("INSERT INTO membros(maquina, caminho, chave) VALUES ('m', ?, ?)", (cam, chave))
        c.execute("INSERT INTO copias(chave, destino, status) VALUES (?, 'hd2', 'ok')", (chave,))
    c.commit()
    monkeypatch.setattr(ARM, "bancos", lambda: [db])
    rodar = lambda argv, **k: subprocess.CompletedProcess(argv, 23, "", "No such file or directory (2)")  # noqa: E731

    def fora(_):
        raise ARM.Indisponivel("HD2 desligado")
    BO.registrar(con, sha, "vm2", aqui, "e3")
    BO.registrar(con, sha, "vm3", de_la, "e3")
    assert BO.buscar(con, sha, tmp_path, rodar, fora) is None and len(BO.copias(con, sha)) == 2      # guarda fora do ar: ficam
    volta = tmp_path / "volta.pdf"
    volta.write_bytes(corpo)
    assert BO.buscar(con, sha, tmp_path, rodar, lambda p: volta) == volta                            # e é por elas que volta
    BO.esquecer(con, sha, "vm2", volta)
    _pdf(aqui, b"%PDF outro documento no mesmo lugar")
    BO.neste_no(con, sha, tmp_path)
    assert ("vm2", str(aqui)) not in BO.copias(con, sha)                                             # trocado: sai
    c.execute("UPDATE copias SET status = 'sumida'")
    c.commit()
    c.close()
    volta.unlink()
    assert BO.buscar(con, sha, tmp_path, rodar, fora) is None and BO.copias(con, sha) == []          # perda tem de aparecer


def test_original_guardado_que_nao_veio_agora_e_espera_e_o_sumido_nao(tmp_path, monkeypatch):
    """29/12/2026: arquivo a caminho do HD2 virava «não está no disco» e ia à quarentena com a cópia certa no índice."""
    from compliance_agent import armazenamento as ARM
    db = tmp_path / "indice.db"
    c = ARM.conectar(db)
    for chave, status in (("n/guardado.pdf", "ok"), ("n/perdido.pdf", "sumida")):
        c.execute("INSERT INTO copias(chave, destino, status) VALUES (?, 'gdrive', ?)", (chave, status))
    c.commit()
    c.close()
    monkeypatch.setattr(ARM, "bancos", lambda: [db])

    class Con:
        def __init__(self, *linhas):
            self.linhas = linhas

        def execute(self, *a):
            return self

        def fetchall(self):
            return list(self.linhas)
    assert BO.guardado_fora_de_alcance(Con(("n/guardado.pdf", False)), "a" * 64) == "gdrive:n/guardado.pdf"
    assert BO.guardado_fora_de_alcance(Con(("n/perdido.pdf", False)), "a" * 64) is None       # perda tem de aparecer
    assert BO.guardado_fora_de_alcance(Con(), "a" * 64) is None
    assert "ainda sem" in BO.guardado_fora_de_alcance(Con(("n/novo.pdf", True)), "a" * 64)    # arquivado hoje
