# -*- coding: utf-8 -*-
"""local_medido_sem_foto_nem_diario — Velloso 024/2026 (SEI-490001/000393/2026, docs 131080655 × 131080955)."""
import json

from compliance_agent.padroes import _aditivos_comum as C
from compliance_agent.padroes import local_medido_sem_foto_nem_diario as L

MEMORIA = ("Localidade:\nRESENDE\n375,00\nm2\n375,00\nm2\n0,00 m2\nMONSUABA\n15.000,00\nm2\n15.000,00\nm2\n0,00 m2\n"
           "Rua Massambará - Limoeiro\n1.050,00\nm2\nRodovia Rio-Santos ao centro de Monsuaba\nPraça Luiz Gonzaga\n")
FOTOS = ("Praça do Bairro Varjão – Pinheiral\nRua Massambará – Limoeiro – Paraíba do Sul\nPraça Luiz Gonzaga – Pinheiral\n"
         "Rua Batista Rodrigues – Vargem Alegre – Barra do Piraí\n")


def test_positivo_monsuaba_15_mil_m2_sem_foto():
    r = L.comparar(MEMORIA, FOTOS, "")
    assert [(x["nome"], x["qtd"], x["unidade"]) for x in r] == [("MONSUABA", 15000.0, "m2")]
    assert r[0]["parcela"] > 0.9


def test_negativo_lugar_na_foto_ou_no_diario():
    assert L.comparar(MEMORIA, FOTOS + "Rodovia Rio-Santos – Monsuaba\n", "") == []
    assert L.comparar(MEMORIA, FOTOS + "Rodovia Rio-Santos – Monsuba\n", "") == []            # erro de digitação
    assert L.comparar(MEMORIA, FOTOS, "RDO concretagem em Monsuaba " * 80) == []


def test_relatorio_que_nao_identifica_lugar_nao_prova_ausencia():
    assert L.comparar(MEMORIA, "Piso de concreto\nMeio-fio\n", "") is None
    assert L.comparar(MEMORIA, FOTOS, "folha digitalizada") is None                           # diário ilegível
    muda = "".join(f"Relatório Fotográfico da 1ª medição\n{x}\n" for x in [*FOTOS.splitlines(), ""])
    assert L.comparar(MEMORIA, muda, "") is None


def test_pedaco_de_descricao_e_parcela_pequena_nao_sao_lugar_ausente():
    """070002/005874/2024: «OU REMOÇÃO» seguido de quantidade era lido como lugar em 30 medições."""
    assert "OU REMOCAO" not in {v["nome"] for v in L.lugares_medidos("OU REMOCAO\n81.273,19\nm2\n" + MEMORIA).values()}
    assert L.comparar(MEMORIA.replace("15.000,00", "20,00"), FOTOS + "Resende\n", "") == []


def test_varrer_grau_cai_quando_o_lugar_aparece_em_outra_medicao(tmp_path, monkeypatch):
    p = tmp_path / "490001_000393_2026"
    p.mkdir()
    pecas = [("Memória de Cálculo 1ª Medição", MEMORIA), ("Relatório Fotográfico 1ª Medição", FOTOS)]

    def grava():
        for i, (_t, x) in enumerate(pecas):
            (p / f"{i}.txt").write_text(x, encoding="utf-8")
        (p / "manifest.json").write_text(json.dumps({"processo": "490001/000393/2026", "docs": [
            {"i": i, "titulo": t, "texto": f"{i}.txt"} for i, (t, _x) in enumerate(pecas)]}), encoding="utf-8")
        return [a["grau"] for a in L.varrer()["achados"]]
    monkeypatch.setattr(C, "ARQUIVO", tmp_path)
    monkeypatch.setattr(C, "info_credor", lambda _c: {}, raising=False)
    monkeypatch.setattr(C, "pago", lambda _c: None)
    assert grava() == ["medio"]
    pecas.append(("Relatório Fotográfico 2ª Medição", "Rodovia Rio-Santos – Monsuaba\n"))
    assert grava() == ["fraco"]
