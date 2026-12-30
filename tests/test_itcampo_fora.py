# -*- coding: utf-8 -*-
"""F3 (25/12/2026): com o it-campo desligado, as VMs assumem a leitura e a conferência do OCR — e o que só ele tem ESPERA,
em segundos, sem gastar tentativa. A queda é simulada: nenhum teste toca a máquina real."""
import json
import socket
import subprocess
import time

import pytest

from compliance_agent import armazenamento as AR
from compliance_agent import no_fora as NF
from compliance_agent.aplicacao.estagios import binario_onde as BO
from compliance_agent.aplicacao.estagios import confirmar_ocr as C
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo import fila
from compliance_agent.fluxo import grafo as G
from compliance_agent.fluxo.fila import Adiado
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tests.test_estagio_confirmar_ocr import FontesFalsas, _e6, _preparar
from tests.test_estagio_texto import PROC, pg  # noqa: F401 — esquema temporário do texto/OCR

ADIAR_DE_VERDADE = BO.adiar_sem_alcance
FORA_DE_VERDADE = NF.fora                                      # o conftest troca `fora`; aqui se mede a função real


def _por_contrato(con, estagio, chave, payload=None):  # noqa: F811
    c = G.carregar().contrato_do_estagio(estagio)
    fila.enfileirar(con, G.carregar().estagios[estagio].tipo, chave, {**(payload or {}), "nos": c["nos"]},
                    recursos=c["recursos"], volta=c["volta"], no_preferido=c["nos"][0])


def _livres(no):
    from compliance_agent.fluxo.governador import SLOTS_INICIAIS
    return SLOTS_INICIAIS[no] | ({"fonte_coleta": 1} if no == "vm2" else {})


@precisa_pg
def test_sem_o_itcampo_a_vm3_le_e_a_vm2_confere(con):  # noqa: F811
    """Contrato e vagas reais. Antes, E5 e E6 disputavam a única vaga pesada da VM-2: o E6 vem antes e o OCR não andava."""
    for i in range(2):
        _por_contrato(con, "E5", f"ocr:{i}")
        _por_contrato(con, "E6", f"confirmar_ocr:{i}")
    for no in ("vm1", "vm2", "vm3", "itcampo"):
        con.execute("INSERT INTO nos(no, heartbeat_em) VALUES (%s, now())", (no,))
    assert fila.reservar(con, "vm3", _livres("vm3")) is None                     # it-campo no ar: o OCR é da placa
    con.execute("UPDATE nos SET heartbeat_em = now() - interval '6 minutes' WHERE no = 'itcampo'")
    j3, j2 = fila.reservar(con, "vm3", _livres("vm3")), fila.reservar(con, "vm2", _livres("vm2"))
    assert (j3.tipo, j3.recursos) == ("ocr", ["cpu_pesado"])
    assert j2.tipo == "confirmar_ocr"
    con.execute("DELETE FROM jobs WHERE tipo = 'confirmar_ocr'")                 # conferência em dia: a VM-2 também lê
    assert fila.reservar(con, "vm2", _livres("vm2")).tipo == "ocr"


def test_no_desligado_responde_em_segundos_e_a_resposta_vale_dois_minutos(tmp_path, monkeypatch):
    monkeypatch.setattr(NF, "_marca", lambda host: tmp_path / host)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    porta = s.getsockname()[1]
    chamadas = []
    monkeypatch.setattr(NF, "_endereco", lambda host: chamadas.append(host) or ("127.0.0.1", porta))
    assert FORA_DE_VERDADE("no-x") and FORA_DE_VERDADE("no-x") and chamadas == ["no-x"]     # ninguém escuta: fora, 1 vez só
    s.listen()
    assert FORA_DE_VERDADE("no-x")                                              # dentro dos 2 minutos vale a marca
    velho = time.time() - NF.FORA_VALE_S - 1
    __import__("os").utime(tmp_path / "no-x", (velho, velho))
    assert not FORA_DE_VERDADE("no-x")                                          # voltou
    s.close()

    def sem_nome(*a, **k):
        raise socket.gaierror("nome desconhecido")
    monkeypatch.setattr(NF.socket, "create_connection", sem_nome)
    assert not FORA_DE_VERDADE("no-y") and not (tmp_path / "no-y").exists()     # apelido desconhecido não prova queda


@precisa_pg
def test_binario_so_no_itcampo_espera_sem_rsync_e_sem_marcar_procura(pg, tmp_path, monkeypatch):  # noqa: F811
    con, _ = pg  # noqa: F811
    monkeypatch.setenv("JFN_NO", "vm3")
    monkeypatch.delenv("JFN_E3_ESPELHO", raising=False)
    monkeypatch.setattr(T.A, "RAIZ", tmp_path)
    monkeypatch.setattr(AR, "cache_frio", lambda: tmp_path / "frio")
    monkeypatch.setattr(AR, "guardados_do_processo", lambda p: [])
    monkeypatch.setattr(BO, "da_nuvem", lambda *a, **k: None)
    rsyncs = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: rsyncs.append(argv) or subprocess.CompletedProcess(argv, 255, "", ""))
    monkeypatch.setattr(BO.buscar, "__defaults__", (subprocess.run, None))
    sha = "ab" * 32
    con.execute("INSERT INTO aquisicao(id, fonte, no, detalhe) VALUES ('e3:f', 'sei:e3', 'itcampo', %s)",
                (json.dumps({"outdir": str(tmp_path / "integra_z")}),))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, aquisicao_id) VALUES "
                "(%s, 'sei:7', %s, 0, 'sei:e3', 'x', 'binario', 'e3:f')", (PROC, sha))
    BO.registrar(con, sha, "itcampo", "/home/iterj/x/7.pdf", "e3")
    monkeypatch.setattr(NF, "fora", lambda host: host == "it-campo")
    with pytest.raises(Adiado, match="espera itcampo voltar") as e:
        T.localizar_binario(con, PROC, "sei:7", sha)
    assert e.value.reabre_em is not None
    assert not rsyncs and not list(tmp_path.glob("frio/**/*.visto"))
    monkeypatch.setattr(NF, "fora", lambda host: False)                         # no ar e não achou: aí sim é falta
    with pytest.raises(RuntimeError, match="não está no disco") as e:
        T.localizar_binario(con, PROC, "sei:7", sha)
    assert not isinstance(e.value, Adiado) and rsyncs


@precisa_pg
def test_os_outros_que_so_o_itcampo_tem_saem_da_frente_juntos(con, pg):  # noqa: F811
    """25 mil de 41 mil OCR estão só no it-campo: adiados um a um, de hora em hora, a VM nunca chegava nos que ela lê."""
    cap, esquema = pg
    s = {k: k * 32 for k in ("a1", "b2", "c3", "d4", "e5")}
    BO.registrar(cap, s["a1"], "itcampo", "/x/a", "e3")                                   # só no nó desligado
    BO.registrar(cap, s["b2"], "itcampo", "/x/b", "e3")
    BO.registrar(cap, s["b2"], "vm3", "/x/b", "e3")                                       # a VM-3 também tem
    for k, copias in (("c3", {"hd2": "ok"}), ("d4", {"hd2": "ok", "gdrive": "ok"})):
        cap.execute("INSERT INTO arquivamento(processo, doc_id, sha256, destino, chave, md5, bytes, origem, apagado, copias, job_chave, ficha) "
                    "VALUES (%s, 'sei:1', %s, 'x', 'k', 'm', 1, '/o', true, %s, 'j', 1)", (PROC, s[k], json.dumps(copias)))
    for i, k in enumerate(s):
        fila.enfileirar(con, "ocr", f"ocr:{k}", {"sha256": s[k]}, prioridade=30 + i)
    fila.enfileirar(con, "ocr", "ocr:legado", {"rel": "integra_x/1.pdf"}, prioridade=40)
    con.execute("INSERT INTO nos(no, heartbeat_em) VALUES ('vm3', now()), ('itcampo', now() - interval '3 hours')")
    assert ADIAR_DE_VERDADE(["vm3"], ("ocr",), con=con, captura=esquema) == 0             # viva: ela mesma lê o que tem
    assert ADIAR_DE_VERDADE(["itcampo", "vm3"], ("ocr",), con=con, captura=esquema) == 3
    esperam = {c for (c,) in con.execute("SELECT chave FROM jobs WHERE disponivel_em > now() + interval '50 minutes'")}
    assert esperam == {"ocr:a1", "ocr:c3", "ocr:legado"}                                  # e5: sem notícia, tenta
    assert con.execute("SELECT max(tentativas) FROM jobs").fetchone()[0] == 0
    assert [r[0] for r in con.execute("SELECT prioridade FROM jobs WHERE chave LIKE 'ocr:__' ORDER BY chave")] == [30, 31, 32, 33, 34]   # volta no mesmo degrau
    assert fila.reservar(con, "vm3", {"cpu_leve": 1}).chave == "ocr:b2"


def test_copia_no_hd_do_itcampo_desligado_e_pulada(monkeypatch):
    con_ = AR.sqlite3.connect(":memory:")
    con_.row_factory = AR.sqlite3.Row
    con_.execute("CREATE TABLE copias(chave, destino, url, status)")
    con_.executemany("INSERT INTO copias VALUES ('u', ?, ?, 'ok')", [("hd2", "hd2:a"), ("gdrive", "gdrive:a")])

    class Rc:
        def pode(self, *a):
            return None
    monkeypatch.setenv("JFN_MAQUINA", "vm3")
    lote = json.loads(AR.caminho_config_nuvens().read_text(encoding="utf-8"))["remotos"]["hd2"]["hash_em_lote"]
    monkeypatch.setattr(AR, "NUVENS", {"remotos": {"hd2": {"hash_em_lote": lote}, "gdrive": {}}})
    monkeypatch.setattr(AR, "PREFERENCIA_DOWNLOAD", ("hd2", "gdrive"))
    assert AR._urls_da_unidade(con_, "u", 1, Rc()) == ["hd2:a", "gdrive:a"]
    monkeypatch.setattr(NF, "fora", lambda host: host == "it-campo")
    assert AR._urls_da_unidade(con_, "u", 1, Rc()) == ["gdrive:a"]


@precisa_pg
def test_conferido_sem_a_4a_leitura_reabre_quando_o_itcampo_volta(pg, tmp_path, monkeypatch):  # noqa: F811
    from tools import reabrir_ocr_a_conferir as RE
    con, nome = pg  # noqa: F811
    pl, sha = _preparar(nome, tmp_path, monkeypatch, texto="total R$ 1.234,56")
    monkeypatch.setattr(C.R, "vlm_no_ar", lambda *a, **k: {})                   # a VM: sem leitor de recortes
    r, ok = _e6(pl, sha, FontesFalsas(leitura="ilegível"), monkeypatch)
    assert ok and r.efeito["estado"] == C.A_CONFERIR
    assert len(RE.chaves(con, C.REGRA)) == 1                                    # antes: r2, nunca mais reabria
    assert RE.chaves(con, C.REGRA, C.SEM_4A) == []                              # it-campo ainda fora: não reabre

    class Proibida(FontesFalsas):
        def leitura(self, *a):
            raise AssertionError("releu a imagem")
    with pytest.raises(Adiado, match="4ª leitura"):
        _e6(pl, sha, Proibida(), monkeypatch, ficha=2)                          # reservado de novo por VM: espera, sem reler
    monkeypatch.setattr(C.R, "vlm_no_ar", lambda *a, **k: {"paddleocr-vl": "x"})
    r, ok = _e6(pl, sha, Proibida(), monkeypatch, ficha=3)
    assert ok and RE.chaves(con, C.REGRA) == []                                 # teve a 4ª leitura: decidido pela regra inteira


def test_ssh_lento_nesta_maquina_nao_prova_que_o_no_caiu(monkeypatch, tmp_path):
    """Com a máquina cheia, `ssh -G` pode passar do prazo: o job não cai nem o nó é dado por desligado."""
    import subprocess

    from compliance_agent import no_fora
    monkeypatch.undo()                                    # o conftest troca `fora`; aqui vale a de verdade
    monkeypatch.setattr(no_fora, "_marca", lambda host: tmp_path / host)

    def estoura(host):
        raise subprocess.TimeoutExpired("ssh", 10)
    monkeypatch.setattr(no_fora, "_endereco", estoura)
    assert no_fora.fora("no-qualquer") is False
    assert not (tmp_path / "no-qualquer").exists()


def test_ssh_de_pe_com_o_linux_parado_vale_como_fora(tmp_path, monkeypatch):
    """29/12/2026: o it-campo compactando o disco; o ssh do Windows atende e o rsync recebe texto que não é dele (rc 2)."""
    from types import SimpleNamespace

    from compliance_agent import no_fora
    monkeypatch.setattr(no_fora, "_marca", lambda host: tmp_path / host)
    no_fora.anotar_rsync("it-campo", SimpleNamespace(returncode=23, stderr="No such file"))
    assert not (tmp_path / "it-campo").exists()
    no_fora.anotar_rsync("it-campo", SimpleNamespace(returncode=2, stderr="rsync error: protocol incompatibility (code 2)"))
    assert (tmp_path / "it-campo").exists()
