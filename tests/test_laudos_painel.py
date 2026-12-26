# -*- coding: utf-8 -*-
"""Laudos do motor na tela de Perícias: mesmo formato da ficha antiga, estado honesto, ausência nunca vira «sem sinal»."""
from __future__ import annotations

import json

from compliance_agent import laudos_painel as LP

LAUDO = {"cobertura": {"leitura": "integral", "fracao": 1.0, "docs_julgados": 3, "docs_com_texto": 4},
         "pecas_nao_lidas": [{"doc_id": "sei:9", "titulo": "Despacho", "motivo": "restrito no SEI"}],
         "eixos": {"contabil": {"grau": None, "estado": "INDISPONIVEL", "motivo": "sem peça do eixo", "pontos": {}, "achados": []},
                   "preco": {"grau": 2, "estado": "PROPOSTA", "motivo": None, "pontos": {"P1": "desconforme", "P2": "conforme"},
                             "achados": [{"grau": 2, "ponto": "P1", "doc_id": "sei:77", "pagina": 3, "citacao": "cotação de CPF 123.456.789-01", "estado": "VERIFICADO",
                                          "descricao": "d", "fundamento": "f", "hipotese_inocente": "h"}]}}}
LINHA = ("1/2026", None, "INCERTO", "claude-x", "pv3-1", "2026-12-21 10:00:00.1+00", "integral", 1.0, None, 2, "preco", 1, False, 9000.0, None, None)


class _Con:
    def __init__(self, linha=LINHA, certame=None, unica=None): self.linha, self.certame, self.unica = linha, certame, unica
    def execute(self, sql, par=()):
        if "c.resposta" in sql:
            self.r = []
            return self
        if "leitura_unica" in sql:
            self.r = [("leitura_unica" if self.unica else None,)] if "to_regclass" in sql else [self.unica]
            return self
        if "leitura_certame" in sql:
            self.r = [("leitura_certame" if self.certame else None,)] if "to_regclass" in sql else [self.certame if isinstance(self.certame, tuple) else (self.certame,)]
            return self
        self.r = ([self.linha] if self.linha else []) if "jsonb_each" in sql else [(LAUDO,)] if "SELECT laudo" in sql else [(1, None, "claude-x", True, "pv3-1", "2026-12-21 10:00:00.1+00")]
        return self
    def fetchall(self): return self.r
    def fetchone(self): return self.r[0] if self.r else None


def test_lista_no_formato_da_tela():
    x = LP.listar(_Con(), "sombra")[0]
    assert x["estado"] == "LAUDO · INCERTO" and x["grau_max"] == 2 and x["valor_pago"] is None and x["n_achados"] == 1 and x["valor_ente_publico"] == 9000.0
    assert LP._estado("PROPOSTA", True) == "LAUDO · CONFERIDO"


def test_laudo_rebaixado_na_conferencia_nao_sai_como_conferido():
    """24/12/2026: 225 laudos que o Opus rebaixou ou contestou saíam «CONFERIDO»: a consulta olhava a data, não o veredito."""
    assert LP._estado("PROPOSTA", True, "confirma") == "LAUDO · CONFERIDO" and LP._estado("PROPOSTA", False, None) == "LAUDO · PROPOSTA"
    linha = (*LINHA[:12], True, 9000.0, "rebaixa", "o CPF 123.456.789-01 não prova")
    x, g = LP.listar(_Con(linha), "sombra")[0], LP.detalhe("1/2026", _Con(linha), "sombra")["global"]
    for r in (x, g):
        assert r["estado"] == LP.REBAIXADO == "LAUDO · REBAIXADO NA CONFERÊNCIA" and r["veredito"] == "rebaixa"
        assert r["veredito_motivo"].endswith("não prova") and "123.456.789-01" not in r["veredito_motivo"]
    assert LP._estado("PROPOSTA", True, "diverge") == LP.REBAIXADO and x["grau_max"] == 2      # marcado, não some


def test_laudo_sem_documento_lido_fica_fora():
    """22/12/2026: 1.509 laudos vazios (captura não chegou) cobririam a perícia antiga na tela."""
    assert "docs_julgados" in LP._SQL_LISTA and LP._SQL_LISTA.count("{esq}") == 2


def test_ficha_traz_achado_com_citacao_e_diz_o_que_nao_leu():
    d = LP.detalhe("1/2026", _Con(), "sombra")
    preco, cont = (next(e for e in d["eixos"] if e["eixo"] == n) for n in ("preco", "contabil"))
    a = preco["achados"][0]
    assert a["documento"] == "Documento SEI 77, p. 3" and a["citacao_conferida"] and "123.456.789-01" not in str(d)
    assert sorted(p["status"] for p in preco["pontos"].values()) == ["atende", "nao_atende"] and not any(k == "P1" for k in preco["pontos"])
    assert cont["grau"] is None and cont["motivo"] == "sem peça do eixo"
    assert d["pecas_nao_lidas"] == ["Despacho: restrito no SEI"] and d["global"]["valor_pago"] is None
    assert LP._grau({"grau": 0, "estado": "INCERTO"}) is None and LP._grau({"grau": 0, "estado": "PROPOSTA"}) == 0
    assert LP.detalhe("2/2026", _Con(None), "sombra") is None


def test_pg_fora_mantem_a_lista_antiga_e_avisa(monkeypatch):
    from rotas.pericias_rotinas import _com_laudos
    monkeypatch.setattr(LP, "listar", lambda: (_ for _ in ()).throw(RuntimeError("sem DSN")))
    r = _com_laudos({"ok": True, "itens": [{"processo": "a"}], "total": 1})
    assert r["total"] == 1 and r["motor"].startswith("INDISPONÍVEL")
    monkeypatch.setattr(LP, "sem_leitura", lambda: 7)
    monkeypatch.setattr(LP, "listar_unica", lambda: [{"processo": p, "grau_max": None, "valor_pago": None, "estado": LP.UNICA, "nota_leitura": 8} for p in "bc"])
    monkeypatch.setattr(LP, "listar_certame", lambda: [])
    monkeypatch.setattr(LP, "listar", lambda: [{"processo": "a", "grau_max": 1, "valor_pago": None, "estado": "LAUDO · CONFERIDO"}])
    r = _com_laudos({"ok": True, "itens": [{"processo": "a", "grau_max": 2, "valor_pago": 5, "estado": "VERIFICADO"}, {"processo": "b", "grau_max": None, "valor_pago": 1, "estado": "VERIFICADO"}]})
    assert [x["processo"] for x in r["itens"]] == ["a", "c", "b"] and r["total"] == 2 and r["leitura_unica"] == 1 and r["itens"][0]["grau_max"] == 1 and r["verificados"] == 2 and r["laudos_motor"] == 1 and r["sem_leitura"] == 7


def test_leitura_do_certame_entra_como_eixo_e_so_o_provado_aparece():
    h = {"padrao": "régua dupla", "quem_caiu": "ALFA", "quem_ganhou": "BETA", "sinal1": {"fato": "Caiu por X.", "doc_id": "sei:5", "citacao": "trecho literal"},
         "sinal2": {"fato": "BETA tinha X."}, "inocente": {"explicacao": "vícios diferentes", "situacao": "não demonstrada"}, "falta": "o atestado",
         "sinal1_provado": True, "situacao": "indício a conferir", "grau": 7}
    certame = {"julgamento": "com indício", "resumo": "Resumo.", "hipoteses": [h, {**h, "sinal1_provado": False}, {**h, "situacao": "falha a verificar", "grau": 3}]}
    e = LP.detalhe("1/2026", _Con(certame=certame), "sombra")["eixos"][0]
    assert e["eixo"] == "certame" and e["grau"] == 2 and [a["grau"] for a in e["achados"]] == [2, 1]
    assert e["achados"][0]["documento"] == "Documento SEI 5" and "Ganhou: BETA." in e["achados"][0]["descricao"]
    assert LP.eixo_certame({"julgamento": "correto", "resumo": "ok"})["grau"] == 0 and LP.eixo_certame({"julgamento": "sem elementos"})["grau"] is None


def test_processo_so_com_leitura_unica_sai_como_hipotese_sem_grau():
    lei = {"resumo": "TAC sem contrato.", "suspeitas": [{"grau": 2, "o_que": "Pago a CPF 123.456.789-01.", "docs": ["sei:7", "sei:8"]}], "documentos_a_ler": ["sei:7"]}
    d = LP.detalhe("3/2026", _Con(None, unica=(8, lei, "unica-1", "2026-12-24 17:00:00+00", 90)), "sombra")
    e, = d["eixos"]
    assert d["global"]["estado"] == LP.UNICA and d["global"]["grau"] is None and e["grau"] is None and e["achados"][0]["grau"] is None
    assert not e["achados"][0]["citacao_conferida"] and "123.456.789-01" not in str(d) and e["motivo"].startswith("nota 8 de 10")
    x, = LP.listar_unica(_Con(unica=("3/2026", 8, 1, "r", "unica-1", "2026-12-24 17:00:00+00")), "sombra")
    assert x["grau_max"] is None and x["nota_leitura"] == 8 and x["estado"] == LP.UNICA


def test_processo_so_com_certame_lido_aparece_na_lista_e_na_ficha(monkeypatch):
    """24/12/2026: 21 das 22 leituras de certame não apareciam em lugar nenhum da tela."""
    lau = {"julgamento": "falha a verificar", "resumo": "CPF 123.456.789-01 caiu.", "hipoteses": [], "pecas_lidas": ["sei:1"], "pecas_com_texto": 9}
    d = LP.detalhe("4/2026", _Con(None, certame=(lau, "certame-3", "2026-12-24 20:34:10+00")), "sombra")
    assert d["global"]["estado"] == "CERTAME · FALHA A VERIFICAR" and d["eixos"][0]["eixo"] == "certame" and "123.456.789-01" not in str(d)
    x, = LP.listar_certame(_Con(certame=("4/2026", "falha a verificar", 2, "r", "certame-3", "2026-12-24 20:34:10+00")), "sombra")
    assert x["grau_max"] is None and x["estado"] == d["global"]["estado"] and x["n_achados"] == 2 and LP.listar_certame(_Con(), "sombra") == []
    from rotas.pericias_rotinas import _com_laudos
    for nome, v in (("listar", []), ("sem_leitura", 0), ("listar_unica", []), ("listar_certame", [x])):
        monkeypatch.setattr(LP, nome, lambda v=v: v)
    r = _com_laudos({"ok": True, "itens": [], "total": 0})
    assert r["total"] == 0 and r["leitura_certame"] == 1 and r["itens"] == [x]


def test_hipotese_nao_esconde_a_pericia_antiga_na_ficha(monkeypatch):
    import json

    from compliance_agent import pericia_integral_painel as PI
    from compliance_agent.aplicacao.estagios import pericia_ficha
    from rotas import pericias_rotinas as R
    monkeypatch.setattr(LP, "detalhe", lambda p: {"ok": True, "origem": "leitura_unica", "eixos": [{"eixo": "leitura_unica"}], "global": {"grau": None}})
    monkeypatch.setattr(pericia_ficha, "sinais_e10", lambda p: [])
    monkeypatch.setattr(PI, "detalhe", lambda p: {"ok": True, "eixos": [{"eixo": "juridico"}], "global": {"grau": 2}})
    r = json.loads(R.api_pericia_integral("1/2026").body)
    assert r["global"]["grau"] == 2 and [e["eixo"] for e in r["eixos"]] == ["juridico", "leitura_unica"]
    monkeypatch.setattr(PI, "detalhe", lambda p: {"ok": False, "erro": "sem perícia"})
    assert json.loads(R.api_pericia_integral("1/2026").body)["origem"] == "leitura_unica"


def test_valor_contestado_pela_conferencia_sai_marcado_na_ficha():
    """26/12/2026: o Opus confirmava o laudo com a ressalva «este valor é de outro processo», e a tela seguia mostrando o valor."""
    laudo = {**LAUDO, "eixos": {"preco": {**LAUDO["eixos"]["preco"], "achados": [
        {**LAUDO["eixos"]["preco"]["achados"][0], "valor_em_risco": 674319.07}, {"grau": 1, "doc_id": "sei:78", "valor_em_risco": 10.0}]}}}
    resp = '{"veredito": "confirma", "justificativa": "j", "valores_contestados": [{"doc_id": "sei:77", "valor": 674319.07, "porque": "outro processo, CPF 123.456.789-01"}]}'

    class Con(_Con):
        def execute(self, sql, par=()):
            if "l.laudo->'eixos', c.resposta" in sql:
                self.r = []
                return self
            if "c.resposta" in sql:
                self.r = [("1/2026", resp)]
                return self
            super().execute(sql, par)
            if "SELECT laudo" in sql:
                self.r = [(laudo,)]
            return self
    a, b = next(e for e in LP.detalhe("1/2026", Con(), "sombra")["eixos"] if e["eixo"] == "preco")["achados"]
    assert a["valor_em_risco"] == 674319.07 and a["valor_contestado"].startswith("outro processo") and "123.456.789-01" not in a["valor_contestado"]
    assert b["valor_em_risco"] == 10.0 and b["valor_contestado"] is None


def test_achado_derrubado_na_conferencia_sai_marcado_na_ficha():
    ach = LAUDO["eixos"]["preco"]["achados"][0]
    laudo = {**LAUDO, "eixos": {"preco": {**LAUDO["eixos"]["preco"], "achados": [ach, {**ach, "descricao": "outro, mesmo documento e ponto"}, ach]}}}
    resp = ('{"veredito": "confirma", "justificativa": "j", "achados_derrubados": [{"id": "preco/1", "doc_id": "sei:77", "falha": "citacao", '
            '"porque": "a citação é do CPF 123.456.789-01"}, {"id": "preco/2", "doc_id": "sei:OUTRO", "falha": "conta", "porque": "id e documento não batem"}]}')

    class Con(_Con):
        def execute(self, sql, par=()):
            if "l.laudo->'eixos', c.resposta" in sql:
                self.r = []
                return self
            if "c.resposta" in sql:
                self.r = [("1/2026", resp)] if "achados_derrubados" in sql else []
                return self
            super().execute(sql, par)
            if "SELECT laudo" in sql:
                self.r = [(laudo,)]
            return self
    a, b, c = next(e for e in LP.detalhe("1/2026", Con(), "sombra")["eixos"] if e["eixo"] == "preco")["achados"]
    assert a["derrubado"] is None and c["derrubado"] is None                    # só o que caiu; id que não bate com o documento não vale
    assert b["derrubado"].startswith("a citação é do CPF") and "123.456.789-01" not in b["derrubado"]
    assert LP.chaves_derrubadas(Con(), "sombra") == ["1/2026|preco/1|sei:77", "1/2026|preco/2|sei:OUTRO"]


def _con_derrubado(derrubados, veredito="rebaixa", motivo="m"):
    """Laudo grave: preço com um achado grave e um de atenção em pontos diferentes; execução com um de atenção."""
    ach = LAUDO["eixos"]["preco"]["achados"][0]
    laudo = {**LAUDO, "eixos": {**LAUDO["eixos"],
             "preco": {**LAUDO["eixos"]["preco"], "pontos": {"P1": "desconforme", "P2": "desconforme"}, "achados": [ach, {**ach, "ponto": "P2", "grau": 1}]},
             "execucao": {"grau": 1, "estado": "PROPOSTA", "pontos": {"X1": "desconforme"}, "achados": [{**ach, "ponto": "X1", "grau": 1}]}}}
    resp = json.dumps({"veredito": veredito, "achados_derrubados": [{"id": i, "doc_id": "sei:77", "falha": "conta", "porque": p} for i, p in derrubados]})
    linha = ("1/2026", 2, *LINHA[2:9], 2, "preco", 3, True, 9000.0, veredito, motivo)

    class Con(_Con):
        def execute(self, sql, par=()):
            if "c.resposta" in sql:
                self.r = ([("1/2026", laudo["eixos"], resp)] if veredito == "rebaixa" else []) if "l.laudo->'eixos'" in sql else [("1/2026", resp)] if "achados_derrubados" in sql else []
                return self
            if "SELECT l.processo, c.veredito" in sql:
                self.r = [("1/2026", veredito, motivo)]
                return self
            super().execute(sql, par)
            if "SELECT processo, laudo->'eixos'" in sql:
                self.r = [("1/2026", laudo["eixos"])]
            elif "SELECT laudo" in sql:
                self.r = [(laudo,)]
            return self
    return Con(linha)


def test_achado_derrubado_nao_conta_na_lista():
    assert LP.listar(_con_derrubado([]), "sombra")[0]["n_achados"] == 3
    x = LP.listar(_con_derrubado([("preco/0", "não fecha")]), "sombra")[0]
    assert x["n_achados"] == 2 and x["eixos_graves"] == ""


def test_ponto_que_perdeu_toda_a_prova_deixa_de_ser_nao_atende():
    def pontos(derr):
        e = next(e for e in LP.detalhe("1/2026", _con_derrubado(derr), "sombra")["eixos"] if e["eixo"] == "preco")
        return [v["status"] for v in e["pontos"].values()], len(e["achados"])
    assert pontos([]) == (["nao_atende", "nao_atende"], 2)
    assert pontos([("preco/0", "não fecha")]) == (["indeterminado", "nao_atende"], 2)          # o achado segue na ficha, com o motivo


def test_nota_que_restou_sai_com_a_original_ao_lado():
    con = _con_derrubado([("preco/0", "não fecha")])
    x, d = LP.listar(con, "sombra")[0], LP.detalhe("1/2026", con, "sombra")
    preco = next(e for e in d["eixos"] if e["eixo"] == "preco")
    execucao = next(e for e in d["eixos"] if e["eixo"] == "execucao")
    assert (x["grau_max"], x["grau_global"], x["grau_original"]) == (1, 1, 2)
    assert (d["global"]["grau"], d["global"]["grau_original"]) == (1, 2) and (preco["grau"], preco["grau_original"]) == (1, 2)
    assert (execucao["grau"], execucao["grau_original"]) == (1, None)
    con = _con_derrubado([("preco/0", "a"), ("preco/1", "b"), ("execucao/0", "c")])
    assert LP.listar(con, "sombra")[0]["grau_max"] == 0 and LP.detalhe("1/2026", con, "sombra")["global"]["grau"] == 0
    con = _con_derrubado([])                                                                    # rebaixado sem achado apontado: nada a recalcular
    x, g = LP.listar(con, "sombra")[0], LP.detalhe("1/2026", con, "sombra")["global"]
    assert (x["grau_max"], x["grau_original"], g["grau"], g["grau_original"]) == (2, None, 2, None)


def test_motivo_troca_o_id_interno_pelo_nome_do_eixo_e_do_ponto():
    d = LP.detalhe("1/2026", _con_derrubado([("preco/0", "repete preco/1 e execucao/9; proc. 1/2026")], motivo="preco/0 caiu"), "sombra")
    porque = next(e for e in d["eixos"] if e["eixo"] == "preco")["achados"][0]["derrubado"]
    assert porque == ("repete Preço: «o preço contratado está dentro do estimado e das referências PRESENTES nos autos» e "
                      "outro achado de Execução; proc. 1/2026")
    assert d["global"]["veredito_motivo"].startswith("Preço: «a pesquisa de preços tem 3+ fontes")


def test_quadro_e_reincidencia_tiram_o_achado_derrubado_no_pg():
    from compliance_agent import quadro_ilicito, reincidencia
    for m in (quadro_ilicito, reincidencia):
        assert LP.SEM_DERRUBADO in m._SQL and "WITH ORDINALITY x(a, i)" in m._SQL and m._SQL.count("%s") == 1


def test_rebaixa_que_so_tira_achado_e_mantem_a_nota_segue_conferido_e_grave():
    """26/12/2026: 420001/004258/2024 e outros 2: os graves ficaram de pé e o laudo inteiro saía da conta dos graves."""
    def ve(derr):
        con = _con_derrubado(derr)
        x, g = LP.listar(con, "sombra")[0], LP.detalhe("1/2026", con, "sombra")["global"]
        assert x["estado"] == g["estado"] and x["veredito"] == g["veredito"] == LP.vereditos(con, "sombra")["1/2026"][0]
        return x["estado"], x["grau_max"], x["veredito"] in LP.CONTRA
    assert ve([("execucao/0", "é de outro item")]) == ("LAUDO · CONFERIDO", 2, False)
    assert ve([("preco/0", "não fecha")]) == (LP.REBAIXADO, 1, True)                              # o grave caiu: rebaixado
    assert ve([]) == (LP.REBAIXADO, 2, True)                                                      # não disse o que caiu: vale o «rebaixa»
    assert ve([("execucao/0", "ok"), ("preco/7", "id que não existe")]) == (LP.REBAIXADO, 2, True)
    con = _con_derrubado([("execucao/0", "x")], veredito="diverge")
    assert LP.listar(con, "sombra")[0]["estado"] == LP.REBAIXADO                                  # «diverge» nunca é suavizado


def test_descricao_cortada_na_gravacao_sai_com_reticencias_e_nao_como_valor_inteiro():
    """080002/017925/2026: «A ficha registra OB de R$ 671» era R$ 671.xxx,xx cortado na letra 400."""
    corta = lambda fim: "a" * (400 - len(fim)) + fim                      # noqa: E731
    for fim, sai in ((" OB de R$ 671", " OB de R$ 671…"), (" OB de R$ 671.", " OB de R$ 671…"), (" OB de R$ 1.493.5", " OB de R$ 1.493.5…"),
                     (" OB de R$ 671.200,", " OB de R$ 671.200…"), (" foi pa", " foi pa…")):
        assert LP._achado({"descricao": corta(fim)})["descricao"].endswith("a" + sai)
    for inteiro in (corta(" OB de R$ 671."[:-1] + ",20."), corta(" fim da frase."), "OB de R$ 671", "b" * 1200, "", None):
        assert LP.texto_cortado(inteiro) == inteiro
