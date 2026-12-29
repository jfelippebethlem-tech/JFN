# -*- coding: utf-8 -*-
"""Rotina que falha por dentro falha por fora; linha parecida da fonte não apaga a outra (25/12/2026)."""
from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

from compliance_agent.collectors import tcerj_aberto as T

ROTEIRO = Path(__file__).resolve().parent.parent / "tools" / "sweep_dados.sh"


def _rodar(tmp_path, passos):
    txt = ROTEIRO.read_text()
    funcao = txt[txt.index("OK=data/sweep_dados_ok"):txt.index("\n}\n") + 3]
    fim = txt[txt.index('if [ -n "$FALHAS" ]'):]
    (tmp_path / "data").mkdir(exist_ok=True)
    r = subprocess.run(["bash", "-c", f'set -u\nPRIO=""\nsay(){{ echo "$*"; }}\n{funcao}\n{passos}\n{fim}'], cwd=tmp_path, capture_output=True, text=True)
    return r.returncode, r.stdout.splitlines()


OK = "sweep_dados: fim — todos os passos sem falha"    # a linha que o efeito da rotina confere


def test_passo_que_falha_derruba_a_rotina_e_a_nova_tentativa_refaz_so_ele(tmp_path):
    passos = 'passo "um" um 5 um.log true\npasso "dois" dois 1 dois.log sleep 5\npasso "três" tres 5 tres.log true'
    rc, linhas = _rodar(tmp_path, passos)
    assert rc == 1 and linhas[:3] == ["um rc=0", "dois rc=124", "três rc=0"] and "dois(rc=124)" in linhas[-1]
    rc, linhas = _rodar(tmp_path, passos.replace("sleep 5", "true"))
    assert rc == 0 and linhas == ["um já feito — pulei", "dois rc=0", "três já feito — pulei", "fim", OK]


def test_passo_pausado_nao_roda_nem_falha(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / ".pause_um").touch()
    assert _rodar(tmp_path, 'passo "um" um 5 um.log false') == (0, ["um pausado — pulei", "fim", OK])


def test_mesma_chave_com_conteudo_diferente_fica_e_a_rodada_seguinte_nao_duplica(tmp_path, monkeypatch):
    base = {"Processo": "P", "Item": "PAPEL", "Objeto": "O", "ValorProcesso": "1", "ValorUnitario": "2"}
    lote = [{**base, "Quantidade": 10}, {**base, "Quantidade": 20}, {**base, "Quantidade": 10}]
    abrir = lambda *a, **k: sqlite3.connect(tmp_path / "c.db")
    monkeypatch.setattr(T, "_fetch", lambda *a, **k: lote)
    for nome in ("_con", "abrir_banco", "_conectar"):
        if hasattr(T, nome):
            monkeypatch.setattr(T, nome, abrir)
    for _ in range(2):
        T.ingerir_compras_diretas()
    assert sorted(r[0] for r in abrir().execute("SELECT quantidade FROM compras_diretas_tcerj")) == ["10", "20"]


def test_socio_sem_cpf_resolvido_volta_a_fila_depois_dos_novos():
    from tools import beneficios_sweep as B
    con = sqlite3.connect(":memory:")
    B.ensure_schema(con)
    con.execute("CREATE TABLE socios_fornecedor (socio_nome_norm, socio_doc)")
    linhas = [("NOVO", None, None, None), ("ANTIGO", 0, 0, "-31 days"), ("RECENTE", 0, 0, "-3 days"), ("RESOLVIDO", 1, 1, "-90 days"), ("API CAIU", 1, 0, "-5 days")]
    for nome, resolvido, verificado, quando in linhas:
        con.execute("INSERT INTO socios_fornecedor VALUES (?, '***111222**')", (nome,))
        if quando:
            con.execute("INSERT INTO socio_beneficio (socio_nome_norm, socio_doc, resolvido, verificado, atualizado_em) "
                        "VALUES (?, '***111222**', ?, ?, datetime('now', ?))", (nome, resolvido, verificado, quando))
    assert [r[0] for r in B._pendentes(con, 9)] == ["NOVO", "ANTIGO", "API CAIU"]


def test_passo_adiado_nao_conta_como_feito_nem_como_falha(tmp_path):
    """25/12/2026: a varredura de fachada pulava por carga com exit 0 e ganhava o carimbo de feita."""
    assert _rodar(tmp_path, 'passo "um" um 5 um.log bash -c "exit 75"') == (0, ["um adiado — fica para a próxima rodada", "fim", OK])
    assert not (tmp_path / "data" / "sweep_dados_ok" / "um").exists()


def test_rotinas_perguntam_a_pressao_da_esteira_e_nao_a_carga():
    for nome in ("sweep_dados.sh", "sweep_sede.sh", "fachada_sweep_rotativo.sh", "cruzador.sh", "sweep_fiscalizacao_247.sh",
                 "refresh_favorecido_resumo.sh"):
        txt = (ROTEIRO.parent / nome).read_text()
        assert "-m compliance_agent.fluxo.governador" in txt and "/proc/loadavg" not in txt, nome


def test_grafo_para_no_tempo_e_o_proximo_continua(tmp_path, monkeypatch):
    """26/12/2026: 420 credores não cabiam em 900 s com a VM-1 cheia; o corte de fora (rc 124) reprovava a rotina inteira."""
    import sqlite3
    from types import SimpleNamespace

    from tools import grafo_persistir as G
    db = tmp_path / "c.db"
    sqlite3.connect(db).close()
    feitos, relogio = [], iter(range(0, 1000, 10))
    monkeypatch.setattr(G, "universo", lambda con, n: con.execute(G._CRIA_MARCA) and [(f"{i:014d}", 1.0) for i in range(9)])
    monkeypatch.setattr(G, "grafo_do_credor", lambda ro, c: feitos.append(c) or (SimpleNamespace(arestas=[]), {}, {"descartados": {}}))
    monkeypatch.setattr(G, "salvar_grafo", lambda con, g: dict.fromkeys(("pessoas_novas", "arestas_novas", "arestas_repetidas", "recusadas"), 0))
    monkeypatch.setattr(G.time, "time", lambda: next(relogio))
    r = G.persistir(9, db=str(db), max_s=35)
    assert len(feitos) == 3 == r["credores"] and r["pedidos"] == 9
    assert sqlite3.connect(db).execute("SELECT count(*) FROM grafo_persistido").fetchone()[0] == 3
    assert "--max-s 780" in open("tools/sweep_dados.sh", encoding="utf-8").read()
