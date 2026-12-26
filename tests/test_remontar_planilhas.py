# -*- coding: utf-8 -*-
"""remontar_planilhas — um PDF que não está em lugar nenhum não derruba a rodada (VM-2, 26/12/2026: parou no 1º de 1.917)."""
from pathlib import Path

from compliance_agent.aplicacao.estagios import ErroPermanente
from tools import remontar_planilhas as R


class _Con:
    def close(self):
        pass


def _preparar(monkeypatch, n, falha):
    fila = [{"processo": f"p{i}", "doc_id": f"sei:{i}", "sha": f"s{i}", "texto_sha": f"t{i}", "lateral": "x", "titulo": "Planilha",
             "chars": 9, "caminho": Path(f"/nada/{i}.e5.json")} for i in range(n)]
    feitas = []

    def localizar(con, processo, doc_id, sha):
        if falha(int(processo[1:])):
            raise RuntimeError(f"{processo} {doc_id}: binário não está no disco; rsync falhou")
        return Path("x.pdf")

    monkeypatch.setattr(R.T, "conectar", lambda dsn: _Con())
    monkeypatch.setattr(R, "alvos", lambda con: fila)
    monkeypatch.setattr(R.T, "localizar_binario", localizar)
    monkeypatch.setattr(R.T, "ler_lateral", lambda p: None)
    monkeypatch.setattr(R.T, "gravar_planilha", lambda pdf, ex, p: feitas.append(p) or p)
    return feitas


def test_pdf_ausente_conta_e_a_rodada_segue(monkeypatch, capsys):
    feitas = _preparar(monkeypatch, 5, lambda i: i == 0)
    assert R.main(["--executar"]) == 0
    assert len(feitas) == 4
    assert "'sem_pdf': 1" in capsys.readouterr().out


def test_muitas_falhas_seguidas_param_com_erro(monkeypatch, capsys):
    feitas = _preparar(monkeypatch, 60, lambda i: True)
    assert R.main(["--executar"]) == 1 and not feitas
    assert f"'sem_pdf': {R.FALHAS_SEGUIDAS}" in capsys.readouterr().out


def test_falhas_espalhadas_nao_param(monkeypatch):
    feitas = _preparar(monkeypatch, 60, lambda i: i % 2 == 0)
    assert R.main(["--executar"]) == 0 and len(feitas) == 30


def test_erro_permanente_tambem_conta(monkeypatch, capsys):
    feitas = _preparar(monkeypatch, 3, lambda i: False)
    monkeypatch.setattr(R.T, "localizar_binario", lambda *a: (_ for _ in ()).throw(ErroPermanente("sem aquisição no PG")))
    assert R.main(["--executar"]) == 0 and not feitas
    assert "'sem_pdf': 3" in capsys.readouterr().out


def test_ensaio_nao_grava(monkeypatch):
    feitas = _preparar(monkeypatch, 3, lambda i: False)
    assert R.main([]) == 0 and not feitas
