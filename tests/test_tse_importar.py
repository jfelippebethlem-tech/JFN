"""Candidatos do TSE trazidos de fora da nuvem: importador → cache → leitor, sem rede."""
import io
import os
import time
import zipfile

import requests

from compliance_agent.pcrj import tse_candidatos as T
from tools import tse_importar as I

CAB = b'"DT_GERACAO";"HH_GERACAO";"ANO_ELEICAO";"SG_UF";"NM_UE";"NM_CANDIDATO"\n'


def _csv(ano: int) -> bytes:
    return CAB + b"".join(f'"x";"y";"{ano}";"RJ";"NITEROI";"FULANO {i}"\n'.encode() for i in range(150))


def test_zip_oficial_vai_para_o_cache_e_o_leitor_nao_usa_rede(tmp_path, monkeypatch):
    monkeypatch.setattr(I, "_cache_path", lambda ano: tmp_path / f"consulta_cand_{ano}_RJ.csv")
    monkeypatch.setattr("compliance_agent.pcrj.comissionados_candidatos._cache_path",
                        lambda ano: tmp_path / f"consulta_cand_{ano}_RJ.csv")
    z = tmp_path / "consulta_cand_2026.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("consulta_cand_2026_RJ.csv", _csv(2026))
        f.writestr("consulta_cand_2026_SP.csv", _csv(2026))
    assert I.importar(z) == [2026]

    def sem_rede(*a, **k):
        raise AssertionError("não devia baixar: o cache existe")
    monkeypatch.setattr(requests, "get", sem_rede)
    assert T._csv_do_ano(2026) == _csv(2026)


def test_csv_solto_ano_pela_coluna(tmp_path, monkeypatch):
    monkeypatch.setattr(I, "_cache_path", lambda ano: tmp_path / f"c_{ano}.csv")
    f = tmp_path / "candidatos.csv"
    f.write_bytes(_csv(2022))
    assert I.importar(f) == [2022]
    assert (tmp_path / "c_2022.csv").exists()


class _Resp:
    def __init__(self, content=b"", headers=None):
        self.content, self.headers = content, headers or {}

    def raise_for_status(self):
        pass


def _tse(monkeypatch, tmp_path, novo: bytes, velho: bytes):
    cache = tmp_path / "consulta_cand_2026_RJ.csv"
    cache.write_bytes(velho)
    antigo = time.time() - 90 * 86400
    os.utime(cache, (antigo, antigo))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("consulta_cand_2026_RJ.csv", novo)
    monkeypatch.setattr("compliance_agent.pcrj.comissionados_candidatos._cache_path", lambda ano: cache)
    monkeypatch.setattr(requests, "head", lambda *a, **k: _Resp(headers={"Last-Modified": "Tue, 29 Dec 2026 11:35:07 GMT"}))
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(b.getvalue()))
    return cache


def test_copia_de_antes_da_eleicao_e_trocada(tmp_path, monkeypatch):
    """29/12/2026: a cópia de 29/09 valia para sempre e nenhum dos 2.055 candidatos de 2026 tinha resultado."""
    novo = _csv(2026).replace(b"NITEROI", b"MARICA")
    cache = _tse(monkeypatch, tmp_path, novo, _csv(2026))
    assert T._csv_do_ano(2026) == novo == cache.read_bytes()


def test_arquivo_novo_sem_cpf_nao_substitui(tmp_path, monkeypatch):
    def com(cpf):
        return b"SG_UF;NM_CANDIDATO;NR_CPF_CANDIDATO\n" + b"".join(b"RJ;F%d;%s\n" % (i, cpf) for i in range(150))
    cache = _tse(monkeypatch, tmp_path, com(b"-4"), com(b"00000000199"))
    assert T._csv_do_ano(2026) == com(b"00000000199") == cache.read_bytes()


def test_resultado_da_eleicao_entra_em_quem_ja_estava_gravado(tmp_path, monkeypatch):
    from compliance_agent.pcrj import db
    base = tmp_path / "p.db"
    db.inicializar(base)
    con = db.conectar(base)
    cab = "ANO_ELEICAO;SG_UF;NM_UE;NM_CANDIDATO;DS_CARGO;SG_PARTIDO;DS_SITUACAO_CANDIDATURA;DS_SIT_TOT_TURNO\n"
    for res in ("#NULO", "ELEITO POR QP", "2º TURNO", "#NULO"):
        linha = f"2026;RJ;RIO DE JANEIRO;FULANO DE TESTE;DEPUTADO ESTADUAL;PX;APTO;{res}\n"
        monkeypatch.setattr(T, "_csv_do_ano", lambda ano, uf="RJ", x=linha: (cab + x).encode("latin-1"))
        T._processar_ano(2026, {"FULANO DE TESTE"}, con)
    assert [tuple(r) for r in con.execute("SELECT resultado, eleito FROM tse_candidatura")] == [("ELEITO POR QP", 1)]


def test_base_de_doadores_acompanha_todas_as_eleicoes(tmp_path, monkeypatch):
    """30/12/2026: o cruzamento sócio × doador lia uma base à parte, parada em 2022."""
    import sqlite3

    import pytest
    from compliance_agent.providers import eleitoral_providers as E
    monkeypatch.setattr(E, "_DB", tmp_path / "doacao_tse.db")
    origem = tmp_path / "c.db"
    con = sqlite3.connect(origem)
    con.execute("CREATE TABLE doacoes_eleitorais (ano_eleicao INT, uf TEXT, nome_doador TEXT, cpf_cnpj_doador TEXT, "
                "nome_candidato TEXT, partido TEXT, valor REAL)")
    con.commit()
    db = E._conn()
    db.execute("INSERT INTO doacao_tse VALUES (2022,'RJ','VELHA','00000000000','X','P',1)")
    db.commit()
    db.close()
    with pytest.raises(ValueError):
        E.espelhar(origem)                                   # origem vazia não apaga
    assert E.stats()
    con.executemany("INSERT INTO doacoes_eleitorais VALUES (?,'RJ','PESSOA A',?,'CAND','P',10)",
                    [(2022, "00000000001"), (2026, "00000000001"), (2026, None)])
    con.commit()
    con.close()
    assert E.espelhar(origem) == {"doacoes_espelhadas": 2, "anos": [2022, 2026]}
    lidas = sqlite3.connect(tmp_path / "doacao_tse.db").execute("SELECT ano, doador_nome FROM doacao_tse ORDER BY 1").fetchall()
    assert lidas == [(2022, "PESSOA A"), (2026, "PESSOA A")]
