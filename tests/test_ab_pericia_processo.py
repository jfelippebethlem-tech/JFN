"""Braços das propostas 2 e 3 da cota (26/12/2026), com juiz falso: nenhuma chamada de IA."""
import json

from compliance_agent import leitura_integral as LI
from compliance_agent.aplicacao.estagios import periciar as P
from tests.test_estagio_periciar import _prep
from tools import ab_pericia_processo as AP


def _numeros(t):
    return [int(ln.split(".")[0]) for ln in t.splitlines() if ln.split(".")[0].isdigit()]


def test_regua_se_divide_sem_perder_conferencia():
    t = P.ARQ_CALIBRAGEM.read_text(encoding="utf-8")
    parte, proc = _numeros(AP.regua(t, "parte")), _numeros(AP.regua(t, "processo"))
    assert proc == list(AP.DO_PROCESSO) and sorted(parte + proc) == _numeros(t) == list(range(1, 14))
    assert "SEVERIDADE" in AP.regua(t, "parte") and "SEVERIDADE" in AP.regua(t, "processo")


def _doc(i, n):
    return {"doc_id": f"d{i}", "titulo": f"t{i}", "texto": (f"palavra{i} " * n)[:n], "sha": str(i), "ocr": False}


def test_ultima_parte_do_documento_grande_recebe_os_seguintes_sem_passar_do_alvo(tmp_path):
    docs = [_doc(1, 2500), _doc(2, 300), _doc(3, 150)]
    hoje, c1 = LI.fatiar(tmp_path, alvo=1000, sobreposicao=50, docs=docs)
    cheia, c2 = LI.fatiar(tmp_path, alvo=1000, sobreposicao=50, docs=docs, completa=True)
    assert len(cheia) < len(hoje) and c1 == c2
    assert all(sum(len(d["texto"]) for d in f["docs"]) <= 1000 for f in cheia if len(f["docs"]) > 1)
    assert [d["texto"] for f in cheia for d in f["docs"]] == [d["texto"] for f in hoje for d in f["docs"]]


def _juiz(vistos):
    def julgar(sis, instr, docs):
        vistos.append((instr, [d.documento_id for d in docs]))
        return P.Julgamento(texto=json.dumps({"eixos": {}}), motor="falso")
    return julgar


def test_conferencia_do_processo_sai_das_partes_e_vai_uma_vez_no_fim(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    fatos = [{"tipo": "ob", "valor": "2026OB1", "doc_id": "1000001", "descricao": "paga", "citacao": "R$ 10.000,00"}]
    extra = {"ob_paga": 1.0, "cerebro": {}}
    t = P.ARQ_CALIBRAGEM.read_text(encoding="utf-8")
    it = {"partes": [f.idx for f in p.fatias], "soltas": False}
    vistos = []
    r = AP.ler_processo(P, it, AP.BRACOS["conf_fim"], p, extra, fatos, _juiz(vistos), t)
    assert r["chamadas"] == len(p.fatias) + 1 == len(vistos)
    assert all("7. ORDEM DOS ATOS" not in i for i, _ in vistos[:-1]) and "7. ORDEM DOS ATOS" in vistos[-1][0]
    assert vistos[-1][1] == [P.DOC_LINHA, P.DOC_FATOS, "achados_das_partes"]
    vistos.clear()
    AP.ler_processo(P, it, AP.BRACOS["atual"], p, extra, fatos, _juiz(vistos), t)
    assert len(vistos) == len(p.fatias) and "7. ORDEM DOS ATOS" in vistos[0][0]
    assert AP.ler_processo(P, it, {}, p, extra, fatos, lambda *_: None, t) is None


def test_grave_sumido_pede_leitura_e_rodar_sem_gastar_nao_chama(tmp_path, monkeypatch):
    g = {"grau": 2, "doc_id": "d", "citacao": "pago em dobro, R$ 5"}
    assert AP.graves_sumidos({"achados": [g]}, {"achados": [{**g, "citacao": "Pago em dobro"}]}) == []
    assert AP.graves_sumidos({"achados": [g]}, {"achados": [{**g, "grau": 1}]}) == [g]
    monkeypatch.setattr(AP, "ESTADO", tmp_path / "a.json")
    AP._gravar({"itens": [{"processo": "x", "partes": [0], "soltas": False, "n_atual": 1, "n_cheias": 1, "bracos": {}}]})
    assert AP.rodar("atual", False) == 0 and AP._ler()["itens"][0]["bracos"] == {}
