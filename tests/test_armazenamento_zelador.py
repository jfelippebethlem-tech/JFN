"""Travas do armazenamento/zelador — controle POSITIVO e NEGATIVO de cada uma (dono: "sem margem pra erro").

Um rclone falso guarda os "objetos" numa pasta; variantes dele mentem (devolvem ok sem gravar, corrompem,
caem) para provar que nada é apagado sem a cópia exigida conferida por hash NO MESMO ciclo.
"""
from __future__ import annotations

import time
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from compliance_agent import armazenamento as A
from tools.zelador import zelador as Z


class NuvemFalsa(A.Rclone):
    """`uso_extra`: bytes que cada remoto "já tem" além do que esta nuvem gravou (para encher até o teto)."""
    def __init__(self, base: Path, mentir_envio=(), corromper=(), fora=(), uso_extra=None):
        super().__init__()
        self.base, self.mentir, self.corromper, self.fora = base, set(mentir_envio), set(corromper), set(fora)
        self.uso_extra = dict(uso_extra or {})

    def _run(self, args, timeout=None):
        """25/12/2026: o que esta classe não cobria caía no rclone DE VERDADE — `cleanup` no B2 de produção a cada rodada."""
        return subprocess.CompletedProcess(args, 0 if args[0] == "cleanup" else 1, "", "nuvem falsa: sem rclone")

    def versao(self):
        return "rclone v-falso"

    def medir_uso(self, nome):
        raiz = self._p(A.NUVENS["remotos"][nome]["raiz"])
        usado = sum(f.stat().st_size for f in raiz.rglob("*") if f.is_file()) if raiz.exists() else 0
        return {"usado": float(usado + self.uso_extra.get(nome, 0)), "total": 20e9, "como": "falso"}

    def _p(self, remoto: str) -> Path:
        return self.base / remoto.replace(":", "/")

    def _dest(self, remoto: str) -> str:
        for d, b in A.DESTINOS.items():
            if remoto.startswith(b):
                return d
        return "indice"

    def enviar(self, local, remoto, substitui=0, sem_comparar=False):
        d = self._dest(remoto)
        if d in self.fora:
            return False, "caiu"
        if d in self.mentir:
            return True, ""                       # rc=0 e nada gravado
        p = self._p(remoto)
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local, p)
        if self.orcamento is not None and A.nome_remoto(remoto):          # como o Rclone real: soma o enviado
            self.orcamento.somar_uso(A.nome_remoto(remoto), p.stat().st_size - substitui)
        if d in self.corromper:
            with open(p, "ab") as f:
                f.write(b"X")
        return True, ""

    def baixar(self, remoto, local, nbytes=0, amostra=False):
        nome, motivo = self._gate("baixar", remoto, nbytes, amostra=amostra)     # o pré-voo de verdade
        if motivo:
            return False, motivo
        p = self._p(remoto)
        if not p.exists():
            return False, "não existe"
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, local)
        self._registrar(nome, "baixar", subprocess.CompletedProcess([], 0, "", ""), p.stat().st_size, amostra=amostra)
        return True, ""

    def stat(self, remoto):
        p = self._p(remoto)
        if not p.exists():
            return None
        h = hashlib.md5(p.read_bytes()).hexdigest()
        return {"Size": p.stat().st_size, "Hashes": {"md5": h}}

    def hash_baixando(self, remoto, tipo="md5", nbytes=0):
        p = self._p(remoto)
        return hashlib.md5(p.read_bytes()).hexdigest() if p.exists() else None

    def acessivel(self, base):
        return self._dest(base) not in self.fora

    def listar(self, base, hash=True):
        return []


@pytest.fixture()
def amb(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "_tmp_base", lambda: str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(Z, "ESTADO", tmp_path / "estado")
    monkeypatch.setattr(A, "cache_frio", lambda: tmp_path / "cache")
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "outros")
    monkeypatch.setattr(A, "caminho_consumo", lambda: tmp_path / "consumo.json")
    monkeypatch.setattr(Z, "idade_dias", lambda p: 999.0)
    monkeypatch.setattr(Z, "_ABERTOS", set())
    monkeypatch.setattr(Z, "abertos_agora", lambda: set())
    monkeypatch.setenv("JFN_MAQUINA", "teste")
    raiz = tmp_path / "dados" / "vm2_quarentena"
    for proc in ("integra_070002_021988_2025", "integra_270090_000112_2023"):
        (raiz / proc).mkdir(parents=True)
        for i in range(3):
            (raiz / proc / f"{i:03d}.pdf").write_bytes(os.urandom(2048))
    return tmp_path, raiz


def _perfil(raiz, classe="quarentena"):
    return Z.Perfil("teste", raizes=[Z.Raiz(raiz, classe, idade_dias=1)], aviso_disco_pct=101)


def _arquivos(raiz):
    return sorted(p for p in raiz.rglob("*") if p.is_file())


# ── exclusão explícita ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("caminho", [
    "/home/ubuntu/JFN/data/compliance.db", "/home/ubuntu/JFN/data/pcrj.db", "/home/ubuntu/JFN/data/receita_estab.db",
    "/home/ubuntu/JFN/data/territorio.db", "/home/ubuntu/JFN/.env", "/home/ubuntu/JFN/data/x.db-wal",
    "/home/ubuntu/JFN/data/x.db-shm", "/home/ubuntu/.config/rclone/rclone.conf", "/home/ubuntu/JFN-test/a.pdf",
    "/mnt/c/up/v69/frame.png", "/home/ubuntu/JFN/.git/objects/ab", "/home/ubuntu/JFN/tools/x.py",
    "/home/ubuntu/JFN/.claude/worktrees/storage/a.pdf", "/home/ubuntu/JFN/data/armazenamento_indice.db",
])
def test_exclusao_explicita_barra(caminho):
    assert Z.proibido(Path(caminho)) is not None


@pytest.mark.parametrize("caminho", [
    "/home/ubuntu/JFN/data/vm2_quarentena/integras-1/integra_1/001.pdf",
    "/home/ubuntu/arquivo_frio/sei_cache/integra_X/002.pdf",
    "/home/ubuntu/backups/compliance-20261116.db.gz",
])
def test_exclusao_nao_barra_o_que_e_frio(caminho):
    assert Z.proibido(Path(caminho)) is None


def test_pode_sair_travas(tmp_path, monkeypatch):
    f = tmp_path / "a.pdf"
    f.write_bytes(b"x")
    monkeypatch.setattr(Z, "idade_dias", lambda p: 10.0)
    assert Z.pode_sair(f, 7, checar_aberto=lambda p: False) is None              # positivo
    assert "menos de" in Z.pode_sair(f, 30, checar_aberto=lambda p: False)       # recente
    assert "aberto" in Z.pode_sair(f, 7, checar_aberto=lambda p: True)           # aberto
    assert "fila" in Z.pode_sair(f, 7, {"a.pdf"}, "a.pdf", checar_aberto=lambda p: False)
    ln = tmp_path / "l.pdf"
    ln.symlink_to(f)
    assert "regular" in Z.pode_sair(ln, 7, checar_aberto=lambda p: False)


def test_fila_velha_ou_ausente_e_falha(tmp_path):
    assert Z._ler_fila([tmp_path / "nao_existe.txt"]) is None
    f = tmp_path / "fila.txt"
    f.write_text("integra_X/001.pdf\n")
    assert Z._ler_fila([f]) == {"integra_X/001.pdf"}
    os.utime(f, (0, 0))
    assert Z._ler_fila([f]) is None


# ── a trava central: cópias conferidas NESTE ciclo ────────────────────────────────────────────────────────
def test_guardar_positivo_apaga_so_com_copia_conferida(amb):
    tmp, raiz = amb
    f = _arquivos(raiz)[0]
    r = A.guardar(f, "quarentena", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar())
    assert r["copias"] == {"gdrive": "ok"} and r["apagado"] and not f.exists()


def test_rclone_diz_ok_mas_nao_gravou_nao_apaga(amb):
    tmp, raiz = amb
    f = _arquivos(raiz)[0]
    r = A.guardar(f, "quarentena", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", mentir_envio={"gdrive"}),
                  con=A.conectar())
    assert r["copias"]["gdrive"] == "sumida" and not r["apagado"] and f.exists()


def test_copia_corrompida_nao_apaga(amb):
    tmp, raiz = amb
    f = _arquivos(raiz)[0]
    r = A.guardar(f, "quarentena", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", corromper={"gdrive"}),
                  con=A.conectar())
    assert r["copias"]["gdrive"] == "divergente" and f.exists()


def test_insubstituivel_exige_dois_provedores(amb):
    tmp, raiz = amb
    segunda = A.POLITICA["insubstituivel"][1]
    f = _arquivos(raiz)[0]
    r = A.guardar(f, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", fora=set(segunda)),
                  con=A.conectar())
    assert r["copias"]["gdrive"] == "ok" and not A.copias_ok(r["copias"]) & set(segunda) and f.exists()
    g = _arquivos(raiz)[1]
    r = A.guardar(g, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar())
    assert r["copias"] == {"gdrive": "ok", segunda[0]: "ok"} and not g.exists()


def test_backup_com_drive_recusando_vai_ao_hd2_no_lugar_do_principal(amb, monkeypatch):
    """Dono 15/12/2026 («1 pode fazer»): o Drive devolvia «tráfego incomum» no envio do backup e o fluxo refazia o
    snapshot inteiro até 7×/dia. O HD2 ocupa a vaga do principal NESTA geração; a 2ª cópia segue noutro remoto."""
    tmp, raiz = amb
    monkeypatch.setenv("JFN_MAQUINA", "vm1")
    A.configurar()
    segunda = [n for n in A.POLITICA["insubstituivel"][1] if n != "hd2"]
    f = _arquivos(raiz)[0]
    r = A.guardar(f, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", mentir_envio={"gdrive"}),
                  con=A.conectar(), reserva_principal="hd2")
    assert r["copias"]["gdrive"] == "sumida" and r["copias"]["hd2"] == "ok"
    assert r["copias"][segunda[0]] == "ok" and r["apagado"] and not f.exists()
    monkeypatch.undo()
    A.configurar()                                    # devolve a config do nó de teste aos outros testes


def test_reserva_nao_conta_duas_vezes_nem_sem_pedido(amb, monkeypatch):
    """Sem 2ª cópia noutro remoto, o HD2 sozinho não libera o local; e sem `reserva_principal` nada muda."""
    tmp, raiz = amb
    monkeypatch.setenv("JFN_MAQUINA", "vm1")
    A.configurar()
    fora = {n for n in A.POLITICA["insubstituivel"][1] if n != "hd2"}
    f, g = _arquivos(raiz)[:2]
    r = A.guardar(f, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", mentir_envio={"gdrive"}, fora=fora),
                  con=A.conectar(), reserva_principal="hd2")
    assert r["copias"].get("hd2") == "ok" and not r["apagado"] and f.exists()
    r = A.guardar(g, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", mentir_envio={"gdrive"}),
                  con=A.conectar())
    assert "hd2" not in r["copias"] and not r["apagado"] and g.exists()
    monkeypatch.undo()
    A.configurar()


def test_segunda_copia_vai_para_a_que_couber(amb):
    """Dono 21/11: insubstituível = Drive + B2 OU R2 — a que couber. B2 no teto → R2; B2 caiu → R2."""
    tmp, raiz = amb
    b2 = A.NUVENS["remotos"]["b2"]
    cheio = b2["armazenamento_gb"] * 1e9 - A.folga_bytes(b2, b2["armazenamento_gb"] * 1e9)
    f, g = _arquivos(raiz)[:2]
    r = A.guardar(f, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", uso_extra={"b2": cheio}),
                  con=A.conectar())
    assert r["copias"] == {"gdrive": "ok", "r2": "ok"} and r["apagado"]
    r = A.guardar(g, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", fora={"b2"}), con=A.conectar())
    assert r["copias"] == {"gdrive": "ok", "b2": "sumida", "r2": "ok"} and r["apagado"]


def test_nenhuma_segunda_copia_cabe_recusa_e_nao_apaga(amb):
    tmp, raiz = amb
    cheios = {n: 2e12 for n in A.POLITICA["insubstituivel"][1]}
    f = _arquivos(raiz)[0]
    nuvem = NuvemFalsa(tmp / "nuvem", uso_extra=cheios)
    r = A.guardar(f, "backup_db", apagar_local=True, rc=nuvem, con=A.conectar())
    assert r["copias"]["|".join(A.POLITICA["insubstituivel"][1])] == "recusado" and f.exists()
    assert nuvem.orcamento.recusas


def test_conferencia_de_ciclo_anterior_nao_vale(amb):
    tmp, raiz = amb
    con = A.conectar()
    u = A.unidade_arquivo(_arquivos(raiz)[0], "quarentena")
    A.enviar_unidade(con, NuvemFalsa(tmp / "nuvem"), u, "ciclo-1")
    assert A.liberado_para_apagar(con, u.chave, "ciclo-1")
    assert not A.liberado_para_apagar(con, u.chave, "ciclo-2")


# ── o ciclo inteiro ───────────────────────────────────────────────────────────────────────────────────────
def test_aplicar_sem_ensaio_e_recusado(amb):
    tmp, raiz = amb
    with pytest.raises(SystemExit):
        Z.rodar(_perfil(raiz), aplicar=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)


def test_ensaio_nao_sobe_nem_apaga(amb):
    tmp, raiz = amb
    antes = _arquivos(raiz)
    rel = Z.rodar(_perfil(raiz), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(),
                  avisar_fn=lambda t: True)
    assert rel["status"] == "ok" and rel["candidatos"] == 2 and _arquivos(raiz) == antes
    assert not (tmp / "nuvem").exists()


def test_ciclo_completo_libera_journal_antes_e_recupera(amb):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    conteudo = {str(p): p.read_bytes() for p in _arquivos(raiz)}
    con = A.conectar()
    Z.rodar(_perfil(raiz), aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    rel = Z.rodar(_perfil(raiz), aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert rel["status"] == "ok" and rel["enviados"] == 2 and _arquivos(raiz) == []
    apagados = [r["alvo"] for r in con.execute("SELECT alvo FROM journal WHERE acao='apagar_local'")]
    assert sorted(apagados) == sorted(conteudo)                       # uma linha por arquivo, gravada antes
    alvo = sorted(conteudo)[0]
    assert A.obter(alvo, rc=nuvem).read_bytes() == conteudo[alvo]     # volta e confere
    assert A.obter(alvo, restaurar=True, rc=nuvem) == Path(alvo) and Path(alvo).read_bytes() == conteudo[alvo]
    assert any(r["chave"].startswith("teste/") for r in A.onde("070002/021988/2025"))


@pytest.mark.parametrize("nuvem_kw", [{"fora": {"gdrive"}}, {"mentir_envio": {"gdrive"}}, {"corromper": {"gdrive"}}])
def test_qualquer_falha_aborta_sem_apagar_e_avisa(amb, nuvem_kw):
    tmp, raiz = amb
    con = A.conectar()
    Z.rodar(_perfil(raiz), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    avisos = []
    antes = _arquivos(raiz)
    rel = Z.rodar(_perfil(raiz), aplicar=True, rc=NuvemFalsa(tmp / "nuvem", **nuvem_kw), con=con,
                  avisar_fn=lambda t: avisos.append(t) or True)
    assert rel["status"] == "abortado" and _arquivos(raiz) == antes and rel["liberado_gb"] == 0
    assert avisos and "ESCALADO" in avisos[0]


def test_recuperacao_que_falha_aborta_o_ciclo(amb):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    con = A.conectar()
    A.guardar(_arquivos(raiz)[0], "quarentena", rc=nuvem, con=con)   # uma cópia antiga, sem apagar
    assert Z.rodar(_perfil(raiz), aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)["status"] == "ok"
    for p in (tmp / "nuvem").rglob("*"):                               # depois, a nuvem estraga o objeto
        if p.is_file():
            p.write_bytes(b"estragado")
    ensaio = Z.rodar(_perfil(raiz), aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert ensaio["status"] == "abortado"                              # o ensaio também enxerga
    antes = _arquivos(raiz)
    rel = Z.rodar(_perfil(raiz), aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert rel["status"] == "abortado" and any("recuperação" in f for f in rel["falhas"])
    assert _arquivos(raiz) == antes


def test_arquivo_aberto_segura_a_pasta(amb, monkeypatch):
    tmp, raiz = amb
    preso = _arquivos(raiz)[0]
    monkeypatch.setattr(Z, "_ABERTOS", {str(preso)})
    monkeypatch.setattr(Z, "abertos_agora", lambda: {str(preso)})
    con = A.conectar()
    Z.rodar(_perfil(raiz), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    rel = Z.rodar(_perfil(raiz), aplicar=True, rc=NuvemFalsa(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    assert preso.exists() and all(p.parent == preso.parent for p in _arquivos(raiz))
    assert rel["recusados"].get("aberto por algum processo") == 1


def test_teto_do_ciclo(amb):
    tmp, raiz = amb
    rel = Z.rodar(Z.Perfil("teste", raizes=[Z.Raiz(raiz, "quarentena", idade_dias=1)], teto_gb=7000 / 1e9,
                           aviso_disco_pct=101), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(),
                  avisar_fn=lambda t: True)
    assert rel["candidatos"] == 1 and rel["recusados"].get("teto do ciclo") == 1


def test_obter_com_nuvem_corrompida_nao_entrega_lixo(amb):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    f = _arquivos(raiz)[0]
    alvo = str(f)
    A.guardar(f, "quarentena", apagar_local=True, rc=nuvem, con=A.conectar())
    for p in (tmp / "nuvem").rglob("*"):
        if p.is_file():
            p.write_bytes(b"estragado")
    with pytest.raises(FileNotFoundError):
        A.obter(alvo, rc=nuvem)


def test_processo_e_cnpj_extraidos():
    assert A.processo_de("/x/integra_070002_021988_2025/001.pdf") == "070002/021988/2025"
    assert A.cnpj_de("fornecedor_12345678000199.json") == "12345678000199"
    assert A.processo_de("sem processo") is None


def test_perfil_de_teste_nunca_toca_navegador_real(amb, monkeypatch):
    tmp, raiz = amb
    def explode():
        raise AssertionError("navegadores_sem_dono chamado fora de perfil real")
    monkeypatch.setattr(Z, "navegadores_sem_dono", explode)
    con = A.conectar()
    Z.rodar(_perfil(raiz), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    Z.rodar(_perfil(raiz), aplicar=True, rc=NuvemFalsa(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    assert Z.perfis()["vm1"].limpar_navegadores and not _perfil(raiz).limpar_navegadores


def test_so_backup_sobe_nao_apaga_e_nao_resobe(amb):
    tmp, raiz = amb
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, so_backup=True)], aviso_disco_pct=101)
    nuvem = NuvemFalsa(tmp / "nuvem")
    con = A.conectar()
    antes = _arquivos(raiz)
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    r1 = Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert r1["enviados"] == 2 and _arquivos(raiz) == antes                 # subiu, nada apagado
    r2 = Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert r2["enviados"] == 0 and r2["recusados"].get("já na nuvem (só backup)") == 2
    (raiz / "integra_070002_021988_2025" / "009.pdf").write_bytes(b"novo")  # pasta mudou → sobe de novo
    r3 = Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert r3["enviados"] == 1


def test_vigiar_avisa_abortado_e_parado_uma_vez(amb, monkeypatch):
    import datetime as dt
    tmp, raiz = amb
    (tmp / "outros").mkdir()
    con = A.conectar(tmp / "outros" / "vm2.db")
    velho = (dt.datetime.now() - dt.timedelta(days=45)).isoformat(timespec="seconds")
    con.execute("INSERT INTO ciclos VALUES('vm2-x','vm2','vm2','aplicar',?,?, 'abortado', ?)",
                (velho, velho, '{"disco_pct_depois": 91, "falhas": ["destino inacessível: gdrive"]}'))
    con.commit()
    con.execute("PRAGMA journal_mode=DELETE")                       # a cópia de outra máquina chega sem diário ao lado
    ditos = []
    Z.ESTADO.mkdir(parents=True, exist_ok=True)
    Z.vigiar_outros(avisar_fn=ditos.append)
    assert len(ditos) == 2 and "ABORTADO" in ditos[0] and "não roda" in ditos[1]
    Z.vigiar_outros(avisar_fn=ditos.append)
    assert len(ditos) == 2                                    # não repete


def test_reenvio_vira_reconferencia_e_libera(amb):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    con = A.conectar()
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "quarentena", idade_dias=1)], aviso_disco_pct=101)
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    # ciclo anterior subiu mas morreu antes de apagar: simula com o envio direto
    c = Z.Ciclo(perfil, True, nuvem, con, 40, id="morto")
    Z.coletar(c)
    Z.enviar(c)
    assert len(c.enviados) == 2 and len(_arquivos(raiz)) == 6
    objetos = sorted((tmp / "nuvem").rglob("*.tar"))
    rel = Z.rodar(perfil, aplicar=True, rc=NuvemFalsa(tmp / "nuvem", mentir_envio={"gdrive"}), con=con,
                  avisar_fn=lambda t: True)          # um envio de verdade "mentiria"; reconferir não envia
    assert rel["status"] == "ok" and _arquivos(raiz) == []
    assert sorted((tmp / "nuvem").rglob("*.tar")) == objetos


def test_reconferencia_que_falha_nao_apaga(amb):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    con = A.conectar()
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "quarentena", idade_dias=1)], aviso_disco_pct=101)
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    c = Z.Ciclo(perfil, True, nuvem, con, 40, id="morto")
    Z.coletar(c)
    Z.enviar(c)
    for p in (tmp / "nuvem").rglob("*.tar"):
        p.unlink()                                   # a nuvem perdeu os pacotes
    rel = Z.rodar(perfil, aplicar=True, rc=NuvemFalsa(tmp / "nuvem", mentir_envio={"gdrive"}), con=con,
                  avisar_fn=lambda t: True)
    assert rel["status"] == "abortado" and len(_arquivos(raiz)) == 6


def test_indice_que_nao_sobe_antes_de_liberar_nao_apaga(amb):
    tmp, raiz = amb
    con = A.conectar()

    class SemIndice(NuvemFalsa):
        def enviar(self, local, remoto):
            if "/indice" in remoto or remoto.startswith("gdrive:indice"):
                return True, ""                     # "ok" sem gravar o índice
            return super().enviar(local, remoto)

    Z.rodar(_perfil(raiz), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    antes = _arquivos(raiz)
    rel = Z.rodar(_perfil(raiz), aplicar=True, rc=SemIndice(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    assert rel["status"] == "abortado" and _arquivos(raiz) == antes


# ── pré-voo por nuvem: limites GRÁTIS da config, controle positivo (no limite passa) e negativo (acima recusa) ──
class RcloneDeMentira(A.Rclone):
    """O Rclone de verdade (pré-voo, contador, recusa), só o PROCESSO é falso: `_run` responde como o rclone."""

    def __init__(self, uso=None, stderr_copyto="", rc_copyto=0):
        super().__init__(binario="rclone-de-mentira")
        self.uso_fake = dict(uso or {})
        self.stderr_copyto, self.rc_copyto = stderr_copyto, rc_copyto
        self.chamadas = []

    def _run(self, args, timeout=None):
        self.chamadas.append(args)
        cp = subprocess.CompletedProcess
        nome = str(args[-1]).split(":", 1)[0]
        if args[0] == "size":
            return cp(args, 0, json.dumps({"count": 10, "bytes": self.uso_fake.get(nome, 0)}), "")
        if args[0] == "about":
            return cp(args, 0, json.dumps({"total": 20e9, "free": 20e9 - self.uso_fake.get(nome, 0)}), "")
        if args[0] == "copyto":
            if self.rc_copyto == 0 and ":" not in str(args[2]):
                Path(args[2]).write_bytes(b"x")
            return cp(args, self.rc_copyto, "", self.stderr_copyto)
        if args[0] == "lsjson":
            return cp(args, 0, json.dumps({"Size": 1, "Hashes": {}}), "")
        return cp(args, 0, "", "")


def _partilha(maq="vm1"):
    return A.NUVENS["partilha_por_maquina"][maq]


def _rc(tmp_path, **kw):
    rc = RcloneDeMentira(**kw)
    rc.orcamento = A.Orcamento(caminho=tmp_path / "consumo.json", maq="vm1")
    return rc


def _fazer(rc, nome, op, tmp_path):
    alvo = A.NUVENS["remotos"][nome]["frio"] + "/x"
    if op == "baixar":
        return rc.baixar(alvo, tmp_path / "baixado", nbytes=1000)[0]
    if op == "stat":
        return rc.stat(alvo) is not None
    return rc.acessivel(alvo)


@pytest.mark.parametrize("nome,chave,op", [
    ("b2", "download_bytes_dia", "baixar"), ("b2", "classe_b_dia", "stat"), ("b2", "classe_c_dia", "acessivel"),
    ("r2", "classe_a_mes", "acessivel"), ("r2", "classe_b_mes", "stat"), ("mega", "download_bytes_dia", "baixar"),
])
def test_limite_de_operacao_passa_no_limite_e_recusa_acima(tmp_path, nome, chave, op):
    rc = _rc(tmp_path)
    contador, _ = chave.rsplit("_", 1)
    teto = A.NUVENS["remotos"][nome]["limites"][chave] * _partilha()
    pedido = A.custo_operacao(A.NUVENS["remotos"][nome]["tipo"], op, 1000)[contador]
    rc.orcamento.registrar(nome, {contador: teto - pedido})        # depois desta operação: exatamente no teto
    n0 = len(rc.chamadas)
    assert _fazer(rc, nome, op, tmp_path) and len(rc.chamadas) == n0 + 1          # positivo: chegou ao rclone
    assert not _fazer(rc, nome, op, tmp_path) and len(rc.chamadas) == n0 + 1      # negativo: nem chamou
    assert rc.orcamento.recusas and contador in rc.orcamento.recusas[-1]


@pytest.mark.parametrize("nome", ["b2", "r2", "mega"])
def test_armazenamento_passa_ate_o_alvo_e_recusa_acima(tmp_path, nome):
    cfg = A.NUVENS["remotos"][nome]
    total = (cfg.get("armazenamento_gb") or 20) * 1e9                       # MEGA: o que o `about` mediu
    alvo = total - A.folga_bytes(cfg, total)
    rc = _rc(tmp_path, uso={nome: alvo - 1000})
    f = tmp_path / "f.bin"
    f.write_bytes(b"0" * 1000)
    assert rc.enviar(f, cfg["frio"] + "/f.bin")[0]                          # positivo: fecha no alvo
    ok, err = rc.enviar(f, cfg["frio"] + "/g.bin")                         # negativo: 1000 B acima
    assert not ok and err.startswith("RECUSADO") and "alvo" in err


def test_sem_medida_de_uso_nao_sobe(tmp_path):
    class SemMedida(RcloneDeMentira):
        def _run(self, args, timeout=None):
            if args[0] in ("size", "about"):
                return subprocess.CompletedProcess(args, 1, "", "falhou")
            return super()._run(args, timeout)
    rc = SemMedida()
    rc.orcamento = A.Orcamento(caminho=tmp_path / "c.json", maq="vm1")
    f = tmp_path / "f.bin"
    f.write_bytes(b"0")
    ok, err = rc.enviar(f, A.NUVENS["remotos"]["b2"]["frio"] + "/f.bin")
    assert not ok and "não medido" in err
    assert rc.enviar(f, "gdrive:frio/f.bin")[0] is False                    # o principal também é medido


def test_provedor_diz_cap_exceeded_esgota_ate_00h_utc(tmp_path):
    rc = _rc(tmp_path, rc_copyto=1, stderr_copyto="ERROR : 403 download_cap_exceeded")
    alvo = A.NUVENS["remotos"]["b2"]["frio"] + "/x"
    assert not rc.baixar(alvo, tmp_path / "b", nbytes=10)[0]
    assert rc.stat(alvo) is None and "esgotado" in rc.orcamento.recusas[-1]     # nem chama mais o B2 hoje
    est = json.loads((tmp_path / "consumo.json").read_text())
    est["b2"]["esgotado_ate"] = "2000-01-01T00:00:00+00:00"                     # o dia virou
    (tmp_path / "consumo.json").write_text(json.dumps(est))
    assert rc.stat(alvo) is not None                                           # controle positivo


def test_partilha_entre_maquinas(tmp_path):
    lim = A.NUVENS["remotos"]["b2"]["limites"]["download_bytes_dia"]
    for maq in ("vm1", "vm2"):
        o = A.Orcamento(caminho=tmp_path / f"{maq}.json", maq=maq)
        assert o.recusa("b2", {"download_bytes": lim * _partilha(maq)}) is None
        assert o.recusa("b2", {"download_bytes": lim * _partilha(maq) + 1})
    assert sum(A.NUVENS["partilha_por_maquina"].values()) <= 1.0              # somadas, nunca passam do grátis


def test_recuperacao_confere_pela_listagem_e_amostra_do_b2_tem_teto(amb):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem", fora={"r2", "mega"})
    con = A.conectar()
    for f in _arquivos(raiz)[:3]:
        A.guardar(f, "backup_db", rc=nuvem, con=con)                       # gdrive + b2
    res = A.testar_recuperacao(con, nuvem, amostra=3)
    b2 = [r for r in res if r["destino"] == "b2"]
    assert [r["modo"] for r in b2].count("listagem") == 3 and any(r["modo"] == "download" for r in b2)
    assert all(r["ok"] for r in res)
    teto = A.NUVENS["remotos"]["b2"]["amostra_download_mb_dia"] * 1e6 * nuvem.orcamento.partilha()
    nuvem.orcamento.registrar("b2", {"amostra_bytes": teto})                 # a amostra do dia acabou
    res = A.testar_recuperacao(con, nuvem, amostra=3)
    b2 = [r for r in res if r["destino"] == "b2"]
    assert any(r["modo"] == "download adiado" for r in b2) and all(r["ok"] for r in res)
    assert not nuvem.orcamento.recusas                                       # adiado não é recusa escalada
    for p in (tmp / "nuvem" / "b2").rglob("*"):                               # negativo: B2 estragado aparece
        if p.is_file():
            p.write_bytes(b"estragado")
    assert not all(r["ok"] for r in A.testar_recuperacao(con, nuvem, amostra=3) if r["destino"] == "b2")


def test_remoto_novo_entra_so_pela_config(amb, tmp_path_factory):
    tmp, raiz = amb
    cfg = json.loads(A.caminho_config_nuvens().read_text(encoding="utf-8"))
    cfg["remotos"]["nuvem_ficticia"] = {"tipo": "filen", "raiz": "nuvem_ficticia:JFN", "frio": "nuvem_ficticia:JFN/frio",
                               "indice": "nuvem_ficticia:JFN/indice", "medir": "about", "margem_gb": 0.5,
                               "preferencia_download": 4, "limites": {"download_bytes_dia": 1e9}}
    cfg["segunda_copia"] = ["nuvem_ficticia", *cfg["segunda_copia"]]
    novo = tmp_path_factory.mktemp("cfg") / "nuvens.json"
    novo.write_text(json.dumps(cfg), encoding="utf-8")
    try:
        A.configurar(novo)
        assert "nuvem_ficticia" in A.DESTINOS and A.POLITICA["insubstituivel"][1][0] == "nuvem_ficticia"
        f = _arquivos(raiz)[0]
        conteudo = f.read_bytes()
        r = A.guardar(f, "backup_db", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar())
        assert r["copias"] == {"gdrive": "ok", "nuvem_ficticia": "ok"} and r["apagado"]
        assert A.obter(str(f), rc=NuvemFalsa(tmp / "nuvem")).read_bytes() == conteudo
    finally:
        A.configurar()
    assert "nuvem_ficticia" not in A.DESTINOS                                          # controle: sem a config, não existe


def test_ciclo_com_recusa_do_prevoo_escala_e_nao_apaga(amb):
    tmp, raiz = amb
    con = A.conectar()
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "backup_db", idade_dias=1)], aviso_disco_pct=101)
    cheios = {n: 2e12 for n in A.POLITICA["insubstituivel"][1]}
    Z.rodar(perfil, aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=con, avisar_fn=lambda t: True)
    avisos, antes = [], _arquivos(raiz)
    rel = Z.rodar(perfil, aplicar=True, rc=NuvemFalsa(tmp / "nuvem", uso_extra=cheios), con=con,
                  avisar_fn=lambda t: avisos.append(t) or True)
    assert rel["status"] == "abortado" and _arquivos(raiz) == antes and rel["recusas_prevoo"]
    assert avisos and "pré-voo" in avisos[0] and "ESCALADO" in avisos[0]
    assert con.execute("SELECT COUNT(*) FROM journal WHERE acao='recusado_prevoo'").fetchone()[0] >= 1


def test_encher_respeita_alvo_e_prioridade(amb, monkeypatch):
    import sqlite3
    tmp, raiz = amb
    monkeypatch.setattr(A, "HOME", tmp)
    for nome, n in (("a.db", 30000), ("b.db", 30000)):
        c = sqlite3.connect(tmp / nome)
        c.execute("CREATE TABLE t(x)")
        c.execute("INSERT INTO t VALUES(?)", (os.urandom(n),))       # incompressível
        c.commit()
        c.close()
    itens = [{"nome": "a.db", "tipo": "sqlite", "caminho": "a.db", "classe": "backup_db"},
             {"nome": "b.db", "tipo": "sqlite", "caminho": "b.db", "classe": "backup_db"},
             {"nome": "ausente.db", "tipo": "sqlite", "caminho": "nao.db", "classe": "backup_db"}]
    b2 = A.NUVENS["remotos"]["b2"]
    alvo_b2 = b2["armazenamento_gb"] * 1e9 - A.folga_bytes(b2, b2["armazenamento_gb"] * 1e9)
    tam_a = A.snapshot_sqlite_gz(tmp / "a.db", tmp / "medida" / "a.db.gz").stat().st_size   # o .gz real
    nuvem = NuvemFalsa(tmp / "nuvem", uso_extra={"b2": alvo_b2 - tam_a - 1})   # no B2 só cabe o 1º
    con = A.conectar()
    plano = A.encher(con, nuvem, aplicar=False, itens=itens, remotos=["b2", "r2"])
    assert plano[0]["destinos_plano"] == ["gdrive", "r2"] and plano[0]["talvez_comprimido"] == ["b2"]
    assert plano[2]["status"] == "ausente"
    assert not (tmp / "nuvem").exists()                                      # o plano não sobe nada
    feito = A.encher(con, nuvem, aplicar=True, itens=itens, remotos=["b2", "r2"])
    assert A.copias_ok(feito[0]["copias"]) == {"gdrive", "b2", "r2"}
    assert A.copias_ok(feito[1]["copias"]) == {"gdrive", "r2"}               # o 2º não cabe mais no B2
    assert A.obter(str(tmp / "a.db.gz"), rc=nuvem).exists()


class NuvemListavel(NuvemFalsa):
    """Lista de verdade (Path relativo à base, Size, md5) e copia remoto → remoto — para a consolidação."""

    def listar(self, base, hash=True):
        raiz = self._p(base)
        if not raiz.exists():
            return []
        return [{"Path": f.relative_to(raiz).as_posix(), "Size": f.stat().st_size,
                 "Hashes": {"md5": hashlib.md5(f.read_bytes()).hexdigest()}} for f in raiz.rglob("*") if f.is_file()]

    def copiar(self, origem, destino, nbytes):
        d = self._p(destino)
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self._p(origem), d)
        if self._dest(destino) in self.corromper:
            with open(d, "ab") as f:
                f.write(b"X")
        return True, ""

    def copiar_lote(self, origem, destino, itens):
        for rel, n in itens:
            self.copiar(f"{origem}/{rel}", f"{destino}/{rel}", n)
        return True, ""

    def apagar(self, remoto):
        self._p(remoto).unlink()
        return True, ""


def _semear_legado(nuvem, maq="teste"):
    """Um re-obtível (sei_cache) e um insubstituível (backup) iguais no R2 e no B2, como o offload-nuvem.sh fez."""
    objs = {f"{maq}/JFN/data/sei_cache/INTEGRA_070002_021988_2025.pdf": os.urandom(4000),
            f"{maq}/compliance-20260809.db.gz": os.urandom(3000)}
    for rel, dado in objs.items():
        for d in ("r2", "b2"):
            p = nuvem._p(A.url(d, rel))
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(dado)
    return objs


def test_consolidar_legado_so_apaga_reobtivel_com_copia_conferida_pela_listagem(amb):
    tmp, _ = amb
    nuvem = NuvemListavel(tmp / "nuvem")
    objs = _semear_legado(nuvem)
    reob, insub = sorted(objs, key=lambda k: "sei_cache" not in k)
    con = A.conectar()
    ensaio = {r["path"]: r for r in A.consolidar_legado(con, nuvem, aplicar=False)}
    assert ensaio[reob]["gdrive"] == "sumida" and ensaio[reob]["sai"] == []        # ensaio: nada sai
    assert nuvem._p(A.url("r2", reob)).exists()
    feito = {r["path"]: r for r in A.consolidar_legado(con, nuvem, aplicar=True)}
    assert feito[reob]["gdrive"] == "ok" and feito[reob]["sai"] == ["r2", "b2"]
    assert not nuvem._p(A.url("r2", reob)).exists() and not nuvem._p(A.url("b2", reob)).exists()
    assert nuvem._p(A.url("gdrive", reob)).read_bytes() == objs[reob]
    assert feito[insub]["sai"] == [] and nuvem._p(A.url("r2", insub)).exists()     # insubstituível fica
    assert nuvem._p(A.url("b2", insub)).exists() and nuvem._p(A.url("gdrive", insub)).exists()
    acoes = [r["acao"] for r in con.execute("SELECT acao FROM journal WHERE acao='apagar_nuvem'")]
    assert len(acoes) == 2                                                         # journal antes de cada apagar


def test_consolidar_legado_copia_divergente_nao_apaga(amb):
    tmp, _ = amb
    nuvem = NuvemListavel(tmp / "nuvem", corromper={"gdrive"})
    objs = _semear_legado(nuvem)
    reob = next(k for k in objs if "sei_cache" in k)
    feito = {r["path"]: r for r in A.consolidar_legado(A.conectar(), nuvem, aplicar=True)}
    assert feito[reob]["gdrive"] == "divergente" and feito[reob]["sai"] == []
    assert nuvem._p(A.url("r2", reob)).read_bytes() == objs[reob] and nuvem._p(A.url("b2", reob)).exists()


def test_consolidar_legado_so_mexe_no_prefixo_da_maquina(amb):
    tmp, _ = amb
    nuvem = NuvemListavel(tmp / "nuvem")
    _semear_legado(nuvem, maq="outra")
    _semear_legado(nuvem)
    feito = A.consolidar_legado(A.conectar(), nuvem, aplicar=True)
    assert feito and all(r["path"].startswith("teste/") for r in feito)
    assert all(p.exists() for p in (tmp / "nuvem" / "r2").rglob("*") if "outra" in str(p))


def test_copiar_lote_orca_a_soma_e_recusa_acima(tmp_path):
    rc = _rc(tmp_path, uso={"r2": 0})
    origem, destino = A.DESTINOS["r2"] + "/vm1", A.DESTINOS["gdrive"] + "/vm1"
    itens = [(f"a/{i}.pdf", 1000) for i in range(3)]
    assert rc.copiar_lote(origem, destino, itens)[0]                              # positivo: um processo só
    assert [c[:2] for c in rc.chamadas if c[0] == "copy"] == [["copy", "--checksum"]]
    teto = A.NUVENS["remotos"]["r2"]["limites"]["classe_b_mes"] * _partilha()
    rc.orcamento.registrar("r2", {"classe_b": teto - 5})                          # cabem 2 objetos (2 B cada)
    ok, err = rc.copiar_lote(origem, destino, itens)                              # negativo: 3 × 2 = 6 > 5
    assert not ok and err.startswith("RECUSADO") and len([c for c in rc.chamadas if c[0] == "copy"]) == 1


def test_terabox_so_copia_extra_nunca_unica_e_teto_por_arquivo(tmp_path, monkeypatch):
    """Coordenador 21/11: TeraBox só 2ª/3ª cópia, 4 GB por arquivo, apagar não devolve a cota."""
    cfg = A.NUVENS["remotos"]["terabox"]
    assert cfg["so_copia_extra"] and A.POLITICA["insubstituivel"][1][-1] == "terabox"
    assert all("terabox" not in v for natureza in A.POLITICA for v in A.POLITICA[natureza][:1])
    monkeypatch.setenv("JFN_DESTINO_REOBTIVEL", "terabox")
    with pytest.raises(ValueError):
        A.configurar()                                                         # negativo: cópia única recusada
    monkeypatch.delenv("JFN_DESTINO_REOBTIVEL")
    A.configurar()
    rc = _rc(tmp_path, uso={"terabox": 0})
    teto = int(cfg["max_arquivo_gb"] * 1e9)
    assert rc.pode_enviar("terabox", teto) is None                            # positivo: no teto passa
    assert "por arquivo" in rc.pode_enviar("terabox", teto + 1)               # negativo: acima recusa
    rc.orcamento.alvo_e_usado("terabox", rc)
    antes = rc.orcamento.uso["terabox"]["usado"]
    rc.orcamento.somar_uso("terabox", -1000)
    assert rc.orcamento.uso["terabox"]["usado"] == antes                      # lixeira: a cota não volta


# ── o caso que o dono recebeu (21/11, ensaio da VM-1): amostra do B2 de 39.125.860 B > saldo 30.000.000 B ──
def _caso_b2(amb, com_pequeno):
    tmp, raiz = amb
    grande = raiz / "INTEGRA_080002_023009_2024_p5.pdf"
    grande.write_bytes(os.urandom(39_125_860))
    nuvem = NuvemFalsa(tmp / "nuvem", fora={"r2", "mega", "terabox", "dropbox", "blomp", "koofr", "box",
                                             "pcloud", "jottacloud"})
    nuvem.orcamento = A.Orcamento(caminho=tmp / "consumo.json", maq="vm1")   # partilha 60% → 30.000.000 B
    con = A.conectar()
    A.guardar(grande, "backup_db", rc=nuvem, con=con)                     # gdrive + b2
    if com_pequeno:
        A.guardar(next(f for f in _arquivos(raiz) if f != grande), "backup_db", rc=nuvem, con=con)
    return nuvem, con


def test_caso_do_dono_amostra_escolhe_a_que_cabe_no_saldo(amb):
    nuvem, con = _caso_b2(amb, com_pequeno=True)                          # positivo: há uma que cabe
    res = [r for r in A.testar_recuperacao(con, nuvem, amostra=2, maximo_mb=300) if r["destino"] == "b2"]
    assert any(r["modo"] == "download" and r["ok"] for r in res)
    assert not any("INTEGRA_080002_023009_2024_p5" in r["chave"] and r["modo"] == "download" for r in res)
    assert not nuvem.orcamento.recusas


def test_caso_do_dono_sem_saida_adia_e_nao_escala(amb):
    tmp, raiz = amb
    nuvem, con = _caso_b2(amb, com_pequeno=False)                         # só a grande: nenhuma cabe hoje
    res = [r for r in A.testar_recuperacao(con, nuvem, amostra=2, maximo_mb=300) if r["destino"] == "b2"]
    assert [r["modo"] for r in res].count("download adiado") == 1 and all(r["ok"] for r in res)
    assert not nuvem.orcamento.recusas
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(tmp / "vazio", "quarentena")], aviso_disco_pct=101)
    avisos = []
    rel = Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: avisos.append(t) or True)
    assert rel["status"] == "ok" and not rel["recusas_prevoo"] and avisos == []   # o aviso do dono não volta


def test_recusa_sem_alternativa_continua_escalando(amb):
    """Controle: quando NÃO há saída (nenhuma 2ª cópia cabe), escala — o adiamento não engole recusa real."""
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem", uso_extra={n: 2e12 for n in A.POLITICA["insubstituivel"][1]})
    r = A.guardar(_arquivos(raiz)[0], "backup_db", rc=nuvem, con=A.conectar())
    assert "recusado" in r["copias"].values() and nuvem.orcamento.recusas


def test_koofr_nao_recebe_o_que_nao_devolve_e_box_tem_teto_por_arquivo(tmp_path):
    rc = _rc(tmp_path, uso={"koofr": 0, "box": 0})
    k = A.NUVENS["remotos"]["koofr"]["frio"]
    assert rc.pode_enviar("koofr", 10, alvo=k + "/x.gz") is None               # positivo: .gz volta
    assert "não devolve" in rc.pode_enviar("koofr", 10, alvo=k + "/x.bin")     # negativo: .bin não volta
    teto = int(A.NUVENS["remotos"]["box"]["max_arquivo_gb"] * 1e9)
    assert rc.pode_enviar("box", teto) is None and "por arquivo" in rc.pode_enviar("box", teto + 1)


def test_aviso_do_zelador_passa_pelo_silencio_da_casa(tmp_path, monkeypatch):
    """Dono, 22/11: "não quero o Yoda falando mais sem que eu peça". Silêncio ativo → nada vai ao Telegram e o
    aviso fica em data/telegram_silenciado.jsonl (origem zelador); com JFN_TELEGRAM_PEDIDO=1 (controle) sai."""
    from compliance_agent.notifications import silencio
    monkeypatch.setattr(silencio, "DATA", tmp_path)
    monkeypatch.setattr(Z, "ESTADO", tmp_path / "estado")
    (tmp_path / "telegram_silencio.json").write_text('{"ativo": true}')
    enviados = []
    monkeypatch.setattr(Z, "_enviar_telegram", lambda t: enviados.append(t) or {"result": {"message_id": 1}})
    monkeypatch.delenv("JFN_TELEGRAM_PEDIDO", raising=False)
    assert Z.avisar("🆘 ESCALADO — teste") is True
    assert enviados == []
    reg = [json.loads(x) for x in (tmp_path / "telegram_silenciado.jsonl").read_text().splitlines()]
    assert reg[-1]["origem"] == "zelador" and reg[-1]["inicio"].startswith("🆘 ESCALADO")
    assert not (tmp_path / "estado" / "aviso-pendente.txt").exists()
    monkeypatch.setenv("JFN_TELEGRAM_PEDIDO", "1")                       # controle positivo: pedido do dono sai
    assert Z.avisar("relatório pedido") is True and enviados == ["relatório pedido"]


def test_backups_subpasta_vira_um_pacote_e_o_primeiro_nivel_sobe_solto(tmp_path, monkeypatch):
    """Ciclo real da VM-1, 22/11: data/backups/manifestos_20260723 (354 JSON) subia arquivo a arquivo (~33 s cada
    no Drive) e o ciclo não fechava. Agora: 1º nível solto, cada subpasta UM pacote."""
    raiz = tmp_path / "backups"
    (raiz / "manifestos").mkdir(parents=True)
    for i in range(5):
        (raiz / "manifestos" / f"{i}.json").write_text(str(i))
    (raiz / "solto.json").write_text("x")
    velho = 1_600_000_000
    for f in [*raiz.rglob("*")]:
        os.utime(f, (velho, velho))
    monkeypatch.setattr(Z, "idade_dias", lambda p: 99.0)
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "backup_db", modo="arquivos", idade_dias=1, recursivo=False),
                                       Z.Raiz(raiz, "backup_db", idade_dias=1)], aviso_disco_pct=101)
    c = Z.Ciclo(perfil, aplicar=False, rc=None, con=A.conectar(tmp_path / "i.db"), teto_gb=40.0)
    Z.coletar(c)
    unidades = sorted((str(alvo.relative_to(raiz)), len(arqs)) for _, alvo, arqs, _, _ in c.candidatos)
    assert unidades == [("manifestos", 5), ("solto.json", 1)]
    assert "não é arquivo regular" not in c.recusados          # a subpasta não conta como recusa no modo raso


# ── Proton (22-23/11): a listagem do WebDAV do OpenList dá o tamanho CIFRADO (+53, +56, +116, +168 B medidos em
#    1 kB, 1 MiB, 5 MB e 12 MiB — NÃO é constante) e nenhum hash → a cópia só se confere baixando ─────────────
class ListagemCifrada(RcloneDeMentira):
    """`lsjson` devolve tamanho+delta e nenhum hash; `hashsum --download` devolve o md5 do conteúdo."""
    def __init__(self, delta, md5_baixado, **kw):
        super().__init__(**kw)
        self.delta, self.md5_baixado = delta, md5_baixado

    def _run(self, args, timeout=None):
        self.chamadas.append(args)
        if args[0] == "lsjson":
            return subprocess.CompletedProcess(args, 0, json.dumps({"Size": 1000 + self.delta, "Hashes": {}}), "")
        if args[0] == "hashsum":
            return subprocess.CompletedProcess(args, 0, f"{self.md5_baixado}  x\n", "")
        return subprocess.CompletedProcess(args, 0, "", "")


def test_proton_tamanho_listado_nao_conta_so_o_hash_baixado(tmp_path):
    nuvens = [n for n in A.POLITICA["insubstituivel"][1] if n not in ("hd", "hd2")]     # o HD (3/12: também nas VMs) vem por último
    assert "proton" in nuvens and nuvens[-1] == "terabox"
    rc = ListagemCifrada(168, "a" * 32)
    rc.orcamento = None
    assert A.conferir_copia(rc, "proton", "k", 1000, "a" * 32, "s") == ("ok", "md5-download", "")   # positivo
    assert A.conferir_copia(rc, "proton", "k", 1000, "b" * 32, "s")[0] == "divergente"           # conteúdo errado
    assert A.conferir_copia(rc, "proton", "k", 1000, "a" * 32, "s", permitir_download=False)[0] == "sem_hash"
    assert A.conferir_copia(rc, "drime", "k", 1000, "a" * 32, "s")[0] == "divergente"            # os outros: igual


def test_proton_rclone_ignora_tamanho_so_nele(tmp_path):
    """O próprio rclone recusa a cópia ('corrupted on transfer: sizes differ', medido 23/11) sem --ignore-size."""
    f = tmp_path / "f"
    assert "--ignore-size" in A.Rclone.args_do_remoto(["copyto", str(f), A.DESTINOS["proton"] + "/x"])
    assert "--ignore-size" in A.Rclone.args_do_remoto(["copyto", A.DESTINOS["proton"] + "/x", str(f)])
    assert "--ignore-size" not in A.Rclone.args_do_remoto(["copyto", str(f), A.DESTINOS["drime"] + "/x"])


def test_nuvem_suspensa_sai_da_segunda_copia_ate_voltar(tmp_path, monkeypatch):
    """MediaFire (23/11): o verificador que não renova a sessão suspende o remoto num arquivo local; volta sozinho."""
    susp = tmp_path / "suspensas.json"
    monkeypatch.setenv("JFN_NUVENS_SUSPENSAS", str(susp))
    A.configurar()
    assert "mediafire" in A.POLITICA["insubstituivel"][1]                     # controle: sem suspensão, está
    susp.write_text(json.dumps({"mediafire": "sessão não renovou"}))
    A.configurar()
    assert "mediafire" not in A.POLITICA["insubstituivel"][1] and "drime" in A.POLITICA["insubstituivel"][1]
    susp.write_text("{}")
    A.configurar()
    assert "mediafire" in A.POLITICA["insubstituivel"][1]


def test_mediafire_sessao_que_nao_renova_suspende_e_a_que_volta_libera(tmp_path, monkeypatch):
    from tools.zelador import mediafire_sessao as M
    monkeypatch.setenv("JFN_NUVENS_SUSPENSAS", str(tmp_path / "s.json"))
    monkeypatch.setattr(M, "recarregar", lambda cookie=None: "success/work")
    monkeypatch.setattr(M, "login_headless", lambda: None)                  # captcha/2FA: sem cookie
    monkeypatch.setattr(M, "lista", lambda: False)
    assert M.main([]) == 2 and "mediafire" in A.suspensas()                 # negativo: suspenso
    monkeypatch.setattr(M, "lista", lambda: True)
    assert M.main([]) == 0 and "mediafire" not in A.suspensas()             # positivo: voltou sozinho


# ── podar: retenção da série de backups diários (tools/backup_compliance.sh, 24/11) ──────────────────────────
def _serie(tmp, nuvem, dias, fora=()):
    con = A.conectar()
    pasta = tmp / "dados" / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    for d in dias:
        f = pasta / f"compliance-202611{d:02d}-035001.db.gz"
        f.write_bytes(os.urandom(1500))
        nuvem.fora = set(fora) if d == dias[-1] else set()
        A.guardar(f, "backup_db", apagar_local=True, rc=nuvem, con=con)
    return con, A.chave_de(pasta / "compliance-", A.maquina())


def test_podar_guarda_as_n_mais_novas_por_destino_e_journal_antes(amb):
    tmp, _ = amb
    nuvem = NuvemListavel(tmp / "nuvem")
    con, pref = _serie(tmp, nuvem, [20, 21, 22, 23, 24])
    segunda = A.POLITICA["insubstituivel"][1][0]
    plano = A.podar(con, nuvem, pref, manter_principal=3, manter_outros=2, aplicar=False)
    assert {(x["destino"], x["chave"][-21:-13]) for x in plano} == {
        ("gdrive", "20261120"), ("gdrive", "20261121"),
        (segunda, "20261120"), (segunda, "20261121"), (segunda, "20261122")} and len(plano) == 5
    assert all(nuvem._p(x["url"]).exists() for x in plano)                       # o plano não apaga nada
    feito = A.podar(con, nuvem, pref, manter_principal=3, manter_outros=2, aplicar=True)
    saiu = [x for x in feito if x["acao"] == "saiu"]
    assert not any(nuvem._p(x["url"]).exists() for x in saiu)
    # 15/12/2026: sem remoto de arquivamento, a ÚLTIMA cópia de uma geração nunca sai (antes 20 e 21 sumiam de vez)
    assert {(x["destino"], x["chave"][-21:-13], x["acao"]) for x in feito if x["acao"] != "saiu"} == {
        ("gdrive", "20261120", "fica"), ("gdrive", "20261121", "fica")}
    ficam = {(r["destino"], r["chave"][-21:-13]) for r in con.execute(
        "SELECT destino, chave FROM copias WHERE chave LIKE ?", (pref + "%",))}
    assert ficam == {("gdrive", "20261120"), ("gdrive", "20261121"), ("gdrive", "20261122"), ("gdrive", "20261123"),
                     ("gdrive", "20261124"), (segunda, "20261123"), (segunda, "20261124")}
    assert con.execute("SELECT count(*) FROM unidades WHERE chave LIKE ?", (pref + "%",)).fetchone()[0] == 5
    assert con.execute("SELECT count(*) FROM journal WHERE acao='apagar_nuvem'").fetchone()[0] == 3


@pytest.fixture
def amb_vm1(amb, monkeypatch):
    """Nó com o HD2 (`so_no`): sem isto, `hd2` só existe em DESTINOS se o host que roda o teste for uma das VMs ou o
    it-campo (a config é lida no import pelo hostname) — na nuvem/CI o teste quebrava por ambiente, não por código."""
    monkeypatch.setenv("JFN_MAQUINA", "vm1")
    A.configurar()
    yield amb
    monkeypatch.undo()
    A.configurar()                                    # devolve a config do nó de teste aos outros testes


def _serie_datada(tmp, nuvem, idades):
    """Série com carimbo relativo a hoje (idade em dias), para a regra dos 30 dias não envelhecer com o calendário."""
    con = A.conectar()
    pasta = tmp / "dados" / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    for i in sorted(idades, reverse=True):
        dia = (A.dt.date.today() - A.dt.timedelta(days=i)).strftime("%Y%m%d")
        f = pasta / f"compliance-{dia}-035001.db.gz"
        f.write_bytes(os.urandom(1500))
        A.guardar(f, "backup_db", apagar_local=True, rc=nuvem, con=con)
    return con, A.chave_de(pasta / "compliance-", A.maquina())


def test_podar_com_arquivo_leva_ao_hd2_o_que_passa_de_30_dias_e_so_entao_tira_do_drive(amb_vm1):
    """Dono 15/12/2026: «isso não é pra acontecer» (backup ia ao lixo do Drive, que o Google apaga em 30 dias) +
    «mais de 30 dias deve ir pro hd2»."""
    tmp, _ = amb_vm1
    nuvem = NuvemListavel(tmp / "nuvem")
    con, pref = _serie_datada(tmp, nuvem, [45, 40, 31, 20, 2, 1])
    feito = A.podar(con, nuvem, pref, manter_principal=2, manter_outros=2, aplicar=True, dias_principal=30,
                    arquivo="hd2")
    no = lambda d: sorted(r["chave"][-21:-13] for r in con.execute(  # noqa: E731
        "SELECT chave FROM copias WHERE destino=? AND status='ok' AND chave LIKE ?", (d, pref + "%")))
    hoje = A.dt.date.today()
    dia = lambda i: (hoje - A.dt.timedelta(days=i)).strftime("%Y%m%d")  # noqa: E731
    assert no("gdrive") == sorted(dia(i) for i in (20, 2, 1))            # até 30 dias fica no Drive
    assert no("hd2") == sorted(dia(i) for i in (45, 40, 31))             # o que passou de 30 foi ao HD2
    for i in (45, 40, 31):                                               # a cópia do HD2 é o mesmo arquivo
        ch = pref + dia(i) + "-035001.db.gz"
        md5 = con.execute("SELECT md5 FROM unidades WHERE chave=?", (ch,)).fetchone()[0]
        assert hashlib.md5(nuvem._p(A.url("hd2", ch)).read_bytes()).hexdigest() == md5
        assert not nuvem._p(A.url("gdrive", ch)).exists()
    assert con.execute("SELECT count(*) FROM journal WHERE acao='arquivar'").fetchone()[0] == 3
    assert all(x["destino"] != "hd2" for x in feito)                     # no HD2 nada é podado


def test_podar_nao_tira_do_drive_se_o_hd2_nao_conferiu(amb_vm1):
    tmp, _ = amb_vm1
    nuvem = NuvemListavel(tmp / "nuvem", corromper={"hd2"})
    con, pref = _serie_datada(tmp, nuvem, [40, 1])
    feito = A.podar(con, nuvem, pref, manter_principal=1, manter_outros=2, aplicar=True, dias_principal=30,
                    arquivo="hd2")
    velho = [x for x in feito if x["destino"] == "gdrive"]
    assert len(velho) == 1 and velho[0]["acao"] == "fica" and "não conferido" in velho[0]["motivo"]
    assert nuvem._p(velho[0]["url"]).exists()


def test_idade_da_chave():
    assert A.idade_da_chave("vm1/x/compliance-20261113-090820.db.gz.age", A.dt.date(2026, 12, 15)) == 32
    assert A.idade_da_chave("vm1/x/sem-carimbo.db.gz") is None


def test_podar_aceita_o_arquivo_no_lugar_do_principal_que_recusou(amb_vm1):
    tmp, _ = amb_vm1
    nuvem = NuvemListavel(tmp / "nuvem")
    con, pref = _serie_datada(tmp, nuvem, [4, 3, 2, 1])
    nova = con.execute("SELECT max(chave) FROM copias WHERE chave LIKE ?", (pref + "%",)).fetchone()[0]
    con.execute("UPDATE copias SET status='sumida' WHERE chave=? AND destino='gdrive'", (nova,))
    p = dict(manter_principal=2, manter_outros=2, dias_principal=30, arquivo="hd2")
    assert [x["acao"] for x in A.podar(con, nuvem, pref, **p)] == ["nada sai"]              # sem reserva: nada sai
    con.execute("INSERT INTO copias SELECT chave,'hd2',url,'ok',hash_tipo,hash,bytes,enviado_em,conferido_em,ciclo_conferido,detalhe "
                "FROM copias WHERE chave=? AND destino='gdrive'", (nova,))
    plano = A.podar(con, nuvem, pref, **p)
    assert plano and {x["acao"] for x in plano} == {"sai"} and "gdrive" not in {x["destino"] for x in plano}


def test_podar_nada_sai_se_o_backup_mais_novo_nao_cumpre_a_politica(amb):
    tmp, _ = amb
    nuvem = NuvemListavel(tmp / "nuvem")
    con, pref = _serie(tmp, nuvem, [20, 21, 22, 23], fora=A.POLITICA["insubstituivel"][1])   # hoje: só o Drive
    r = A.podar(con, nuvem, pref, manter_principal=1, manter_outros=1, aplicar=True)
    assert len(r) == 1 and r[0]["acao"] == "nada sai"
    assert con.execute("SELECT count(*) FROM journal WHERE acao='apagar_nuvem'").fetchone()[0] == 0
    with pytest.raises(ValueError):
        A.podar(con, nuvem, pref, manter_principal=0, manter_outros=1)


def test_subpastas_filtra_o_que_vira_pacote(amb):
    """2/12/2026: na VM-1 `data/sei_cache` guarda as íntegras (`integra_*`, re-obtíveis) E estado vivo (sessão do SIAFE,
    checkpoints): só as subpastas que casam com `subpastas` são candidatas — o resto nem é olhado."""
    tmp, raiz = amb
    vivo = raiz / "_retomada"
    vivo.mkdir()
    (vivo / "siafe_state.json").write_text("{}")
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, subpastas="integra_*")],
                      aviso_disco_pct=101)
    rel = Z.rodar(perfil, aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)
    assert rel["status"] == "ok" and rel["candidatos"] == 2 and (vivo / "siafe_state.json").exists()


def test_hd_externo_so_existe_no_it_campo_e_vira_destino_do_reobtivel_la(monkeypatch):
    """Dono 2/12/2026: «o it-campo não deve ficar com esses arquivos do JFN, e sim deve ir pro HD externo». O remoto
    `hd` (D:\\JFN-Frio pelo rclone local) só é carregado no it-campo — nas VMs nem existe (o inventário das nuvens
    abortaria o zelador por um remoto que não está lá)."""
    monkeypatch.setenv("JFN_MAQUINA", "vm9")                    # 3/12: o HD vai ao it-campo, à VM-1 e à VM-2 (sftp)
    monkeypatch.delenv("JFN_DESTINO_REOBTIVEL", raising=False)
    A.configurar()
    assert "hd2" not in A.NUVENS["remotos"] and "hd2" not in A.DESTINOS and "hd2" not in A.POLITICA["insubstituivel"][1]
    assert "hd" not in A.NUVENS["remotos"]          # 5/12/2026: HD1 aposentado (dono: «libera todo o hd1»)
    monkeypatch.setenv("JFN_MAQUINA", "itcampo")
    monkeypatch.setenv("JFN_DESTINO_REOBTIVEL", "hd2")
    A.configurar()
    assert A.POLITICA["reobtivel"] == (("hd2",),) and A.DESTINOS["hd2"] == "hd2:frio"
    # insubstituível: Drive + a 2ª nuvem que couber; o HD só como ÚLTIMA opção da 2ª vaga (2/12: B2 e R2 cheios e o
    # rclone do it-campo sem outras nuvens — o índice não tinha 2º lugar e todo ciclo abortava no fim)
    assert A.POLITICA["insubstituivel"][1][-2:] == ("hd2", "hd") and A.INDICE_REMOTO["hd2"] == "hd2:indice"
    for vm in ("vm1", "vm2", "vm3"):    # dono 3/12: «use o storage que tem no hd externo do it campo» — o MESMO hd:
        monkeypatch.setenv("JFN_MAQUINA", vm)
        A.configurar()
        assert A.POLITICA["reobtivel"] == (("hd2",),) and A.DESTINOS["hd2"] == "hd2:frio"
    monkeypatch.setenv("JFN_MAQUINA", "vm9")
    with pytest.raises(ValueError):
        A.configurar()                                                         # nó sem o HD pedindo o HD: recusa
    monkeypatch.delenv("JFN_DESTINO_REOBTIVEL")
    monkeypatch.setenv("JFN_MAQUINA", "teste")
    A.configurar()


def test_se_precisar_so_age_com_o_disco_do_perfil_acima_do_limite(monkeypatch, amb):
    """Dono 2/12/2026: «zelador tem que rodar sempre que necessário» — rotina diária que só age acima do limite; no
    it-campo o disco que importa é o C: (o vhdx do WSL mora lá), não o / do WSL."""
    tmp, raiz = amb
    medidos = []
    monkeypatch.setattr(Z, "disco_pct", lambda alvo="/": medidos.append(alvo) or 70.0)
    rodou, frescor = [], []
    monkeypatch.setattr(Z, "rodar", lambda *a, **k: rodou.append(1) or {"status": "ok"})
    monkeypatch.setattr(Z, "refrescar_indice", lambda *a, **k: frescor.append(1) or "ok")
    monkeypatch.setattr(Z, "perfis", lambda: {"x": Z.Perfil("x", raizes=[], disco_alvo="/mnt/c")})
    assert Z.main(["--perfil", "x", "--aplicar", "--se-precisar", "85"]) == 0 and rodou == [] and medidos == ["/mnt/c"]
    assert frescor == [1]                                  # 11/12: pulou o ciclo, mas o índice sai fresco no hd2
    monkeypatch.setattr(Z, "disco_pct", lambda alvo="/": 91.0)
    assert Z.main(["--perfil", "x", "--aplicar", "--se-precisar", "85"]) == 0 and rodou == [1]
    assert Z.perfis()["x"].disco_alvo == "/mnt/c"


def test_rotina_de_hora_em_hora_trabalha_em_turno_curto_e_a_semanal_nao(monkeypatch):
    """23/12/2026: no it-campo (C: sempre acima do limite) a rodada horária enviava até 5 h e segurava a troca de código."""
    visto = []
    monkeypatch.setattr(Z, "rodar", lambda p, **k: visto.append(p.horas_envio) or {"status": "ok"})
    monkeypatch.setattr(Z, "disco_pct", lambda alvo="/": 93.0)
    assert Z.main(["--perfil", "itcampo", "--aplicar", "--se-precisar", "40", "--horas", "0.75"]) == 0
    assert Z.main(["--perfil", "itcampo", "--aplicar"]) == 0
    assert visto == [0.75, Z.perfis()["itcampo"].horas_envio] and visto[1] > 2
    rotinas = yaml.safe_load((Path(Z.__file__).resolve().parents[2] / "config/fluxo.yaml").read_text())["rotinas"]
    horarias = {k: r["comando"] for k, r in rotinas.items() if {"tools/zelador/zelador.py", "--se-precisar"} <= set(r.get("comando", []))}
    assert len(horarias) == 4 and all("--horas" in c for c in horarias.values()), horarias


def test_perfil_do_it_campo_tira_as_sessoes_antigas_e_mede_o_c():
    it = Z.perfis()["itcampo"]
    assert it.disco_alvo == "/mnt/c"
    subs = {r.subpastas for r in it.raizes if r.caminho.name == "JFN-sessoes"}
    assert {"*/data/sei_cache/integra_*", "*/data/sei_arquivo/*"} <= subs
    assert any("playwright-artifacts" in g for g in it.tmp_globs)
    assert not any(str(r.caminho).startswith("/mnt/") for r in it.raizes)       # 9p do WSL trava: C: sai pelo Windows


def test_pasta_ilegivel_agora_e_pulada_sem_derrubar_o_ciclo(amb, monkeypatch):
    """2/12/2026: no it-campo o /mnt/c (9p) devolveu ENOMEM ao listar UMA pasta e o ciclo inteiro morreu em traceback."""
    tmp, raiz = amb
    real = Path.rglob

    def rglob(self, pad):
        if self.name == "integra_070002_021988_2025":
            raise OSError(12, "Cannot allocate memory")
        return real(self, pad)
    monkeypatch.setattr(Path, "rglob", rglob)
    rel = Z.rodar(_perfil(raiz), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)
    assert rel["status"] == "ok" and rel["candidatos"] == 1
    assert any("ilegível" in k for k in rel["recusados"])


def test_lote_junta_pastas_pequenas_num_pacote_e_indexa_cada_membro(amb):
    """2/12/2026: na VM-1 o zelador subiu 641 pastas pequenas em 5 h (0,7 GB): o custo é por pacote (~20 s no Drive).
    Com `lote_mb`, pastas pequenas da mesma raiz vão juntas — cada arquivo segue indexado pelo caminho original."""
    tmp, raiz = amb
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, lote_mb=50)], aviso_disco_pct=101)
    rel = Z.rodar(perfil, aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)
    assert rel["status"] == "ok" and rel["candidatos"] == 1                      # 2 pastas → 1 pacote
    Z.rodar(perfil, aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)
    flag = Z.ESTADO / "ensaio_ok-teste.json"
    rel = Z.rodar(perfil, aplicar=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True,
                  ensaio_flag=flag)
    assert rel["status"] == "ok" and rel["enviados"] == 1 and _arquivos(raiz) == []
    con = A.conectar()
    origens = {r[0] for r in con.execute("SELECT caminho FROM membros")}
    assert len(origens) == 6 and all("integra_" in o for o in origens)          # cada PDF achável pelo caminho


def test_stat_no_hd_local_pede_so_o_md5(tmp_path, monkeypatch):
    """2/12/2026: no HD (remoto `local`) o rclone calcula TODOS os hashes ao conferir — 607 s para um pacote de 1,67 GB,
    acima do prazo de 600 s: a cópia virava 'sumida' e o ciclo abortava. Local: só md5 e sha1. Nuvem: igual (os hashes
    vêm dos metadados e o Dropbox/dosya dependem de outros tipos)."""
    monkeypatch.setenv("JFN_MAQUINA", "itcampo")
    A.configurar()
    try:
        rc = _rc(tmp_path)
        rc.orcamento.maq = "itcampo"
        rc.stat("hd2:frio/x.tar")
        rc.stat("gdrive:frio/x.tar")
        hd, gd = [c for c in rc.chamadas if c[0] == "lsjson"]
        assert "md5" in hd and "sha1" not in hd and hd.count("--hash-type") == 1     # 25/12: duas leituras de 3 GB estouravam o prazo
        assert "--hash-type" not in gd
    finally:
        monkeypatch.setenv("JFN_MAQUINA", "teste")
        A.configurar()


def test_inventario_que_falha_so_bloqueia_nuvem_que_guarda_copia(amb):
    """3/12: MediaFire vazio sem sessão abortava o zelador da VM-1 todo dia. Sem cópia lá → aviso; com cópia → falha."""
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    con = A.conectar()
    A.guardar(_arquivos(raiz)[0], "backup_db", rc=nuvem, con=con)
    com = next(r["destino"] for r in con.execute("SELECT destino FROM copias WHERE status='ok'"))
    vazia = next(n for n in A.NUVENS["remotos"]
                 if not con.execute("SELECT 1 FROM copias WHERE destino=? AND status='ok'", (n,)).fetchone())
    falhas, avisos = Z.inventario_falhou(con, {com: "erro", vazia: "erro"})
    assert falhas == [f"inventário de {com} falhou"]
    assert Z.inventario_falhou(con, {com: "erro"}, {com})[0] == []             # desligado e visto pelo pré-voo: avisa, não aborta
    assert len(avisos) == 1 and avisos[0].startswith(f"inventário de {vazia} falhou")
    assert Z.inventario_falhou(con, {com: 3, vazia: 0}) == ([], [])
    assert Z.inventario_falhou(con, {com: "erro", "motivos": {com: "rclone rc=1: caiu"}})[0] == [
        f"inventário de {com} falhou [rclone rc=1: caiu]"]                     # 28/12/2026: a causa fica registrada


def test_recuperacao_com_b2_esgotado_adia_a_listagem_e_nao_falha(amb):
    """3/12: B2 no limite grátis do dia devolvia stat None → «sumida» → zelador abortado. Esgotado = adiado."""
    nuvem, con = _caso_b2(amb, com_pequeno=True)
    nuvem.orcamento.esgotar("b2", "403 cap exceeded")
    res = [r for r in A.testar_recuperacao(con, nuvem, amostra=2, maximo_mb=300) if r["destino"] == "b2"]
    assert res and all(r["ok"] for r in res)
    assert any(r["modo"] == "listagem adiada" and "esgotado" in r["detalhe"] for r in res)
    assert not any(r["modo"] == "listagem" for r in res)                    # nem chamou o B2


def test_recuperacao_copia_sumida_de_verdade_continua_falhando(amb):
    """Controle: B2 com saldo e objeto apagado lá → falha (o adiamento não engole cópia sumida)."""
    nuvem, con = _caso_b2(amb, com_pequeno=True)
    for r in con.execute("SELECT url FROM copias WHERE destino='b2'").fetchall():
        nuvem._p(r["url"]).unlink()
    res = [r for r in A.testar_recuperacao(con, nuvem, amostra=2, maximo_mb=300)
           if r["destino"] == "b2" and r["modo"] == "listagem"]
    assert res and not any(r["ok"] for r in res)
    assert all("não listado" in r["detalhe"] for r in res)


def test_hd2_de_4tb_e_destino_do_reobtivel_nos_tres_nos(monkeypatch):
    """Dono 4/12/2026: «coloquei um hd de 4tb externo no it campo. vá numerando os hds» + «jogue tudo o que puder pro
    hd de 4 tb». HD1 = `hd` (D:, 932 GB), HD2 = `hd2` (F:, 4 TB, alias para F:/JFN-Frio/porta). O HD2 vira o destino do
    re-obtível onde existe (it-campo, VM-1, VM-2)."""
    monkeypatch.setenv("JFN_DESTINO_REOBTIVEL", "hd2")
    for no in ("itcampo", "vm1", "vm2", "vm3"):
        monkeypatch.setenv("JFN_MAQUINA", no)
        A.configurar()
        assert A.POLITICA["reobtivel"] == (("hd2",),) and A.DESTINOS["hd2"] == "hd2:frio"
        # HD1 montado no Linux em 31/12/2026 (dono: «Monta o hd1 no linux junto com o hd2, pra pararem de disputar»): existe nos 4 nós
        assert A.DESTINOS["hd"] == "hd:frio" and A.POLITICA["insubstituivel"][1][-1] == "hd"
        assert A.INDICE_REMOTO["hd2"] == "hd2:indice"
        with monkeypatch.context() as m:        # ordem de produção: o novo grava no HD1, o HD2 serve a leitura do acervo
            m.setenv("JFN_DESTINO_REOBTIVEL", "hd,hd2,gdrive")
            A.configurar()
            assert A.POLITICA["reobtivel"] == (("hd", "hd2", "gdrive"),)
    monkeypatch.setenv("JFN_MAQUINA", "vm9")
    with pytest.raises(ValueError):
        A.configurar()
    monkeypatch.delenv("JFN_DESTINO_REOBTIVEL")
    monkeypatch.setenv("JFN_MAQUINA", "teste")
    A.configurar()


def test_obter_acha_o_arquivo_guardado_por_outro_no_pelo_mesmo_data(amb):
    """4/12/2026: o it-campo arquivou 50.883 PDFs com o caminho dele (/home/iterj/JFN-worker/data/...); na VM-2 o mesmo
    `data/...` tem outro prefixo e o `obter` procurava só o caminho exato — inalcançáveis fora do it-campo."""
    tmp, _ = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    f = tmp / "no_a" / "JFN-worker" / "data" / "sei_cache" / "integra_020001_000424_2026" / "007.pdf"
    f.parent.mkdir(parents=True)
    conteudo = os.urandom(4096)
    f.write_bytes(conteudo)
    A.guardar(f, "quarentena", apagar_local=True, rc=nuvem, con=A.conectar())
    assert not f.exists()
    outro_no = tmp / "no_b" / "JFN" / "data" / "sei_cache" / "integra_020001_000424_2026" / "007.pdf"
    assert A.obter(outro_no, rc=nuvem).read_bytes() == conteudo
    with pytest.raises(FileNotFoundError):                      # fora de `data/`: só o caminho exato vale
        A.obter(tmp / "no_b" / "integra_020001_000424_2026" / "007.pdf", rc=nuvem)


def test_guardados_do_processo_entrega_por_conteudo_com_um_download_por_pacote(amb):
    """23/12/2026: o `000.pdf` do pacote era outro documento na árvore de hoje; `obter` pergunta pelo nome e não achava."""
    tmp, raiz = amb
    proc = raiz / "integra_070002_021988_2025"
    esperado = {p.read_bytes() for p in proc.iterdir()}
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, lote_mb=50)], aviso_disco_pct=101)
    nuvem = NuvemFalsa(tmp / "nuvem")
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=A.conectar(), avisar_fn=lambda t: True)
    Z.rodar(perfil, aplicar=True, rc=nuvem, con=A.conectar(), avisar_fn=lambda t: True,
            ensaio_flag=Z.ESTADO / "ensaio_ok-teste.json")
    proc.mkdir(parents=True, exist_ok=True)
    (proc / "000.pdf").write_bytes(b"%PDF recaptura: mesmo nome, outro documento")
    A.guardar(proc / "000.pdf", "sei_pdf", apagar_local=True, rc=nuvem, con=A.conectar())
    baixados, original = [], nuvem.baixar
    nuvem.baixar = lambda url, *a, **k: baixados.append(url) or original(url, *a, **k)
    achados = {p.read_bytes() for p in A.guardados_do_processo("070002/021988/2025", rc=nuvem)}
    assert achados == esperado | {b"%PDF recaptura: mesmo nome, outro documento"}
    assert len(baixados) == 2                                     # o pacote e o avulso, uma vez cada
    list(A.guardados_do_processo("070002/021988/2025", rc=nuvem))
    assert len(baixados) == 2                                     # a segunda procura sai do cache
    assert list(A.guardados_do_processo("999999/000001/2025", rc=nuvem)) == []


def test_obter_sincroniza_indices_velhos_uma_vez_antes_de_desistir(amb, monkeypatch):
    tmp, _ = amb
    chamadas = []
    monkeypatch.setattr(A, "sincronizar_indices", lambda rc=None: chamadas.append(1) or {"vm2": "falso"})
    ausente = tmp / "x" / "data" / "sei_cache" / "integra_020001_000424_2026" / "999.pdf"
    with pytest.raises(FileNotFoundError):
        A.obter(ausente, rc=NuvemFalsa(tmp / "nuvem"))
    assert chamadas == [1]
    with pytest.raises(FileNotFoundError):                      # 2º ausente na mesma janela: não baixa de novo
        A.obter(ausente.with_name("998.pdf"), rc=NuvemFalsa(tmp / "nuvem"))
    assert chamadas == [1]
    with pytest.raises(FileNotFoundError):                      # sem processo no caminho: nem procura em outro nó
        A.obter(tmp / "x" / "data" / "sei_cache" / "solto.pdf", rc=NuvemFalsa(tmp / "nuvem"))
    assert chamadas == [1]


def test_obter_nao_troca_arquivo_de_estado_pelo_homonimo_de_outro_no(amb):
    """Fora das capturas SEI o mesmo nome em outro nó é OUTRO arquivo (banco, json de estado): só o caminho exato."""
    tmp, _ = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    f = tmp / "no_a" / "JFN" / "data" / "estado.json"
    f.parent.mkdir(parents=True)
    f.write_bytes(b'{"no": "a"}')
    A.guardar(f, "quarentena", apagar_local=True, rc=nuvem, con=A.conectar())
    with pytest.raises(FileNotFoundError):
        A.obter(tmp / "no_b" / "JFN" / "data" / "estado.json", rc=nuvem)


class B2ClasseBEsgotada(RcloneDeMentira):
    """`lsjson --stat` devolve «diretório» de −1 (403 do HEAD com a Classe B do dia esgotada); a listagem da pasta
    (Classe C) ainda responde — 5/12/2026, o zelador da VM-1 abortava com cópia presente."""

    def __init__(self, presentes):
        super().__init__()
        self.presentes = presentes

    def _run(self, args, timeout=None):
        self.chamadas.append(args)
        cp = subprocess.CompletedProcess
        if args[0] == "lsjson" and "--stat" in args:
            return cp(args, 0, json.dumps({"Path": "", "Size": -1, "IsDir": True}), "")
        if args[0] == "lsjson":
            return cp(args, 0, json.dumps([{"Name": n, "Size": 7, "Hashes": {"sha1": "abc"}} for n in self.presentes]), "")
        if args[0] == "copyto":
            return cp(args, 0, "", "")                      # sai 0 e não grava nada (HEAD recusado)
        return super()._run(args, timeout)


def test_stat_com_head_recusado_confere_pela_listagem_da_pasta(tmp_path):
    rc = B2ClasseBEsgotada(["a.json"])
    rc.orcamento = A.Orcamento(caminho=tmp_path / "consumo.json", maq="vm1")
    pasta = A.NUVENS["remotos"]["b2"]["frio"] + "/vm1/p"
    assert rc.stat(pasta + "/a.json") == {"Name": "a.json", "Size": 7, "Hashes": {"sha1": "abc"}}
    assert rc.stat(pasta + "/sumiu.json") is None                       # controle negativo: ausente segue ausente


def test_baixar_que_sai_zero_sem_arquivo_nao_e_download(tmp_path):
    rc = B2ClasseBEsgotada(["a.json"])
    rc.orcamento = A.Orcamento(caminho=tmp_path / "consumo.json", maq="vm1")
    alvo = A.NUVENS["remotos"]["b2"]["frio"] + "/vm1/p/a.json"
    ok, err = rc.baixar(alvo, tmp_path / "nao_criado", nbytes=7, amostra=True)
    assert not ok and err == A.SEM_ARQUIVO


def test_inventario_do_hd_externo_lista_sem_hash(amb, monkeypatch):
    """5/12/2026: `lsjson --hash` no HD (tipo local, via sftp) relia 90 GB a ~5 MB/s, passava das 2 h e o «inventário
    de hd falhou» abortava o zelador antes de liberar. HD lista só tamanho; nuvem continua com hash."""
    pedidos = {}

    class Rc(A.Rclone):
        def __init__(self):
            self.orcamento = None

        def listar(self, base, hash=True):
            pedidos[base] = hash
            return []
    monkeypatch.setitem(A.NUVENS, "remotos", {"hd": {"tipo": "local", "raiz": "hd:"},
                                               "gdrive": {"tipo": "drive", "raiz": "gdrive:"}})
    A.inventariar_nuvens(A.conectar(), Rc())
    assert pedidos == {"hd:": False, "gdrive:": True}


def test_inventario_copia_de_zero_byte_nao_vira_divergente(amb, monkeypatch):
    """Revisão de 5/12: `int(0 or -1) != int(0 or -2)` marcava cópia íntegra de 0 byte como «divergente»."""
    class Rc(A.Rclone):
        def __init__(self):
            self.orcamento = None

        def listar(self, base, hash=True):
            return [{"Path": A._prefixo_frio("gdrive") + "vazio.txt", "Size": 0}]
    monkeypatch.setitem(A.NUVENS, "remotos", {"gdrive": {"tipo": "drive", "raiz": "gdrive:", "frio": "gdrive:frio"}})
    con = A.conectar()
    con.execute("INSERT INTO copias(chave, destino, url, status, bytes) VALUES('vazio.txt','gdrive','x','ok',0)")
    con.commit()
    A.inventariar_nuvens(con, Rc())
    assert con.execute("SELECT status FROM copias WHERE chave='vazio.txt'").fetchone()[0] == "ok"


def test_refrescar_indice_manda_snapshot_ao_hd1_e_sem_ele_ao_hd2(amb, monkeypatch):
    """11/12/2026: as cópias dos índices da VM-1/VM-2 pararam em 06/12 porque só o ciclo completo exportava."""
    tmp, raiz = amb
    monkeypatch.setitem(A.INDICE_REMOTO, "hd2", "hd2:indice")
    monkeypatch.setitem(A.INDICE_REMOTO, "hd", "hd:indice")
    enviados = {}

    class Rc:
        def enviar(self, local, remoto):
            enviados[remoto] = Path(local).stat().st_size
            return True, ""

        def stat(self, remoto):
            return {"Size": enviados.get(remoto)}

    assert Z.refrescar_indice(Rc()) == "ok" and list(enviados) == [f"hd:indice/{A.maquina()}.db"]

    class SemHd1(Rc):
        def enviar(self, local, remoto):
            return super().enviar(local, remoto) if remoto.startswith("hd2:") else (False, "desligado")

    enviados.clear()
    assert Z.refrescar_indice(SemHd1()) == "ok no hd2; hd: desligado" and list(enviados) == [f"hd2:indice/{A.maquina()}.db"]

    class RcMente(Rc):
        def stat(self, remoto):
            return {"Size": 1}

    assert Z.refrescar_indice(RcMente()).startswith("falhou")
    monkeypatch.delitem(A.INDICE_REMOTO, "hd2")
    monkeypatch.delitem(A.INDICE_REMOTO, "hd")
    assert Z.refrescar_indice(Rc()) == "sem hd nem hd2 na config"


# ── 12/12/2026: destino com fallback, pré-voo sem impasse, pacote só de PDF e liberação por marcos ─────────────
def _reob_lista(monkeypatch, lista="gdrive,mega"):
    monkeypatch.setenv("JFN_DESTINO_REOBTIVEL", lista)
    A.configurar()


def test_reobtivel_com_lista_vai_ao_proximo_destino_quando_o_primeiro_esta_cheio_ou_caiu(amb, monkeypatch):
    """Dono 12/12: «tipo um fallback se um drive estiver cheio usa outro», «priorizando os 400 GB do Google Drive».
    Uma cópia só, no primeiro da lista que couber; Drive cheio ou fora do ar → o seguinte; e só apaga com cópia
    conferida."""
    tmp, raiz = amb
    _reob_lista(monkeypatch)
    try:
        assert A.POLITICA["reobtivel"] == (("gdrive", "mega"),)
        f, g, h = _arquivos(raiz)[:3]
        r = A.guardar(f, "quarentena", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar())
        assert r["copias"] == {"gdrive": "ok"} and r["apagado"]                  # com espaço: o Drive leva
        r = A.guardar(g, "quarentena", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", uso_extra={"gdrive": 2e12}),
                      con=A.conectar())
        assert r["copias"] == {"mega": "ok"} and r["apagado"]                    # Drive cheio: nem tenta
        r = A.guardar(h, "quarentena", apagar_local=True, rc=NuvemFalsa(tmp / "nuvem", fora={"gdrive"}),
                      con=A.conectar())
        assert r["copias"]["mega"] == "ok" and r["copias"]["gdrive"] != "ok" and r["apagado"]
        nada = NuvemFalsa(tmp / "nuvem", fora={"gdrive", "mega"})
        i = _arquivos(raiz)[0]
        r = A.guardar(i, "quarentena", apagar_local=True, rc=nada, con=A.conectar())
        assert not r["apagado"] and i.exists()                                    # nenhum destino: fica no disco
    finally:
        monkeypatch.delenv("JFN_DESTINO_REOBTIVEL")
        A.configurar()


def test_destino_que_falha_tres_vezes_seguidas_sai_do_ciclo(amb, monkeypatch):
    tmp, raiz = amb
    _reob_lista(monkeypatch)
    try:
        nuvem, con = NuvemFalsa(tmp / "nuvem", fora={"gdrive"}), A.conectar()
        for f in _arquivos(raiz)[:4]:
            A.guardar(f, "quarentena", apagar_local=True, rc=nuvem, con=con)
        assert "gdrive" in nuvem.desistidos
        tentou = con.execute("SELECT count(*) FROM journal WHERE acao='enviar' AND detalhe='gdrive'").fetchone()[0]
        assert tentou == 3 and _arquivos(raiz)[:0] == [] and len(_arquivos(raiz)) == 2      # o 4º foi direto ao MEGA
    finally:
        monkeypatch.delenv("JFN_DESTINO_REOBTIVEL")
        A.configurar()


def test_reobtivel_lista_invalida_e_recusada(monkeypatch):
    monkeypatch.setenv("JFN_MAQUINA", "teste")
    monkeypatch.setenv("JFN_DESTINO_REOBTIVEL", "gdrive,nao_existe")
    with pytest.raises(ValueError):
        A.configurar()
    monkeypatch.setenv("JFN_DESTINO_REOBTIVEL", "gdrive,hd2")       # hd2 não existe neste nó (so_no): sobra o Drive
    A.configurar()
    assert A.POLITICA["reobtivel"] == (("gdrive",),)
    monkeypatch.delenv("JFN_DESTINO_REOBTIVEL")
    A.configurar()


def test_disco_cheio_nao_aborta_o_ciclo_no_prevoo(amb, monkeypatch):
    """12/12/2026: 5 ciclos seguidos da VM-2 abortaram com «só 0,1 GB livres para empacotar» e o disco a 99% — quem
    libera o disco não pode se recusar a rodar com o disco cheio. O pacote que não cabe é recusado; o ciclo segue."""
    tmp, raiz = amb
    uso = shutil.disk_usage(tmp)
    monkeypatch.setattr(Z.shutil, "disk_usage", lambda p: type(uso)(uso.total, uso.total - int(0.1e9), int(0.1e9)))
    rel = Z.rodar(_perfil(raiz), aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(),
                  avisar_fn=lambda t: True)
    assert rel["status"] == "ok" and rel["candidatos"] == 0
    assert rel["recusados"].get("maior que o espaço para empacotar") == 2


def test_pacote_so_de_pdf_deixa_o_resto_e_libera_por_marcos(amb):
    """Cache vivo da VM-2: só os PDF do processo entram no pacote (manifesto e estado vivo ficam) e o disco cai a cada
    marco, com o índice exportado antes — sem esperar o fim do envio."""
    tmp, raiz = amb
    for d in raiz.iterdir():
        (d / "manifesto.json").write_text("{}")
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, subpastas="integra_*", padrao="*.pdf")],
                      aviso_disco_pct=101, liberar_a_cada_gb=1e-6)
    Z.rodar(perfil, aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)
    rel = Z.rodar(perfil, aplicar=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True,
                  ensaio_flag=Z.ESTADO / "ensaio_ok-teste.json")
    assert rel["status"] == "ok" and rel["enviados"] == 2
    assert [p.name for p in _arquivos(raiz)] == ["manifesto.json", "manifesto.json"]
    assert sum(a.startswith("marco:") for a in rel["acoes"]) == 2
    con = A.conectar()
    assert con.execute("SELECT count(*) FROM membros WHERE local_apagado_em IS NOT NULL").fetchone()[0] == 6


def test_pasta_parcial_deixa_o_arquivo_novo_e_leva_os_parados(amb, monkeypatch):
    """Processo ainda em captura: o PDF de hoje fica, os parados há 2 dias saem (sem `parcial` um arquivo novo
    segurava o processo inteiro e o cache vivo não esvaziava)."""
    tmp, raiz = amb
    novo = raiz / "integra_070002_021988_2025" / "000.pdf"
    monkeypatch.setattr(Z, "idade_dias", lambda p: 0.0 if p == novo else 999.0)
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, subpastas="integra_*", padrao="*.pdf",
                                              parcial=True)], aviso_disco_pct=101)
    Z.rodar(perfil, aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)
    rel = Z.rodar(perfil, aplicar=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True,
                  ensaio_flag=Z.ESTADO / "ensaio_ok-teste.json")
    assert rel["status"] == "ok" and rel["enviados"] == 2 and _arquivos(raiz) == [novo]


# ── 12/12/2026: o mesmo conteúdo não sobe duas vezes; PDF parcial ou corrompido sai listado ───────────────────
def _pdf(n=2048):
    return b"%PDF-1.7\n" + os.urandom(n) + b"\n%%EOF\n"


def _perfil_sei(raiz):
    return Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, subpastas="integra_*", padrao="*.pdf",
                                            parcial=True)], aviso_disco_pct=101)


def _rodar(perfil, nuvem, con=None):
    con = con or A.conectar()
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    return Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True,
                   ensaio_flag=Z.ESTADO / "ensaio_ok-teste.json")


def test_pdf_defeito_reconhece_vazio_sem_cabecalho_e_cortado(tmp_path):
    casos = {"bom.pdf": (_pdf(), None), "vazio.pdf": (b"", "vazio"),
             "erro.pdf": (b"<html>Sessao expirada</html>" * 50, "sem cabeçalho de PDF"),
             "cortado.pdf": (_pdf(20_000)[:15_000], "sem o fim do PDF (parcial)")}
    for nome, (dados, esperado) in casos.items():
        (tmp_path / nome).write_bytes(dados)
        assert A.pdf_defeito(tmp_path / nome) == esperado, nome


def test_conteudo_ja_guardado_nao_sobe_de_novo_e_volta_pelo_indice(amb):
    """A mesma íntegra capturada por outra sessão (outra pasta, mesmos bytes): o 2º ciclo não envia nada, aponta o
    índice para a unidade que já existe, reconfere a cópia e libera o disco; `obter` devolve o arquivo."""
    tmp, raiz = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    assert _rodar(_perfil_sei(raiz), nuvem, con)["enviados"] == 2
    objetos = sorted(p.name for p in (tmp / "nuvem").rglob("*") if p.is_file() and "indice" not in str(p))
    copia = tmp / "dados" / "sessao2" / "integra_070002_021988_2025"
    copia.mkdir(parents=True)
    dados = _pdf()
    (raiz / "integra_070002_021988_2025").mkdir(exist_ok=True)
    (raiz / "integra_070002_021988_2025" / "000.pdf").write_bytes(dados)
    assert _rodar(_perfil_sei(raiz), nuvem, con)["repetidos"] == 0          # conteúdo novo: sobe
    (copia / "777.pdf").write_bytes(dados)                                  # o mesmo conteúdo, noutra pasta
    rel = _rodar(_perfil_sei(copia.parent), nuvem, con)
    assert rel["status"] == "ok" and rel["repetidos"] == 1 and _arquivos(copia.parent) == []
    depois = sorted(p.name for p in (tmp / "nuvem").rglob("*") if p.is_file() and "indice" not in str(p))
    assert len(depois) == len(objetos) + 1                                  # só o pacote do conteúdo novo; a cópia não
    assert A.obter(str(copia / "777.pdf"), rc=nuvem).read_bytes() == dados


def test_conteudo_guardado_por_outra_maquina_e_adotado(amb, monkeypatch):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    dados = _pdf()
    (raiz / "integra_070002_021988_2025" / "000.pdf").write_bytes(dados)
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp / "la" / "vm9.db")         # a outra máquina guarda
    (tmp / "outros").mkdir()
    monkeypatch.setenv("JFN_MAQUINA", "vm9")
    assert _rodar(_perfil_sei(raiz), nuvem)["enviados"] == 2
    A.conectar().execute("VACUUM INTO ?", (str(tmp / "outros" / "vm9.db"),))        # e a cópia dele chega inteira, sem diário
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp / "indice.db")             # esta só tem o índice da outra
    monkeypatch.setenv("JFN_MAQUINA", "teste")
    monkeypatch.setattr(A, "bancos", lambda: [tmp / "indice.db", tmp / "outros" / "vm9.db"])
    aqui = tmp / "dados" / "aqui" / "integra_070002_021988_2025"
    aqui.mkdir(parents=True)
    (aqui / "000.pdf").write_bytes(dados)
    rel = _rodar(_perfil_sei(aqui.parent), nuvem)
    assert rel["repetidos"] == 1 and rel["enviados"] == 1 and _arquivos(aqui.parent) == []
    assert A.obter(str(aqui / "000.pdf"), rc=nuvem).read_bytes() == dados


def test_copia_guardada_que_nao_confere_faz_o_arquivo_subir(amb, monkeypatch):
    """A cópia antiga não confere neste ciclo: nada de apontar para ela — o arquivo daqui sobe e só então sai.
    (Cópia SUMIDA do destino já aborta o ciclo inteiro no pré-voo; aqui é a reconferência da unidade que falha.)"""
    tmp, raiz = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    dados = _pdf()
    (raiz / "integra_070002_021988_2025" / "000.pdf").write_bytes(dados)
    _rodar(_perfil_sei(raiz), nuvem, con)
    monkeypatch.setattr(A, "reconferir_unidade", lambda *a, **k: {})
    copia = tmp / "dados" / "sessao2" / "integra_070002_021988_2025"
    copia.mkdir(parents=True)
    (copia / "777.pdf").write_bytes(dados)
    rel = _rodar(_perfil_sei(copia.parent), nuvem, con)
    assert rel["repetidos"] == 0 and rel["enviados"] == 1 and _arquivos(copia.parent) == []
    assert A.obter(str(copia / "777.pdf"), rc=nuvem).read_bytes() == dados


def test_pdf_cortado_sai_listado_no_relatorio_e_no_journal(amb):
    tmp, raiz = amb
    cortado = raiz / "integra_070002_021988_2025" / "000.pdf"
    cortado.write_bytes(_pdf(20_000)[:9_000])
    for p in _arquivos(raiz):
        if p != cortado:
            p.write_bytes(_pdf())
    con = A.conectar()
    rel = _rodar(_perfil_sei(raiz), NuvemFalsa(tmp / "nuvem"), con)
    assert rel["defeituosos"] == 1 and rel["defeituosos_lista"][0][0] == str(cortado)
    assert [r["alvo"] for r in con.execute("SELECT alvo FROM journal WHERE acao='pdf_defeituoso'")] == [str(cortado)]


class PastaComTres(RcloneDeMentira):
    """Três arquivos numa pasta do remoto; cada `lsjson --stat` é uma ida ao remoto (≈6 s no HD2 por sftp, 12/12/2026)."""

    def __init__(self, tamanho=7):
        super().__init__()
        self.itens = [{"Name": n, "Size": tamanho, "Hashes": {"md5": "h" + n}} for n in ("a.pdf", "b.pdf", "c.pdf")]

    def _run(self, args, timeout=None):
        self.chamadas.append(args)
        cp = subprocess.CompletedProcess
        if args[0] == "lsjson" and "--stat" in args:
            nome = str(args[-1]).rpartition("/")[2]
            return cp(args, 0, json.dumps(next((i for i in self.itens if i["Name"] == nome), None)), "")
        if args[0] == "lsjson":
            return cp(args, 0, json.dumps(self.itens), "")
        if args[0] in ("copyto", "deletefile"):
            return cp(args, 0, "", "")
        return super()._run(args, timeout)


def test_conferencia_por_pasta_lista_uma_vez_e_responde_os_irmaos(tmp_path):
    rc = PastaComTres()
    rc.orcamento = A.Orcamento(caminho=tmp_path / "consumo.json", maq="vm2")
    rc.pastas = {}
    pasta = A.NUVENS["remotos"]["gdrive"]["frio"] + "/vm2/integra_x"
    for n in ("a.pdf", "b.pdf", "c.pdf"):
        assert rc.stat(f"{pasta}/{n}")["Hashes"]["md5"] == "h" + n
    assert len([c for c in rc.chamadas if c[0] == "lsjson"]) == 2          # tamanho + hash, uma vez só; nenhum --stat
    assert not any("--stat" in c for c in rc.chamadas)
    assert rc.stat(f"{pasta}/sumiu.pdf") is None                           # controle negativo: confere um a um
    assert any("--stat" in c for c in rc.chamadas)
    (tmp_path / "novo").write_bytes(b"1234567")
    rc.itens.append({"Name": "d.pdf", "Size": 7, "Hashes": {"md5": "hd.pdf"}})
    rc.enviar(tmp_path / "novo", f"{pasta}/d.pdf")                          # envio esquece a pasta: o novo é visto
    assert rc.stat(f"{pasta}/d.pdf")["Hashes"]["md5"] == "hd.pdf"


def test_conferencia_por_pasta_nao_lista_com_hash_pasta_grande_nem_sem_ligar(tmp_path):
    rc = PastaComTres(tamanho=A.Rclone.PASTA_LOTE_MAX)                      # 3 × 2 GiB: hash em lote leria tudo
    rc.orcamento = A.Orcamento(caminho=tmp_path / "consumo.json", maq="vm2")
    rc.pastas = {}
    pasta = A.NUVENS["remotos"]["gdrive"]["frio"] + "/vm2/pacotes"
    assert rc.stat(f"{pasta}/a.pdf")["Name"] == "a.pdf"
    assert not any(c[0] == "lsjson" and "--hash" in c and "--stat" not in c for c in rc.chamadas)
    desligado = PastaComTres()
    desligado.orcamento = A.Orcamento(caminho=tmp_path / "consumo2.json", maq="vm2")
    desligado.stat(f"{pasta}/a.pdf")
    assert all("--stat" in c for c in desligado.chamadas if c[0] == "lsjson")   # padrão segue um a um


def test_hd_por_sftp_calcula_o_hash_da_pasta_num_comando_so(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_MAQUINA", "vm2")
    rc = PastaComTres()
    rc.orcamento = A.Orcamento(caminho=tmp_path / "consumo.json", maq="vm2")
    rc.pastas = {}
    scripts = []

    def ssh(host, script, timeout=1800):
        scripts.append((host, script))
        return subprocess.CompletedProcess([], 0, "a.pdf|7|AABBCCDDEEFF00112233445566778899\n"
                                                  "b.pdf|9|AABBCCDDEEFF00112233445566778899\nlixo\n", "")
    rc._ssh = ssh
    real = json.loads((A.REPO / "config" / "armazenamento_nuvens.json").read_text(encoding="utf-8"))["remotos"]["hd2"]
    monkeypatch.setitem(A.NUVENS, "remotos", {"hd2": real})                # o atalho é o da configuração de produção
    pasta = "hd2:frio/vm2/JFN-worker/data/sei_cache/integra_x"
    assert rc.stat(f"{pasta}/a.pdf")["Hashes"] == {"md5": "aabbccddeeff00112233445566778899"}
    assert scripts[0][0] == "it-campo" and r"F:\JFN-Frio\porta\frio\vm2\JFN-worker\data\sei_cache\integra_x'" in scripts[0][1]
    assert not any("--hash" in c for c in rc.chamadas)                    # nenhum hash pelo rclone (10 s por arquivo)
    assert rc.stat(f"{pasta}/b.pdf")["Hashes"]["md5"] == "hb.pdf"          # tamanho não bate com a listagem: um a um
    assert len(scripts) == 1
    monkeypatch.setenv("JFN_MAQUINA", "itcampo")                           # no próprio it-campo o HD é disco local
    local = PastaComTres()
    local.orcamento = A.Orcamento(caminho=tmp_path / "c2.json", maq="itcampo")
    local.pastas = {}
    local._ssh = ssh
    local.stat(f"{pasta}/a.pdf")
    assert len(scripts) == 1


@pytest.mark.parametrize("disco,esperado", [(50.0, "ok"), (Z.PRESSAO_PCT, "insuficiente")])
def test_ciclo_com_disco_no_limiar_que_nao_libera_nada_nao_e_ok(amb, monkeypatch, disco, esperado):
    """12/12/2026: VM-2 a 95% com ciclo «ok» sem liberar um byte. Liberou → ok; nada a liberar no limiar → sem_efeito.
    Liberou e o disco segue sob pressão → insuficiente (24/12). O disco é fixado: lido da máquina, o teste caía na VM-2."""
    monkeypatch.setattr(Z, "disco_pct", lambda alvo="/": disco)
    tmp, raiz = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "quarentena", idade_dias=1)], aviso_disco_pct=0)
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)["status"] == esperado
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    rel = Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert rel["status"] == "sem_efeito" and rel["liberado_gb"] == 0 and not rel["falhas"]


def test_vms_tem_limite_de_60_e_o_pdf_sei_da_vm1_tem_saida():
    """Dono 15/12/2026: «vm1 vm2 e vm3 não podem ficar com mais de 60% de storage cheio, o zelador tem que colocar
    abaixo e mandar pro hd2». A VM-1 estava a 80% com 32 GB de PDF SEI sem rota."""
    ps = Z.perfis()
    assert ps["vm1"].aviso_disco_pct == ps["vm2"].aviso_disco_pct == ps["vm3"].aviso_disco_pct == Z.LIMITE_VMS_PCT == 60.0
    assert ("integra_*", "*.pdf", True) in [(r.subpastas, r.padrao, r.parcial) for r in ps["vm3"].raizes]   # 21/12/2026
    cache = Z.HOME / "JFN" / "data" / "sei_cache"
    rotas = [(r.modo, r.padrao, r.subpastas) for r in ps["vm1"].raizes if r.caminho == cache]
    assert ("pastas", "*.pdf", "integra_*") in rotas and ("arquivos", "INTEGRA_*.pdf", "*") in rotas
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "fluxo.yaml").read_text())
    rot = next(v for v in cfg.values() if isinstance(v, dict) and "zelador_vm3" in v)
    for nome in ("zelador_vm1_se_precisar", "zelador_vm2_se_precisar", "zelador_vm3_se_precisar", "zelador_vm3"):
        cmd = rot[nome]["comando"]
        assert cmd[cmd.index("--se-precisar") + 1] == "60", nome


def test_nenhum_remoto_passa_de_90_por_cento():
    """Dono 16/12/2026: «os drives com no máx 90%». Margem pequena num remoto grande não deixa passar do teto;
    margem maior que 10% continua valendo (o mais conservador vence)."""
    assert A.folga_bytes({"margem_gb": 50}, 4000e9) == pytest.approx(400e9)      # HD2: 10% > 50 GB
    assert A.folga_bytes({"margem_gb": 5}, 15e9) == pytest.approx(5e9)          # margem > 10%: vale a margem
    assert A.folga_bytes({"margem_gb": 0, "teto_uso": 0.8}, 100e9) == pytest.approx(20e9)
    for nome, cfg in A.NUVENS["remotos"].items():
        total = float(cfg.get("armazenamento_gb") or 100) * 1e9
        assert total - A.folga_bytes(cfg, total) <= 0.90 * total + 1, nome


def test_mega_apaga_sem_lixeira(tmp_path):
    """Dono 16/12/2026: no MEGA a lixeira conta na cota — a retenção apaga de vez (`apagar_flags`); os outros não mudam."""
    rc = _rc(tmp_path)
    rc.apagar(A.NUVENS["remotos"]["mega"]["frio"] + "/x")
    rc.apagar(A.NUVENS["remotos"]["b2"]["frio"] + "/x")
    apagados = [a for a in rc.chamadas if a[0] == "deletefile"]
    assert apagados[0][1:-1] == ["--mega-hard-delete"] and apagados[0][-1].startswith("mega:")
    assert apagados[1] == ["deletefile", A.NUVENS["remotos"]["b2"]["frio"] + "/x"]


def test_orfaos_das_nuvens_viram_externos_achaveis_e_somem_quando_indexados(tmp_path, monkeypatch):
    """Dono 16/12/2026: «há vários lixos guardados em vários lugares». Arquivo do remoto fora de TODOS os índices
    (o local e os das outras máquinas) é registrado como órfão — nunca apagado — e o `onde` o acha pelo processo.
    Controle negativo: o que um índice conhece (local ou alheio) e a pasta do índice exportado não são órfãos."""
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "outros")
    (tmp_path / "outros").mkdir()
    outro = A.conectar(tmp_path / "outros" / "vm2.db")
    outro.execute("INSERT INTO copias(chave, destino, url, status) VALUES('vm2/x.tar', 'gdrive', 'gdrive:frio/vm2/x.tar', 'ok')")
    outro.commit()
    outro.close()
    con = A.conectar()
    con.execute("INSERT INTO copias(chave, destino, url, status) VALUES('vm1/a.db.gz', 'gdrive', 'gdrive:frio/vm1/a.db.gz', 'ok')")
    lst = ["frio/vm1/a.db.gz", "frio/vm2/x.tar", "indice/vm1.db",
           "frio/vm2/arquivo_frio/sei_cache/integra_020001_000408_2025__ae2076b80346.tar"]
    con.executemany("INSERT INTO remotos VALUES('gdrive', ?, 1000, 'abc', NULL, '2026-12-16')", [(p,) for p in lst])
    con.commit()
    r = A.registrar_orfaos(con, ["gdrive"])
    assert r == {"gdrive": {"arquivos": 1, "bytes": 1000}}
    ext = con.execute("SELECT origem, onde, status FROM externos").fetchall()
    assert [tuple(e) for e in ext] == [("orfao:gdrive",
                                         "gdrive:frio/vm2/arquivo_frio/sei_cache/integra_020001_000408_2025__ae2076b80346.tar",
                                         "orfao")]
    achados = [x for x in A.onde("020001/000408/2025") if x.get("externo")]
    assert len(achados) == 1 and achados[0]["status"] == "orfao"
    con.execute("INSERT INTO copias(chave, destino, url, status) VALUES(?, 'gdrive', ?, 'ok')",
                ("vm2/arquivo_frio/sei_cache/integra_020001_000408_2025__ae2076b80346.tar",
                 "gdrive:frio/vm2/arquivo_frio/sei_cache/integra_020001_000408_2025__ae2076b80346.tar"))
    assert A.registrar_orfaos(con, ["gdrive"]) == {"gdrive": {"arquivos": 0, "bytes": 0}}
    assert con.execute("SELECT COUNT(*) FROM externos").fetchone()[0] == 0


def test_manifestos_do_disco_entram_no_indice_e_o_onde_acha(tmp_path, monkeypatch):
    """Dono 16/12/2026: «indexa o HD2 inteiro» · «indexa absolutamente tudo». O caminho de cada arquivo já vem do
    inventário do PG; daqui sai o que só os manifestos do disco sabem — a ORIGEM de cada cópia e os MEMBROS de cada
    pacote —, com md5, achável pelo processo. Refeito a cada ciclo; disco desmontado mantém o índice anterior."""
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "outros")
    frio = tmp_path / "F" / "JFN-Frio"
    (frio / "_indice").mkdir(parents=True)
    (frio / "_indice" / "indice.jsonl").write_text(json.dumps({
        "caminho_hd": "D:/JFN-Frio/sei/integra_020001_001026_2025/015.pdf", "origem": "vm2:~/arquivo_frio/sei_pdfs",
        "origem_rel": "integra_020001_001026_2025/015.pdf", "md5": "05a1"}) + "\n" + "lixo que não é json\n")
    (frio / "_indice" / "hd1.jsonl").write_text(json.dumps({
        "de": "D:/JFN-Frio/00-LEIAME.md", "para": "F:/JFN-Frio/00-LEIAME.md", "md5": "74cb"}) + "\n")
    (frio / "_indice" / "pacotes.jsonl").write_text(json.dumps({
        "origem": "it-campo:C:/JFN-Arquivo/sei_arquivo_substituido/020003_000053_2026__x/manifest.json",
        "pacote": "D:/JFN-Frio/itcampo_c_tar/p_00001.tar.gz", "membro": "020003_000053_2026__x/manifest.json",
        "bytes": 33, "md5": "8770", "em": "2026-12-02"}) + "\n")
    monkeypatch.setitem(A.NUVENS, "discos_inteiros", [
        {"nome": "hd2", "raiz_local": str(frio), "so_no": ["teste"], "manifestos": "_indice"}])
    con = A.conectar()
    assert A.indexar_discos(con, maq="teste") == {"hd2": {"arquivos_com_origem": 2, "membros_de_pacote": 1}}
    pdf = con.execute("SELECT caminho_original, onde, hash FROM externos WHERE onde LIKE '%015.pdf'").fetchone()
    assert tuple(pdf) == ("vm2:~/arquivo_frio/sei_pdfs/integra_020001_001026_2025/015.pdf",
                          "hd2:sei/integra_020001_001026_2025/015.pdf", "05a1")
    assert [x["onde"] for x in A.onde("020003/000053/2026") if x.get("externo")] == [
        "hd2:itcampo_c_tar/p_00001.tar.gz#020003_000053_2026__x/manifest.json"]
    assert [x["onde"] for x in A.onde("020001/001026/2025") if x.get("externo")] == [
        "hd2:sei/integra_020001_001026_2025/015.pdf"]
    shutil.rmtree(frio)                                                       # disco desmontado
    assert "erro" in A.indexar_discos(con, maq="teste")["hd2"]
    assert con.execute("SELECT COUNT(*) FROM externos").fetchone()[0] == 3    # índice anterior mantido
    assert not A.indexar_discos(con, maq="vm1")                               # máquina que não vê o disco


def test_onde_acha_orfao_pelo_cnpj(tmp_path, monkeypatch):
    """16/12/2026: as análises órfãs do R2 ficam em anexos/analises/<cnpj>/ — a busca por CNPJ não olhava `externos`."""
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "outros")
    con = A.conectar()
    with con:
        con.execute("INSERT INTO externos VALUES(?,?,?,?,?,?,?,?)", ("orfao:r2", "anexos/analises/24006302000488/a.json",
                    "r2:anexos/analises/24006302000488/a.json", None, None, 10, "2026-12-16", "orfao"))
    assert [x["onde"] for x in A.onde("24006302000488") if x.get("externo")] == [
        "r2:anexos/analises/24006302000488/a.json"]


def test_repetidos_no_remoto_saem_e_uma_copia_sempre_fica(tmp_path, monkeypatch):
    """Dono 16/12/2026: «Apagar repetições». Fica toda cópia referenciada por índice; sem referência, fica a do caminho
    canônico (fora de .cache/); sem md5, nada decide; o índice exportado não entra; sai sem lixeira."""
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "outros")
    monkeypatch.setitem(A.NUVENS["remotos"], "gdrive", {**A.NUVENS["remotos"]["gdrive"],
                                                       "sem_lixeira_flags": ["--drive-use-trash=false"]})
    con = A.conectar()
    linhas = [("frio/itcampo/.cache/jfn-frio/x/040.pdf", 20, "aa"), ("frio/itcampo/JFN-worker/x/040.pdf", 20, "aa"),
              ("frio/vm2/x/040.pdf", 20, "aa"),           # sem referência: fica o mais curto fora de .cache/
              ("frio/u/ref.tar", 9, "bb"), ("frio/u/copia.tar", 9, "bb"),       # grupo com referência
              ("frio/s/a.pdf", 5, None), ("frio/s/b.pdf", 5, None),             # sem md5: não decide
              ("indice/i.db", 7, "cc"), ("frio/i.db", 7, "cc")]                 # o índice exportado não conta
    with con:
        con.executemany("INSERT INTO remotos(remoto, caminho, bytes, md5, visto_em) VALUES('gdrive',?,?,?,'2026-12-16')",
                        linhas)
    monkeypatch.setattr(A, "_conhecidos", lambda con, nomes: {"gdrive": {"frio/u/ref.tar"}})

    class RC:
        apagados = []

        def apagar(self, remoto, extra=()):
            self.apagados.append((remoto, extra))
            return True, ""
    rc = RC()
    ens = A.apagar_repetidos(con, rc, "gdrive", aplicar=False)
    assert (ens["grupos"], ens["repetidos"], ens["bytes"], rc.apagados) == (2, 3, 49, [])
    r = A.apagar_repetidos(con, rc, "gdrive")
    assert r["apagados"] == 3 and not r["falhas"]
    assert sorted(x[0] for x in rc.apagados) == ["gdrive:frio/itcampo/.cache/jfn-frio/x/040.pdf",
                                                 "gdrive:frio/itcampo/JFN-worker/x/040.pdf", "gdrive:frio/u/copia.tar"]
    assert all(x[1] == ("--drive-use-trash=false",) for x in rc.apagados)
    ficam = {c for (c,) in con.execute("SELECT caminho FROM remotos")}
    assert {"frio/vm2/x/040.pdf", "frio/u/ref.tar", "frio/s/a.pdf", "frio/s/b.pdf"} <= ficam
    assert con.execute("SELECT count(*) FROM journal WHERE acao='apagar_repetido'").fetchone()[0] == 3
    assert A.apagar_repetidos(con, rc, "gdrive")["repetidos"] == 0                  # idempotente


def test_repetidos_com_limite_apaga_ate_o_teto_e_o_resto_fica_para_a_proxima(tmp_path, monkeypatch):
    """16/12/2026: ~16 s por exclusão no Drive — 1.070 repetições levariam ~5 h; a rotina diária apaga até o limite."""
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "outros")
    con = A.conectar()
    with con:
        con.executemany("INSERT INTO remotos(remoto, caminho, bytes, md5, visto_em) VALUES('gdrive',?,?,?,'2026-12-16')",
                        [(f"frio/x/{i}.pdf", 10, "aa") for i in range(5)])
    monkeypatch.setattr(A, "_conhecidos", lambda con, nomes: {"gdrive": set()})

    class RC:
        def apagar(self, remoto, extra=()):
            return True, ""
    assert A.apagar_repetidos(con, RC(), "gdrive", limite=2)["apagados"] == 2
    r = A.apagar_repetidos(con, RC(), "gdrive", limite=2)
    assert (r["repetidos"], r["apagados"]) == (2, 2)
    assert A.apagar_repetidos(con, RC(), "gdrive", limite=2)["repetidos"] == 0
    assert con.execute("SELECT count(*) FROM remotos").fetchone()[0] == 1          # uma cópia sempre fica


def test_repeticao_que_ja_sumiu_do_remoto_nao_e_falha(tmp_path, monkeypatch):
    """16/12/2026: 8 de 9 apagadas e a 9ª «object not found» (já não estava lá) virava rc 2 e a rotina voltava à fila.
    Controle negativo: outro erro continua falha e a linha fica no índice."""
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "indice.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "outros")
    con = A.conectar()
    with con:
        con.executemany("INSERT INTO remotos(remoto, caminho, bytes, md5, visto_em) VALUES('gdrive',?,?,?,'2026-12-16')",
                        [("frio/a.pdf", 10, "aa"), ("frio/x/a.pdf", 10, "aa"), ("frio/b.pdf", 10, "bb"),
                         ("frio/x/b.pdf", 10, "bb")])
    monkeypatch.setattr(A, "_conhecidos", lambda con, nomes: {"gdrive": set()})

    class RC:
        def apagar(self, remoto, extra=()):
            return False, ("ERROR : x: object not found" if remoto.endswith("a.pdf") else "ERROR : quota exceeded")
    r = A.apagar_repetidos(con, RC(), "gdrive")
    assert r["apagados"] == 1 and len(r["falhas"]) == 1 and "quota" in r["falhas"][0]
    assert con.execute("SELECT count(*) FROM remotos WHERE md5='aa'").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM remotos WHERE md5='bb'").fetchone()[0] == 2


def test_repetida_referenciada_e_reapontada_e_so_entao_sai(tmp_path, monkeypatch):
    """16/12/2026: 1.099 das 1.100 repetições do Drive eram referenciadas por índices (it-campo e VM-2). Cada máquina
    reaponta o SEU índice para a cópia canônica que a âncora (it-campo) referencia; a VM-1 só apaga o que, na visão
    dela, ninguém referencia — índice velho de outra máquina só faz guardar mais."""
    outros = tmp_path / "outros"
    outros.mkdir()
    monkeypatch.setitem(A.NUVENS["remotos"], "gdrive", {**A.NUVENS["remotos"]["gdrive"], "ancora_repetidos": "itcampo"})
    cache, worker, vm2 = ("frio/itcampo/.cache/jfn-frio/x/040.pdf", "frio/itcampo/JFN-worker/x/040.pdf",
                          "frio/vm2/JFN-worker/x/040.pdf")

    def indice(caminho, maq, urls, foto=False):
        monkeypatch.setattr(A, "caminho_indice", lambda: caminho)
        monkeypatch.setattr(A, "maquina", lambda: maq)
        con = A.conectar()
        with con:
            for i, u in enumerate(urls):
                con.execute("INSERT INTO copias(chave, destino, url, status) VALUES(?,?,?,'ok')", (f"{maq}{i}", "gdrive",
                            "gdrive:" + u))
            if foto:
                con.executemany("INSERT INTO remotos(remoto, caminho, bytes, md5, visto_em) VALUES('gdrive',?,20,'aa','x')",
                                [(cache,), (worker,), (vm2,)])
        return con
    itc = indice(outros / "itcampo.db", "itcampo", [cache, worker])
    itc.close()
    v2 = indice(outros / "vm2.db", "vm2", [vm2])
    v2.close()
    monkeypatch.setattr(A, "dir_indices_outros", lambda: outros)
    vm1 = indice(tmp_path / "vm1.db", "vm1", [], foto=True)

    class RC:
        apagados = []

        def apagar(self, remoto, extra=()):
            self.apagados.append(remoto)
            return True, ""
    rc = RC()
    assert A.apagar_repetidos(vm1, rc, "gdrive")["repetidos"] == 0          # todas referenciadas: nada sai
    # a VM-2 reaponta o seu (a âncora referencia `worker`, a canônica dela), o it-campo reaponta o `.cache`
    for maq in ("vm2", "itcampo"):
        monkeypatch.setattr(A, "caminho_indice", lambda m=maq: outros / f"{m}.db")
        monkeypatch.setattr(A, "dir_indices_outros", lambda: tmp_path / "visao")
        (tmp_path / "visao").mkdir(exist_ok=True)
        import shutil
        vm1.execute("PRAGMA wal_checkpoint(TRUNCATE)")                      # a cópia leva a foto que está no WAL
        shutil.copy(tmp_path / "vm1.db", tmp_path / "visao" / "vm1.db")
        for o in ("itcampo", "vm2"):
            if o != maq:
                shutil.copy(outros / f"{o}.db", tmp_path / "visao" / f"{o}.db")
        monkeypatch.setattr(A, "maquina", lambda m=maq: m)
        con = A.conectar()
        assert A.reapontar_repetidos(con, "gdrive") == 1
        assert {u for (u,) in con.execute("SELECT url FROM copias")} == {"gdrive:" + worker}
        con.close()
        shutil.rmtree(tmp_path / "visao")
    monkeypatch.setattr(A, "caminho_indice", lambda: tmp_path / "vm1.db")
    monkeypatch.setattr(A, "dir_indices_outros", lambda: outros)
    monkeypatch.setattr(A, "maquina", lambda: "vm1")
    r = A.apagar_repetidos(vm1, rc, "gdrive")
    assert r["apagados"] == 2 and sorted(rc.apagados) == sorted(["gdrive:" + cache, "gdrive:" + vm2])


def test_repetida_que_ja_saiu_e_seguida_ate_a_igual_que_ficou(amb, tmp_path):
    """31/12/2026: 43 cópias apagadas em 25/12 seguiam «ok» no índice do it-campo, e o ciclo dele abortava."""
    (tmp_path / "outros").mkdir()
    vm1 = A.conectar(tmp_path / "outros" / "vm1.db")
    md5, outro = "a" * 32, "b" * 32
    for alvo, m, fica in (("gdrive:x/1", md5, "gdrive:x/2"), ("gdrive:x/2", md5, "gdrive:x/3 com nome"), ("gdrive:y/1", outro, "gdrive:y/2")):
        vm1.execute("INSERT INTO journal(acao, alvo, detalhe) VALUES('apagar_repetido', ?, ?)", (alvo, f"md5 {m} · 20 B · fica {fica}"))
    vm1.commit()
    vm1.execute("PRAGMA journal_mode=DELETE")                       # a cópia de outra máquina chega sem diário ao lado
    vm1.close()
    con = A.conectar()
    for chave, u in (("a", "gdrive:x/1"), ("b", "gdrive:y/1"), ("c", "gdrive:z/1")):
        con.execute("INSERT INTO unidades(chave, md5, bytes) VALUES(?,?,20)", (chave, md5))
        con.execute("INSERT INTO copias(chave, destino, url, status) VALUES(?,'gdrive',?,'ok')", (chave, u))
    assert A.seguir_apagados(con) == 1
    assert [u for (u,) in con.execute("SELECT url FROM copias ORDER BY chave")] == ["gdrive:x/3 com nome", "gdrive:y/1", "gdrive:z/1"]
    assert A.seguir_apagados(con) == 0


def test_toda_maquina_limpa_o_temporario_da_porta_e_o_itcampo_solta_o_cache_em_2_dias():
    """21/12/2026: 59 GB de download interrompido em ~/.zelador/tmp e o C: do it-campo a 99,8%."""
    ps = Z.perfis()
    for nome in ("vm1", "vm2", "vm3", "itcampo"):
        assert str(Z.HOME / ".zelador" / "tmp" / "*") in ps[nome].tmp_globs, nome
    assert [r.idade_dias for r in ps["itcampo"].raizes if r.classe == "sei_pdf"] == [2]
    assert Z.Perfil("teste", []).tmp_globs == []                      # perfil de teste nunca mexe na pasta real


def _pacote_de_um_processo(tmp, raiz, nuvem):
    pasta = raiz / "integra_070002_021988_2025"
    corpos = {p.name: p.read_bytes() for p in pasta.iterdir()}
    for aplicar in (False, True):                                    # ensaio, depois o ciclo que sobe e apaga o local
        Z.rodar(_perfil(raiz), aplicar, rc=nuvem, con=A.conectar(), avisar_fn=lambda _t: True)
    assert not (pasta / "000.pdf").exists()
    return pasta, corpos


def test_um_pacote_baixado_serve_os_vizinhos_do_processo(amb, monkeypatch):
    """21/12/2026: cada PDF baixava o pacote inteiro (780 MB) de novo."""
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    pasta, corpos = _pacote_de_um_processo(tmp, raiz, nuvem)
    vezes = []
    baixar = nuvem.baixar
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: vezes.append(a[0]) or baixar(*a, **k))
    for nome, corpo in corpos.items():
        assert A.obter(pasta / nome, rc=nuvem).read_bytes() == corpo
    assert len(vezes) == 1
    assert not list((tmp / "tmp").iterdir())


def test_pacote_no_disco_montado_e_lido_no_lugar(amb, monkeypatch):
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    pasta, corpos = _pacote_de_um_processo(tmp, raiz, nuvem)
    monkeypatch.setattr(A, "_no_disco_local", lambda url: nuvem._p(url))
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: pytest.fail("não era para copiar o pacote"))
    assert A.obter(pasta / "001.pdf", rc=nuvem).read_bytes() == corpos["001.pdf"]


def test_avulso_no_disco_local_vem_sem_rclone_e_fica_la(amb, monkeypatch):
    """28/12/2026: a procura por conteúdo abria um `rclone` por PDF (~7 s) numa pasta de 600, com o HD2 na própria máquina."""
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    pdf = raiz / "integra_070002_005877_2024" / "638.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"%PDF avulso")
    A.guardar(pdf, "sei_pdf", apagar_local=True, rc=nuvem, con=A.conectar())
    monkeypatch.setattr(A, "_no_disco_local", lambda url: nuvem._p(url))
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: pytest.fail("não era para usar o rclone"))
    achados = list(A.guardados_do_processo("070002/005877/2024", rc=nuvem))
    assert [p.read_bytes() for p in achados] == [b"%PDF avulso"]
    con = A.conectar()
    assert all(nuvem._p(u).is_file() for (u,) in con.execute("SELECT url FROM copias"))      # o original continua no disco


def test_procura_por_conteudo_avisa_o_que_nao_veio(amb, monkeypatch):
    """28/12/2026: pacote que não baixou era engolido, e a procura contava como completa."""
    tmp, raiz = amb
    nuvem = NuvemFalsa(tmp / "nuvem")
    pdf = raiz / "integra_070002_005878_2024" / "001.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"%PDF fora")
    A.guardar(pdf, "sei_pdf", apagar_local=True, rc=nuvem, con=A.conectar())
    assert A.quantos_guardados("070002/005878/2024") == 1 and A.quantos_guardados("999999/000001/2025") == 0
    monkeypatch.setattr(A, "_baixar_de", lambda *a, **k: None)
    with pytest.raises(A.Indisponivel, match="1 arquivo"):
        list(A.guardados_do_processo("070002/005878/2024", rc=nuvem))


def test_disco_local_so_na_maquina_que_o_monta(tmp_path, monkeypatch):
    monkeypatch.setitem(A.NUVENS, "discos_inteiros", [{"nome": "hd2", "raiz_local": str(tmp_path), "so_no": ["itcampo"]}])
    (tmp_path / "porta" / "frio").mkdir(parents=True)
    (tmp_path / "porta" / "frio" / "x.tar").write_bytes(b"1")
    monkeypatch.setenv("JFN_MAQUINA", "itcampo")
    assert A._no_disco_local("hd2:frio/x.tar") == tmp_path / "porta" / "frio" / "x.tar"
    assert A._no_disco_local("hd2:frio/nao.tar") is None and A._no_disco_local("gdrive:frio/x.tar") is None
    monkeypatch.setenv("JFN_MAQUINA", "vm2")
    assert A._no_disco_local("hd2:frio/x.tar") is None


def test_arquivo_que_o_e7_apaga_no_meio_nao_aborta_o_ciclo(amb, monkeypatch):
    """22/12/2026: um PDF arquivado por outro estágio durante o ciclo cancelava a liberação de tudo."""
    tmp, raiz = amb
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "sei_pdf", idade_dias=1, subpastas="integra_*", padrao="*.pdf")],
                      aviso_disco_pct=101)
    Z.rodar(perfil, aplicar=False, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True)
    todos = _arquivos(raiz)
    orig_enviar, orig_pacote, n = Z.enviar, A.unidade_pacote, []

    def enviar(c):
        todos[0].unlink()                                  # some ANTES do pacote da 1ª pasta
        return orig_enviar(c)

    def pacote(alvo, arquivos, *a, **k):
        if alvo != todos[0].parent and not n:              # some DURANTE o pacote da 2ª pasta
            n.append(sorted(arquivos)[-1])
            n[0].unlink()
        return orig_pacote(alvo, arquivos, *a, **k)
    monkeypatch.setattr(Z, "enviar", enviar)
    monkeypatch.setattr(A, "unidade_pacote", pacote)
    rel = Z.rodar(perfil, aplicar=True, rc=NuvemFalsa(tmp / "nuvem"), con=A.conectar(), avisar_fn=lambda t: True,
                  ensaio_flag=Z.ESTADO / "ensaio_ok-teste.json")
    assert rel["status"] == "ok" and rel["falhas"] == [] and rel["enviados"] == 1
    sobrou = _arquivos(raiz)
    assert sobrou and all(f.parent == n[0].parent for f in sobrou)      # a 2ª pasta fica inteira para o próximo ciclo


def test_arquivo_que_some_enquanto_o_lote_e_assinado_nao_derruba_o_ciclo(tmp_path, monkeypatch):
    """22/12/2026: `_agrupar` assinava minutos depois da lista; um PDF arquivado nesse meio derrubava a rodada (rc=1)."""
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(b"a" * 10)
    b.write_bytes(b"b" * 7)
    real = A.assinatura_de

    def some_no_meio(arquivos, base):
        b.unlink(missing_ok=True)
        return real(arquivos, base)
    monkeypatch.setattr(A, "assinatura_de", some_no_meio)
    assert Z.assinar_vivos([a, b], tmp_path) == ([a], 10, real([a], tmp_path))
    a.unlink()
    assert Z.assinar_vivos([a, b], tmp_path)[0] == []


def test_agrupar_ignora_o_que_ja_sumiu(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "_tmp_base", lambda: str(tmp_path))
    a, b = tmp_path / "p/a.pdf", tmp_path / "p/b.pdf"
    a.parent.mkdir()
    a.write_bytes(b"a" * 10)
    raiz = Z.Raiz(tmp_path, "sei_pdf", idade_dias=1, lote_mb=50)
    c = type("C", (), {"candidatos": [(raiz, a.parent, [a, b], 17, "x")]})()
    Z._agrupar(c, raiz, 0)
    assert [(x[2], x[3]) for x in c.candidatos] == [([a], 10)]


def test_pasta_de_trabalho_de_processo_morto_sai_sozinha(tmp_path):
    """22/12/2026: 32 GB de `tmp*` esquecidos na porta do it-campo, à espera do ciclo do zelador."""
    velho, novo, outro = tmp_path / "tmpvelho", tmp_path / "tmpnovo", tmp_path / "ciclo-123"
    for d in (velho, novo, outro):
        d.mkdir()
        (d / "u").write_bytes(b"x")
    for d in (velho, outro):
        os.utime(d, (time.time() - 30 * 3600,) * 2)
    assert A._varrer_tmp(tmp_path) == 1
    assert not velho.exists() and novo.exists() and outro.exists()       # só a pasta temporária, e só a parada


def test_pasta_de_trabalho_sai_assim_que_o_dono_morre(tmp_path):
    """24/12/2026: 31 GB de um dia só na VM-2 — esperar 24 h não segura. O nome diz o processo e a hora em que nasceu."""
    p = subprocess.Popen(["sleep", "30"])
    try:
        viva = tmp_path / f"p{p.pid}-{A._nascimento(p.pid)}"
        numero_reusado = tmp_path / f"p{p.pid}-1"
        for d in (viva, numero_reusado):
            d.mkdir()
            (d / "u").write_bytes(b"x")
        assert A._varrer_tmp(tmp_path) == 1 and viva.exists() and not numero_reusado.exists()
    finally:
        p.kill()
        p.wait()
    assert A._varrer_tmp(tmp_path) == 1 and not viva.exists()


def test_sob_pressao_o_reobtivel_sai_com_meio_dia_e_o_insubstituivel_espera():
    pdf, banco = Z.Raiz(Path("/x"), "sei_pdf", idade_dias=2), Z.Raiz(Path("/x"), "backup_db", idade_dias=14)
    assert Z.idade_minima(pdf, 79.9) == 2 and Z.idade_minima(pdf, 80) == 0.5
    assert Z.idade_minima(banco, 99) == 14


def test_jobs_simultaneos_do_mesmo_pacote_baixam_uma_vez_so(amb, monkeypatch):
    """22/12/2026: 20 jobs de texto do mesmo processo baixavam juntos o mesmo pacote de 245 MB no it-campo."""
    import threading
    tmp, raiz = amb
    monkeypatch.setattr(A, "HOME", tmp / "casa")
    nuvem = NuvemFalsa(tmp / "nuvem")
    baixados = []
    original = nuvem.baixar

    def lento(remoto, local, nbytes=0, amostra=False):
        baixados.append(remoto)
        time.sleep(0.3)
        return original(remoto, local, nbytes, amostra)
    pasta, corpos = _pacote_de_um_processo(tmp, raiz, nuvem)
    monkeypatch.setattr(nuvem, "baixar", lento)
    lidos = []
    ts = [threading.Thread(target=lambda a=a: lidos.append(A.obter(pasta / a, rc=nuvem).read_bytes() == corpos[a])) for a in corpos]
    for x in ts:
        x.start()
    for x in ts:
        x.join()
    assert len(lidos) == len(corpos) > 1 and all(lidos) and len(baixados) == 1


def test_pedido_que_chegou_ao_cache_durante_o_download_serve(tmp_path):
    """22/12/2026: devolvia None e o job baixava o pacote de novo, da cópia seguinte."""
    import tarfile
    alvo, tar = tmp_path / "cache" / "a.pdf", tmp_path / "p.tar"
    alvo.parent.mkdir()
    alvo.write_bytes(b"x")
    with tarfile.open(tar, "w") as tf:
        tf.add(alvo, arcname="a.pdf")
    assert A._tirar_do_pacote(tar, {"nome": "a.pdf", "md5": A.hashes(alvo)[0]}, [], alvo, tmp_path) == alvo


def test_pacote_desta_maquina_e_lido_por_posicao_sem_reler_o_indice(tmp_path, monkeypatch):
    """29/12/2026: 58% do tempo do leitor de texto era percorrer o índice do pacote no HD2 para tirar um documento."""
    import tarfile
    monkeypatch.setattr(A, "HOME", tmp_path / "casa")
    (tmp_path / "o").mkdir()
    corpos = {f"p/{'nome comprido ' * 12}{i}.pdf": bytes([65 + i]) * (700 + i) for i in range(4)}      # nome > 100: cabeçalho estendido
    tar = tmp_path / "p.tar"
    with tarfile.open(tar, "w") as tf:
        for n, c in corpos.items():
            (f := tmp_path / "o" / "x").write_bytes(c)
            tf.add(f, arcname=n)
    membros = [{"nome": n, "md5": A.hashlib.md5(c).hexdigest()} for n, c in corpos.items()]
    destinos = [tmp_path / "cache" / f"{i}.pdf" for i in range(4)]
    assert A._tirar_do_pacote(tar, membros[2], [(membros[3], destinos[3])], destinos[2], tmp_path, True) == destinos[2]
    monkeypatch.setattr(A.tarfile, "open", lambda *a, **k: pytest.fail("releu o índice do pacote"))
    assert A._tirar_do_pacote(tar, membros[0], [], destinos[0], tmp_path, True) == destinos[0]
    assert [d.read_bytes() for d in (destinos[0], destinos[2], destinos[3])] == [list(corpos.values())[i] for i in (0, 2, 3)]
    assert A._tirar_do_pacote(tar, {**membros[1], "md5": "0" * 32}, [], destinos[1], tmp_path, True) is None      # md5 é quem decide
    assert not destinos[1].exists()


def test_snapshot_nao_recomeca_quando_outro_processo_grava(tmp_path, monkeypatch):
    """23/12/2026: o backup do compliance.db recomeçava do zero a cada gravação alheia e estourava o prazo de 3 h."""
    import gzip
    import sqlite3

    from compliance_agent import armazenamento as A
    base = tmp_path / "viva.db"
    con = sqlite3.connect(base)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t(x)")
    con.executemany("INSERT INTO t VALUES (?)", [("z" * 900,)] * 20_000)
    con.commit()
    outro = sqlite3.connect(base)
    passos = []

    class Origem(sqlite3.Connection):
        def backup(self, destino, **kw):
            def progresso(_, falta, total):
                passos.append(falta)
                if len(passos) in (5, 15, 25):
                    outro.execute("INSERT INTO t VALUES ('gravado durante a cópia')")
                    outro.commit()
            return super().backup(destino, pages=200, progress=progresso)
    real = sqlite3.connect
    monkeypatch.setattr(A.sqlite3, "connect", lambda *a, **k: real(*a, factory=Origem, **k))
    gz = A.snapshot_sqlite_gz(base, tmp_path / "copia.db.gz")
    assert passos == sorted(passos, reverse=True) and len(passos) > 25
    (tmp_path / "volta.db").write_bytes(gzip.decompress(gz.read_bytes()))
    assert real(tmp_path / "volta.db").execute("SELECT count(*) FROM t").fetchone()[0] == 20_000
    assert real(base).execute("SELECT count(*) FROM t").fetchone()[0] == 20_003


def test_copia_do_frio_sai_por_idade_e_mais_cedo_com_o_disco_cheio(amb, monkeypatch):
    """24/12/2026: 205 GB de cópias do HD2 paradas no C: do it-campo; `conteudo/` não tinha regra nenhuma."""
    base = A.cache_frio()
    idades = {"conteudo/velha.pdf": 3.0, "home/x/meio.pdf": 0.7, "conteudo/nova.pdf": 0.1, "conteudo/aberta.pdf": 3.0}
    for n in idades:
        (base / n).parent.mkdir(parents=True, exist_ok=True)
        (base / n).write_bytes(b"x" * 10)
    monkeypatch.setattr(Z, "idade_dias", lambda p: idades[str(Path(p).relative_to(base))])
    monkeypatch.setattr(Z, "aberto", lambda p: p.name == "aberta.pdf")
    con = A.conectar()

    def ciclo(dias=1.0, disco=50.0, executar=True):
        monkeypatch.setattr(Z, "disco_pct", lambda *_: disco)
        c = Z.Ciclo(Z.Perfil("t", [], cache_frio_dias=dias), executar, None, con, 1.0, id="t")
        Z.cache_do_frio(c, executar)
        return c.regenerado_bytes, {n for n in idades if (base / n).exists()}
    todas = set(idades)
    assert ciclo(dias=0) == (0, todas) and ciclo(executar=False) == (0, todas)
    assert ciclo() == (10, todas - {"conteudo/velha.pdf"})
    assert ciclo(disco=96.0) == (10, {"conteudo/nova.pdf", "conteudo/aberta.pdf"})
    assert Z.perfis()["itcampo"].cache_frio_dias == 1.0


def _guardada(amb, nome="solto.pdf", classe="sei_pdf"):
    tmp, raiz = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    arq = raiz / nome
    arq.write_bytes(os.urandom(4096))
    u = A.unidade_arquivo(arq, classe, maq="teste")
    assert A.copias_ok(A.enviar_unidade(con, nuvem, u, "c1")) == {"gdrive"}
    return nuvem, con, u


def _copia(con, chave, destino="gdrive"):
    return con.execute("SELECT * FROM copias WHERE chave=? AND destino=?", (chave, destino)).fetchone()


def test_copia_reapontada_e_conferida_onde_o_indice_diz(amb):
    """25/12/2026: 16 ciclos da VM-2 abortados porque a amostra procurava a cópia no endereço canônico, e não no da igual
    para onde `reapontar_repetidos` a tinha levado."""
    nuvem, con, u = _guardada(amb)
    novo = A.url("gdrive", "outra/igual.pdf")
    nuvem._p(novo).parent.mkdir(parents=True)
    nuvem._p(A.url("gdrive", u.chave)).rename(nuvem._p(novo))
    con.execute("UPDATE copias SET url=? WHERE chave=?", (novo, u.chave))
    assert all(r["ok"] for r in A.testar_recuperacao(con, nuvem))
    assert [r["status"] for r in A.conferir(con, nuvem)] == ["ok"]
    assert A.reconferir_unidade(con, nuvem, u, "c2") == {"gdrive": "ok"} and _copia(con, u.chave)["url"] == novo
    nuvem._p(novo).unlink()                               # sumiu de verdade: continua falhando
    assert not all(r["ok"] for r in A.testar_recuperacao(con, nuvem))


def test_destino_desligado_adia_a_prova_e_nao_aborta_o_ciclo(amb, monkeypatch):
    """25/12/2026: com o it-campo desligado, a amostra do HD2 abortava o zelador das VMs."""
    nuvem, con, u = _guardada(amb)
    monkeypatch.setattr(nuvem, "baixar", lambda *a, **k: (False, "couldn't initialise SFTP"))
    assert not all(r["ok"] for r in A.testar_recuperacao(con, nuvem))          # no ar e o download falha: é falha
    nuvem.fora.add("gdrive")
    res = A.testar_recuperacao(con, nuvem)
    assert all(r["ok"] for r in res) and "download adiado" in {r["modo"] for r in res}


def test_montagem_ausente_pula_so_o_que_mora_nela(amb, tmp_path):
    _, raiz = amb
    fora = tmp_path / "it-campo"
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(fora / "vm1", "quarentena"), Z.Raiz(raiz, "quarentena")], montagens=[fora])
    c = Z.Ciclo(perfil, True, NuvemFalsa(tmp_path / "nuvem"), A.conectar(), 1.0, id="c1")
    Z.prevoo(c)
    assert not c.falhas and [r.caminho for r in c.perfil.raizes] == [raiz]
    c.perfil = Z.Perfil("teste", raizes=[Z.Raiz(fora / "vm1", "quarentena")], montagens=[fora])
    Z.prevoo(c)
    assert c.falhas                                       # nada mais a fazer: continua sendo falha


def test_provedor_mudo_nao_rebaixa_a_copia_nem_libera_o_local(amb, monkeypatch):
    nuvem, con, u = _guardada(amb)

    def mudo(remoto):
        nuvem.sem_resposta = "rclone rc=124: timeout"
    monkeypatch.setattr(nuvem, "stat", mudo)
    assert A.reconferir_unidade(con, nuvem, u, "c2") == {"gdrive": "nao_conferida"}
    assert _copia(con, u.chave)["status"] == "ok" and not A.liberado_para_apagar(con, u.chave, "c2")
    assert all(r["ok"] for r in A.testar_recuperacao(con, nuvem) if r["modo"] == "listagem adiada")


def test_copia_dada_como_sumida_volta_se_estiver_inteira(amb):
    nuvem, con, u = _guardada(amb)
    _, _, v = _guardada(amb, "perdida.pdf")
    nuvem._p(A.url("gdrive", v.chave)).unlink()
    con.execute("UPDATE copias SET status='sumida', ciclo_conferido=NULL")
    assert A.reabilitar_copias(con, nuvem) == {"olhadas": 2, "voltaram": 1}
    assert _copia(con, u.chave)["status"] == "ok" and _copia(con, v.chave)["status"] == "sumida"
    assert not A.liberado_para_apagar(con, u.chave, "c1")   # voltar ao índice nunca autoriza apagar


def test_indice_vai_ao_segundo_lugar_quando_o_do_disco_esta_em_uso(amb, monkeypatch):
    """25/12/2026: «permission denied» ao trocar itcampo.db lido por outra máquina; o ciclo não liberava nada."""
    tmp, _ = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    monkeypatch.setitem(A.NUVENS["remotos"]["b2"], "tipo", "local")
    enviar, presos, comparou = nuvem.enviar, {f"{A.INDICE_REMOTO['b2']}/teste.db"}, []
    monkeypatch.setattr(nuvem, "enviar", lambda loc, rem, substitui=0, sem_comparar=False: comparou.append(not sem_comparar) or (
                        (False, "permission denied") if rem in presos else enviar(loc, rem, substitui)))
    out = A.exportar_indice(con, nuvem)
    assert out["b2"] == "ok" and A.indice_exportado(out)
    assert nuvem._p(f"{A.INDICE_REMOTO['b2']}/teste.reserva.db").exists()
    assert comparou[-2:] == [False, False]                               # no disco, quem confere é o hash depois, não a releitura antes
    presos.add(f"{A.INDICE_REMOTO['b2']}/teste.reserva.db")
    nuvem._p(f"{A.INDICE_REMOTO['b2']}/teste.reserva.db").unlink()
    assert A.exportar_indice(con, nuvem)["b2"].startswith("falhou")


def test_repetido_pequeno_num_pacote_grande_sobe_sem_reler_o_pacote(amb, monkeypatch):
    nuvem, con, u = _guardada(amb)
    tmp, raiz = amb
    gemeo = raiz / "gemeo.pdf"
    shutil.copyfile(raiz / "solto.pdf", gemeo)
    c = Z.Ciclo(_perfil(raiz, "sei_pdf"), True, nuvem, con, 1.0, id="c2")
    lidos, r = [], Z.Raiz(raiz, "sei_pdf")
    reconferir = A.reconferir_unidade
    monkeypatch.setattr(A, "reconferir_unidade", lambda *a: lidos.append(a[2].chave) or reconferir(*a))
    con.execute("UPDATE unidades SET bytes=?", (300_000_000,))
    assert Z._adotar_repetidos(c, r, [gemeo]) == ([gemeo], 0) and not lidos
    con.execute("UPDATE unidades SET bytes=4096")
    assert Z._adotar_repetidos(c, r, [gemeo]) == ([], 4096) and lidos == [u.chave]


def test_pressao_comeca_no_limite_do_perfil():
    """25/12/2026: a VM-2 parada entre 76% e 79% com ciclo «ok» e nenhum candidato; o limite do dono é 60%."""
    vm2, it = Z.perfis()["vm2"], Z.perfis()["itcampo"]
    pdf = Z.Raiz(Path("/x"), "sei_pdf", idade_dias=2)
    assert Z.pressao(vm2) == 60 and Z.pressao(it) == 80
    assert Z.idade_minima(pdf, 76, Z.pressao(vm2)) == 0.5 and Z.idade_minima(pdf, 59, Z.pressao(vm2)) == 2


def test_cache_do_frio_respeita_o_teto_e_poupa_o_que_acabou_de_chegar(amb, monkeypatch):
    base = A.cache_frio()
    base.mkdir(parents=True, exist_ok=True)
    idades = {"a.pdf": 0.4, "b.pdf": 0.3, "c.pdf": 0.2, "d.pdf": 0.05}
    for n in idades:
        (base / n).write_bytes(b"x" * 1000)
    monkeypatch.setattr(Z, "idade_dias", lambda p: idades[p.name])
    monkeypatch.setattr(Z, "disco_pct", lambda *_: 50.0)
    con = A.conectar()

    def ficam(teto):
        c = Z.Ciclo(Z.Perfil("t", [], cache_frio_dias=1.0, cache_frio_gb=teto), True, None, con, 1.0, id="t")
        Z.cache_do_frio(c, True)
        return {n for n in idades if (base / n).exists()}
    assert ficam(0) == set(idades)
    assert ficam(2.5e-6) == {"c.pdf", "d.pdf"}
    assert ficam(1e-9) == {"d.pdf"}


def test_folga_do_vhdx_e_o_que_o_arquivo_ocupa_alem_do_conteudo(tmp_path):
    d = tmp_path / "iterj" / "AppData" / "Local" / "wsl" / "ubuntu"
    assert Z.folga_do_vhdx(1, tmp_path) is None
    d.mkdir(parents=True)
    with open(d / "ext4.vhdx", "wb") as f:
        f.truncate(3_000_000_000)
    assert Z.folga_do_vhdx(1_000_000_000, tmp_path) == {"vhdx_gb": 3.0, "usado_dentro_gb": 1.0, "folga_dentro_gb": 2.0}


def _hd(tmp_path, monkeypatch):
    """rclone DE VERDADE com o destino numa pasta local (alias), como o hd2 no it-campo: (Rclone, raiz ainda por criar)."""
    raiz, conf = tmp_path / "f" / "porta", tmp_path / "rclone.conf"
    conf.write_text(f"[gdrive]\ntype = alias\nremote = {raiz}\n")
    monkeypatch.setenv("RCLONE_CONFIG", str(conf))
    monkeypatch.setitem(A.NUVENS["remotos"]["gdrive"], "tipo", "local")
    return A.Rclone(orcamento=None), raiz


@pytest.mark.skipif(not shutil.which("rclone"), reason="sem rclone")
def test_raiz_que_nao_responde_nao_prova_ausencia(amb, tmp_path, monkeypatch):
    """25/12/2026: o rclone devolve 3 («directory not found») tanto para a pasta que não existe quanto para o HD2 desmontado;
    com o disco fora, todas as cópias dele viravam «sumida»."""
    rc, raiz = _hd(tmp_path, monkeypatch)
    alvo = "gdrive:frio/x/a.pdf"
    assert rc.stat(alvo) is None and rc.sem_resposta                   # raiz ausente (F: desmontado)
    assert A.conferir_copia(rc, "gdrive", "x/a.pdf", 1, "m", "s")[0] == "nao_conferida"
    assert not rc.acessivel("gdrive:frio")                                # nem serve de destino: gravaria no ponto de montagem
    raiz.mkdir(parents=True)
    assert rc.stat(alvo) is None and rc.sem_resposta                   # raiz vazia prova tão pouco quanto a ausente
    (raiz / "frio" / "x").mkdir(parents=True)
    (raiz / "frio" / "x" / "outro.pdf").write_bytes(b"1")
    rc.raizes.clear()                                                  # ciclo seguinte: a resposta é guardada por ciclo
    assert rc.stat(alvo) is None and not rc.sem_resposta               # raiz viva: ausência provada
    assert rc.stat("gdrive:frio/nao_existe/a.pdf") is None and not rc.sem_resposta
    assert A.conferir_copia(rc, "gdrive", "x/a.pdf", 1, "m", "s")[0] == "sumida"
    assert rc.acessivel("gdrive:frio")


@pytest.mark.skipif(not shutil.which("rclone"), reason="sem rclone")
def test_raiz_e_perguntada_uma_vez_e_de_novo_quando_a_resposta_envelhece(amb, tmp_path, monkeypatch):
    rc, raiz = _hd(tmp_path, monkeypatch)
    (raiz / "frio").mkdir(parents=True)
    idas, run = [], rc._run
    monkeypatch.setattr(rc, "_run", lambda args, timeout=None: idas.append(args) or run(args, timeout))
    for n in "abc":
        assert rc.stat(f"gdrive:frio/{n}.pdf") is None and not rc.sem_resposta
    assert sum(a[0] == "lsf" for a in idas) == 1
    raiz.rename(tmp_path / "desmontado")                               # o disco cai no meio do ciclo
    monkeypatch.setattr(A, "RAIZ_VALE_S", 0)
    assert rc.stat("gdrive:frio/a.pdf") is None and rc.sem_resposta


def test_inventario_vazio_com_copias_no_indice_e_erro_e_nao_rebaixa(amb, monkeypatch):
    nuvem, con, u = _guardada(amb)
    out = A.inventariar_nuvens(con, nuvem, {"gdrive": "gdrive:"})       # listagem respondeu [], o índice diz que há cópia
    assert out["gdrive"] == "erro" and _copia(con, u.chave)["status"] == "ok"
    assert Z.inventario_falhou(con, out)[0]
    monkeypatch.setattr(nuvem, "listar", lambda base, hash=True: [{"Path": "outra", "Size": 1}])
    A.inventariar_nuvens(con, nuvem, {"gdrive": "gdrive:"})             # a raiz lista outra coisa: sumiu de fato
    assert _copia(con, u.chave)["status"] == "sumida"


def test_inventario_nao_julga_copia_conferida_depois_de_a_listagem_comecar(amb, monkeypatch):
    """31/12/2026: a listagem do Drive durou 8 min; a cópia do compliance.db, conferida por md5 no meio, saiu «sumida» e o backup falhou."""
    nuvem, con, u = _guardada(amb)

    def listar(base, hash=True):
        con.execute("UPDATE copias SET conferido_em='2999-01-01T00:00:00' WHERE chave=?", (u.chave,))
        return [{"Path": "outra", "Size": 1}]
    monkeypatch.setattr(nuvem, "listar", listar)
    out = A.inventariar_nuvens(con, nuvem, {"gdrive": "gdrive:"})
    assert _copia(con, u.chave)["status"] == "ok" and out["copias_sumidas_ou_divergentes"] == []


def test_consolidar_legado_recusa_principal_vazio_com_copias_no_indice(amb, monkeypatch):
    nuvem, con, u = _guardada(amb)
    monkeypatch.setattr(nuvem, "listar", lambda base, hash=True:
                        [{"Path": "x.pdf", "Size": 1, "Hashes": {"md5": "0" * 32}}] if base.startswith("r2") else [])
    with pytest.raises(A.ErroArmazenamento, match="vazia"):
        A.consolidar_legado(con, nuvem, maq="teste")
    assert _copia(con, u.chave)["status"] == "ok"


# ── 25/12/2026: C: parado com o WSL folgado, e o índice de 2 GB subindo três vezes por ciclo ─────────────────
@pytest.mark.parametrize("folga,esperado", [(0.0, "insuficiente"), (30.0, "preso_no_vhdx")])
def test_c_cheio_so_por_folga_do_vhdx_preso_no_vhdx(amb, monkeypatch, folga, esperado):
    """O zelador do it-campo saía rc 2 para sempre (C: em 97,2% por 7 ciclos): o que libera fica dentro do vhdx. Só deixa
    de ser falha quando, descontada essa folga, o disco já estaria abaixo do limite."""
    tmp, raiz = amb
    monkeypatch.setattr(Z, "disco_pct", lambda alvo="/": 97.0)
    monkeypatch.setattr(Z, "folga_do_vhdx", lambda: {"folga_dentro_gb": folga})
    monkeypatch.setattr(Z.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(int(100e9), int(97e9), int(3e9)))
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "quarentena", idade_dias=1)], disco_alvo="/mnt/c")
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    rel = Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    assert rel["liberado_gb"] >= 0 and rel["status"] == esperado


def test_indice_nao_sobe_de_novo_se_o_marco_ja_liberou_tudo(amb, monkeypatch):
    tmp, raiz = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    perfil = Z.Perfil("teste", raizes=[Z.Raiz(raiz, "quarentena", idade_dias=1)], aviso_disco_pct=101, liberar_a_cada_gb=1e-9)
    Z.rodar(perfil, aplicar=False, rc=nuvem, con=con, avisar_fn=lambda t: True)
    vezes, exportar = [], A.exportar_indice
    monkeypatch.setattr(A, "exportar_indice", lambda *a, **k: vezes.append(1) or exportar(*a, **k))
    rel = Z.rodar(perfil, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True)
    marcos = sum(a.startswith("marco:") for a in rel["acoes"])
    assert rel["status"] == "ok" and marcos and len(vezes) == marcos + 1       # os marcos e a exportação final


def test_limpeza_por_disco_cheio_passa_a_frente_da_fila():
    """25/12/2026: em 42, a limpeza da VM-2 esperava atrás de 60 mil textos com o disco em 87%, e os textos o enchiam."""
    from compliance_agent.fluxo import grafo
    g = grafo.carregar()
    assert all(g.rotinas[f"zelador_{v}_se_precisar"].prioridade < 20 for v in ("vm1", "vm2", "vm3"))


def test_operacao_lenta_nao_segura_a_trava_do_indice(amb, tmp_path, monkeypatch):
    """24 a 26/12/2026: o zelador do it-campo caiu 3 vezes com «database is locked». O inventário apagava a foto de uma
    nuvem e listava a seguinte (até 2 h) com a transação aberta; a conferência e a leitura do disco faziam igual."""
    con = A.conectar()
    outro = A.sqlite3.connect(str(A.caminho_indice()), timeout=0)

    def grava(*_a, **_k):                       # outro processo escreve no meio da operação lenta
        outro.execute("INSERT INTO journal(acao) VALUES('outro')")
        outro.commit()

    class Rc(A.Rclone):
        def __init__(self):
            self.orcamento = None

        def listar(self, base, hash=True):
            grava()
            return [{"Path": "x", "Size": 1}]
    monkeypatch.setitem(A.NUVENS, "remotos", {"hd": {"tipo": "local", "raiz": "hd:", "frio": "hd:frio"},
                                              "gdrive": {"tipo": "drive", "raiz": "gdrive:", "frio": "gdrive:frio"}})
    A.inventariar_nuvens(con, Rc())

    for k in "ab":
        con.execute("INSERT INTO unidades(chave, bytes) VALUES(?, 1)", (k,))
        con.execute("INSERT INTO copias(chave, destino, url, status) VALUES(?, 'gdrive', 'x', 'ok')", (k,))
    con.commit()
    monkeypatch.setattr(A, "conferir_copia", lambda *a, **k: (grava(), ("ok", "md5", ""))[1])
    assert len(A.conferir(con, Rc())) == 2

    def manifestos(*_a):
        for i in range(3):
            grava()
            yield ("disco:hd2", f"o{i}", f"hd2:{i}", None, None, 1, "", "no_disco")
    (tmp_path / "d" / "_indice").mkdir(parents=True)
    monkeypatch.setattr(A, "_manifestos_do_disco", manifestos)
    monkeypatch.setitem(A.NUVENS, "discos_inteiros", [{"nome": "hd2", "raiz_local": str(tmp_path / "d"), "so_no": ["t"]}])
    for _ in range(2):                          # refeito a cada ciclo, sem repetir linha
        assert A.indexar_discos(con, maq="t")["hd2"]["arquivos_com_origem"] == 3
    assert con.execute("SELECT COUNT(*) FROM externos WHERE origem='disco:hd2'").fetchone()[0] == 3


@pytest.mark.parametrize("status,candidatos,se_precisar,rc", [
    ("insuficiente", 0, "60", 0), ("insuficiente", 12, "60", 2), ("sem_efeito", 0, "60", 2), ("insuficiente", 0, None, 2),
    ("abortado", 0, "60", 2), ("ok", 3, "60", 0)])
def test_disco_alto_sem_nada_na_idade_nao_e_falha_da_rotina(monkeypatch, status, candidatos, se_precisar, rc):
    """26/12/2026: VM-2 em 82%, 15.501 arquivos com menos de meio dia e nenhum candidato: 5 repetições e quarentena, toda hora."""
    monkeypatch.setattr(Z, "disco_pct", lambda alvo="/": 82.0)
    monkeypatch.setattr(Z, "rodar", lambda *a, **k: {"status": status, "candidatos": candidatos})
    assert Z.main(["--perfil", "vm2", "--aplicar", *(["--se-precisar", se_precisar] if se_precisar else [])]) == rc


def test_foto_das_nuvens_uma_vez_por_dia_na_rotina_horaria(amb, monkeypatch):
    """28/12/2026: de hora em hora a VM-1 refazia a foto das nuvens (~1 h de disco) para achar 0 candidatos."""
    tmp, raiz = amb
    con, nuvem, fotos = A.conectar(), NuvemFalsa(tmp / "nuvem"), []
    monkeypatch.setattr(A, "inventariar_nuvens", lambda *a, **k: fotos.append(1) or {n: 0 for n in A.NUVENS["remotos"]})
    monkeypatch.setattr(Z, "limpar_worktrees", lambda *a, **k: None)
    monkeypatch.setattr(Z, "regeneraveis", lambda *a, **k: None)
    vazia = tmp / "vazia"
    vazia.mkdir()

    def ciclo(pasta, horas):
        p = Z.Perfil("vm1", raizes=[Z.Raiz(pasta, "quarentena", idade_dias=1)], aviso_disco_pct=101)
        rel = Z.rodar(p, aplicar=True, rc=nuvem, con=con, avisar_fn=lambda t: True, ensaio_flag=flag, foto_h=horas)
        assert rel["status"] == "ok", rel["falhas"]
        return rel
    flag = tmp / "ensaio_ok.json"
    flag.write_text("{}")
    ciclo(vazia, 20)
    assert len(fotos) == 1                              # nenhuma foto ainda: tira
    assert any("ainda vale" in a for a in ciclo(vazia, 20)["acoes"]) and len(fotos) == 1
    ciclo(vazia, 0)
    assert len(fotos) == 2                              # ciclo pedido à mão ou semanal: sempre refaz
    assert ciclo(raiz, 20)["enviados"] == 2 and len(fotos) == 3      # houve envio: refaz antes de apagar
    con.execute("UPDATE journal SET quando='2026-01-01T00:00:00' WHERE acao='foto_nuvens'")
    ciclo(vazia, 20)
    assert len(fotos) == 4                              # foto velha: refaz


def test_conteudo_novo_no_mesmo_caminho_nao_grava_por_cima_do_que_so_a_nuvem_tem(amb):
    """31/12/2026: o SEI renumerou a árvore e o `374.html` novo tomou o lugar do antigo na nuvem e no índice."""
    tmp, _ = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    p = tmp / "dados" / "integra_150013_000591_2025" / "374.html"
    p.parent.mkdir(parents=True, exist_ok=True)
    velho, novo = b"<html>declaracao</html>", b"<html>despacho de retificacao</html>"
    chaves = []
    for conteudo in (velho, novo, novo):
        p.write_bytes(conteudo)
        r = A.guardar(p, "sei_cache", apagar_local=True, rc=nuvem, con=con)
        assert r["apagado"]
        chaves.append(r["chave"])
        con.execute("UPDATE unidades SET criado_em = ? WHERE chave = ?", (f"2026-12-3{len(chaves) - 1}T00:00:00", r["chave"]))
        con.commit()
    assert chaves[0] != chaves[1] and chaves[1].endswith(".html")
    guardados = {r["md5"] for r in con.execute("SELECT md5 FROM unidades")}
    assert len(guardados) == 2
    assert A.obter(str(p), rc=nuvem).read_bytes() == novo                       # pelo caminho, o mais novo


def test_arquivo_vivo_que_mudou_continua_substituindo_a_versao_anterior(amb):
    tmp, _ = amb
    nuvem, con = NuvemFalsa(tmp / "nuvem"), A.conectar()
    p = tmp / "dados" / "vivo.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    chaves = set()
    for conteudo in (b"um", b"dois"):
        p.write_bytes(conteudo)
        chaves.add(A.guardar(p, "sei_cache", rc=nuvem, con=con)["chave"])
    assert len(chaves) == 1
