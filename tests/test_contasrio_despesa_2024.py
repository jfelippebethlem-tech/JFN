# -*- coding: utf-8 -*-
"""Despesa por credor da Prefeitura de 2024 em diante (Open_Data_EMP) e leitura dos contratos em imagem."""
import os
import sqlite3
import time

import pytest

from compliance_agent.emendas import db as edb
from compliance_agent.pcrj import contasrio, gastos_db

CAB = ("Exercicio;Codigo_Orgao_Unidade_Gestora ;Descricao_Orgao_Unidade_Gestora;Codigo_Fonte_Recurso;Codigo_Natureza_Despesa;"
       "Tipo_Favorecido;Codigo_Favorecido;Descricao_Favorecido;Valor_Atualizado;Valor_a_Liquidar;Valor_Liquido_Liquidado_a_Pagar;"
       "Valor_Retido_Liquidado_a_Pagar;Valor_Liquido_Pago;Valor_Retido_Pago\n")
L1 = "2026;1101;CASA CIVIL;500;339039;PJ;00000000000191;EMPRESA A LTDA;4633,97;0;100;10,5;4301,04;222,43\n"
L2 = "2026;1101;CASA CIVIL;500;339039;PJ;00000000000191;EMPRESA A;1000;0;0;0;1000;0\n"        # mesma empresa, outra grafia
FOLHA = "2026;1101;CASA CIVIL;500;319011;FP;000000001;FOLHA;999;0;0;0;999;0\n"


def _con(tmp_path):
    con = edb.conectar(tmp_path / "t.db")
    gastos_db.init_schema(con)
    return con


def _carga(con, tmp_path, corpo):
    f = tmp_path / "Open_Data_EMP_2026.csv"
    f.write_text(CAB + corpo, encoding="utf-8")
    return contasrio.carregar_empenhos_csv(con, f, f.name)


def _tot(con):
    return tuple(round(x, 2) for x in con.execute("SELECT sum(empenhado), sum(liquidado), sum(pago) FROM pcrj_despesa").fetchone())


def test_emp_soma_liquido_e_retido_e_nao_perde_grafia(tmp_path):
    con = _con(tmp_path)
    assert _carga(con, tmp_path, L1 + L2 + FOLHA) == 1                  # folha fica fora, como até 2023
    assert _tot(con) == (5633.97, 5633.97, 5523.47)
    assert tuple(con.execute("SELECT exercicio, credor_documento FROM pcrj_despesa").fetchone()) == (2026, "00000000000191")


def test_recarga_nao_soma_linha_que_saiu_do_arquivo(tmp_path):
    con = _con(tmp_path)
    _carga(con, tmp_path, L1 + L2.replace(";500;", ";501;"))
    _carga(con, tmp_path, L2)
    assert _tot(con) == (1000.0, 1000.0, 1000.0)
    with pytest.raises(ValueError):                                     # arquivo vazio não zera a base
        _carga(con, tmp_path, "")
    assert _tot(con) == (1000.0, 1000.0, 1000.0)


def test_ano_de_2024_em_diante_vem_do_arquivo_novo(tmp_path, monkeypatch):
    pedidos = []

    def baixar(url, destino):
        pedidos.append(url)
        destino.write_text(CAB + L1, encoding="utf-8")
    monkeypatch.setattr(contasrio, "DIR_ARQUIVOS", tmp_path)
    monkeypatch.setattr(contasrio, "baixar", baixar)
    monkeypatch.setattr(contasrio, "descobrir_arquivos", lambda: {"verificado": True, "arquivos": [], "motivo": None})
    r = contasrio.coletar_exercicios(_con(tmp_path), [2026])
    assert r["resultado"] == {"Empenhos_2026": 1} and pedidos == [contasrio.BASE + "/arquivos/Open_Data_EMP_2026.csv"]


def test_data_do_contrato_e_a_da_exportacao(tmp_path):
    from tools import contasrio_ingest as I
    linha = ["11222333000181 - EMPRESA A", "o", "u", "Contrato", "2025", "123", "", "obj", "Assinado", "", "", "p", "f", "", "1", "1",
             "0", "1", "1"]
    f = tmp_path / "contratos_2025.csv"
    f.write_text(";".join(I.COLS) + "\n" + ";".join(linha) + "\n", encoding="latin-1")
    os.utime(f, (time.mktime((2026, 9, 13, 12, 0, 0, 0, 0, -1)),) * 2)
    I.ingerir_contratos(tmp_path, tmp_path / "pcrj.db")
    assert sqlite3.connect(tmp_path / "pcrj.db").execute("SELECT coletado_em FROM contasrio_contrato").fetchone()[0][:10] == "2026-09-13"


def test_contrato_em_imagem_tem_leitor_e_corrompido_nao_vira_ocr(tmp_path, monkeypatch):
    from compliance_agent.fluxo import grafo
    from tools import ocr_contratos_imagem as O
    rotina = grafo.carregar().rotinas["ocr_contratos_imagem"]
    assert rotina.ativa or "dono" in rotina.bloqueio            # 29/12/2026: contratos da Prefeitura pausados por ordem dele
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE contrato_integra (numero_controle_pncp, fornecedor_nome, url, valor_global, texto, n_chars, processos_sei, "
                "estado, coletado_em, fonte_texto)")
    con.execute("INSERT INTO contrato_integra VALUES ('1','A','http://x',1,'\n\n\n\n\n',5,'[]','PDF_IMAGEM','','ocr')")
    con.execute("INSERT INTO contrato_integra VALUES ('2','B','http://y',2,'',0,'[]','PDF_IMAGEM','',NULL)")
    con.commit()
    corpo = {"http://x": b"%PDF-1.6 x" + b"\xef\xbf\xbd" * 500, "http://y": b"%PDF-1.4 bom"}
    monkeypatch.setattr(O, "DB", str(db))
    monkeypatch.setattr(O.rede_segura, "obter", lambda url, *a, **k: type("R", (), {"content": corpo[url]})())
    monkeypatch.setattr(O, "_ocr_pdf", lambda blob, **k: "contrato " * 60)
    monkeypatch.setattr("sys.argv", ["x"])
    O.main()
    assert dict(con.execute("SELECT numero_controle_pncp, fonte_texto FROM contrato_integra")) == {"1": "arquivo_corrompido", "2": "ocr"}
    monkeypatch.setattr(O.rede_segura, "obter", lambda *a, **k: pytest.fail("arquivo já conferido voltou à fila"))
    O.main()
