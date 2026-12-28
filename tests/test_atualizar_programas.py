"""Atualização dos programas de terceiros: política obrigatória, espera de 3 dias, repositório nosso intocado e volta provada."""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from tools import atualizar_programas as A

AGORA = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def _dias(n):
    return AGORA - timedelta(days=n)


# ───────────── configuração ─────────────
def test_yaml_valido_e_os_quatro_nos_cobertos():
    cfg = A.carregar()
    for no in cfg["nos"]:
        nomes = [i["nome"] for i in A.itens_do_no(cfg, no)]
        assert nomes and len(nomes) == len(set(nomes)), no
    assert cfg["dias_minimos"] >= 3


def test_repo_do_dono_nunca_entra_na_lista_de_atualizaveis():
    cfg = A.carregar()
    nossos = {str(A.pasta(c)) for r in cfg["repos_do_dono"] for c in r["nos"].values()}
    de_terceiros = {str(A.pasta(i["caminho"])) for no in cfg["nos"] for i in A.itens_do_no(cfg, no) if "caminho" in i}
    assert not nossos & de_terceiros
    assert next(p for p in cfg["programas"] if p["nome"] == "whatsapp-mcp")["politica"] == "so_avisa"


@pytest.mark.parametrize("item, falta", [
    ({"como": "npm"}, "política obrigatória"),
    ({"como": "npm", "politica": "talvez"}, "política obrigatória"),
    ({"como": "npm", "politica": "auto"}, "teste de fumaça"),
    ({"como": "manual", "politica": "auto", "fumaca": "true"}, "saiba voltar"),
    ({"como": "npm", "politica": "so_avisa"}, "exige motivo"),
    ({"como": "curl", "politica": "fixo", "motivo": "x"}, "desconhecido"),
])
def test_config_incompleta_e_recusada(tmp_path, item, falta):
    arq = tmp_path / "p.yaml"
    arq.write_text(yaml.safe_dump({"nos": {"vm1": ""}, "programas": [{"nome": "x", "origem": "npm:x", "nos": {"vm1": {}}, **item}]}))
    with pytest.raises(ValueError, match=falta):
        A.carregar(arq)


# ───────────── escolha da versão ─────────────
@pytest.mark.parametrize("versoes, estado, alvo", [
    ({"1.0.0": 90, "1.1.0": 10}, "atualizar", "1.1.0"),
    ({"1.0.0": 90, "1.1.0": 2}, "nova_demais", "1.0.0"),               # publicada há menos de 3 dias: não entra
    ({"1.0.0": 90, "1.1.0": 10, "1.2.0": 1}, "atualizar", "1.1.0"),    # pega a madura, não a recém-saída
    ({"1.0.0": 90}, "em_dia", "1.0.0"),
    ({"0.9.0": 90}, "em_dia", "0.9.0"),                                # nunca para trás
    ({"1.0.0": 90, "2.0.0": 30}, "avisa", "2.0.0"),                    # troca do primeiro número: gente decide
])
def test_escolher(versoes, estado, alvo):
    r = A.escolher("1.0.0", {v: _dias(d) for v, d in versoes.items()}, AGORA, 3)
    assert (r["estado"], r["alvo"]) == (estado, alvo)


def test_origem_vazia_e_erro_e_nao_em_dia():
    with pytest.raises(ValueError):
        A.escolher("1.0.0", {}, AGORA, 3)


def test_dependencia_recente_barra_a_instalacao_pelo_pip(tmp_path, monkeypatch):
    comandos = []

    def rodar(cmd, *a, **k):
        comandos.append([str(c) for c in cmd])
        return json.dumps({"install": [{"metadata": {"name": "intruso", "version": "9"}}]})
    monkeypatch.setattr(A, "rodar", rodar)
    monkeypatch.setattr(A, "publicada_em", lambda n, v: _dias(1))
    inst = A.Instalacao({"nome": "x", "como": "pip-venv", "origem": "pypi:x", "caminho": str(tmp_path)}, AGORA, 3)
    with pytest.raises(A.NovaDemais, match="intruso"):
        inst.instalar("1.1")
    assert len(comandos) == 1 and "--dry-run" in comandos[0]


# ───────────── a volta, com um programa de verdade ─────────────
@pytest.fixture
def programa(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "GUARDA", tmp_path / "guarda")
    monkeypatch.setattr(A, "CASA", tmp_path / "casa")
    monkeypatch.setattr(A, "falhas_conhecidas", lambda i, v: [])
    monkeypatch.setattr(A, "publicadas", lambda o: {"1.0.0": _dias(90), "1.1.0": _dias(10)})
    exe = tmp_path / "prog"
    exe.write_text("#!/bin/sh\necho prog 1.0.0\n")
    exe.chmod(0o755)
    return {"nome": "prog", "no": "vm1", "politica": "auto", "como": "binario", "origem": "github:a/b", "caminho": str(exe),
            "instalar": "sed -i s/1.0.0/{versao}/ {caminho}", "fumaca": f"{exe} --version | grep -q prog"}


def test_ensaio_nao_muda_nada(programa):
    r = A.cuidar(programa, AGORA, 3)
    assert (r["estado"], r["teste"]) == ("atualizar", "passou")
    assert "1.0.0" in open(programa["caminho"]).read()


def test_atualiza_e_registra_antes_e_depois(programa, tmp_path):
    r = A.cuidar(programa, AGORA, 3, aplicar=True)
    assert (r["estado"], r["atual"], r["depois"]) == ("atualizado", "1.0.0", "1.1.0")
    assert not (tmp_path / "guarda" / "prog").exists()


def test_volta_sozinho_quando_o_teste_falha(programa):
    antes = open(programa["caminho"]).read()
    programa["fumaca"] = f"{programa['caminho']} --version | grep -q 1.0.0"         # a versão nova reprova
    r = A.cuidar(programa, AGORA, 3, aplicar=True)
    assert (r["estado"], r["depois"]) == ("voltou", "1.0.0") and r["estado"] in A.RUINS
    assert open(programa["caminho"]).read() == antes and os.access(programa["caminho"], os.X_OK)


def test_instalador_que_apaga_tudo_tambem_volta(programa):
    programa["instalar"] = "rm {caminho}; false"
    assert A.cuidar(programa, AGORA, 3, aplicar=True)["estado"] == "voltou"
    assert "1.0.0" in open(programa["caminho"]).read()


def test_ja_quebrado_nao_e_tocado_e_conta_como_erro(programa):
    programa["fumaca"] = "false"
    r = A.cuidar(programa, AGORA, 3, aplicar=True)
    assert r["estado"] == "ja_quebrado" and r["estado"] in A.RUINS and "1.0.0" in open(programa["caminho"]).read()


def test_volta_que_nao_resolve_e_dita(programa, tmp_path):
    marca = tmp_path / "marca"
    programa["fumaca"] = f"test ! -e {marca}"
    programa["instalar"] = f"touch {marca}"
    assert A.cuidar(programa, AGORA, 3, aplicar=True)["estado"] == "falhou"
    assert (tmp_path / "guarda" / "prog").is_dir()                                   # não joga a cópia fora
    marca.unlink()
    assert "não terminou" in A.cuidar(programa, AGORA, 3, aplicar=True)["nota"]      # nem escreve por cima dela


def test_so_avisa_nunca_atualiza(programa):
    programa |= {"politica": "so_avisa", "motivo": "é nosso"}
    r = A.cuidar(programa, AGORA, 3, aplicar=True)
    assert (r["estado"], r["nota"]) == ("avisa", "é nosso") and "1.0.0" in open(programa["caminho"]).read()


def test_modo_seguranca_so_mexe_no_que_tem_falha_publica(programa, monkeypatch):
    assert A.cuidar(programa, AGORA, 3, aplicar=True, seguranca=True)["estado"] == "atualizar"
    monkeypatch.setattr(A, "falhas_conhecidas", lambda i, v: ["GHSA-x"])
    assert A.cuidar(programa, AGORA, 3, aplicar=True, seguranca=True)["estado"] == "atualizado"


def test_atalho_apagado_pelo_instalador_volta(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "GUARDA", tmp_path / "g")
    monkeypatch.setattr(A, "CASA", tmp_path)
    pac, bin_ = tmp_path / "n/lib/node_modules/p", tmp_path / "n/bin"
    pac.mkdir(parents=True)
    bin_.mkdir()
    (pac / "package.json").write_text('{"version": "1.0.0"}')
    (bin_ / "p").symlink_to("../lib/node_modules/p/package.json")
    inst = A.Instalacao({"nome": "p", "como": "npm", "origem": "npm:p", "prefixo": str(tmp_path / "n")}, AGORA, 3)
    inst.guardar()
    (bin_ / "p").unlink()
    (pac / "package.json").write_text('{"version": "2.0.0"}')
    inst.voltar()
    assert inst.atual() == "1.0.0" and json.loads((bin_ / "p").read_text())["version"] == "1.0.0"


# ───────────── repositório ─────────────
def _git(d, *a, data="2026-12-01T00:00:00Z"):
    env = {**os.environ, "GIT_COMMITTER_DATE": data, "GIT_AUTHOR_DATE": data}
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, env=env,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def clone(tmp_path):
    origem, copia = tmp_path / "origem", tmp_path / "copia"
    subprocess.run(["git", "init", "-q", "-b", "main", str(origem)], check=True)
    (origem / "a").write_text("1\n")
    _git(origem, "add", "a")
    _git(origem, "commit", "-qm", "1")
    subprocess.run(["git", "clone", "-q", str(origem), str(copia)], check=True)
    for texto, data in (("2\n", "2026-12-10T00:00:00Z"), ("3\n", "2026-12-24T00:00:00Z")):       # maduro e recente
        (origem / "a").write_text(texto)
        _git(origem, "commit", "-qam", texto, data=data)
    return copia, {"nome": "r", "no": "vm1", "politica": "auto", "como": "git", "origem": "git:x", "caminho": str(copia),
                   "fumaca": "true"}


def test_repositorio_avanca_so_ate_o_commit_maduro(clone):
    copia, item = clone
    assert A.cuidar(item, AGORA, 3, aplicar=True)["estado"] == "atualizado"
    assert (copia / "a").read_text() == "2\n"
    assert A.cuidar(item, AGORA, 3, aplicar=True)["estado"] == "nova_demais"


def test_repositorio_sujo_nao_e_tocado(clone):
    copia, item = clone
    (copia / "nosso").write_text("x")
    antes = _git(copia, "rev-parse", "HEAD")
    r = A.cuidar(item, AGORA, 3, aplicar=True)
    assert r["estado"] == "avisa" and "não toco" in r["nota"]
    assert _git(copia, "rev-parse", "HEAD") == antes and (copia / "nosso").read_text() == "x"


def test_repositorio_com_commit_nosso_nao_e_tocado(clone):
    copia, item = clone
    (copia / "b").write_text("x")
    _git(copia, "add", "b")
    _git(copia, "commit", "-qm", "nosso")
    assert "mesclar à mão" in A.cuidar(item, AGORA, 3, aplicar=True)["nota"]


def test_repositorio_volta_quando_o_teste_falha(clone):
    copia, item = clone
    item["fumaca"] = f"grep -q 1 {copia}/a"
    assert A.cuidar(item, AGORA, 3, aplicar=True)["estado"] == "voltou"
    assert (copia / "a").read_text() == "1\n" and not _git(copia, "status", "--porcelain")


def test_repo_do_dono_so_e_comparado(clone):
    copia, _ = clone
    antes = _git(copia, "rev-parse", "HEAD")
    r = A.conferir_nosso({"nome": "x", "ramo": "main", "nos": {"vm1": str(copia)}}, "vm1")
    assert r["estado"] == "avisa" and "atrás" in r["nota"] and _git(copia, "rev-parse", "HEAD") == antes


# ───────────── skill com ajuste nosso ─────────────
def test_skill_mescla_limpa_e_conflito_nao_grava(tmp_path):
    base, nova, nossa = (tmp_path / x for x in ("base", "nova", "nossa"))
    linhas = [f"linha {i}" for i in range(12)]
    for d, troca in ((base, {}), (nova, {10: "deles"}), (nossa, {1: "nosso"})):
        d.mkdir()
        (d / "S.md").write_text("\n".join(troca.get(i, x) for i, x in enumerate(linhas)) + "\n")
    assert "mesclada" in A.mesclar_skill(base, nova, nossa)
    assert {"nosso", "deles"} <= set((nossa / "S.md").read_text().splitlines())
    (nova / "S.md").write_text((nova / "S.md").read_text().replace("linha 1\n", "outra coisa\n"))
    antes = (nossa / "S.md").read_text()
    assert "conflita" in A.mesclar_skill(base, nova, nossa) and (nossa / "S.md").read_text() == antes


# ───────────── erro nunca passa calado ─────────────
def test_falha_sai_com_codigo_de_erro_e_na_linha_do_sensor(tmp_path, monkeypatch, capsys):
    from compliance_agent.fluxo.sensores import _RX_PASSO_RC
    monkeypatch.setattr(A, "GUARDA", tmp_path / "g")
    monkeypatch.setattr(A, "RAIZ", tmp_path)
    monkeypatch.setattr(A.os, "nice", lambda n: 0)
    monkeypatch.setattr(A, "conferir_nosso", lambda r, no: {"nome": r["nome"], "no": no, "estado": "em_dia"})
    monkeypatch.setattr(A, "cuidar", lambda i, *a: {"nome": i["nome"], "no": i["no"], "politica": "auto", "atual": "1",
                                                    "estado": "voltou" if i["nome"] == "graphify" else "em_dia"})
    assert A.main(["--no", "vm1", "--aplicar"]) == 1
    assert '"graphify@vm1: voltou"' in capsys.readouterr().out.splitlines()[-1]
    passos = {m[2]: m[3] for m in _RX_PASSO_RC.finditer((tmp_path / "data/atualizar_programas.log").read_text())}
    assert passos["graphify@vm1"] == "1" and passos["gitnexus@vm1"] == "0"
    assert json.loads((tmp_path / "data/programas_vm1.json").read_text())["itens"]


def test_servidor_mcp_sem_ferramenta_reprova(tmp_path):
    s = tmp_path / "s.py"
    s.write_text("import sys, json\nfor ln in sys.stdin:\n    d = json.loads(ln)\n    if 'id' in d:\n"
                 "        print(json.dumps({'id': d['id'], 'result': {'tools': json.loads(sys.argv[1])}}), flush=True)\n")
    A.fumaca_mcp(f"python3 {s} '[1]'", 20)
    with pytest.raises(RuntimeError, match="sem ferramentas"):
        A.fumaca_mcp(f"python3 {s} '[]'", 20)


def test_limite_do_github_espera_zerar_e_segue(monkeypatch):
    import io
    import urllib.error

    sonos, respostas = [], [True, False]

    def abrir(req, timeout):
        if respostas.pop(0):
            raise urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded",
                                         {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(A.time.time() + 600)}, None)
        return io.BytesIO(b'[{"ok": 1}]')

    monkeypatch.setattr(A.urllib.request, "urlopen", abrir)
    monkeypatch.setattr(A.time, "sleep", sonos.append)
    assert A.baixar("https://api.github.com/x") == [{"ok": 1}]
    assert 590 < max(sonos) < 610


def test_403_sem_limite_esgotado_nao_espera(monkeypatch):
    import urllib.error

    assert A._ate_zerar_o_limite(urllib.error.HTTPError("u", 403, "proibido", {}, None)) == 0
