# -*- coding: utf-8 -*-
"""Releitura das folhas digitalizadas lidas só pelo rodapé do SEI (26/12/2026)."""
import json

from compliance_agent.fluxo import fila
from compliance_agent.fluxo import grafo as G
from compliance_agent.fluxo import planejador as P
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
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
    chave = "texto:1/2/2026|sei:1|" + "aa" * 8
    assert _roda(monkeypatch, tmp_path, True, "--executar") == (0, [(chave, "so_moldura", True)])
    assert _roda(monkeypatch, tmp_path, True, "--executar", "--sem-reler-fatos") == (0, [(chave, P.SEM_FATOS, True)])


@precisa_pg
def test_sem_reler_fatos_segue_do_texto_ao_ocr_e_a_confirmacao_sem_abrir_o_e8(con):  # noqa: F811
    """O id do pedido passa do E4 ao E5 e ao E6; nenhum dos três reabre `fatos`, e o evento guarda a marca."""
    g, sha, k = G.carregar(), "a" * 64, "270006/000236/2026|sei:1"
    gp, ct, term = g.grafo_planejador(), g.contrato(), g.terminais()

    def rodada(corr):
        for fonte, tipo in (("texto", "texto_novo"), ("texto", "pagina_escaneada"), ("ocr", "texto_novo"), ("ocr", "numero_ia"),
                            ("confirmar_ocr", "confirmado"), ("confirmar_ocr", "a_conferir")):
            fila.emitir(con, fonte, tipo, k, {"sha256": sha, "paginas": [1], "correlation_id": corr})
        P.propagar_eventos(con, gp, ct, terminais=term)
        return dict(con.execute("SELECT tipo, correlation_id FROM jobs").fetchall())

    jobs = rodada(P.SEM_FATOS)
    assert "fatos" not in jobs and jobs["ocr"] == jobs["confirmar_ocr"] == P.SEM_FATOS
    marcados = con.execute("SELECT count(*) FROM eventos WHERE detalhe->'encerrado' ? %s", (P.SEM_FATOS_MOTIVO,)).fetchone()[0]
    assert marcados == 4
    assert "fatos" in rodada("so_moldura")                          # o pedido comum segue reabrindo
