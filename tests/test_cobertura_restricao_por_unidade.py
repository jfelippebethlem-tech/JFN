# -*- coding: utf-8 -*-
"""Tentado e BARRADO é uma cegueira diferente de nunca tocado — e é limite institucional.

O cartão de cobertura dizia quantos processos a casa consegue ler e quantos nunca tocou, e calava
sobre os que ela TENTOU ler e não conseguiu: o processo existe, o itkava tem login, e a árvore não
abre. Isso não se resolve com código — resolve-se com pedido formal de acesso.

Medido em 2026-08-04 sobre o registro de controle: **422 de 1.248 processos tentados (33,8%)**
estão como RESTRITO/RESTRITO?, e a restrição é da UNIDADE, não do processo:

    040014 Fundo Único de Previdência ......  93% (52 de 56)
    260006/080001 Fundo Estadual de Saúde ..  58% / 52%
    080002 Fundação Saúde ..................  50% (130 de 261)
    270131 / 270003 / 270006 ...............  1% a 3%

Metade da Saúde está fora de alcance — e a Fundação Saúde é justamente a entidade que paga 27% de
tudo por TAC/indenização (R$ 2,81 bi).

26/12/2026: aqueles números eram do registro antigo, que não prova restrição (2.113 de 2.421 marcas sem recusa do SEI). A conta
passou a ser a resposta do SEI ao E2; os testes abaixo valem para ela.
"""
import json
import sqlite3

import pytest

from compliance_agent.reporting import cobertura_captura as C

RESPOSTA = {}


@pytest.fixture(autouse=True)
def _sei_ao_e2(monkeypatch):
    RESPOSTA.clear()
    monkeypatch.setattr(C, "_resposta_do_sei", lambda: (dict(RESPOSTA), "2026-11-26 00:00"))


def _ambiente(tmp_path, registro, com_ob=True):
    (tmp_path / "data").mkdir(exist_ok=True)
    acervo = tmp_path / "data" / "sei_arquivo"
    acervo.mkdir()
    RESPOSTA.update(registro)
    db = tmp_path / "data" / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ordens_bancarias (numero_sei TEXT, ug_nome TEXT, valor REAL, ug_codigo TEXT)")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (processo TEXT, valor REAL, status TEXT)")
    if com_ob:
        # o NOME vem do espelho; o VALOR PAGO, do SIAFE (24/11/2026) — o 9.999 do espelho não pode entrar
        con.executemany("INSERT INTO ordens_bancarias (numero_sei, ug_nome, valor) VALUES (?,?,?)",
                        [("SEI-040014/000001/2024", "FUNDO UNICO DE PREVIDENCIA", 9_999.0)] * 3)
        con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?)",
                        [("SEI-040014/000001/2024", 1_000.0, "Contabilizado")] * 3
                        + [("SEI-040014/000002/2024", 5_000.0, "Cancelado")])
    con.commit(); con.close()
    return db, acervo


def _registro(n_restritos, n_ok, prefixo="040014"):
    return {f"{prefixo}{i:06d}2024": "restrito" if i < n_restritos else "aberto" for i in range(n_restritos + n_ok)}


def test_a_restricao_e_medida_e_nomeada_por_unidade(tmp_path):
    db, acervo = _ambiente(tmp_path, _registro(52, 4))
    r = C.medir(db=db, acervo=acervo)["restricao"]
    assert r["disponivel"] is True
    assert r["processos_tentados"] == 56 and r["restritos"] == 52
    u = r["por_unidade"][0]
    assert u["ug"] == "040014" and u["pct"] == 93
    assert "PREVIDENCIA" in u["nome"], "unidade sem nome não serve para pedir acesso"
    # rateio proporcional: 52 de 56 restritos sobre R$ 3.000,00 pagos
    assert u["valor_pago"] == 3_000.0
    assert round(u["valor_sob_restricao"]) == round(3_000.0 * 52 / 56)


def test_marca_antiga_sem_recusa_do_sei_e_a_reconferir_e_nao_restricao(tmp_path):
    """26/12/2026: das 2.421 marcas que barravam pedido, 55 tinham a recusa do SEI e 253 já tinham árvore lida."""
    db, acervo = _ambiente(tmp_path, {"0400140000012024": "aberto", "0400140000022024": "restrito"})
    (tmp_path / "data" / "sei_restritos.json").write_text(json.dumps({
        str(n): {"numero": f"SEI-040014/00000{n}/2024", "status": st} for n, st in
        ((1, "RESTRITO"), (2, "RESTRITO"), (3, "RESTRITO"), (4, "RESTRITO?"), (5, "OK"))}), encoding="utf-8")
    r = C.medir(db=db, acervo=acervo)["restricao"]
    assert (r["processos_tentados"], r["restritos"], r["a_reconferir"]) == (2, 1, 2)


def test_pg_fora_do_ar_nao_vira_numero_antigo(tmp_path, monkeypatch):
    db, acervo = _ambiente(tmp_path, _registro(30, 5))

    def cai():
        raise ConnectionError("sem PG")
    monkeypatch.setattr(C, "_resposta_do_sei", cai)
    r = C.medir(db=db, acervo=acervo)["restricao"]
    assert r["disponivel"] is False and "restritos" not in r and "ConnectionError" in r["motivo"]


def test_unidade_com_poucos_processos_nao_entra_no_ranking(tmp_path):
    """Duas leituras de uma unidade não sustentam "93% restrito" — ruído vira manchete falsa."""
    db, acervo = _ambiente(tmp_path, _registro(2, 0))
    assert C.medir(db=db, acervo=acervo)["restricao"]["por_unidade"] == []


def test_sem_registro_o_bloco_se_declara_indisponivel(tmp_path):
    (tmp_path / "data").mkdir()
    acervo = tmp_path / "data" / "sei_arquivo"; acervo.mkdir()
    db = tmp_path / "data" / "c.db"; sqlite3.connect(db).close()
    # sem `ob_orcamentaria_siafe` o resto fica INDISPONÍVEL, mas o bloco de restrição existe e se
    # declara honestamente — calar duas coisas por falta de uma seria pior.
    assert C.medir(db=db, acervo=acervo)["restricao"] == {"disponivel": False}


def test_sem_tabela_de_ob_ainda_mede_sem_o_nome(tmp_path):
    """Perder o nome da unidade não pode apagar a medição da porta fechada."""
    db, acervo = _ambiente(tmp_path, _registro(30, 5), com_ob=False)
    r = C.medir(db=db, acervo=acervo)["restricao"]
    assert r["restritos"] == 30 and r["por_unidade"][0]["nome"] == ""


def test_ordena_pela_RELEVANCIA_do_ponto_cego_nao_pelo_percentual():
    """Percentual sem dinheiro engana. Medido em 2026-08-04: a unidade que liderava por percentual
    (040014, 93% restrito) tem 40 processos somando R$ 0,9 mi, enquanto a Fundação Saúde, com 50%,
    responde por R$ 10,41 bi. Ordenar por percentual poria a menor no topo do cartão como se fosse
    o maior ponto cego."""
    import sqlite3 as _s
    import tempfile
    from pathlib import Path as _P
    tmp = _P(tempfile.mkdtemp())
    (tmp / "data").mkdir()
    acervo = tmp / "data" / "sei_arquivo"; acervo.mkdir()
    RESPOSTA.update(_registro(52, 4) | _registro(130, 131, "080002"))
    db = tmp / "data" / "c.db"
    con = _s.connect(db)
    con.execute("CREATE TABLE ordens_bancarias (numero_sei TEXT, ug_nome TEXT, valor REAL, ug_codigo TEXT)")
    con.execute("CREATE TABLE ob_orcamentaria_siafe (processo TEXT, valor REAL, status TEXT)")
    con.execute("INSERT INTO ordens_bancarias (numero_sei, ug_nome, valor) VALUES ('SEI-040014/1/2024','PREVIDENCIA',900000.0)")
    con.execute("INSERT INTO ordens_bancarias (numero_sei, ug_nome, valor) VALUES ('SEI-080002/1/2024','FUNDACAO SAUDE',1781000000.0)")
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('SEI-040014/1/2024',900000.0,'Contabilizado')")
    con.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('SEI-080002/1/2024',1781000000.0,'Contabilizado')")
    con.commit(); con.close()
    u = C.medir(db=db, acervo=acervo)["restricao"]["por_unidade"]
    assert u[0]["ug"] == "080002", f"topo veio {u[0]['ug']} (percentual, não relevância)"
    assert u[0]["pct"] < u[1]["pct"], "o topo tem percentual MENOR — é o valor que manda"
