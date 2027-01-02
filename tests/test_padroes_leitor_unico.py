# -*- coding: utf-8 -*-
"""B7 (02/01/2027): o parecer (Lex) e a perícia recebem o MESMO achado de `data/padroes`. Até aqui só o arquivo era lido em comum; cada um
interpretava o achado por conta própria, e o fraco da perícia saía médio no parecer."""
import json

import pytest

from compliance_agent import lex_fatos as L
from compliance_agent import sinais_regras as SR

P, Q = "SEI-080002/000001/2026", "SEI-080002/000002/2026"


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))
    d = tmp_path / "padroes"
    d.mkdir()

    def gravar(regra, *achados):
        (d / f"{regra}.json").write_text(json.dumps({"id": regra, "gerado_em": "2027-01-01T10:00:00", "achados": list(achados)}))
        return d
    return gravar


def _a(processo=P, grau="forte", prova="doc 1: fato", **k):
    return {"processo": processo, "grau": grau, "prova": prova, "porque": "conferir. Inocentes: erro de digitação", **k}


def _lex(*processos):
    return L.padroes_do_alvo({L.processo_canonico(p) for p in processos}, "")


@pytest.mark.parametrize("processo", [P, "080002/000001/2026", "SEI-080002/1/26", "SEI-080002000001/2026"])
@pytest.mark.parametrize("grau", ["forte", "medio", "médio", "fraco", ""])
def test_os_dois_recebem_o_mesmo_achado(pasta, processo, grau):
    d = pasta("r", _a(processo, grau, repete=Q))
    (linha,), _ = SR.dos_padroes(d)
    (ach,) = _lex(P)["achados"]
    assert (linha[0], linha[1], linha[2], linha[4]) == ("0800020000012026", ach["padrao"], ach["forca"], ach["inocente"])
    assert linha[3].startswith(ach["prova"]) and ach["repete"] == Q and Q in linha[3]


def test_achado_com_dois_processos_chega_aos_dois_pelos_dois_caminhos(pasta):
    d = pasta("r", _a(f"{P} e {Q}"))
    assert {x[0] for x in SR.dos_padroes(d)[0]} == {"0800020000012026", "0800020000022026"}
    assert len(_lex(P)["achados"]) == len(_lex(Q)["achados"]) == len(_lex(P, Q)["achados"]) == 1


def test_fraco_nao_sai_medio_no_parecer(pasta):
    for regra, grau in (("a", "fraco"), ("b", "medio"), ("c", "forte")):
        pasta(regra, _a(grau=grau))
    assert [(x["rf"], x["grav"]) for x in L.achados_padroes(_lex(P))] == [("P/a", 1), ("P/b", 2), ("P/c", 3)]


def test_parecer_conta_processo_e_nao_linha_e_mostra_o_achado_mais_forte(pasta):
    pasta("r", _a(grau="fraco", prova="fraca"), _a(grau="forte", prova="forte"), _a(Q, prova="forte", repete=P))
    (x,) = L.achados_padroes(_lex(P, Q))
    assert "em **2** processo(s)" in x["obs"] and "forte" in x["obs"] and "fraca" not in x["obs"] and x["processos"] == [P, Q]
    assert "1 achado(s) repete(m) fato já apontado em outro processo" in x["obs"]


def test_sem_repeticao_a_frase_do_parecer_e_a_de_antes(pasta):
    pasta("r", _a())
    (x,) = L.achados_padroes(_lex(P))
    assert x["obs"] == f"Padrão da casa **r** disparou em **1** processo(s) deste fornecedor (ex.: {P}): doc 1: fato"
    assert x["inocente"] == "conferir. Inocentes: erro de digitação"


def test_explicacao_inocente_escrita_depois_do_motivo_tambem_chega(pasta):
    """`retificacao_altera_valor`: 173 achados iam à perícia sem a hipótese inocente que o próprio texto traz."""
    d = pasta("r", {**_a(), "porque": "1 valor com número ≠ extenso. Valor só muda por aditivo; erro material corrigido é a explicação inocente a afastar"})
    assert SR.dos_padroes(d)[0][0][4] == "erro material corrigido"
