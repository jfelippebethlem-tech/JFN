# -*- coding: utf-8 -*-
"""Rotinas novas de 29/12/2026: coleta vazia ou parcial não pode sair como sucesso."""
import io

import pandas as pd
import pytest

from compliance_agent.collectors import tcerj_licitantes as L
from compliance_agent.pcrj import camara_gabinetes as G


class _Resp:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


def _planilha(monkeypatch, linhas):
    b = io.BytesIO()
    pd.DataFrame(linhas).to_excel(b, header=False, index=False)
    monkeypatch.setattr(G.requests, "get", lambda *a, **k: _Resp(b.getvalue()))


def test_gabinetes_grava(tmp_path, monkeypatch):
    _planilha(monkeypatch, [["N", "Gabinete Parlamentar Nº 48", "Fulano Sintético", ""]])
    assert G.coletar(db_path=tmp_path / "p.db") == {"gabinetes_mapeados": 1}


def test_gabinetes_planilha_sem_linha_e_erro(tmp_path, monkeypatch):
    _planilha(monkeypatch, [["a", "b", "c", "d"]])
    with pytest.raises(RuntimeError, match="nenhum gabinete"):
        G.coletar(db_path=tmp_path / "p.db")


def _rodar(monkeypatch, tmp_path, capsys, falha_em=None):
    anos = []

    def coletar(tipo, *, ano, **_):
        anos.append(ano)
        yield {k: None for k in ("mes", "tipo_participacao", "data_homologacao", "modalidade", "objeto",
                                 "qtd_participantes", "valor_homologacao", "valor_estimado", "tipologia")} | {
            "ente": "X", "ano": ano, "processo": "1", "participante": "EMPRESA", "resultado": tipo}
        if ano == falha_em:
            raise L.ColetaIncompleta("página falhou")

    monkeypatch.setattr(L, "coletar", coletar)
    return L.main(["--db", str(tmp_path / "c.db")]), sorted(set(anos)), capsys.readouterr().out


def test_licitantes_sem_ano_le_tres_exercicios(monkeypatch, tmp_path, capsys):
    rc, anos, saida = _rodar(monkeypatch, tmp_path, capsys)
    assert rc == 0 and len(anos) == 3 and anos[2] - anos[0] == 2 and "total: 6" in saida


def test_licitantes_um_ano_incompleto_termina_em_erro(monkeypatch, tmp_path, capsys):
    from datetime import date

    rc, anos, saida = _rodar(monkeypatch, tmp_path, capsys, falha_em=date.today().year - 1)
    assert rc == 1 and len(anos) == 3 and "INCOMPLETA" in saida and "total: 6" in saida
