# -*- coding: utf-8 -*-
"""Alívio de disco: só sai o PDF com cópia conferida (md5 + tamanho); controle negativo em cada regra."""
import json
import os
import time
from pathlib import Path

from tests.fluxo_pg import precisa_pg
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura
from tools import alivio_disco as AD


class _Con:
    def __init__(self, linhas):
        self.linhas = linhas

    def execute(self, *_):
        return list(self.linhas)


def _pdf(pasta, nome, conteudo, idade_h=48):
    pasta.mkdir(parents=True, exist_ok=True)
    p = pasta / nome
    p.write_bytes(conteudo)
    t = time.time() - idade_h * 3600
    os.utime(p, (t, t))
    return p


def test_so_apaga_o_que_tem_copia_conferida(tmp_path):
    cache = tmp_path / "sei_cache"
    com = _pdf(cache / "integra_1", "000.pdf", b"copia conferida")
    sem = _pdf(cache / "integra_1", "001.pdf", b"sem copia alguma")
    parcial = _pdf(cache / "integra_2", "000.pdf", b"copia nao conferida")
    novo = _pdf(cache / "integra_2", "001.pdf", b"copia conferida", idade_h=1)        # captura em curso: não é candidato
    con = _Con([(AD.md5_arquivo(com), com.stat().st_size, "itcampo/x/000.pdf", {"hd2": "ok"}),
                (AD.md5_arquivo(parcial), parcial.stat().st_size, "itcampo/y/000.pdf", {"hd2": "ok", "gdrive": "falhou"})])
    diario = tmp_path / "diario.jsonl"
    ens = AD.rodar(con, cache, aplicar=False, ate_pct=None, diario=diario)
    assert ens["com_copia"] == 1 and ens["apagados"] == 0 and com.exists()             # ensaio não apaga
    r = AD.rodar(con, cache, aplicar=True, ate_pct=None, diario=diario)
    assert r["apagados"] == 1 and not com.exists()
    assert sem.exists() and parcial.exists() and novo.exists()
    linha = json.loads(diario.read_text().strip())
    assert linha["copia"] == "itcampo/x/000.pdf" and linha["arquivo"].endswith("integra_1/000.pdf")


def test_para_quando_o_disco_chega_ao_alvo(tmp_path):
    cache = tmp_path / "sei_cache"
    a = _pdf(cache / "integra_1", "000.pdf", b"um")
    con = _Con([(AD.md5_arquivo(a), a.stat().st_size, "k", {"hd2": "ok"})])
    r = AD.rodar(con, cache, aplicar=True, ate_pct=70, diario=tmp_path / "d.jsonl", pct=lambda _: 60.0)
    assert r["apagados"] == 0 and a.exists()                                           # já abaixo do alvo: não toca


def test_copia_trazida_de_outro_no_sai_e_deixa_o_indice(tmp_path, monkeypatch):
    """15/12/2026: cópia trazida do it-campo (original lá, `e3` no binario_onde) sai daqui; a própria fica."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    cache = tmp_path / "sei_cache"
    trazida = _pdf(cache / "integra_x", "a.pdf", b"trazida", idade_h=48)
    propria = _pdf(cache / "integra_y", "b.pdf", b"propria", idade_h=48)
    esquecidos = []
    monkeypatch.setattr(BO, "esquecer", lambda con, sha, no, cam: esquecidos.append((sha, no, str(cam))))
    monkeypatch.setattr(AD, "IDADE_MIN_S", 0)
    r = AD.rodar(_Con([]), cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl",
                 trazida={str(trazida.resolve()): "s" * 64}, no="vm2")
    assert r["trazidas"] == 1 and not trazida.exists() and propria.exists()
    assert esquecidos == [("s" * 64, "vm2", str(trazida.resolve()))]


def test_sql_do_alivio_tem_schema_em_toda_tabela():
    """16/12/2026: `trazidas()` lia `binario_onde` sem schema e a conexão do fluxo não acha a tabela do `public` —
    o alívio da VM-2 caiu em quarentena a cada ciclo (5 em 24 h) com o disco a 90%. Toda tabela aqui leva schema."""
    import re
    from pathlib import Path
    fonte = (Path(__file__).resolve().parent.parent / "tools" / "alivio_disco.py").read_text(encoding="utf-8")
    soltas = [t for t in re.findall(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w.]*)", fonte) if "." not in t and t != "md5"]  # md5 = memo SQLite local
    assert not soltas, soltas


def test_md5_do_sem_copia_nao_e_relido_a_cada_ciclo(tmp_path, monkeypatch):
    """16/12/2026: 21 arquivos em 15 min — cada ciclo relia o md5 de todo PDF sem cópia. Com o memo, o 2º ciclo não
    relê nada; arquivo mudado é relido; o apagado sai do memo."""
    cache = tmp_path / "sei_cache"
    sem = _pdf(cache / "integra_1", "000.pdf", b"x" * 15)
    com = _pdf(cache / "integra_1", "001.pdf", b"y" * 15)
    con = _Con([(AD.md5_arquivo(com), 15, "itcampo/x/001.pdf", {"hd2": "ok"})])
    memo = AD.abrir_memo(tmp_path / "memo.db")
    lidos = []
    real = AD.md5_arquivo
    monkeypatch.setattr(AD, "md5_arquivo", lambda p: lidos.append(p.name) or real(p))
    AD.rodar(con, cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", memo=memo)
    assert sorted(lidos) == ["000.pdf", "001.pdf"] and not com.exists()
    assert [r[0] for r in memo.execute("SELECT caminho FROM md5")] == [str(sem)]   # o apagado saiu do memo
    lidos.clear()
    r = AD.rodar(con, cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", memo=memo)
    assert lidos == [] and r["sem_copia"] == 1                                       # 2º ciclo: nada relido
    sem.write_bytes(b"z" * 15)
    t = time.time() - 40 * 3600
    os.utime(sem, (t, t))
    AD.rodar(con, cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", memo=memo)
    assert lidos == ["000.pdf"]                                                      # mudou: relido


def test_indice_vai_pela_conexao_dos_estagios_e_a_linha_orfa_some(tmp_path, monkeypatch):
    """16/12/2026: o `esquecer` ia pela conexão do fluxo (search_path = fluxo) e estourava DEPOIS do unlink — cada
    rodada apagava 1 arquivo e caía (6 FalhaTransitoria em 24 h) e o índice seguia apontando para o apagado. Agora vai
    por `con_bo`, e a linha de cópia trazida cujo arquivo já não existe aqui é esquecida."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    cache = tmp_path / "sei_cache"
    a = _pdf(cache / "integra_x", "a.pdf", b"trazida 1", idade_h=48)
    b = _pdf(cache / "integra_x", "b.pdf", b"trazida 2", idade_h=48)
    sumida = str((cache / "integra_x" / "ja_apagada.pdf").resolve())
    pelo = []
    con_bo = object()
    monkeypatch.setattr(BO, "esquecer", lambda con, sha, no, cam: pelo.append((con, Path(str(cam)).name)))
    monkeypatch.setattr(AD, "IDADE_MIN_S", 0)
    r = AD.rodar(_Con([]), cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", no="vm2", con_bo=con_bo,
                 trazida={str(a.resolve()): "a" * 64, str(b.resolve()): "b" * 64, sumida: "c" * 64})
    assert r["trazidas"] == 2 and r["apagados"] == 2 and r["esquecidas"] == 1 and not a.exists() and not b.exists()
    assert sorted(pelo, key=lambda x: x[1]) == [(con_bo, "a.pdf"), (con_bo, "b.pdf"), (con_bo, "ja_apagada.pdf")]


def test_disco_apertado_encurta_a_carencia_so_da_copia_trazida(tmp_path, monkeypatch):
    """27/12/2026: 28 GB trazidos em 6 h e carência de 6 h = VM-2 em 95%. Apertado, a trazida sai antes; a própria, não."""
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    cache = tmp_path / "sei_cache"
    trazida = _pdf(cache / "integra_x", "a.pdf", b"trazida", idade_h=48)             # chegou agora (ctime), captura antiga
    propria = _pdf(cache / "integra_y", "b.pdf", b"propria", idade_h=1)
    monkeypatch.setattr(BO, "esquecer", lambda *a: None)
    monkeypatch.setattr(AD, "IDADE_TRAZIDA_APERTADO_S", 0)
    kw = dict(aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", trazida={str(trazida.resolve()): "s" * 64}, no="vm2")
    AD.rodar(_Con([]), cache, pct=lambda _: 60.0, **kw)
    assert trazida.exists()
    r = AD.rodar(_Con([]), cache, pct=lambda _: 95.0, **kw)
    assert not trazida.exists() and propria.exists() and r["sem_copia"] == 0          # a própria nem é examinada
    recente = _pdf(cache / "integra_x", "c.pdf", b"baixada agora", idade_h=2)         # rclone/tar gravam a data da chegada
    AD.rodar(_Con([]), cache, pct=lambda _: 95.0, **{**kw, "trazida": {str(recente.resolve()): "s" * 64}})
    assert not recente.exists() and propria.exists()


def test_arquivo_que_some_no_meio_nao_derruba_a_rodada(tmp_path, monkeypatch):
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    cache = tmp_path / "sei_cache"
    some, fica = _pdf(cache / "integra_a", "a.pdf", b"some", idade_h=48), _pdf(cache / "integra_b", "b.pdf", b"sai", idade_h=30)
    monkeypatch.setattr(BO, "esquecer", lambda *a: None)
    monkeypatch.setattr(AD, "IDADE_MIN_S", 0)
    lista = AD.candidatos(cache)
    some.unlink()
    monkeypatch.setattr(AD, "candidatos", lambda *a, **k: lista)
    r = AD.rodar(_Con([]), cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", no="vm2",
                 trazida={str(some.resolve()): "s" * 64, str(fica.resolve()): "f" * 64})
    assert r["apagados"] == 1 and not fica.exists()


def test_copia_trazida_sem_registro_sai_so_com_o_mesmo_conteudo_do_original(tmp_path, monkeypatch):
    """16/12/2026 (medido): até ae6c6038 trazer um documento copiava a pasta INTEIRA da captura e só o pedido entrava
    no índice — 8.724 PDFs (10,8 GB) na VM-1 ficavam como «sem cópia». Sem registro local, sai a cópia cujo caminho,
    tamanho E sha256 batem com a captura original (`e3`) de outro nó; tamanho igual com conteúdo outro fica."""
    import hashlib
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    cache = tmp_path / "sei_cache"
    igual = _pdf(cache / "integra_z", "001.pdf", b"original")
    outro = _pdf(cache / "integra_z", "002.pdf", b"diferent")                        # mesmo tamanho, outro conteúdo
    sem_origem = _pdf(cache / "integra_w", "001.pdf", b"so aqui!")
    monkeypatch.setattr(BO, "esquecer", lambda *a: None)
    monkeypatch.setattr(AD, "IDADE_MIN_S", 0)
    sha = hashlib.sha256(b"original").hexdigest()
    origem = {"integra_z/001.pdf": (sha, 8), "integra_z/002.pdf": (sha, 8)}
    ens = AD.rodar(_Con([]), cache, aplicar=False, ate_pct=None, diario=tmp_path / "d.jsonl", origem=origem, no="vm1")
    assert ens["trazidas_sem_registro"] == 1 and igual.exists()                      # ensaio conta e não apaga
    r = AD.rodar(_Con([]), cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", origem=origem, no="vm1")
    assert r["trazidas_sem_registro"] == 1 and r["apagados"] == 1
    assert not igual.exists() and outro.exists() and sem_origem.exists()


def test_html_da_captura_trazida_tambem_sai(tmp_path, monkeypatch):
    """16/12/2026: o HTML (documento interno do SEI) vinha com a pasta inteira; mesma regra do PDF, por sha256."""
    import hashlib
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    cache = tmp_path / "sei_cache"
    h = _pdf(cache / "integra_z", "003.html", b"<html>x</html>")
    outro = _pdf(cache / "integra_z", "004.html", b"<html>y</html>")
    monkeypatch.setattr(BO, "esquecer", lambda *a: None)
    monkeypatch.setattr(AD, "IDADE_MIN_S", 0)
    origem = {"integra_z/003.html": (hashlib.sha256(b"<html>x</html>").hexdigest(), 14),
              "integra_z/004.html": (hashlib.sha256(b"<html>x</html>").hexdigest(), 14)}
    r = AD.rodar(_Con([]), cache, aplicar=True, ate_pct=None, diario=tmp_path / "d.jsonl", origem=origem, no="vm1")
    assert r["apagados"] == 1 and not h.exists() and outro.exists()


def test_maquina_que_o_indice_nao_conhece_nao_apaga(monkeypatch, tmp_path, capsys):
    """Sem JFN_NO o nó virava o hostname e os originais da própria máquina passavam por cópia de outra."""
    from compliance_agent.aplicacao.estagios import arvore
    from compliance_agent.fluxo import fila
    from tools import alivio_disco as A
    monkeypatch.setenv("JFN_NO", "jfn-vm3")
    monkeypatch.setattr(A, "CACHE", tmp_path)
    monkeypatch.setattr(fila, "conectar", lambda *a, **k: object())
    monkeypatch.setattr(arvore, "conectar", lambda *a, **k: object())
    monkeypatch.setattr(A, "rodar", lambda *a, **k: (_ for _ in ()).throw(AssertionError("não podia rodar")))
    assert A.main(["--aplicar"]) == 75 and "nó desconhecido" in capsys.readouterr().out


@precisa_pg
def test_origem_regravada_por_outro_documento_nao_autoriza_apagar(pg):  # noqa: F811
    """01/01/2027: 66 PDFs de 18 processos tinham como único endereço um caminho que a recaptura já tinha regravado."""
    con, esquema = pg
    for sha, no, cam, fonte, quando in (("a" * 64, "itcampo", "/o/sei_cache/p/030.pdf", "e3", 2), ("b" * 64, "itcampo", "/o/sei_cache/p/030.pdf", "e3", 1),
                                        ("c" * 64, "itcampo", "/o/sei_cache/p/031.pdf", "e3", 2), ("a" * 64, "vm2", "/c/a.pdf", "localizador", 1),
                                        ("c" * 64, "vm2", "/c/c.pdf", "localizador", 1)):
        con.execute("INSERT INTO binario_onde(sha256, no, caminho, bytes, fonte, visto_em) VALUES (%s,%s,%s,9,%s, now() - %s * interval '1 day')",
                    (sha, no, cam, fonte, quando))

    class Con:                                           # o alívio lê `public`; o teste mora num esquema temporário
        def execute(self, sql, par=()):
            return con.execute(sql.replace("public.", f"{esquema}."), par)
    assert AD.trazidas(Con(), "vm2") == {"/c/c.pdf": "c" * 64}
    assert AD.originais(Con(), "vm2") == {"p/030.pdf": ("b" * 64, 9), "p/031.pdf": ("c" * 64, 9)}
