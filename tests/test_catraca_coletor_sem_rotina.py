# -*- coding: utf-8 -*-
"""CATRACA — coletor sem rotina, sem chamador e sem motivo escrito não entra (dono, 29/12/2026).

Estende a de módulo sem chamador (`test_catraca_modulo_sem_chamador`): ter quem importe não basta para uma FONTE —
o dado envelhece calado se nada a relê. `config/coletores.yaml` é o registro, um item por arquivo de `collectors/`.
"""
import re

import yaml

from tests.test_catraca_modulo_sem_chamador import RAIZ, orfaos


def _yaml(nome):
    return yaml.safe_load((RAIZ / "config" / nome).read_text(encoding="utf-8"))


def _cita(texto: str, caminho: str) -> bool:
    modulo = caminho.removesuffix(".py").replace("/", ".")
    return caminho in texto or bool(re.search(rf"{re.escape(modulo)}\b", texto))


def problemas(modulos: set, registro: dict, rotinas: dict, medicoes: dict, sem_chamador: set, ler) -> list[str]:
    out = [f"{m}: coletor sem entrada em config/coletores.yaml" for m in sorted(modulos - set(registro))]
    out += [f"{m}: entrada de coletor que não existe" for m in sorted(set(registro) - modulos)]
    for m in sorted(modulos & set(registro)):
        e = registro[m]
        if "rotina" not in e:
            if e.get("situacao") not in ("biblioteca", "sob_demanda", "substituida", "sem_uso") or not e.get("motivo"):
                out.append(f"{m}: sem rotina exige `situacao` e `motivo`")
            elif e["situacao"] in ("biblioteca", "sob_demanda") and m in sem_chamador:
                out.append(f"{m}: dito {e['situacao']}, mas ninguém o chama")
            continue
        r = rotinas.get(e["rotina"])
        if not r or r.get("ativa") is False:
            out.append(f"{m}: rotina {e['rotina']} não existe ou está desligada")
            continue
        texto = yaml.safe_dump([r.get("comando"), r.get("passos")], width=10_000)
        for elo in [*e.get("via", []), f"compliance_agent/collectors/{m}.py"]:
            # dentro de `collectors/` o import é só pelo nome (`from ... import folha_dprj`)
            if not (_cita(texto, elo) or re.search(rf"import[^\n]*\b{re.escape(elo.split('/')[-1][:-3])}\b", texto)):
                out.append(f"{m}: a rotina {e['rotina']} não chega em {elo}")
                break
            texto = ler(elo)
        nomes = e.get("medicao") or []
        if not nomes and not e.get("sem_medicao"):
            out.append(f"{m}: sem `medicao` de idade nem `sem_medicao` com o motivo")
        out += [f"{m}: medição {n} não existe em pipelines.yaml" for n in nomes if n not in medicoes]
    return out


def test_todo_coletor_tem_rotina_ou_motivo():
    modulos = {p.stem for p in (RAIZ / "compliance_agent/collectors").glob("*.py") if p.stem != "__init__"}
    achados = problemas(
        modulos, _yaml("coletores.yaml")["coletores"], _yaml("fluxo.yaml")["rotinas"],
        {i["nome"]: i for i in _yaml("pipelines.yaml")["pipelines"]},
        {x.rsplit(".", 1)[1] for x in orfaos() if ".collectors." in x},
        lambda c: (RAIZ / c).read_text(encoding="utf-8") if (RAIZ / c).exists() else "")
    assert not achados, "\n  ".join(["Coletor fora da régua:", *achados])


def test_catraca_reprova_o_que_deve():
    rotinas = {"r": {"comando": ["{py}", "-m", "compliance_agent.collectors.bom"]}, "off": {"ativa": False}}
    registro = {"bom": {"rotina": "r", "medicao": ["x"]}, "mudo": {"rotina": "r", "medicao": ["x"]},
                "parado": {"rotina": "off"}, "lib": {"situacao": "biblioteca", "motivo": "m"},
                "semmotivo": {"situacao": "sob_demanda"}, "semidade": {"rotina": "r", "via": []}}
    achados = problemas({"novo", *registro}, registro, rotinas, {"x": {}}, {"lib"}, lambda c: "")
    texto = "\n".join(achados)
    assert {a.split(":")[0] for a in achados} == {"novo", "mudo", "parado", "lib", "semmotivo", "semidade"}
    assert "não chega" in texto and "bom:" not in texto


def test_medicao_dos_coletores_le_a_data_do_dado():
    medicoes = {i["nome"]: i for i in _yaml("pipelines.yaml")["pipelines"]}
    # sentinela em arquivo (a orquestradora e o TCE-RJ antigo) não conta como data do dado
    nomes = {n for e in _yaml("coletores.yaml")["coletores"].values() for n in e.get("medicao", [])}
    assert [n for n in sorted(nomes - {"folha-orquestrador"}) if not medicoes[n].get("consulta")] == []
