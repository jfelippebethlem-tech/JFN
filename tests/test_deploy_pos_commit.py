# -*- coding: utf-8 -*-
"""Deploy pós-commit (tools/deploy_pos_commit.sh, 24/11/2026): reinicia o jfn.service só quando o commit toca
código do servidor, confere 200 e, se falhar, grava o estado que o sensor `deploy` da automelhoria lê — sem laço."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def _repo(tmp_path: Path, http: str) -> tuple[Path, dict]:
    repo = tmp_path / "repo"
    (repo / "rotas").mkdir(parents=True)
    (repo / "data").mkdir()
    env0 = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    g = lambda *a: subprocess.run(["git", *a], cwd=repo, env=env0, check=True, capture_output=True)  # noqa: E731
    g("init", "-q")
    (repo / "docs.md").write_text("a")
    g("add", "docs.md"); g("commit", "-qm", "base")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "systemctl").write_text(f"#!/bin/bash\necho \"$@\" >> {tmp_path}/systemctl.log\n")
    (fake / "curl").write_text(f"#!/bin/bash\nprintf {http}\n")
    (fake / "systemd-run").write_text(f"#!/bin/bash\necho \"systemd-run $@\" >> {tmp_path}/systemctl.log\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    src = (RAIZ / "tools" / "deploy_pos_commit.sh").read_text().replace("cd /home/ubuntu/JFN", f"cd {repo}")
    (tmp_path / "deploy.sh").write_text(src)
    env = dict(env0, PATH=f"{fake}:/usr/bin:/bin", DEPLOY_ESPERA_S="0", DEPLOY_SAUDE_S="0", DEPLOY_PONTE_S="3", XDG_RUNTIME_DIR="/tmp")
    return repo, dict(env, _g=g)


def _rodar(tmp_path, env):
    e = {k: v for k, v in env.items() if k != "_g"}
    return subprocess.run(["bash", str(tmp_path / "deploy.sh")], env=e, timeout=60)


def test_commit_so_de_docs_nao_reinicia(tmp_path):
    repo, env = _repo(tmp_path, "200")
    (repo / "docs.md").write_text("b")
    env["_g"]("commit", "-qam", "docs")
    assert _rodar(tmp_path, env).returncode == 0
    assert not (tmp_path / "systemctl.log").exists()


def test_commit_em_rotas_reinicia_e_confere_200(tmp_path):
    repo, env = _repo(tmp_path, "200")
    (repo / "rotas" / "x.py").write_text("x = 1")
    env["_g"]("add", "rotas/x.py"); env["_g"]("commit", "-qm", "rota")
    assert _rodar(tmp_path, env).returncode == 0
    assert "restart jfn.service" in (tmp_path / "systemctl.log").read_text()
    est = json.loads((repo / "data" / "deploy_estado.json").read_text())
    assert est["ok"] is True
    assert not (repo / "data" / ".deploy_em_curso").exists()      # a marca que pausa os caches sai no fim
    assert (repo / "data" / "deploy_ultimo_commit.txt").exists()
    os.remove(tmp_path / "systemctl.log")
    assert _rodar(tmp_path, env).returncode == 0                   # mesmo HEAD: não reinicia de novo
    assert not (tmp_path / "systemctl.log").exists()


def test_saude_ruim_grava_falha_sem_laco_e_o_sensor_acusa(tmp_path):
    repo, env = _repo(tmp_path, "500")
    (repo / "rotas" / "x.py").write_text("x = 1")
    env["_g"]("add", "rotas/x.py"); env["_g"]("commit", "-qm", "rota quebrada")
    assert _rodar(tmp_path, env).returncode == 0
    est = json.loads((repo / "data" / "deploy_estado.json").read_text())
    assert est["ok"] is False and "500" in est["motivo"]
    assert (tmp_path / "systemctl.log").read_text().count("restart") == 1
    from tools.automelhoria_geral import sensor_deploy
    itens = sensor_deploy(repo / "data" / "deploy_estado.json")
    assert [i["assinatura"] for i in itens] == ["deploy:falhou"]
    assert sensor_deploy(tmp_path / "nao_existe.json") == []


def test_raiz_que_redireciona_308_e_saude_e_o_ponto_de_partida_anda(tmp_path):
    """21/12/2026: `/` virou 308 → /painel; todo deploy «falhava» e o commit seguinte reiniciava o painel de novo."""
    repo, env = _repo(tmp_path, "200")
    curl = tmp_path / "bin" / "curl"
    curl.write_text('#!/bin/bash\ncase "${@: -1}" in */) printf 308;; *) printf 200;; esac\n')
    (repo / "rotas" / "x.py").write_text("x = 1")
    env["_g"]("add", "rotas/x.py"); env["_g"]("commit", "-qm", "rota")
    _rodar(tmp_path, env)
    assert json.loads((repo / "data" / "deploy_estado.json").read_text())["ok"] is True
    _rodar(tmp_path, env)
    assert (tmp_path / "systemctl.log").read_text().count("restart") == 1


def test_commit_em_worktree_nao_reinicia_o_painel(tmp_path):
    repo, env = _repo(tmp_path, "200")
    wt = tmp_path / "wt"
    env["_g"]("worktree", "add", "-q", "-b", "rascunho", str(wt))
    (wt / "rotas").mkdir()
    (wt / "rotas" / "y.py").write_text("y = 1")
    env["_g"]("-C", str(wt), "add", "rotas/y.py"); env["_g"]("-C", str(wt), "commit", "-qm", "rascunho")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout
    (repo / "data" / "deploy_ultimo_commit.txt").write_text(base)
    _rodar(tmp_path, dict(env, GIT_DIR=str(repo / ".git" / "worktrees" / "wt")))      # como o gancho herda
    assert not (tmp_path / "systemctl.log").exists()


def test_ponte_sobe_antes_do_restart_e_sai_no_fim(tmp_path):
    """22/12/2026: três publicações em 70 min, 45 a 95 s de painel fora do ar em cada uma."""
    repo, env = _repo(tmp_path, "200")
    (repo / "rotas" / "x.py").write_text("x = 1")
    env["_g"]("add", "rotas/x.py"); env["_g"]("commit", "-qm", "rota")
    _rodar(tmp_path, env)
    feitos = (tmp_path / "systemctl.log").read_text().splitlines()
    sobe = next(i for i, x in enumerate(feitos) if x.startswith("systemd-run") and "--unit=jfn-painel-troca" in x)
    troca = feitos.index("--user restart jfn.service")
    assert sobe < troca < max(i for i, x in enumerate(feitos) if x == "--user stop jfn-painel-troca.service")
    est = json.loads((repo / "data" / "deploy_estado.json").read_text())
    assert est["ponte"] == "sim" and est["quedas"] == 0


def test_sensor_acusa_painel_que_caiu_na_publicacao(tmp_path):
    from tools.automelhoria_geral import sensor_deploy
    f = tmp_path / "e.json"
    f.write_text(json.dumps({"ok": True, "commit": "abc", "ponte": "nao", "quedas": 40}))
    assert [i["assinatura"] for i in sensor_deploy(f)] == ["deploy:painel_caiu"]


def test_duas_instancias_escutam_a_mesma_porta():
    import socket

    import server
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
    a, b = server._escutas("127.0.0.1", porta, 0), server._escutas("127.0.0.1", porta, 0)
    assert a[0].getsockname() == b[0].getsockname()
    for s in a + b:
        s.close()


def test_codigo_que_nao_sobe_nao_derruba_o_painel(tmp_path):
    repo, env = _repo(tmp_path, "000")
    (tmp_path / "bin" / "systemctl").write_text(
        f'#!/bin/bash\necho "$@" >> {tmp_path}/systemctl.log\n[ "$2" = is-active ] && exit 3\nexit 0\n')
    (tmp_path / "bin" / "journalctl").write_text("#!/bin/bash\necho SyntaxError\n")
    (tmp_path / "bin" / "journalctl").chmod(0o755)
    (repo / "rotas" / "x.py").write_text("x = 1")
    env["_g"]("add", "rotas/x.py"); env["_g"]("commit", "-qm", "rota que quebra o boot")
    _rodar(tmp_path, env)
    assert "restart" not in (tmp_path / "systemctl.log").read_text()
    est = json.loads((repo / "data" / "deploy_estado.json").read_text())
    assert est["ok"] is False and "anterior" in est["motivo"]


def test_unidade_da_troca_nao_usa_nome_de_servico_que_ja_existe():
    """23/12/2026: a instância da troca se chamava `jfn-ponte`, o nó Tailscale das sessões da nuvem, e o deploy o parou."""
    import re
    raiz = Path(__file__).resolve().parents[1]
    usadas = set(re.findall(r"--unit=([\w-]+)", (raiz / "tools/deploy_pos_commit.sh").read_text(encoding="utf-8")))
    instaladas = {m for f in raiz.glob("tools/**/*.sh") if f.name != "deploy_pos_commit.sh"
                  for m in re.findall(r"systemd/user/([\w-]+)\.service", f.read_text(encoding="utf-8", errors="ignore"))}
    assert usadas and "jfn-ponte" in instaladas and not usadas & instaladas
