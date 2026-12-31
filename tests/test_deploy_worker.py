# -*- coding: utf-8 -*-
"""O2.4 — deploy por evento do worker (tools/deploy_worker.py, rotina E17 deploy_vm2): fast-forward, HEAD igual ao
que o origin anuncia, md5 da árvore == md5 do HEAD, recarga só quando o HEAD muda; código local mexido é recusado."""
from __future__ import annotations

import subprocess

import pytest

from compliance_agent.fluxo import grafo
from tools import deploy_worker as dw


def _g(cwd, *a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True)


@pytest.fixture()
def par(tmp_path):
    canon, worker = tmp_path / "canon", tmp_path / "worker"
    canon.mkdir()
    _g(canon, "init", "-q", "-b", "main")
    (canon / "tools").mkdir()
    (canon / "tools" / "a.py").write_text("x = 1\n")
    (canon / "data").mkdir()
    (canon / "data" / "fila.json").write_text("[]\n")
    _g(canon, "add", "-A")
    _g(canon, "commit", "-q", "-m", "c1")
    _g(tmp_path, "clone", "-q", str(canon), str(worker))
    return canon, worker


def _recargas():
    feitas = []
    return feitas, lambda unit, sha: feitas.append((unit, sha))


def test_sem_novidade_nao_recarrega(par):
    _, worker = par
    feitas, rec = _recargas()
    r = dw.deploy(worker, "jfn-fluxo@vm2.service", rec)
    assert not r["mudou"] and not feitas and r["md5"] == dw.md5_trabalho(worker)


def test_commit_novo_avanca_confere_md5_e_agenda_recarga(par):
    canon, worker = par
    (canon / "tools" / "a.py").write_text("x = 2\n")
    _g(canon, "commit", "-qam", "c2")
    feitas, rec = _recargas()
    r = dw.deploy(worker, "jfn-fluxo@vm2.service", rec)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=canon, capture_output=True, text=True).stdout.strip()
    assert r["mudou"] and r["head"] == head and feitas == [("jfn-fluxo@vm2.service", head)]
    assert (worker / "tools" / "a.py").read_text() == "x = 2\n"


def test_codigo_local_mexido_recusa_e_dado_local_nao(par):
    _, worker = par
    (worker / "data" / "fila.json").write_text("[1]\n")      # dado da máquina: não impede
    dw.deploy(worker, None)
    (worker / "tools" / "a.py").write_text("x = 99\n")       # código à mão: deriva, recusa
    with pytest.raises(RuntimeError, match="código local modificado"):
        dw.deploy(worker, None)


def test_md5_da_arvore_pega_arquivo_ausente(par):
    _, worker = par
    m = dw.md5_head(worker)
    assert dw.md5_trabalho(worker) == m
    (worker / "tools" / "a.py").unlink()
    assert dw.md5_trabalho(worker) != m


def test_sha_fixo_para_no_commit_pedido_mesmo_com_origin_adiante(par):
    """Religação O9.0: a janela fixa o SHA do main; commit novo na VM-1 durante a janela não entra no worker."""
    canon, worker = par
    (canon / "tools" / "a.py").write_text("x = 2\n")
    _g(canon, "commit", "-qam", "c2")
    alvo = subprocess.run(["git", "rev-parse", "HEAD"], cwd=canon, capture_output=True, text=True).stdout.strip()
    (canon / "tools" / "a.py").write_text("x = 3\n")
    _g(canon, "commit", "-qam", "c3")                         # o main andou depois do SHA fixado
    r = dw.deploy(worker, None, sha=alvo)
    assert r["head"] == alvo and r["mudou"] and (worker / "tools" / "a.py").read_text() == "x = 2\n"
    assert dw.deploy(worker, None, sha=alvo)["mudou"] is False                 # idempotente
    assert dw.main(["--sha", "abc"]) == 1                                       # SHA curto é recusado


def test_duas_instalacoes_ao_mesmo_tempo_uma_espera_a_outra(par, monkeypatch):
    """31/12/2026, VM-2: as duas andaram juntas e o repositório parou no meio."""
    import threading
    import time
    dentro, maximo = [], []

    def falso(raiz, unit, sha=None):
        dentro.append(1)
        maximo.append(len(dentro))
        time.sleep(0.2)
        dentro.pop()
        return {"antes": "a", "head": "b", "md5": "m", "mudou": False, "recarga": False}
    monkeypatch.setattr(dw, "RAIZ", par[1])
    monkeypatch.setattr(dw, "deploy", falso)
    monkeypatch.setattr(dw, "registrar_navegador", lambda raiz: False)
    ts = [threading.Thread(target=dw.main, args=([],)) for _ in range(3)]
    [x.start() for x in ts]
    [x.join() for x in ts]
    assert maximo == [1, 1, 1]
    assert dw._git(par[1], "status", "--porcelain") == "", "a trava fica dentro do .git"


def test_rotina_deploy_vm2_no_grafo_real_religada_na_o90():
    g = grafo.carregar()
    r = g.rotinas["deploy_vm2"]
    assert r.estagio == "E17" and r.nos == ["vm2"] and r.ativa and "Religada na O9.0" in r.nota
    assert r.evento and r.evento.depende == ["codigo_commit"] and "codigo_commit" in g.fontes
    assert r.comando[:3] == ["{py}", "-m", "tools.deploy_worker"]


def test_registra_o_jfn_como_dono_do_navegador(tmp_path):
    """Sem o registro, o `playwright install` de outro projeto apaga o chromium do SEI (VM-2, 27/12/2026)."""
    pacote = tmp_path / "w/.venv/lib/python3.12/site-packages/playwright/driver/package"
    pacote.mkdir(parents=True)
    cache = tmp_path / "ms-playwright"
    assert dw.registrar_navegador(tmp_path / "w", cache) is False and not cache.exists()   # nó sem navegador
    cache.mkdir()
    assert dw.registrar_navegador(tmp_path / "w", cache) is True
    links = list((cache / ".links").iterdir())
    assert [x.read_text() for x in links] == [str(pacote)] and len(links[0].name) == 40
    assert dw.registrar_navegador(tmp_path / "w", cache) is False
