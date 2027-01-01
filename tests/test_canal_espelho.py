# -*- coding: utf-8 -*-
"""O lateral chega à VM-2 por um canal aberto, conferido pelo sha256 relido lá, e a falha nunca passa por entrega."""
import hashlib
import json
import subprocess
import sys

import pytest

from compliance_agent.aplicacao.estagios import canal_espelho as CE
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo.fila import Adiado


@pytest.fixture
def la(tmp_path, monkeypatch):
    """A «VM-2» é uma pasta; o recebedor é o de verdade, num processo daqui, sem ssh."""
    monkeypatch.setenv(T.ENV_RAIZ_TEXTO, str(tmp_path / "aqui"))
    monkeypatch.setenv("JFN_NO", "itcampo")
    monkeypatch.setenv("JFN_TEXTO_ESPELHO", f"vm2-ts:{tmp_path / 'la'}")
    abertos = []
    monkeypatch.setattr(CE, "comando", lambda host: abertos.append(host) or [sys.executable, "-c", CE.RECEBEDOR])
    monkeypatch.setattr(T, "_CANAL", CE.Canal())
    monkeypatch.setattr(T.subprocess, "run", lambda *a, **k: pytest.fail(f"abriu processo: {a[0][0]}"))
    yield tmp_path / "la", abertos
    T._CANAL.fechar()


def _lat(n):
    return T.caminho_lateral("1/2/2026", f"sei:{n}", f"{n:064x}", "e4")


def test_muitos_laterais_numa_conexao_so_e_iguais_nos_dois_lados(la):
    pasta, abertos = la
    for n in range(20):
        p = _lat(n)
        sha = T.gravar_lateral(p, {"texto": "ção\n" * 5000, "n": n})
        outro = pasta / p.parent.name / p.name
        assert hashlib.sha256(outro.read_bytes()).hexdigest() == sha
    assert abertos == ["vm2-ts"] and not list(pasta.rglob("*.tmp*"))


def test_canal_que_caiu_reabre_no_documento_seguinte(la):
    pasta, abertos = la
    T.gravar_lateral(_lat(1), {"n": 1})
    T._CANAL._p.kill()
    T._CANAL._p.wait()
    T.gravar_lateral(_lat(2), {"n": 2})
    assert len(abertos) == 2 and json.loads((pasta / _lat(2).parent.name / _lat(2).name).read_text()) == {"n": 2}


def _rsync(monkeypatch, rc):
    chamados = []
    monkeypatch.setattr(T.subprocess, "run", lambda cmd, **k: chamados.append(cmd) or subprocess.CompletedProcess(cmd, rc, "", "x"))
    return chamados


def test_sha_diferente_na_outra_ponta_nao_conta_e_cai_no_rsync(la, monkeypatch):
    monkeypatch.setattr(CE, "comando", lambda h: [sys.executable, "-c", "import sys\nsys.stdin.buffer.readline()\nprint('0'*64, flush=True)"])
    chamados = _rsync(monkeypatch, 0)
    T.gravar_lateral(_lat(3), {"n": 3})
    assert [c[0] for c in chamados] == ["rsync"]


def test_rede_fora_devolve_o_job_a_fila_sem_gastar_tentativa(la, monkeypatch):
    monkeypatch.setattr(CE, "comando", lambda h: [sys.executable, "-c", "raise SystemExit(255)"])
    _rsync(monkeypatch, 255)
    with pytest.raises(Adiado):
        T.gravar_lateral(_lat(4), {"n": 4})
    _rsync(monkeypatch, 11)                                # disco cheio lá: defeito, não rede
    with pytest.raises(RuntimeError) as e:
        T.gravar_lateral(_lat(4), {"n": 4})
    assert not isinstance(e.value, Adiado)


def test_outra_ponta_muda_nao_prende_o_trabalhador(la, monkeypatch):
    monkeypatch.setattr(CE, "PRAZO_S", 0.5)
    monkeypatch.setattr(CE, "comando", lambda h: [sys.executable, "-c", "import time; time.sleep(60)"])
    assert T._CANAL.enviar("vm2-ts", "x/y.json", b"1" * 1_000_000) is False      # maior que o cano: a escrita também tem prazo


def test_queda_no_meio_do_arquivo_nao_deixa_nome_final(tmp_path):
    alvo = tmp_path / "p" / "a.json"
    cab = json.dumps({"caminho": str(alvo), "bytes": 100, "sha256": "0" * 64}).encode()
    r = subprocess.run([sys.executable, "-c", CE.RECEBEDOR], input=cab + b"\n" + b"meio", capture_output=True, timeout=30)
    assert r.stdout == b"" and not alvo.exists()


def test_trabalhador_da_corrente_liga_o_canal(monkeypatch):
    from types import SimpleNamespace

    from compliance_agent.aplicacao.estagios import arvore
    from compliance_agent.fluxo import corrente as C
    monkeypatch.setattr(T, "_CANAL", None)
    monkeypatch.setattr(arvore, "reaproveitar_conexoes", lambda: None)
    monkeypatch.setattr(C, "devolver_memoria", lambda: None)
    visto = []
    monkeypatch.setattr(C, "trabalhar", lambda *a, **k: visto.append(T._CANAL) or {})
    C._filho("texto", "itcampo", 0, None, SimpleNamespace(put=lambda x: None), 0, 0)
    assert isinstance(visto[0], CE.Canal)
