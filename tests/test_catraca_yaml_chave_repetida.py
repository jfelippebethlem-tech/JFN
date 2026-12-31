# -*- coding: utf-8 -*-
"""Chave repetida em YAML não dá erro: vale a última, e a primeira some calada. 31/12/2026: a junção de dois ramos embaralhou duas fichas de
`qualidade_detectores.yaml` (10 chaves repetidas), o arquivo carregava e os testes passavam."""
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]


def repetidas(texto: str) -> list[tuple[int, str]]:
    out = []

    def anda(no):
        if isinstance(no, yaml.MappingNode):
            vistas = set()
            for k, v in no.value:
                if k.value in vistas and k.tag != "tag:yaml.org,2002:merge":
                    out.append((k.start_mark.line + 1, k.value))
                vistas.add(k.value if isinstance(k.value, str) else id(k))
                anda(v)
        elif isinstance(no, yaml.SequenceNode):
            for v in no.value:
                anda(v)
    for doc in yaml.compose_all(texto, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
        anda(doc)
    return out


def test_ve_a_repetida_e_so_no_mesmo_nivel():
    assert repetidas("a:\n  x: 1\n  y: 2\n  x: 3\n") == [(4, "x")]
    assert repetidas("a: {x: 1}\nb: {x: 1}\nc:\n- x: 1\n- x: 2\n") == []


def test_nenhum_yaml_do_sistema_tem_chave_repetida():
    ruins = {}
    for p in [*(RAIZ / "config").rglob("*.yaml"), RAIZ / "capabilities.yaml"]:
        if r := repetidas(p.read_text(encoding="utf-8")):
            ruins[str(p.relative_to(RAIZ))] = r[:5]
    assert not ruins, f"chave repetida: só a última vale, a primeira some: {ruins}"
