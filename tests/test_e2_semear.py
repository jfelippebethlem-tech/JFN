

def test_so_a_recusa_do_sei_barra_o_pedido():
    """26/12/2026: o registro antigo barrava 2.113 processos sem recusa nenhuma do SEI (R$ 3,99 bi em OB). O recusado de fato
    tem job `arvore:` em quarentena, e por ele fica fora; a marca antiga não é mais consultada."""
    from tools import e2_semear as E

    class Con:
        def execute(self, sql, par=()):
            r = [("arvore:140001/012802/2025",)] if "FROM fluxo.jobs" in sql else []
            return type("R", (), {"fetchone": lambda _s: ("x",), "fetchall": lambda _s: r, "__iter__": lambda _s: iter(r)})()
    assert "140001/012802/2025" in E.ja_tem(Con(), legado=False)
    assert not hasattr(E, "restritos_confirmados")


def test_urgente_do_dono_entra_sem_ob_e_o_resto_sem_ob_fica_fora():
    """4/12/2026 (dono: «priorizar as perícias de todos os contratos vigentes»): processo da lente urgente entra no
    semeador mesmo sem OB paga nem fila antiga; sem lente e sem OB continua fora (controle negativo)."""
    from types import SimpleNamespace as N
    from tools import e2_semear as E
    itens = [(N(processo="a", ob_paga=0.0), {"sinais": {"urgente_dono": True}}),     # vigente sem OB: entra
             (N(processo="b", ob_paga=0.0), {"sinais": {"urgente_dono": False}}),    # sem lente, sem OB: fora
             (N(processo="c", ob_paga=10.0), {"sinais": {"urgente_dono": False}}),   # com OB: entra (regra antiga)
             (N(processo="d", ob_paga=0.0), {"sinais": {"urgente_dono": True}})]     # urgente, mas já tem árvore
    out = E.selecionar(None, {"d"}, 10, {}, lentes_res={}, fila=lambda *a, **k: iter(itens))
    assert [it.processo for it, _, _ in out] == ["a", "c"]


def test_extras_urgentes_so_das_lentes_urgentes():
    from types import SimpleNamespace as N
    from tools import e2_semear as E
    res = {"v": N(urgente=True, processos=frozenset({"p1"})), "o": N(urgente=False, processos=frozenset({"p2"})),
           "x": N(urgente=True, processos=None)}
    assert E.extras_urgentes(res) == {"lente_urgente:v": {"p1"}}


def test_urgente_com_so_arvore_legada_entra_e_o_comum_nao():
    """Árvore legada (carga O3.1) não basta para o urgente do dono: 417 vigentes só tinham ela, sem captura."""
    from types import SimpleNamespace as N
    from tools import e2_semear as E
    itens = [(N(processo="leg_urg", ob_paga=0.0), {"sinais": {"urgente_dono": True}}),
             (N(processo="leg_comum", ob_paga=5.0), {"sinais": {"urgente_dono": False}}),
             (N(processo="nativo_urg", ob_paga=0.0), {"sinais": {"urgente_dono": True}})]
    excluir = {"leg_urg", "leg_comum", "nativo_urg"}            # ja_tem(legado=True)
    excluir_urg = {"nativo_urg"}                                # ja_tem(legado=False): só leitura/job nativo
    out = E.selecionar(None, excluir, 10, {}, lentes_res={}, fila=lambda *a, **k: iter(itens),
                       excluir_urgente=excluir_urg)
    assert [it.processo for it, _, _ in out] == ["leg_urg"]


def test_ja_tem_sem_legado_ignora_a_tabela_arvores():
    from tools import e2_semear as E

    class Pg:
        def execute(self, sql, args=()):
            class R:
                def __init__(s, v): s.v = v
                def fetchone(s): return s.v
                def __iter__(s): return iter(s.v)
            if "to_regclass" in sql:
                return R(("x",))
            if "arvore_leitura" in sql:
                return R([("nat",)])
            if "public.arvores" in sql:
                return R([("leg",)])
            return R([("arvore:job",)])
    assert E.ja_tem(Pg()) == {"nat", "leg", "job"}
    assert E.ja_tem(Pg(), legado=False) == {"nat", "job"}


def test_captura_vazia_nao_conta_como_processo_lido():
    """26/12/2026: a linha com 0 documento em `arvores` tirava o processo da semeadura para sempre."""
    import sqlite3
    from tools import e2_semear as E
    con = sqlite3.connect(":memory:")
    con.execute("create table arvores (processo, n_docs)")
    con.executemany("insert into arvores values (?,?)", [("lido", 12), ("vazio", 0), ("sem_conta", None)])

    class Pg:
        def execute(self, sql, args=()):
            if "to_regclass" in sql:
                return con.execute("select ?", ("x" if args == ("public.arvores",) else None,))
            if "to_regclass" not in sql and "public.arvores" in sql:
                return con.execute(sql.replace("public.", ""))
            return iter([])
    assert E.ja_tem(Pg()) == {"lido"}


def test_familia_dos_urgentes_vem_da_familia_e_da_fila_de_licitacao(tmp_path):
    """5/12/2026 (perícia passo 1): 70 vigentes tinham família conhecida e 674 familiares NENHUM job de árvore — a
    contratação de origem nunca chegava ao acervo. O familiar de um urgente herda a urgência (só no semeador)."""
    import json
    from types import SimpleNamespace as N
    from tools import e2_semear as E
    (tmp_path / "sei_familia.json").write_text(json.dumps(
        {"cita": {"SEI-010001/000001/2026": {"SEI-010001/000009/2024": 3, "SEI-010001/000002/2026": 1},
                  "SEI-020002/000005/2026": {"SEI-020002/000006/2025": 2}}}), encoding="utf-8")
    (tmp_path / "sei_fila_licitacao.json").write_text(json.dumps(
        [{"sei": "030003/000007/2023", "origem": "010001/000001/2026"},
         {"sei": "040004/000008/2023", "origem": "999999/000001/2026"}]), encoding="utf-8")
    res = {"vig": N(urgente=True, processos=frozenset({"010001/000001/2026", "010001/000002/2026"})),
           "outra": N(urgente=False, processos=frozenset({"020002/000005/2026"}))}
    fam = E.familia_dos_urgentes(res, tmp_path)
    # o familiar que já é urgente não entra; o pai não urgente não conta; a licitação citada pelo urgente entra
    assert fam == {"010001/000009/2024": "010001/000001/2026", "030003/000007/2023": "010001/000001/2026"}
    assert E.familia_dos_urgentes(res, tmp_path / "nada") == {}


def test_semear_grava_citado_por_do_familiar():
    from types import SimpleNamespace as N
    from tools import e2_semear as E
    gravados = []

    class G:
        def contrato_do_estagio(self, e): return {"prioridade": 50, "recursos": [], "volta": None, "no_preferido": None}
        def payload_do_estagio(self, e): return {"estagio": "E2"}
    import compliance_agent.fluxo.fila as F
    orig = F.enfileirar
    F.enfileirar = lambda con, tipo, chave, p, **k: gravados.append(p) or 1
    try:
        E.semear(None, G(), [(N(processo="fam"), {}, 1), (N(processo="outro"), {}, 2)], familia={"fam": "vig"})
    finally:
        F.enfileirar = orig
    assert gravados[0]["citado_por"] == "vig" and "citado_por" not in gravados[1]


def test_familia_tem_cota_no_lote():
    from types import SimpleNamespace as N
    from tools import e2_semear as E
    itens = [(N(processo=f"f{i}", ob_paga=1.0), {"sinais": {"urgente_dono": True}}) for i in range(10)] + \
            [(N(processo=f"v{i}", ob_paga=0.0), {"sinais": {"urgente_dono": True}}) for i in range(10)]
    out = E.selecionar(None, set(), 8, {}, lentes_res={}, fila=lambda *a, **k: iter(itens),
                       familia={f"f{i}" for i in range(10)})
    nomes = [it.processo for it, _, _ in out]
    assert sum(n.startswith("f") for n in nomes) == 2 and len(nomes) == 8     # 25% de 8


def test_tac_do_diario_vira_pedido_por_valor_e_sem_repetir(monkeypatch):
    """25/12/2026 (dono: «vc consegue os processos sei dos tacs tambem?»): 11.824 de 14.418 nunca tinham sido pedidos."""
    import sqlite3
    from compliance_agent.fluxo import fila
    from tools import e2_semear as E
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE doerj_tac(processo TEXT, valor REAL)")
    con.executemany("INSERT INTO doerj_tac VALUES (?,?)", [
        ("SEI-080002/000001/2024", 300000.0), ("SEI-080002/000001/2024", 300000.0),   # dois extratos do mesmo: soma
        ("SEI-080002/000002/2024", None), ("SEI-080002/000003/2024", 9e6), ("", 5.0), ("ilegível", 5.0)])
    alvos = E.tac_sem_job(con, {"080002/000003/2024"})                                # o 3 já foi pedido
    assert alvos == [("080002/000001/2024", 600000.0), ("080002/000002/2024", 0.0)]
    vistos = []
    monkeypatch.setattr(fila, "enfileirar", lambda c, t, ch, p, **k: vistos.append((t, ch, k["prioridade"])) or (1 if len(vistos) == 1 else None))
    contrato = {"prioridade": 50, "recursos": ["navegador"], "volta": None, "no_preferido": None}
    g = type("G", (), {"contrato_do_estagio": lambda s, e: contrato, "payload_do_estagio": lambda s, e: {"estagio": e}})()
    assert E.semear_tac(None, g, alvos) == 1                                          # o segundo já existia: não conta
    assert vistos == [("arvore", "arvore:080002/000001/2024", E.PRIORIDADE_TAC), ("arvore", "arvore:080002/000002/2024", 50)]


def test_contratacao_direta_sem_pagamento_proprio_e_pedida(monkeypatch):
    """26/12/2026 (Pólis Civitas, Eureka): o dinheiro sai em OUTRO processo, então o da contratação não tem OB e o semeador por OB
    nunca o pedia: 413 contratações diretas de R$ 3 milhões ou mais (R$ 6,66 bi) sem nenhum pedido."""
    import sqlite3
    from compliance_agent.fluxo import fila
    from tools import e2_semear as E
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE contratos_siga(processo TEXT, valor_contrato REAL, tipo_aquisicao TEXT, fornecedor TEXT, data_contratacao TEXT)")
    inex, pregao = "Inexigibilidade - 14.133/2021", "Pregão Eletrônico"
    con.executemany("INSERT INTO contratos_siga VALUES (?,?,?,?,?)", [
        ("SEI-030001/103373/A/2024", 2e6, inex, "EDITORA X", "2025-01-17"), ("SEI-030001/103373/B/2024", 2e6, inex, "EDITORA X", "2025-01-17"),  # lotes somam
        ("SEI-030001/000002/2024", 9e6, "Dispensa - Especial", "OSS Y", "2024-01-01"),
        ("SEI-030001/000003/2024", 9e6, pregao, "Z", "2024-01-01"), ("SEI-030001/000004/2024", 1e6, inex, "W", "2024-01-01"),
        ("SEI-030001/000005/2024", 9e6, inex, "LIGHT SERVICOS DE ELETRICIDADE SA", "2024-01-01"),
        ("SEI-030001/000006/2024", 9e6, inex, "JA PEDIDO", "2024-01-01"), ("SEI-030001/000007/2012", 9e6, inex, "ANTIGO", "2012-01-01")])
    alvos = E.diretas_sem_job(con, {"030001/000006/2024"})
    assert alvos == [("030001/000002/2024", 9e6), ("030001/103373/2024", 4e6)]
    vistos = []
    monkeypatch.setattr(fila, "enfileirar", lambda c, t, ch, p, **k: vistos.append((ch, p["origem"], k["prioridade"])) or 1)
    contrato = {"prioridade": 50, "recursos": ["navegador"], "volta": None, "no_preferido": None}
    g = type("G", (), {"contrato_do_estagio": lambda s, e: contrato, "payload_do_estagio": lambda s, e: {"estagio": e}})()
    assert E.semear_tac(None, g, alvos, "contratos_siga") == 2
    assert vistos[0] == ("arvore:030001/000002/2024", "contratos_siga", E.PRIORIDADE_TAC)


def test_origem_que_a_pericia_declarou_faltar_e_pedida():
    """26/12/2026: 449 processos de origem citados em 285 laudos como «sem acervo capturado» nunca tinham sido pedidos."""
    from tools import e2_semear as E

    class Pg:
        def execute(self, sql, args=()):
            assert "l.vigente" in sql and "'sem acervo capturado'" in sql
            return iter([("SEI-080001/007247/2021", "a"), ("080001/007247/2021", "b"), ("SEI-080001/007247/2021", "a"),
                         ("SEI-150001/000060/2025", "a"), ("SEI-030029/000877/2024", "c"), (None, "d")])
    assert E.origens_sem_job(Pg(), {"030029/000877/2024"}) == [("080001/007247/2021", 2.0), ("150001/000060/2025", 1.0)]


def test_processo_aberto_so_volta_depois_da_fila_principal(monkeypatch, capsys):
    """Dono, 27/12/2026: «quando tudo terminar eles entram na fila pra serem atualizados, certo?»."""
    from argparse import Namespace

    from compliance_agent.fluxo import fila
    from tools import e2_semear as E

    class Pg:
        def __init__(self, na_fila):
            self.na_fila = na_fila

        def execute(self, sql, args=()):
            if "count(*)" in sql:
                assert args == (E.ATUALIZACAO,)               # o próprio pedido de atualização não conta como fila principal
                return self
            assert "termo de encerramento de processo" in sql and "j.estado = 'feito'" in sql and args == (30, 2)
            return iter([("080001/000001/2024",), ("080001/000002/2024",)])

        def fetchone(self):
            return (self.na_fila,)

        def close(self): pass

    pedidos = []
    monkeypatch.setattr(fila, "enfileirar", lambda con, tipo, chave, payload, **k: pedidos.append((chave, k["reabrir"], k["correlation_id"])) or 1)
    a = Namespace(teto=2, ensaio=False, mostrar=5)
    monkeypatch.setattr(fila, "conectar", lambda: Pg(26_245))
    assert E._main_atualizar(a) == 0 and not pedidos and "espera a fila principal (26245" in capsys.readouterr().out
    monkeypatch.setattr(fila, "conectar", lambda: Pg(3))
    assert E._main_atualizar(a) == 0
    assert pedidos == [("arvore:080001/000001/2024", True, E.ATUALIZACAO), ("arvore:080001/000002/2024", True, E.ATUALIZACAO)]
    assert "semeados 2 de 2 (atualiza" in capsys.readouterr().out
