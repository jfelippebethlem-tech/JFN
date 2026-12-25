# -*- coding: utf-8 -*-
"""A fila do fiscal precisa CHEGAR ao painel — e chegar com a hierarquia intacta.

O ranking existia há semanas e vivia só como markdown em disco: quem quisesse a prioridade da casa
tinha de abrir um arquivo. É a família "construído, testado, nunca rodado" — o código estava certo
e não virava decisão de fiscalização.

O que estes testes vedam, além da rota existir:

1. **O parser não pode inventar item.** A rota lê a saída do ranking com uma expressão regular; se
   ela casar linha de cabeçalho ou de rodapé, a fila ganha processo que não existe. Cada item tem
   de ter número de processo com a forma de processo.
2. **`so_osint` filtra, não reordena.** O sinal OSINT é indício sobre a EMPRESA; o achado é vício
   lido nos AUTOS. Filtrar é legítimo; promover o indício acima do achado não é.
3. **Fila vazia é resposta honesta, não erro.** Se nenhum processo tem sinal OSINT hoje, a rota
   devolve lista vazia com `ok`, e o painel diz "não observado nesta rodada" — nunca "não existe".
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from server import app

_RX_PROC = re.compile(r"^\d{6}/\d{6}/\d{4}$")


@pytest.fixture(scope="module")
def cli(servidor_sem_boot_externo):
    """O cliente entra em CONTEXTO de propósito — sem isso o `startup` não roda.

    Medido em 07/08/2026: `TestClient(app)` sem `with` devolvia 404 no espelho da VM-2 e 200 aqui,
    para a mesma rota e o mesmo código. A diferença não era ambiente nem rota sumida: parte do
    roteamento é montada no ciclo de vida da aplicação, e sem abri-lo o teste media a aplicação
    pela metade. Um 404 assim seria lido como "a rota desapareceu" — a pior forma de falso alarme,
    porque manda procurar defeito onde não há.
    """
    with TestClient(app) as c:
        yield c


def _fila(cli, **q):
    r = cli.get("/api/fiscal/fila", params={"limite": 60, **q})
    if r.status_code == 503:
        pytest.skip("ranking indisponível neste ambiente (acervo parcial)")
    assert r.status_code == 200, r.text
    return r.json()


def test_rota_responde_com_fila(cli):
    d = _fila(cli)
    assert d["ok"] is True
    assert d["total"] == len(d["itens"])
    assert d["regua"], "a régua tem de viajar com a fila: número sem critério não se confere"


def test_parser_nao_inventa_item(cli):
    """Cada linha da fila tem de ser um PROCESSO — cabeçalho e rodapé não podem virar item."""
    for x in _fila(cli)["itens"]:
        assert _RX_PROC.match(x["processo"]), f"não é número de processo: {x['processo']!r}"
        assert x["pontos"] >= 0
        assert x["posicao"] >= 1


def test_ordem_e_decrescente_em_pontos(cli):
    pts = [x["pontos"] for x in _fila(cli)["itens"]]
    assert pts == sorted(pts, reverse=True), "fila fora de ordem não é fila"


def test_so_osint_filtra_e_preserva_a_posicao_original(cli):
    """Filtrar é legítimo; PROMOVER o indício acima do achado lido nos autos não é.

    A posição de cada item vem do ranking completo. Se o filtro reordenasse, um processo com
    sinal OSINT e nenhum vício apareceria como "o primeiro da fila" — exatamente a inversão que a
    régua de pontos existe para impedir.
    """
    todos = _fila(cli)
    so = _fila(cli, so_osint=1)
    assert all(x["osint"] for x in so["itens"])
    if not so["itens"]:
        pytest.skip("nenhum processo com sinal OSINT nesta rodada — ausência é resposta válida")
    pos_original = {x["processo"]: x["posicao"] for x in todos["itens"]}
    for x in so["itens"]:
        if x["processo"] in pos_original:
            assert x["posicao"] == pos_original[x["processo"]], (
                "o filtro renumerou a fila — a posição tem de ser a do ranking completo")


def test_fila_vazia_nao_e_erro(cli):
    """Zero item continua sendo `ok`: o painel precisa distinguir vazio de falha."""
    d = _fila(cli, so_osint=1)
    assert d["ok"] is True
    assert isinstance(d["itens"], list)


def test_elos_ocultos_declara_a_cobertura_do_grafo(cli):
    """O denominador viaja com os elos — 39 pares sobre 9,4% do universo não é 39 sobre tudo.

    Medido em 2026-08-08: o grafo tinha percorrido 1.558 dos 16.651 credores com OB e a tela dizia
    "39 elos" sem dizer sobre quanto. Credor não percorrido não foi afastado — não foi visto, e é
    a mesma família do gate que media o que LI em vez do que EXISTE.
    """
    r = cli.get("/api/osint/elos_ocultos", params={"limite": 1})
    if r.status_code == 503:
        pytest.skip("levantamento de elos não materializado neste ambiente")
    d = r.json()
    if not d.get("ok"):
        pytest.skip(f"elos indisponíveis: {d.get('erro', '?')[:60]}")
    cg = d.get("cobertura_grafo")
    if cg is None:
        pytest.skip("cobertura indisponível (banco parcial) — a rota degrada sem ela, não mente")
    assert cg["universo"] >= cg["percorridos"] >= 0
    assert cg["pct"] is None or 0 <= cg["pct"] <= 100


def test_so_osint_nao_depende_da_janela_de_limite(cli):
    """O sinal OSINT pontua pouco e cai para o fundo da fila — filtrar dentro do top-N mentia.

    Medido em 2026-08-08: `so_osint=1&limite=5` devolvia 0 e `so_osint=1&limite=60` devolvia 2,
    enquanto o acervo tinha 13 processos com sinal OSINT (posições até #309). Zero por corte de
    janela lê-se como "não há sinal OSINT" — o oposto da verdade. O modo `--osint` do ranking
    lista todos, em qualquer posição, e o filtro deixou de depender de `limite`.
    """
    pequeno = cli.get("/api/fiscal/fila", params={"so_osint": 1, "limite": 5})
    grande = cli.get("/api/fiscal/fila", params={"so_osint": 1, "limite": 300})
    if pequeno.status_code == 503 or grande.status_code == 503:
        pytest.skip("ranking indisponível neste ambiente")
    dp, dg = pequeno.json(), grande.json()
    if not dp.get("ok"):
        pytest.skip("fila indisponível neste ambiente")
    assert dp["total"] == dg["total"], (
        f"o filtro OSINT ainda depende da janela: limite=5 deu {dp['total']}, "
        f"limite=300 deu {dg['total']} — corte de janela virou 'não há'")
    assert all(x["osint"] for x in dp["itens"]), "veio item sem sinal OSINT no modo só-OSINT"


def test_ranking_calcula_uma_vez_e_falha_nao_entra_no_cache(monkeypatch, tmp_path):
    """11/12/2026 (auditoria do painel): o ranking leva 37–91 s e o painel desiste aos 30 s. A rota guarda o
    resultado (um cálculo por chave, TTL 1 h) — mas um ranking que FALHOU não pode ficar servido como fila."""
    import subprocess
    import types

    import rotas.investigacao as inv
    from rotas.vinculos import api_fiscal_fila
    monkeypatch.setattr(inv, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(inv, "_cache", {})
    chamadas = []
    saida = {"rc": 1}

    def falso(*a, **k):
        chamadas.append(a)
        return types.SimpleNamespace(returncode=saida["rc"], stdout="  1. [ 9 pts] 080002/000001/2026 (alto) — x\n",
                                     stderr="\n1234 processos avaliados · 7 com achado forte (≥5 pts)\n")
    monkeypatch.setattr(subprocess, "run", falso)
    assert api_fiscal_fila(limite=7).status_code == 503        # falhou: 503 e nada guardado
    saida["rc"] = 0
    assert api_fiscal_fila(limite=7).status_code == 200
    assert api_fiscal_fila(limite=7).status_code == 200
    d = __import__("json").loads(api_fiscal_fila(limite=7).body)
    assert d["total"] == 1234 and len(d["itens"]) == 1         # o total é o do ranking, não o da lista cortada
    assert len(chamadas) == 2                                  # a falha + UM cálculo; o 3º veio do cache
