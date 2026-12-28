"""A rotina que traz o arquivo dos próximos da fila do OCR: só busca o que falta, uma falha não para as outras e o prazo vale."""
from pathlib import Path

from compliance_agent.aplicacao.estagios import ocr_adiantar as OA


class Con:
    def __init__(self, n):
        self.linhas = [(f"ocr:p|sei:{i}|x", {"processo": "p", "doc_id": f"sei:{i}", "sha256": f"{i:064x}"}) for i in range(n)]
        self.pedido = None

    def execute(self, sql, par):
        self.pedido = par
        return self

    def fetchall(self):
        return self.linhas


def _preparar(monkeypatch, aqui=(), quebra=()):
    buscados = []
    monkeypatch.setattr(OA.BO, "neste_no", lambda con, sha, raiz: Path("x") if int(sha, 16) in aqui else None)

    def localizar(con, processo, doc_id, sha, payload, no):
        if int(sha, 16) in quebra:
            raise RuntimeError("fora do ar")
        buscados.append(doc_id)
    monkeypatch.setattr(OA.O, "localizar_pdf", localizar)
    return buscados


def test_busca_so_o_que_falta_e_segue_depois_da_falha(monkeypatch):
    buscados = _preparar(monkeypatch, aqui={0, 3}, quebra={1})
    con = Con(5)
    c = OA.adiantar(con, "itcampo", 5, 60)
    assert buscados == ["sei:2", "sei:4"] and con.pedido == ("itcampo", 5)
    assert c == {"na_fila": 5, "ja_aqui": 2, "trazidos": 2, "falhas": 1}


def test_para_no_prazo(monkeypatch):
    buscados = _preparar(monkeypatch)
    t = iter([0, 1, 2, 99, 100])
    assert OA.adiantar(Con(5), "itcampo", 5, 10, relogio=lambda: next(t))["trazidos"] == 2 == len(buscados)
