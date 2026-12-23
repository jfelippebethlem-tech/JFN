# -*- coding: utf-8 -*-
"""Executor noturno: escolhe REINCIDIU antes de aberto, só áreas de código, e não repete item em 7 dias."""
from tools.automelhoria_executor import escolher, slug, _NEGADAS


def _it(a, area, st="aberto", p="2026-11-01"):
    return {"assinatura": a, "area": area, "status": st, "titulo": a, "primeiro": p}


def test_escolhe_reincidiu_e_area_de_codigo_e_nao_repete():
    fila = {x["assinatura"]: x for x in [
        _it("q:1", "qualidade"), _it("d:1", "detector"), _it("c:1", "catraca", "REINCIDIU"),
        _it("s:1", "systemd", "REINCIDIU"), _it("cur", "detector", "curado"), _it("d:2", "detector")]}
    out = [x["assinatura"] for x in escolher(fila, {}, 3, agora=1e9)]
    assert out == ["c:1", "d:1", "d:2"]
    out = [x["assinatura"] for x in escolher(fila, {"c:1": {"ts": 1e9 - 86400}}, 3, agora=1e9)]
    assert out == ["d:1", "d:2", "q:1"]


def test_nunca_push_e_slug():
    assert "Bash(git push:*)" in _NEGADAS
    assert slug("detector:fp:emendas_d3") == "detector-fp-emendas-d3"


def test_executor_roda_o_claude_sem_chave_da_api(monkeypatch, tmp_path):
    """Opus nunca pela API paga: o CLI do executor recebe o ambiente limpo do motor (sem ANTHROPIC_API_KEY)."""
    from compliance_agent.llm import claude_motor as M
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-teste")
    assert "ANTHROPIC_API_KEY" not in M.ambiente_limpo()
    import inspect
    import tools.automelhoria_executor as E
    fonte = inspect.getsource(E.executar)
    assert "env=M.ambiente_limpo()" in fonte and "M._trava_arq()" in fonte and "motivo_desligado" in fonte


# ── 15/12/2026: o conserto FORTE é aplicado sozinho (dono: «não precisa do meu ok») ─────────────────────────────
def _repo_com_branch(tmp_path):
    import subprocess as sp
    g = lambda *a, cwd: sp.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
    origem, repo = tmp_path / "origem.git", tmp_path / "repo"
    sp.run(["git", "init", "-q", "--bare", "-b", "main", str(origem)], check=True)
    sp.run(["git", "clone", "-q", str(origem), str(repo)], check=True, capture_output=True)
    for k, v in (("user.name", "t"), ("user.email", "t@t")):
        g("config", k, v, cwd=repo)
    (repo / "a.txt").write_text("1\n")
    g("add", "a.txt", cwd=repo); g("commit", "-q", "-m", "base", cwd=repo); g("push", "-q", "origin", "main", cwd=repo)  # noqa: E702
    wt_base = tmp_path / "wts"
    wt = wt_base / "item-1"
    g("worktree", "add", "-q", "-b", "automelhoria/item-1", str(wt), "main", cwd=repo)
    (wt / "b.txt").write_text("conserto\n")
    g("add", "b.txt", cwd=wt); g("commit", "-q", "-m", "fix", cwd=wt)  # noqa: E702
    return repo, wt_base, g


def _portao(tmp_path, rc):
    f = tmp_path / f"portao{rc}.sh"
    f.write_text(f"#!/bin/sh\nexit {rc}\n")
    f.chmod(0o755)
    return str(f)


def test_forte_aprovado_no_portao_vai_ao_main_e_ao_origin(tmp_path, monkeypatch):
    import tools.automelhoria_executor as E
    repo, wt_base, g = _repo_com_branch(tmp_path)
    monkeypatch.setattr(E, "WT_BASE", wt_base)
    monkeypatch.setattr(E, "PY", _portao(tmp_path, 0))
    r = E.aplicar({"branch": "automelhoria/item-1", "criterio_forte": True, "criterio": "forte"}, repo=repo)
    assert r["aplicado"] and (repo / "b.txt").exists()
    assert g("rev-parse", "origin/main", cwd=repo) == g("rev-parse", "main", cwd=repo) or \
        g("ls-remote", str(tmp_path / "origem.git"), "main", cwd=repo).split()[0] == g("rev-parse", "main", cwd=repo)
    assert not (wt_base / "item-1").exists()


def test_portao_reprovado_ou_fraco_nao_mexe_no_main(tmp_path, monkeypatch):
    import tools.automelhoria_executor as E
    repo, wt_base, g = _repo_com_branch(tmp_path)
    antes = g("rev-parse", "main", cwd=repo)
    monkeypatch.setattr(E, "WT_BASE", wt_base)
    monkeypatch.setattr(E, "PY", _portao(tmp_path, 1))
    r = E.aplicar({"branch": "automelhoria/item-1", "criterio_forte": True}, repo=repo)
    assert not r["aplicado"] and "portão reprovou" in r["motivo"]
    assert E.aplicar({"branch": "automelhoria/item-1", "criterio_forte": False, "criterio": "FRACO"}, repo=repo) == {
        "aplicado": False, "motivo": "FRACO"}
    assert g("rev-parse", "main", cwd=repo) == antes and (wt_base / "item-1").exists()


def test_parte_do_publicado_quando_ha_envio_ainda_nao_instalado(tmp_path, monkeypatch):
    """23/12/2026: outra sessão publicou; o main local estava atrás e o executor gravou por cima da base velha."""
    import tools.automelhoria_executor as E
    repo, wt_base, g = _repo_com_branch(tmp_path)
    g("push", "-q", "origin", "main", cwd=repo)
    outro = tmp_path / "outro"
    g("clone", "-q", "-b", "main", str(tmp_path / "origem.git"), str(outro), cwd=tmp_path)
    (outro / "c.txt").write_text("de outra sessão")
    g("add", "c.txt", cwd=outro)
    g("-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "outro", cwd=outro)
    g("push", "-q", "origin", "main", cwd=outro)
    monkeypatch.setattr(E, "WT_BASE", wt_base)
    monkeypatch.setattr(E, "PY", _portao(tmp_path, 0))
    r = E.aplicar({"branch": "automelhoria/item-1", "criterio_forte": True, "criterio": "forte"}, repo=repo)
    assert r["aplicado"] and "PUSH falhou" not in r["motivo"], r
    assert (repo / "b.txt").exists() and (repo / "c.txt").exists()
    assert g("ls-remote", str(tmp_path / "origem.git"), "main", cwd=repo).split()[0] == g("rev-parse", "main", cwd=repo)
