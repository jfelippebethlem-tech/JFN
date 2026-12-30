"""30/12/2026: a fonte sem resposta virava «não encontrado», e outubro a dezembro de 2026 fecharam com 0 registros."""
import json

import pytest

from compliance_agent.pcrj import comissionados_candidatos as C

LINHA = {"nome": "FULANO DE TAL", "cargo": "ASSESSOR DAS-7", "lotacao": "X", "admissao": "01/02/2022", "exoneracao": "", "matricula": "1"}


@pytest.fixture
def rodar(monkeypatch, tmp_path):
    db = tmp_path / "p.db"
    monkeypatch.setattr(C, "_candidatos", lambda *_: {"FULANO DE TAL": {"nome": "FULANO DE TAL", "cidade": "RIO", "ano": 2024, "cargo": "VEREADOR"}})
    monkeypatch.setattr(C, "_cargo_comissionado", lambda c: True)
    monkeypatch.setattr(C, "competencias_mensais", lambda *_: [(10, 2026)])

    def _rodar(*respostas):
        fila = list(respostas)

        class S:
            def __init__(self, **_):
                pass

            def consultar_nome(self, *_):
                return fila.pop(0)
        monkeypatch.setattr(C, "Sessao", S)
        r = C.coletar_mensal(db_path=db, workers=1)
        ck = tmp_path / "pcrj_comiss_mensal.done"
        return r["registros"], r["em_aberto"], json.loads(ck.read_text()) if ck.exists() else []
    return _rodar


def test_sem_resposta_ou_folha_vazia_deixa_o_mes_em_aberto(rodar):
    assert rodar(None, None) == (0, 1, [])
    assert rodar([]) == (0, 1, [])


def test_responde_na_segunda_vez_e_fecha(rodar):
    assert rodar(None, [LINHA]) == (1, 0, [[10, 2026]])
