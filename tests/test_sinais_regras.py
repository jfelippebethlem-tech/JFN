# -*- coding: utf-8 -*-
"""31/12/2026 — o que as regras provam chega à perícia; caso lido sem regra que o acenda vira cobrança; conserto pronto não se perde."""
import json
import sqlite3
import subprocess

from compliance_agent import sinais_regras as SR


def _acervo(tmp_path):
    p = tmp_path / "data" / "padroes"
    p.mkdir(parents=True)
    ach = {"processo": "SEI-080002/021371/2026", "grau": "forte", "prova": "doc 45: igual em 9 de 9 postos (ver 111111/222222/2020)",
           "porque": "não prova sobrepreço. Inocentes não excluídas: referência de contrato anterior"}
    (p / "a.json").write_text(json.dumps({"id": "a", "achados": [ach, ach, {"processo": None}, {**ach, "prova": "outra", "grau": "fraco"}]}))
    (p / "_cache.json").write_text("{}")
    (p / "quebrado.json").write_text("{")
    con = sqlite3.connect(tmp_path / "data" / "achados.db")
    con.execute("CREATE TABLE achado_detector(processo, detector, score, status, motivo, explicacao_inocente, gerado_em)")
    con.executemany("INSERT INTO achado_detector VALUES(?,?,?,?,?,?,?)", [
        ("SEI-080002/021371/2026", "C2", 0.9, "confirmado", "motivo", "inocente", "2026-12-30"),
        ("SEI-080002/021371/2026", "C6", 0.9, "descartado", "não é sinal", "", ""), ("", "P7", 1, "confirmado", "sem processo", "", "")])
    con.commit()
    con.close()
    return tmp_path


def test_le_so_o_processo_do_achado_sem_repetir_e_so_o_confirmado(tmp_path):
    r = _acervo(tmp_path) / "data"
    a, lidas = SR.dos_padroes(r / "padroes")
    assert lidas == {"a"}                                       # o ilegível não conta como lido: fica o que já estava publicado
    b, det = SR.dos_detectores(r / "achados.db")
    assert det == {"C2", "C6", "P7"} and [x[1] for x in b] == ["C2"]
    linhas = SR.numerar(a + b)
    assert {x[0] for x in linhas} == {"0800020213712026"}       # o número citado na prova não vira processo do achado
    assert [(x[1], x[2], x[3]) for x in linhas] == [("C2", 1, 3), ("a", 1, 3), ("a", 2, 1)]
    assert linhas[1][5] == "referência de contrato anterior"


class _Con:
    def __init__(self, existe):
        self.existe = existe

    def execute(self, sql, args=()):
        self.sql = sql
        return self

    def fetchone(self):
        return ("t",) if self.existe else (None,)

    def fetchall(self):
        return [("a", 3, "prova", "inocente"), ("b", 1, "fraca", None)]


def test_formato_dos_sinais_do_e10_e_tabela_ausente():
    s = SR.do_processo("SEI-080002/021371/2026", _Con(True))
    assert s[0] == {"detector": "regra.a", "estado": "INDICIO", "resumo": "prova", "hipoteses_inocentes": ["inocente"]}
    assert s[1]["estado"] == "INCERTO" and s[1]["hipoteses_inocentes"] == []
    assert SR.do_processo("SEI-080002/021371/2026", _Con(False)) == [] and SR.do_processo("", _Con(True)) == []


def test_caso_sem_regra_e_cobrado_e_o_coberto_nao():
    from tools.automelhoria_geral import casos_sem_regra
    fm = {"esfera": "estadual", "grau": "🔴 indício", "data": "2026-12-30"}
    t = "autos 080002/000001/2026 e 080002/000002/2026"
    notas = [("apagado", t, fm), ("aceso", "080002/000002/2026", fm), ("declarado", t, {**fm, "regra": "r1"}),
             ("regra-inexistente", t, {**fm, "regra": "nao_existe"}), ("nao-generaliza", t, {**fm, "sem_regra": "fato único"}),
             ("fserj-tac-x", t, fm), ("municipal", t, {**fm, "esfera": "municipal"}), ("verde", t, {**fm, "grau": "🟢"}),
             ("sem-processo", "nada", fm),
             # 31/12/2026: conserv-upa-seap-quinze-meses-sem-contrato era cobrado porque «TAC» só estava no grau
             ("conserv-quinze-meses", t, {**fm, "grau": "🔴 grave (15 meses seguidos por TAC)"})]
    r = casos_sem_regra(notas, {"0800020000022026": {"r1"}}, {"r1"})
    assert {c["caso"] for c in r} == {"apagado", "regra-inexistente"}


def test_corrida_refaz_e_push_demorado_nao_vira_nao_aplicado(tmp_path, monkeypatch):
    import tools.automelhoria_executor as E
    from tests.test_automelhoria_executor import _portao, _repo_com_branch
    repo, wt_base, g = _repo_com_branch(tmp_path)
    monkeypatch.setattr(E, "WT_BASE", wt_base)
    monkeypatch.setattr(E, "PY", _portao(tmp_path, 0))
    base, chamadas = g("rev-parse", "main", cwd=repo), []
    monkeypatch.setattr(E, "_base_publicada", lambda _r: chamadas.append(1) or ("0" * 40 if len(chamadas) == 2 else base))
    ok = E._ok

    def lento(*a, **k):
        if a[:2] == ("git", "push"):
            raise subprocess.TimeoutExpired(a, 1)
        return ok(*a, **k)
    monkeypatch.setattr(E, "_ok", lento)
    ledger = {"x": {"branch": "automelhoria/item-1", "criterio": "forte: 1", "aplicacao": {"aplicado": False}},
              "y": {"branch": "automelhoria/sumiu", "criterio": "forte: 1"}, "z": {"branch": "automelhoria/item-1", "criterio": "FRACO"}}
    assert E.reaplicar(ledger, repo) == 1 and len(chamadas) == 4
    assert ledger["x"]["aplicacao"]["aplicado"] and "PUSH falhou" in ledger["x"]["aplicacao"]["motivo"]
    assert (repo / "b.txt").exists() and E.pendentes(ledger, repo) == []


def test_cruzamentos_com_a_folha_viram_sinal_sem_o_nome_da_pessoa(tmp_path):
    """31/12/2026: diretor sócio, atesto de ex-empregado e servidor que assina pela clínica rodavam e só iam ao painel."""
    socio = {"nome": "FULANA INVENTADA DE TAL", "cnpj_raiz": "1", "empresa": "CLINICA X LTDA", "cargo": "DIRETOR ASSISTENCIAL", "unidade": "UPA 24H Y",
             "cargo_de": "2023-09-21", "socio_de": "2023-06-05", "qualificacao": "Sócio", "socios": 53, "mesmo_dia": 10, "mesma_unidade": True,
             "processos": [{"processo": "080002/008655/2024"}]}
    recebe = {"nome": "BELTRANO INVENTADO DE TAL", "empresa": "LIMPEZA Z LTDA", "cpf_confere": True, "cargo": "DIRETOR", "papeis": ["atestou"], "distancia": 0,
              "pecas": ["lista"], "empresas_que_assina": 1, "meses": ["2026-06"], "docs": [["080002/019104/2026", "sei:2"]],
              "docs_assina": [["080002/008575/2026", "sei:1"]]}
    assina = {"nome": "SICRANO INVENTADO DE TAL", "empresa": "CLINICA W LTDA", "orgao": "SECRETARIA DE SAUDE", "cargo": "MÉDICO", "folha_de": "2026-06",
              "folha_ate": "2026-12", "provado_na_data": False, "assinou_no_sei": True, "mesmo_orgao": True, "sem_fim_comercial": False,
              "pago_pelo_orgao": 75135763.78, "docs": [{"em": "2026-03-26", "processo": "080001/014855/2026", "doc_id": "sei:3", "externo": True}]}
    (tmp_path / "pessoas_tac.json").write_text(json.dumps({"em": "2026-12-31T06:00:00", "diretor_socio": [socio, {**socio, "mesma_unidade": False}],
                                                           "atesta_e_recebe": [recebe, {**recebe, "cpf_confere": False}, {**recebe, "distancia": 12}],
                                                           "inss_socios": [], "atesto_depois": [], "atesto_sem_cargo": [], "diretor_na_escala": []}))
    itens = [assina, {**assina, "empresa": "COOPERATIVA DE TRABALHO V"}, {**assina, "sem_fim_comercial": True}, {**assina, "mesmo_orgao": False}]
    (tmp_path / "assina_pela_empresa.json").write_text(json.dumps({"itens": itens}))
    linhas, lidas = SR.de_pessoas(tmp_path)
    assert lidas == {"diretor_socio", "atesta_e_recebe", "assina_pela_empresa", "inss_socios", "atesto_depois_da_ob", "atesto_sem_cargo", "diretor_na_escala"}
    assert [(x[0], x[1], x[2]) for x in linhas] == [
        ("0800020086552024", "diretor_socio", 3), ("0800020086552024", "diretor_socio", 2), ("0800020085752026", "atesta_e_recebe", 3),
        ("0800020085752026", "atesta_e_recebe", 1), ("0800020085752026", "atesta_e_recebe", 2), ("0800010148552026", "assina_pela_empresa", 3),
        ("0800010148552026", "assina_pela_empresa", 2), ("0800010148552026", "assina_pela_empresa", 1)]
    assert "INVENTAD" not in json.dumps(linhas) and "R$ 75.135.763,78" in linhas[5][3] and "ficha funcional" in linhas[5][4]
    (tmp_path / "pessoas_tac.json").write_text("{")
    assert SR.de_pessoas(tmp_path)[1] == {"assina_pela_empresa"}          # o ilegível não apaga o que estava publicado


def test_achados_do_tac_que_so_iam_ao_painel_viram_sinal(tmp_path):
    p = "080002/000001/2026"
    inss = {"processo": p, "empresa": "CLINICA X LTDA", "nivel": "forte", "quadro": 4, "scp": False, "presenca": False, "docs": ["sei:1"], "teto_retencao": 727672.0,
            "texto": "Indício: o INSS não foi retido porque o serviço seria prestado pelos próprios sócios, mas, de 407 pessoas na escala, 1 é sócia."}
    depois = {"processo": p, "empresa": "CLINICA X LTDA", "doc_id": "sei:2", "pago_em": "2026-04-22", "ob": "2026OB14839", "pago": 28872.26, "dias": 180,
              "quem": [{"nome": "FULANA INVENTADA", "cargo": "DIRETORIA GERAL", "em": "2026-10-19"}], "outros_antes": 0}
    cargo = {"nome": "FULANA INVENTADA", "cargo": "DIRETORIA TECNICA", "nomeado_em": "2026-06-16",
             "docs": [{"processo": p, "doc_id": "sei:3", "servico_ate": "2026-01", "assinou_em": "2026-07-22"}]}
    escala = {"nome": "FULANA INVENTADA", "empresa": "CLINICA X LTDA", "cargo": "DIRETOR", "unidade": "UPA Y",
              "processos": [{"processo": p, "de": "2026-05", "doc_id": "sei:4", "plantoes": 12, "mesma_unidade": True}]}
    (tmp_path / "pessoas_tac.json").write_text(json.dumps({"em": "2026-12-31T06:00:00", "diretor_socio": [], "atesta_e_recebe": [], "atesto_sem_cargo": [cargo],
        "inss_socios": [inss, {**inss, "nivel": "a_conferir"}], "atesto_depois": [depois, {**depois, "outros_antes": 2}], "diretor_na_escala": [escala]}))
    linhas, _ = SR.de_pessoas(tmp_path)
    assert [(x[1], x[2]) for x in linhas] == [("inss_socios", 3), ("inss_socios", 1), ("atesto_depois_da_ob", 3), ("atesto_depois_da_ob", 1),
                                              ("atesto_sem_cargo", 2), ("diretor_na_escala", 3)]
    assert "INVENTADA" not in json.dumps(linhas) and "R$ 727.672,00" in linhas[0][3] and "recolhido o INSS" in linhas[0][4]
    assert "pago em 22/04/2026 (2026OB14839, R$ 28.872,26" in linhas[2][3]


def test_irregularidade_de_tac_e_credor_sem_beneficiario_viram_sinal(tmp_path):
    p, q = "080002/016793/2026", "080002/016999/2026"
    termos = [{"processo": p, "numero": "1", "doe": "2026-07-06", "valor": 1291519.56}, {"processo": q, "numero": "2", "doe": "2026-07-07", "valor": None}]
    base = {"empresa": "CLINICA X LTDA", "texto": "2 termos para o mesmo serviço.", "conferir": "Ver se cada termo cobre equipe diferente."}
    (tmp_path / "tac_irregularidades.json").write_text(json.dumps({"gerado_em": "2026-12-31T02:48:00+00:00", "achados": [
        {**base, "nivel": "a_conferir", "termos": termos}, {**base, "nivel": "forte", "termos": termos[:1]}]}))
    (tmp_path / "credor_sem_beneficiario.json").write_text(json.dumps({"gerado_em": "2026-12-31T12:58:21", "indicios": [
        {"processo": p, "valor": 200000.0, "ordens": 1, "de": "2026-04-10", "ate": "2026-04-10", "credores": ["Cardiologia"], "pecas_lidas": 14}]}))
    linhas, lidas = SR.de_pessoas(tmp_path)
    assert lidas == {"tac_irregularidade", "credor_sem_beneficiario"}
    assert [(x[1], x[2]) for x in linhas] == [("tac_irregularidade", 1), ("tac_irregularidade", 1), ("tac_irregularidade", 3), ("credor_sem_beneficiario", 2)]
    assert f"mesmo apontamento em {q}" in linhas[0][3] and "mesmo apontamento" not in linhas[2][3] and linhas[0][5] == "2026-12-31T02:48:00"
    assert "R$ 200.000,00 em 1 ordem(ns)" in linhas[3][3]


def test_suprimento_na_conta_do_setor_e_sinal_fraco(tmp_path):
    (tmp_path / "credor_sem_beneficiario.json").write_text(json.dumps({"gerado_em": "2027-01-01T12:00:00", "indicios": [
        {"processo": "260006/053172/2026", "valor": 30000.0, "ordens": 1, "de": "2026-11-24", "ate": "2026-11-24", "credores": ["HURHC"], "pecas_lidas": 10,
         "suprimento": True}]}))
    (linha,), _ = SR.de_pessoas(tmp_path)
    assert linha[2] == 1 and "prestação de contas" in linha[3]


def test_fato_repetido_diz_onde_ja_foi_apontado(tmp_path):
    p, q = "SEI-080002/000001/2026", "SEI-080002/000002/2026"
    longo = "mapa doc 9: " + "x" * 900
    (tmp_path / "m.json").write_text(json.dumps({"id": "m", "achados": [
        {"processo": p, "grau": "forte", "prova": longo}, {"processo": p, "grau": "forte", "prova": "outro termo", "repete": p},
        {"processo": q, "grau": "forte", "prova": longo, "repete": p}]}))
    linhas, _ = SR.dos_padroes(tmp_path)
    assert ["já apontado em" in x[3] for x in linhas] == [False, False, True], "no próprio processo não há o que remeter"
    assert linhas[2][3].endswith(f"[mesmo fato já apontado em {p}: aqui, conferir só se ele vale para este pagamento]") and len(linhas[2][3]) <= 600


class _Tac:
    def __init__(self, rows, existe=True):
        self.rows, self.existe = rows, existe

    def execute(self, sql, args=()):
        self.r = [("t" if self.existe else None,)] if "to_regclass" in sql else self.rows
        return self

    def fetchone(self):
        return self.r[0]

    def fetchall(self):
        return self.r


def test_tac_pago_chega_pronto_e_tabela_vazia_nao_apaga():
    """31/12/2026: 154 de 164 graves de TAC já estavam em `tac_alvo`, e a perícia relia o processo para redescobrir."""
    rows = [("080001/009848/2024", "EMPRESA X", "2024-03", "2024-04", 166413.47, 3, 500000, True, False),
            ("080001/003395/2024", "EMPRESA Y", None, None, 197212.15, 1, 197212.15, False, False),
            ("080001/000001/2024", "EMPRESA Z", "2024-03", "2024-03", 10, 1, 10, True, True)]
    linhas, lidas = SR.do_tac(_Tac(rows))
    assert lidas == {"pago_por_tac"} and [(x[0], x[2]) for x in linhas][0] == ("0800010098482024", 3)
    x, y, z = (l[3] for l in linhas)
    assert "R$ 166.413,47 em ordem bancária a EMPRESA X, serviço de 03/2024 a 04/2024" in x and "em 3 processos" in x and "não se localizou" in x
    assert "serviço de" not in y.split("ordem bancária")[1] and "apuração" not in y and "processos deste órgão" not in y     # não lido: nada se afirma
    assert "serviço de 03/2024." in z and "instaurada" in z and "não se localizou" not in z
    assert SR.do_tac(_Tac([])) == ([], set()) and SR.do_tac(_Tac(rows, existe=False)) == ([], set())


def test_repasse_do_piso_da_enfermagem_nao_e_servico_sem_contrato(tmp_path):
    con = sqlite3.connect(tmp_path / "c.db")
    con.execute("CREATE TABLE doerj_tac(processo, objeto)")
    piso = "Tem por objeto o repasse dos recursos da “assistência financeira complementar prestada pela União”"
    con.executemany("INSERT INTO doerj_tac VALUES(?,?)", [("SEI-080002/036988/2026", piso), ("SEI-080002/000002/2026", piso),
                                                          ("SEI-080002/000002/2026", "indenização por serviços de limpeza"), ("SEI-080002/000003/2026", None)])
    con.commit()
    con.close()
    piso = SR.so_do_piso(tmp_path / "c.db")
    assert piso == {"0800020369882026"}                     # com serviço no meio, ou sem objeto lido, continua sinal
    row = ("080002/036988/2026", "E", None, None, 5, 1, 5, False, False)
    assert SR.do_tac(_Tac([row]), piso)[0] == [] and len(SR.do_tac(_Tac([row]))[0]) == 1


def test_tac_em_curso_cede_a_vez_a_pago_por_tac():
    """A varredura é da véspera: o processo que entrou em `tac_alvo` depois dela não sai com dois sinais do mesmo termo."""
    linhas = [("1", "tac_em_curso", 2, "a", "", ""), ("2", "tac_em_curso", 2, "b", "", ""), ("1", "pago_por_tac", 3, "c", "", ""), ("1", "x", 3, "d", "", "")]
    assert [(x[0], x[1]) for x in SR.sem_tac_repetido(linhas)] == [("2", "tac_em_curso"), ("1", "pago_por_tac"), ("1", "x")]
    assert SR.SO_TAC == ("pago_por_tac", "tac_em_curso", "tac_encomendado")
