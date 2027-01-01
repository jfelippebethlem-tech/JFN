# -*- coding: utf-8 -*-
"""O conversor de "falha de ambiente" em SKIP não pode virar tapete para regressão.

Em 2026-08-02 quatro testes reprovaram o CI por rodarem contra uma `compliance.db` VAZIA que o
próprio runner cria — falha de ambiente lida como regressão. O conftest passou a converter isso
em skip, mas **apenas quando a base comprovadamente não serve**. Estes testes travam as duas
metades da regra: reconhecer a base real e recusar a base de fachada.
"""
import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

# o conftest.py não é importável pelo nome (não está no sys.path como módulo) — carrega pelo
# caminho, que é o mesmo arquivo que o pytest usa em runtime.
_spec = importlib.util.spec_from_file_location(
    "jfn_conftest_sob_teste", Path(__file__).resolve().parent / "conftest.py")
conftest = importlib.util.module_from_spec(_spec)
sys.modules["jfn_conftest_sob_teste"] = conftest
_spec.loader.exec_module(conftest)


def _fabricar_base(tmp_path, n_tabelas: int, tamanho: int) -> str:
    p = tmp_path / "compliance.db"
    con = sqlite3.connect(p)
    for i in range(n_tabelas):
        con.execute(f"create table t{i} (a text)")
    con.commit()
    con.close()
    with open(p, "ab") as f:                      # engorda até o tamanho pedido
        falta = tamanho - p.stat().st_size
        if falta > 0:
            f.write(b"\0" * falta)
    return str(p)


def test_base_criada_por_teste_nao_conta_como_utilizavel(tmp_path, monkeypatch):
    """Poucas tabelas e arquivo pequeno = base de fachada; o teste dependente deve poder pular."""
    alvo = _fabricar_base(tmp_path, n_tabelas=3, tamanho=4096)
    monkeypatch.setattr("compliance_agent.reporting.intel_base._DB", alvo, raising=False)
    assert conftest._base_utilizavel() is False


def test_base_real_e_reconhecida(tmp_path, monkeypatch):
    """Dezenas de tabelas e tamanho de produção = base real; falha aqui É regressão."""
    alvo = _fabricar_base(tmp_path, n_tabelas=30, tamanho=2_000_000)
    monkeypatch.setattr("compliance_agent.reporting.intel_base._DB", alvo, raising=False)
    assert conftest._base_utilizavel() is True


def test_base_ausente_nao_e_utilizavel(tmp_path, monkeypatch):
    monkeypatch.setattr("compliance_agent.reporting.intel_base._DB",
                        str(tmp_path / "nao_existe.db"), raising=False)
    assert conftest._base_utilizavel() is False


def test_sintomas_cobrem_os_erros_reais_de_base_ausente():
    """Os três erros que o SQLite dá quando a base não serve — vistos no runner em 2026-08-02."""
    assert "no such table" in conftest._SINTOMAS_SEM_BASE
    assert "no such column" in conftest._SINTOMAS_SEM_BASE
    assert "unable to open database file" in conftest._SINTOMAS_SEM_BASE


def test_na_vm_com_base_real_nada_e_convertido_em_skip():
    """Guarda contra o pior cenário: mascarar regressão na máquina que TEM os dados."""
    if not conftest._BASE_UTILIZAVEL:
        pytest.skip("esta máquina não tem a base real — nada a garantir aqui")
    assert conftest._BASE_UTILIZAVEL is True


def _falha(arq):
    con = sqlite3.connect(arq)
    try:
        con.execute("select * from tabela_que_nao_existe")
    except sqlite3.Error:
        return type("Call", (), {"excinfo": pytest.ExceptionInfo.from_current()})
    finally:
        con.commit()


def test_banco_do_proprio_teste_sem_tabela_e_falha_e_nao_ambiente(tmp_path):
    """31/12/2026: 11 testes do armazenamento quebrados passaram dois dias como «AMBIENTE sem compliance.db»."""
    assert conftest._de_outro_banco(_falha(tmp_path / "indice.db")) is True
    assert conftest._de_outro_banco(_falha(":memory:")) is True
    assert conftest._de_outro_banco(_falha(tmp_path / "compliance.db")) is False


def test_teste_nao_herda_a_configuracao_do_motor():
    env = {"JFN_INDICE_CENTRAL": "1", "JFN_INTERRUPTORES": '{"JFN_API_SO_LOTE": "1"}', "JFN_API_SO_LOTE": "1", "JFN_DESTINO_REOBTIVEL": "hd",
           "JFN_EVIDENCIAS_DSN": "x", "PATH": "/bin"}
    conftest._sem_o_motor(env)
    assert env == {"JFN_EVIDENCIAS_DSN": "x", "PATH": "/bin"}


def test_nenhum_programa_vivo_poe_a_pasta_fixa_da_vm1_no_caminho_dos_modulos():
    """31/12/2026: na VM-2 `~/JFN` é uma cópia de novembro. Quem importava `sei_session` passava a carregar módulos de lá, na
    produção e no portão (`server` sem `_ESTADO_SCHEMA`). A raiz é a do próprio arquivo."""
    import re
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    fixo = re.compile(r"""sys\.path\.(?:insert|append)\([^\n]*["']/home/|Path\(["']/home/[^\n]*sys\.path\.(?:insert|append)\([^\n]*REPO""")
    culpados = [str(f.relative_to(raiz)) for p in ("compliance_agent", "tools", "rotas") for f in (raiz / p).rglob("*.py")
                if "_arquivo" not in f.parts and fixo.search(f.read_text(encoding="utf-8", errors="replace"))]
    assert culpados == []


def test_toda_configuracao_yaml_abre():
    """31/12/2026: duas fichas de regra tinham «palavra: outra» sem aspas; quem as lia como YAML caía."""
    from pathlib import Path

    import yaml
    for f in (Path(__file__).resolve().parents[1] / "config").rglob("*.yaml"):
        yaml.safe_load(f.read_text(encoding="utf-8"))


def test_o_no_do_motor_nao_entra_nos_testes():
    """01/01/2027: a suíte da VM-2 roda como trabalho do motor; com `JFN_NO=vm2` o executor «vm2» virava local e a cópia «da
    VM-2» virava dela mesma: 4 falhas que não existiam à mão."""
    env = {"JFN_NO": "vm2", "JFN_CLAUDE_VAGAS": "2", "HOME": "/x"}
    conftest._sem_o_motor(env)
    assert env == {"HOME": "/x"}


def test_servidor_de_teste_usa_porta_que_o_filtro_do_motor_libera():
    """Na fatia do motor o filtro recusa porta aleatória de 127.0.0.1 (13 testes com servidor próprio caíam por isso)."""
    import socket
    pedidos = []

    def bind(_s, fim):
        pedidos.append(fim)
        if fim[1] == 7:
            raise OSError("em uso")
    novo = conftest._bind_na_faixa(bind, [7, 8])
    with socket.socket() as s:
        novo(s, ("127.0.0.1", 0))
        novo(s, ("127.0.0.1", 99))
    assert pedidos == [("127.0.0.1", 7), ("127.0.0.1", 8), ("127.0.0.1", 99)]
