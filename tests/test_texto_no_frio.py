# -*- coding: utf-8 -*-
"""Texto da esteira que saiu da VM-2 para o HD2 volta sozinho (26/12/2026). O que não volta agora é INDISPONÍVEL (espera),
nunca «não existe»: senão a perícia fecharia laudo com documento faltando."""
import json
import subprocess
from pathlib import Path

import pytest

from compliance_agent import armazenamento as A
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo.fila import Adiado
from tests.test_armazenamento_zelador import NuvemFalsa, amb  # noqa: F401
from tools.zelador import zelador as Z

FRIO, VIVO = "070002_021988_2025", "270090_000112_2023"


@pytest.fixture()
def acervo(amb, monkeypatch):  # noqa: F811
    tmp, _ = amb
    raiz = tmp / "data" / "sei_texto"
    for proc in (FRIO, VIVO):
        (raiz / proc).mkdir(parents=True)
        for i in range(3):
            (raiz / proc / f"sei_{i}.aaaa.e4.json").write_text(json.dumps({"paginas": [{"texto": f"{proc} {i}"}]}))
    (raiz / T.PASTA_DEDUP / "ab").mkdir(parents=True)
    (raiz / T.PASTA_DEDUP / "ab" / "x.json").write_text("{}")
    monkeypatch.setenv(T.ENV_RAIZ_TEXTO, str(raiz))
    monkeypatch.setenv("JFN_NO", T.NO_CANONICO)
    monkeypatch.delenv("JFN_TEXTO_ESPELHO", raising=False)
    monkeypatch.setattr(Z, "pastas_com_job", lambda: {VIVO})
    nuvem = NuvemFalsa(tmp / "nuvem")
    nuvem.baixados = []
    baixar = nuvem.baixar
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: nuvem.baixados.append(a[0]) or baixar(*a, **k))
    monkeypatch.setattr(A, "Rclone", lambda *a, **k: nuvem)
    return raiz, nuvem


def _ciclo(raiz, nuvem):
    perfil = Z.Perfil("teste", [Z.Raiz(raiz, "sei_texto", idade_dias=7, subpastas="[0-9]*", padrao="*.json", lote_mb=30, relido=True)],
                      aviso_disco_pct=101)
    for aplicar in (False, True):
        r = Z.rodar(perfil, aplicar, rc=nuvem, con=A.conectar(), avisar_fn=lambda _t: True)
    nuvem.baixados.clear()
    return r


def _nomes(pasta):
    return sorted(p.name for p in pasta.glob("*.json"))


def test_sai_so_o_processo_parado_e_volta_inteiro_com_um_download(acervo):
    raiz, nuvem = acervo
    antes = {p.name: p.read_bytes() for p in (raiz / FRIO).iterdir()}
    r = _ciclo(raiz, nuvem)
    assert r["status"] == "ok" and r["recusados"]["processo com job na fila"] == 1
    assert _nomes(raiz / FRIO) == [] and len(_nomes(raiz / VIVO)) == 3 and (raiz / T.PASTA_DEDUP / "ab" / "x.json").exists()
    assert T.nomes_no_frio(raiz / FRIO) == set(antes)
    assert T.ler_lateral(raiz / FRIO / "sei_1.aaaa.e4.json")[0]["paginas"][0]["texto"] == f"{FRIO} 1"
    assert {n: (raiz / FRIO / n).read_bytes() for n in antes} == antes and len(nuvem.baixados) == 1
    assert nuvem.baixados[0].endswith(".tar.gz")


def test_quem_nunca_existiu_e_none_e_nao_pergunta_a_ninguem(acervo, monkeypatch):
    raiz, nuvem = acervo
    _ciclo(raiz, nuvem)
    monkeypatch.setattr(A, "obter", lambda *a, **k: pytest.fail("não era para procurar no frio"))
    assert T.ler_lateral(raiz / FRIO / "sei_9.bbbb.e4.json") is None
    assert T.ler_lateral(raiz / VIVO / "sei_9.bbbb.e4.json") is None
    with pytest.raises(FileNotFoundError):
        T.corpo_lateral(str(raiz / FRIO / "sei_9.bbbb.e4.json"))


def test_guardado_que_nao_volta_e_indisponivel_e_o_job_espera(acervo, monkeypatch):
    from compliance_agent.aplicacao.estagios import fatos as F
    raiz, nuvem = acervo
    _ciclo(raiz, nuvem)
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: (False, "HD desligado"))
    p = raiz / FRIO / "sei_1.aaaa.e4.json"
    with pytest.raises(A.Indisponivel):
        A.obter(p, restaurar=True)
    assert issubclass(T.TextoIndisponivel, Adiado) and not issubclass(T.TextoIndisponivel, OSError)
    for ler in (lambda: T.ler_lateral(p), lambda: T.corpo_lateral(str(p)),
                lambda: F._texto_gravado({"parametros": {"lateral": str(p), "lateral_sha": "x"}}, "E4")):
        with pytest.raises(T.TextoIndisponivel):
            ler()


def test_volta_a_versao_mais_nova_e_nunca_a_velha_do_vizinho(acervo, monkeypatch):
    raiz, nuvem = acervo
    _ciclo(raiz, nuvem)
    novo = raiz / FRIO / "sei_0.aaaa.e4.json"
    novo.write_text('{"v": 2}')                                   # relido depois de o processo ter saído
    monkeypatch.setattr(A, "agora", lambda: "2099-01-01T00:00:00")
    _ciclo(raiz, nuvem)
    assert not novo.exists()
    assert T.ler_lateral(raiz / FRIO / "sei_1.aaaa.e4.json") and not novo.exists()     # o velho do pacote 1 não entra
    assert T.ler_lateral(novo)[0] == {"v": 2}
    novo.unlink()
    baixar = nuvem.baixar
    monkeypatch.setattr(nuvem, "baixar", lambda r, *a, **k: (False, "x") if _mais_novo(r) else baixar(r, *a, **k))
    with pytest.raises(T.TextoIndisponivel):                      # o pacote novo não veio: a versão velha não serve
        T.ler_lateral(novo)


def _mais_novo(url):
    con = A.conectar()
    chave = con.execute("SELECT chave FROM unidades ORDER BY criado_em DESC LIMIT 1").fetchone()[0]
    return url.endswith(chave)


def test_fila_sem_resposta_nenhum_texto_sai_e_o_ciclo_segue(acervo, monkeypatch):
    raiz, nuvem = acervo
    monkeypatch.setattr(Z, "pastas_com_job", lambda: None)
    r = _ciclo(raiz, nuvem)
    assert r["status"] == "ok" and len(_nomes(raiz / FRIO)) == 3


def test_job_que_entra_na_fila_durante_o_envio_segura_o_texto(acervo, monkeypatch):
    raiz, nuvem = acervo
    enviar = Z.enviar

    def depois(c):
        enviar(c)
        monkeypatch.setattr(Z, "pastas_com_job", lambda: {FRIO})
    monkeypatch.setattr(Z, "enviar", depois)
    _ciclo(raiz, nuvem)
    assert len(_nomes(raiz / FRIO)) == 3


def test_texto_regravado_na_hora_de_apagar_fica(acervo, monkeypatch):
    raiz, nuvem = acervo
    alvo = raiz / FRIO / "sei_0.aaaa.e4.json"
    anotar = T.anotar_no_frio

    def outro_no_grava(pasta, nomes):
        anotar(pasta, nomes)
        if nomes == [alvo.name]:
            alvo.write_text('{"v": 2}')
    monkeypatch.setattr(T, "anotar_no_frio", outro_no_grava)
    _ciclo(raiz, nuvem)
    assert _nomes(raiz / FRIO) == [alvo.name] and alvo.read_text() == '{"v": 2}'
    assert not list((raiz / FRIO).glob("*.saindo"))


def test_disco_cheio_nao_encurta_os_7_dias_do_texto(monkeypatch):
    monkeypatch.delenv("JFN_ZELADOR_TEXTO", raising=False)
    assert not any(r.classe == "sei_texto" for r in Z.perfis()["vm2"].raizes)      # desligada até os 4 nós terem o código
    monkeypatch.setenv("JFN_ZELADOR_TEXTO", "1")
    r = next(r for r in Z.perfis()["vm2"].raizes if r.classe == "sei_texto")
    assert (r.idade_dias, Z.idade_minima(r, 99.0, 60.0), r.relido, r.parcial) == (7, 7, True, False)
    assert not any(x.classe == "sei_texto" for n in ("vm1", "vm3", "itcampo") for x in Z.perfis()[n].raizes)


def test_pastas_com_job_le_processo_e_ref_e_fila_fora_e_none(monkeypatch):
    from compliance_agent.fluxo import fila

    class Con:
        def execute(self, sql, args):
            assert "'ref'" in sql and set(args[0]) >= {"fatos", "periciar", "conferir", "confirmar_ocr", "ocr", "texto", "arquivar"}
            return self

        def fetchall(self):
            return [("070002/021988/2025",), ("SEI-270090/000112/2023",), (None,)]

        def close(self):
            pass
    monkeypatch.setattr(fila, "conectar", lambda: Con())
    assert Z.pastas_com_job() == {FRIO, VIVO}
    monkeypatch.setattr(fila, "conectar", lambda: (_ for _ in ()).throw(RuntimeError("PG fora")))
    assert Z.pastas_com_job() is None


# ── outro nó: o texto mora na VM-2 ──────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def outro_no(tmp_path, monkeypatch):
    """`vm2` = pasta que faz de VM-2; o ssh falso é quem repõe o texto lá."""
    vm2, aqui = tmp_path / "vm2", tmp_path / "aqui"
    (vm2 / FRIO).mkdir(parents=True)
    estado = {"no_ar": True, "repoe": True, "ssh": 0}
    monkeypatch.setenv(T.ENV_RAIZ_TEXTO, str(aqui))
    monkeypatch.setenv("JFN_NO", "itcampo")
    monkeypatch.setenv("JFN_TEXTO_ESPELHO", "vm2-ts:JFN-worker/data/sei_texto")

    def rodar(cmd, **_k):
        def sai(rc):
            return subprocess.CompletedProcess(cmd, rc, "", "")
        if not estado["no_ar"]:
            return sai(255)
        if cmd[0] == "ssh":
            estado["ssh"] += 1
            assert cmd[-1].startswith("cd JFN-worker && ") and f"data/sei_texto/{FRIO}/" in cmd[-1] and "--restaurar" in cmd[-1]
            if not estado["repoe"]:
                return sai(1)
            (vm2 / FRIO / "a.e4.json").write_text('{"v": 1}')
            return sai(0)
        origem = vm2 / cmd[-2].split("/data/sei_texto/")[1]
        if not origem.exists():
            return sai(23)
        Path(cmd[-1]).write_bytes(origem.read_bytes())
        return sai(0)
    monkeypatch.setattr(T.subprocess, "run", rodar)
    return aqui / FRIO / "a.e4.json", vm2 / FRIO, estado


def test_outro_no_pede_a_vm2_que_reponha_e_traz(outro_no):
    p, vm2, estado = outro_no
    T.anotar_no_frio(vm2, ["a.e4.json"])
    assert T.ler_lateral(p)[0] == {"v": 1} and estado["ssh"] == 1


def test_outro_no_sem_anotacao_e_ausente_de_verdade(outro_no):
    p, _, estado = outro_no
    assert T.ler_lateral(p) is None and estado["ssh"] == 0


@pytest.mark.parametrize("falha", ["no_ar", "repoe"])
def test_outro_no_sem_resposta_e_indisponivel(outro_no, falha):
    p, vm2, estado = outro_no
    T.anotar_no_frio(vm2, ["a.e4.json"])
    estado[falha] = False
    with pytest.raises(T.TextoIndisponivel):
        T.ler_lateral(p)


def test_copia_velha_aqui_e_a_certa_no_frio(outro_no):
    p, vm2, estado = outro_no
    T.anotar_no_frio(vm2, ["a.e4.json"])
    p.parent.mkdir(parents=True)
    p.write_text('{"v": 0}')
    assert T.renovar_lateral(p, T.sha256_bytes(b'{"v": 1}'))[0] == {"v": 1} and estado["ssh"] == 1
    assert T.renovar_lateral(p, "0" * 64) is None                      # o espelho tem, mas é outra versão


# ── leitores que abriam o arquivo direto ────────────────────────────────────────────────────────────────────
class _PG:
    def __init__(self, linhas):
        self.linhas = linhas

    def execute(self, sql, *_a):
        self.sql = sql
        return self

    def fetchall(self):
        return self.linhas[0] if "julgamento_sei j" in self.sql or len(self.linhas) == 1 else self.linhas[1]


def test_leitores_trazem_do_frio_e_nao_julgam_com_peca_faltando(acervo, monkeypatch, capsys):
    from compliance_agent.editais import julgamento_sei as J
    from tools import leitura_certame as L
    raiz, nuvem = acervo
    p = raiz / FRIO / "sei_1.aaaa.e4.json"
    monkeypatch.setattr(L.SS, "e_tela", lambda t: True)
    telas = _PG([[(FRIO, "sei:1", str(p), "texto_nativo"), (VIVO, "sei:1", str(raiz / VIVO / p.name), "texto_nativo")]])
    julg = _PG([[(FRIO, 1)], [("sei:1", "Ata (1)", 1, "texto_nativo", str(p))]])
    _ciclo(raiz, nuvem)
    baixar = nuvem.baixar
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: (False, "HD desligado"))
    assert list(L.telas_do_acervo(telas)) == [VIVO]
    n = J.ler(julg)
    assert n["sem julgamento"] == 0 and n["no frio, não voltou"] == 1 and "UPDATE" not in julg.sql
    monkeypatch.setattr(nuvem, "baixar", baixar)
    assert set(L.telas_do_acervo(telas)) == {FRIO, VIVO}
    assert J._pecas(_PG([julg.linhas[1]]), FRIO) == [("sei:1", "Ata (1)", f"{FRIO} 1")]


@pytest.mark.parametrize("modulo", ["pessoas_tac", "assina_pela_empresa"])
def test_varreduras_contam_o_que_nao_voltou_e_seguem(modulo, monkeypatch):
    import contextlib
    import importlib
    M = importlib.import_module(f"compliance_agent.{modulo}")

    class Con:
        def execute(self, sql, *_a):
            self.linhas = [] if "_lido" in sql.split("WHERE")[0] else [(FRIO, "sei:1", "x.json", "s")]
            return self

        def __iter__(self):
            return iter(self.linhas)

        def fetchall(self):
            return self.linhas

        def transaction(self):
            return contextlib.nullcontext()

        def cursor(self):
            return contextlib.nullcontext(self)

        def executemany(self, *_a):
            pass

    def frio(_c):
        raise T.TextoIndisponivel("HD desligado")
    monkeypatch.setattr(T, "corpo_lateral", frio)
    r = M.ler(Con())
    assert r["ausentes"] == 1 and r["lidos"] == 0


def test_planilha_remontada_que_saiu_ainda_e_encontrada(acervo):
    from compliance_agent.aplicacao.estagios import fatos as F
    raiz, nuvem = acervo
    t = "linha | 1"
    e4 = T.caminho_lateral("070002/021988/2025", "sei:7", "c" * 64, "e4")
    e4.write_text(json.dumps({"paginas": [{"texto": t}]}))
    T._lateral_da_planilha(e4).write_text(json.dumps({"texto": "TABELA", "texto_sha": T.sha256_texto(t)}))
    _ciclo(raiz, nuvem)
    assert not e4.exists() and T.existe_lateral(T._lateral_da_planilha(e4)) and not T.existe_lateral(e4.with_name("nao.json"))
    sha = F._sha(F.normalizar_texto(t, "Planilha")[0])
    assert T.planilha_do_documento("070002/021988/2025", "sei:7", "Planilha", sha) == "TABELA"


def test_pacote_gz_so_para_texto(tmp_path):
    f = tmp_path / "p" / "a.json"
    f.parent.mkdir()
    f.write_text("x" * 100_000)
    u = A.unidade_pacote(f.parent, [f], "sei_texto", tmp_path / "t", "c", gz=True)
    v = A.unidade_pacote(f.parent, [f], "sei_cache", tmp_path / "t", "c")
    assert u.chave.endswith(".tar.gz") and v.chave.endswith(".tar") and u.bytes < v.bytes / 10
