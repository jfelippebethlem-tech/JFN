# -*- coding: utf-8 -*-
"""Releitura das folhas digitalizadas lidas só pelo rodapé do SEI (26/12/2026)."""
import json

from compliance_agent.fluxo import fila
from tools import reler_so_moldura as R


def _lista(tmp_path):
    f = tmp_path / "l.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in (
        ["1/2/2026 sei:1", "aa" * 32, 9, [1, 2], [3]], ["1/2/2026 sei:2", "bb" * 32, 4, [], []],
        ["3/4/2026 sei:3", "cc" * 32, "FileNotFoundError"], ["3/4/2026 sei:4", "dd" * 32, 5, [5], []])), encoding="utf-8")
    return str(f)


def test_lista_soma_as_folhas_e_deixa_fora_o_erro_e_o_documento_sem_folha(tmp_path):
    assert R.carregar(_lista(tmp_path)) == {"aa" * 32: 3, "dd" * 32: 1}


def test_contrato_atesto_e_nota_vem_antes_do_valor():
    docs = [("rico", "sei:1", "a", "Anexo projeto"), ("medio", "sei:2", "b", "Nota Fiscal 12"), ("pobre", "sei:3", "c", "Contrato 5/2025"),
            ("sem", "sei:4", "d", "Atesto do fiscal"), ("rico", "sei:5", "e", "Guia de ISS 38ª Medição")]
    r = R.ordenar(docs, dict.fromkeys("abcde", 1), {"rico": 9e6, "medio": 5e3, "pobre": 10.0})
    assert [x["processo"] for x in r] == ["medio", "pobre", "sem", "rico", "rico"] and r[2]["ob_paga"] is None      # sem OB não é zero


class Con:
    def __init__(self, no_ar):
        self.no_ar, self.linhas = no_ar, []

    def execute(self, sql, par=()):
        self.linhas = [("1/2/2026", "sei:1", "aa" * 32, "Contrato")] if sql == R.SQL_DOCS else [(1,)] if self.no_ar and sql == R.SQL_NO_AR else []
        return self

    def fetchall(self):
        return self.linhas

    def fetchone(self):
        return self.linhas[0] if self.linhas else None

    def close(self):
        pass


def _roda(monkeypatch, tmp_path, no_ar, *args):
    jobs = []
    monkeypatch.setattr(fila, "conectar", lambda *a, **k: Con(no_ar))
    monkeypatch.setattr(fila, "enfileirar", lambda con, tipo, chave, payload, **k: jobs.append((chave, payload["origem"], k["reabrir"])) or 1)
    monkeypatch.setattr(R, "ob_paga", lambda db, ps: {})
    return R.main([_lista(tmp_path), *args]), jobs


def test_ensaio_nao_grava_e_executar_so_com_a_leitura_nova_no_ar(monkeypatch, tmp_path):
    assert _roda(monkeypatch, tmp_path, True) == (0, [])
    assert _roda(monkeypatch, tmp_path, False, "--executar") == (2, [])
    assert _roda(monkeypatch, tmp_path, True, "--executar") == (0, [("texto:1/2/2026|sei:1|" + "aa" * 8, "so_moldura", True)])
