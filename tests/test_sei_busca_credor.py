import json
import sqlite3

from tools import sei_busca_credor as B


def _base():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE contratos_tcerj (processo TEXT, cnpj TEXT, unidade TEXT)")
    c.execute("CREATE TABLE ob_orcamentaria_siafe (ug_emitente TEXT, processo TEXT)")
    c.execute("INSERT INTO contratos_tcerj VALUES ('SEI-330005/000022/2026','1','ITERJ - INSTIT DE TERRAS')")
    c.execute("INSERT INTO contratos_tcerj VALUES ('SEI-999999/000001/2026','1','XYZ - ORGAO INEXISTENTE')")
    for _ in range(3):
        c.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('133100','SEI-330005/000022/2026')")
        c.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('999100','SEI-999999/000001/2026')")
    return c


def test_sigla_so_vale_se_existe_na_lista_do_sei(tmp_path, monkeypatch):
    arq = tmp_path / "orgaos.json"
    arq.write_text(json.dumps({"orgaos": ["ITERJ", "SEFAZ"]}))
    monkeypatch.setattr(B, "ORGAOS_SEI", arq)
    assert B.siglas_por_ug(_base()) == {"133100": "ITERJ"}          # XYZ não existe no SEI: fora


def test_sem_lista_de_orgaos_nao_inventa_sigla(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "ORGAOS_SEI", tmp_path / "nao_existe.json")
    assert B.siglas_por_ug(_base()) == {}


def test_filtrar_so_pagamento_de_unidade_que_a_ug_usa():
    todos = {"330005/000008/2024": "Financeiro: Pagamento", "330005/000009/2024": "Contratação: Aditivo",
             "080001/042896/2025": "Financeiro: Pagamento de Despesas de Serviços Contratados"}
    assert B.filtrar(todos, {"330005"}) == ["SEI-330005/000008/2024"]


def test_prefixo_precisa_de_3_obs_para_ser_aprendido():
    c = _base()
    c.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('133100','SEI-777777/000001/2026')")   # 1 só: ruído
    assert B.prefixos_por_ug(c)["133100"] == {"330005"}


def test_sigla_tce_vira_opcao_do_sei():
    v = {"DER", "DETRO", "EMATER", "DEGASE", "FS", "SEDEC", "RIOPREV", "ITERJ", "PESAGRO"}
    assert B.sigla_sei("DER-RJ", v) == "DER" and B.sigla_sei("DETRO-RJ", v) == "DETRO"
    assert B.sigla_sei("EMATER-RIO", v) == "EMATER" and B.sigla_sei("PESAGRO-RIO", v) == "PESAGRO"
    assert B.sigla_sei("NOVO DEGASE", v) == "DEGASE" and B.sigla_sei("FSERJ", v) == "FS"
    assert B.sigla_sei("FUNESBOM", v) == "SEDEC" and B.sigla_sei("RIOPREVIDÊNCIA", v) == "RIOPREV"
    assert B.sigla_sei("ITERJ", v) == "ITERJ" and B.sigla_sei("FDRM-RJ", v) == ""


def _roda(monkeypatch, tmp_path, respostas, extra=(), relogio=None):
    """Roda o `main` com 3 chaves, sem SEI: `respostas` são os JSON da busca, na ordem."""
    import contextlib
    import sys
    db, vistas = tmp_path / "c.db", []
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE sei_fila_captura (numero_sei TEXT, sei_norm TEXT, motivo TEXT, total_pago REAL, n_docs INT, visto_em TEXT)")
    c.commit()
    monkeypatch.setattr(B, "DB", db)
    monkeypatch.setattr(B, "prefixos_por_ug", lambda _c: {"1": {"330005"}})
    monkeypatch.setattr(B, "siglas_por_ug", lambda _c: {"1": "ITERJ"})
    monkeypatch.setattr(B, "chaves", lambda _c: [("a", "1", 2021), ("b", "1", 2021), ("c", "1", 2021)])
    monkeypatch.setattr("compliance_agent.recursos.browser_lock", lambda **_k: contextlib.nullcontext())

    def buscar(cnpj, _ano, _sigla, paginas=25):
        vistas.append((cnpj, paginas))
        return respostas[len(vistas) - 1]
    monkeypatch.setattr(B, "buscar", buscar)
    if relogio:
        monkeypatch.setattr(B.time, "monotonic", lambda: next(relogio))
    monkeypatch.setattr(sys, "argv", ["x", "--lote", "3", *extra])
    assert B.main() == 0
    return vistas, dict(c.execute("SELECT cnpj, estado FROM sei_busca_credor"))


def test_diz_como_a_busca_acabou_e_nao_herda_o_motivo_da_anterior(monkeypatch, tmp_path, capsys):
    ok = {"ok": True, "estado": "com_resultado", "n_total": 2, "n_registros": 587, "todos": {}, "parcial": True, "fim_paginacao": "prazo"}
    fim = {**ok, "parcial": False, "fim_paginacao": "ultima_pagina"}
    vistas, est = _roda(monkeypatch, tmp_path, [ok, fim, {"ok": False, "erro": "login"}])
    assert est == {"a": "com_resultado_parcial", "b": "com_resultado", "c": "erro"} and {p for _, p in vistas} == {25}
    linhas = [x for x in capsys.readouterr().out.splitlines() if " UG " in x]
    assert "587 registro(s), fim: prazo" in linhas[0] and "fim: ultima_pagina" in linhas[1]
    assert "fim:" not in linhas[2] and "motivo: login" in linhas[2]


def test_solta_a_vaga_do_navegador_quando_passa_do_tempo(monkeypatch, tmp_path):
    r = {"ok": True, "estado": "sem_resultado", "n_total": 0, "todos": {}}
    vistas, _ = _roda(monkeypatch, tmp_path, [r, r, r], ("--minutos", "20"), iter([0, 1, 1300, 1301]))
    assert [c for c, _ in vistas] == ["a"]


def test_resultado_de_antes_do_conserto_da_paginacao_volta_a_fila():
    c = sqlite3.connect(":memory:")
    c.execute(B._DDL)
    for k, est, em in (("velho", "com_resultado", "2026-12-24T04:38:39"), ("zero", "sem_resultado", "2026-12-23T18:07:02"),
                       ("novo", "com_resultado", "2026-12-24T09:00:00")):
        c.execute("INSERT INTO sei_busca_credor VALUES (?,'1',2021,?,1,'[]',?)", (k, est, em))
    assert [k for k, *_ in B.pendentes(c, [("velho", "1", 2021), ("zero", "1", 2021), ("novo", "1", 2021)])] == ["velho", "zero"]
