# -*- coding: utf-8 -*-
"""E11 `periciar` (O6.4): grau fora de {0,1,2} rejeitado (não clampado), eixo INCERTO não puxa o global, citação
inexistente invalida o achado, cérebro FORA dos marcadores de documento (e não citável), sem teto de 240k por processo,
versionamento (mesma chave = nada; chave nova = n+1 com supersedes), retomada sem pagar de novo, gates genéricos
(nega OB, ausência), registro do estágio, rotina inativa, Lex sem o limite de 3 processos e os bugs do lex_execucao
(`_chave_processo` pelo dominio/processo_id; radical "medi"). LLM sempre FALSO. Partes de PG só com JFN_EVIDENCIAS_DSN
(VM-2) — sempre num esquema temporário."""
import json
import sqlite3
import uuid
from pathlib import Path

import pytest
import yaml

from compliance_agent import evidencias as EV
from compliance_agent import leitura_integral as LI
from compliance_agent.adaptadores.llm import prompt_seguro as PS
from compliance_agent.aplicacao.estagios import estagio_de
from compliance_agent.aplicacao.estagios import periciar as P
from tests.fluxo_pg import DSN, precisa_pg

PROC = "999001/000001/2026"
DESPACHO = ("Autorizo o pagamento de R$ 10.000,00 à empresa ACME LTDA, CNPJ 11.222.333/0001-81, referente à "
            "nota fiscal 3890, emitida em 10/04/2026, conforme o atesto do fiscal do contrato.")
ATESTO = "Atesto que os serviços foram prestados integralmente no período de março de 2026, conforme medição nº 3."
CEREBRO = {"estado": "OK", "motivo": "1 item",
           "texto": "CONTEXTO DO SEGUNDO CÉREBRO (jfn-brain) sobre X — REFERÊNCIA\n- [fonte: nota casos/acme.md] "
                    "A ACME LTDA foi citada em representação do TCE-RJ por sobrepreço em 2025.",
           "itens": [{"fonte": "nota casos/acme.md"}]}


def _acervo(tmp_path: Path, monkeypatch, docs: list[tuple[str, str]], proc: str = PROC) -> Path:
    monkeypatch.setattr(EV, "ARQUIVO", tmp_path)
    monkeypatch.setattr(LI, "_CONF", set())
    pasta = tmp_path / proc.replace("/", "_")
    (pasta / "texto").mkdir(parents=True)
    man = {"captura_completa": True, "docs_faltantes": [], "docs": []}
    for i, (titulo, texto) in enumerate(docs):
        rel = f"texto/{i:03d}.txt"
        (pasta / rel).write_text(texto, encoding="utf-8")
        man["docs"].append({"i": i, "titulo": titulo, "texto": rel, "ocr": False})
    (pasta / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    return pasta


def _prep(tmp_path, monkeypatch, docs=None, **kw):
    _acervo(tmp_path, monkeypatch, docs or [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO)])
    return P.preparar(PROC, kw.pop("fatos", []), **kw)


def _eixo(grau=0, achados=(), **extra):
    return {"grau": grau, "pontos": {}, "achados": list(achados), "lacunas": [], **extra}


def _resposta(eixos: dict) -> str:
    return json.dumps({"eixos": eixos}, ensure_ascii=False)


# ── grau validado {0,1,2} ───────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("v", [3, -1, 1.5, "2", True, "alto", 10])
def test_grau_fora_da_escala_e_rejeitado_nao_clampado(v):
    assert P.grau_valido(v) == (False, None)
    r = P.validar_eixo("contratacao", _eixo(grau=v), {}, {}, ob_paga=None)
    assert r["rejeitado"] and "fora de {0,1,2}" in r["rejeitado"] and r["grau"] is None


def test_graus_validos():
    assert [P.grau_valido(v) for v in (0, 1, 2, None)] == [(True, 0), (True, 1), (True, 2), (True, None)]


def test_eixo_so_com_grau_rejeitado_vira_indisponivel_e_nao_conta(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    c = P.interpretar(_resposta({n: _eixo(grau=7) for n in p.eixos}), p, p.fatias[0], ob_paga=None)
    eix = P.agregar(p, [c], cnpj_resolvido=True)
    assert all(e["estado"] == P.INDISPONIVEL and e["grau"] is None for e in eix.values())
    assert P.grau_global(eix) is None


# ── citação ancorada ──────────────────────────────────────────────────────────────────────────────────────
def test_citacao_inexistente_invalida_o_achado_e_derruba_o_grau(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    f = p.fatias[0]
    inventado = {"doc_id": "sei:1000001", "citacao": "Autorizo o pagamento de R$ 99.999,00 à empresa ACME LTDA",
                 "descricao": "valor pago acima do contratado", "grau": 2, "fundamento": "L14 art. 124", "forca_prova": "direta"}
    r = P.validar_eixo("preco", _eixo(grau=2, achados=[inventado]), p.originais, f.mapa, ob_paga=None)
    assert r["achados"] == [] and r["descartados"][0]["estado"] == P.FALHA_CITACAO
    assert r["descartados"][0]["motivo"] == "citação não existe no documento"
    assert r["grau"] is None and "INCERTO" in r["nota"]
    outro = {**inventado, "doc_id": "sei:9", "citacao": "Autorizo o pagamento de R$ 10.000,00 à empresa ACME LTDA"}
    assert "não existe no processo" in P.ancorar_achado(outro, p.originais, f.mapa)["motivo"]


def test_citacao_real_e_ancorada_com_offset_e_sha(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    a = P.ancorar_achado({"doc_id": "sei:1000001", "citacao": "Autorizo   o pagamento de R$ 10.000,00 à empresa",
                          "descricao": "x", "grau": 1, "fundamento": "L4320 art. 63"}, p.originais, p.fatias[0].mapa)
    d = p.originais["sei:1000001"]
    assert a["estado"] == "VERIFICADO" and d["texto"][a["inicio"]:a["fim"]] == a["citacao"]
    assert a["doc_sha"] == d["sha"] and a["pagina"] == 1


def test_gates_genericos_nega_ob_ausencia_e_r4(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    cit = "Autorizo o pagamento de R$ 10.000,00 à empresa ACME LTDA"
    nega = {"doc_id": "sei:1000001", "citacao": cit, "descricao": "ausência de ordem bancária do pagamento", "grau": 2,
            "fundamento": "L4320 art. 64"}
    r = P.validar_eixo("execucao", _eixo(grau=2, achados=[nega]), p.originais, p.fatias[0].mapa, ob_paga=10000.0)
    assert not r["achados"] and "SIAFE" in r["descartados"][0]["motivo"]
    aus = {**nega, "descricao": "Não consta relatório fotográfico nos autos"}
    r = P.validar_eixo("execucao", _eixo(grau=1, achados=[aus]), p.originais, p.fatias[0].mapa, ob_paga=None)
    assert not r["achados"] and "lacuna" in r["descartados"][0]["motivo"] and r["lacunas"]
    sem_norma = {**nega, "descricao": "pagamento integral com atesto genérico", "fundamento": ""}
    r = P.validar_eixo("execucao", _eixo(grau=2, achados=[sem_norma]), p.originais, p.fatias[0].mapa, ob_paga=None)
    assert r["grau"] == 1 and r["achados"][0]["grau"] == 1


# ── agregação: eixo INCERTO não puxa o global ─────────────────────────────────────────────────────────────
def test_eixo_incerto_nao_puxa_o_global(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    cit = {"doc_id": "sei:1000001", "citacao": "Autorizo o pagamento de R$ 10.000,00 à empresa ACME LTDA",
           "descricao": "pagamento sem cobertura contratual", "grau": 2, "fundamento": "L4320 art. 60", "forca_prova": "direta"}
    resp = {n: _eixo(grau=0) for n in p.eixos}
    resp["contabil"] = _eixo(grau=2, achados=[cit], incerto=True)          # o modelo disse: incerto
    resp["preco"] = _eixo(grau=1, achados=[{**cit, "grau": 1}])
    c = P.interpretar(_resposta(resp), p, p.fatias[0], ob_paga=None)
    eix = P.agregar(p, [c], cnpj_resolvido=True)
    assert eix["contabil"]["grau"] == 2 and eix["contabil"]["estado"] == P.INCERTO
    assert eix["preco"]["estado"] == P.PROPOSTA and P.grau_global(eix) == 1
    # sem CNPJ resolvido, o societário é INCERTO mesmo com grau 2 — e também não puxa
    resp["societario"] = _eixo(grau=2, achados=[cit])
    c = P.interpretar(_resposta(resp), p, p.fatias[0], ob_paga=None)
    eix = P.agregar(p, [c], cnpj_resolvido=False)
    assert eix["societario"]["estado"] == P.INCERTO and P.grau_global(eix) == 1


def test_agregacao_entre_fatias_maximo_e_precedencia_dos_pontos(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    cit = {"doc_id": "sei:1000002", "citacao": ATESTO[:60], "descricao": "atesto genérico", "grau": 1,
           "fundamento": "L14 art. 140"}
    a = P.interpretar(_resposta({n: _eixo(grau=0, pontos={"X2": "conforme"}) for n in p.eixos}), p, p.fatias[0],
                      ob_paga=None)
    b = P.interpretar(_resposta({n: _eixo(grau=1, achados=[cit], pontos={"X2": "desconforme"}) for n in p.eixos}),
                      p, p.fatias[0], ob_paga=None)
    eix = P.agregar(p, [a, b], cnpj_resolvido=True)
    assert eix["execucao"]["grau"] == 1 and eix["execucao"]["pontos"]["X2"] == "desconforme"
    assert eix["execucao"]["fatias_validas"] == 2


def test_abstencao_e_estado_com_motivo(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    c = P.interpretar('{"absteve": true, "motivo": "texto ilegível"}', p, p.fatias[0], ob_paga=None)
    eix = P.agregar(p, [c], cnpj_resolvido=True)
    assert all(e["estado"] == P.ABSTEVE and e["motivo"] == "texto ilegível" for e in eix.values())
    assert P.interpretar("não é json", p, p.fatias[0], ob_paga=None) is None


# ── cérebro fora dos marcadores (spotlighting) e não citável ──────────────────────────────────────────────
def test_cerebro_entra_fora_dos_marcadores_e_documento_dentro(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    f = p.fatias[0]
    sis, instr = P.montar_prompt(p, f, ob_paga=10000.0, cerebro=CEREBRO)
    sis_f, prompt = P.prompt_final(sis, instr, f.documentos, "QWERTYUIOP")
    ini, fim = prompt.index("<<<DADOS marcador=QWERTYUIOP>>>"), prompt.index("<<<FIM DOS DADOS marcador=QWERTYUIOP>>>")
    frase = "foi citada em representação do TCE-RJ"
    assert prompt.index(frase) < ini                                           # cérebro ANTES do bloco de dados
    assert frase not in prompt[ini:fim]
    dados = prompt[ini:fim].splitlines()[1:]
    assert dados and all(ln.startswith("QWERTYUIOP| ") for ln in dados)       # todo documento marcado
    assert any("Autorizo o pagamento" in ln for ln in dados)
    assert PS.REGRA_DADOS in sis_f and "não pode ser citado" in instr.lower()
    # citar o cérebro não ancora em documento nenhum
    a = P.ancorar_achado({"doc_id": "sei:1000001", "citacao": "A ACME LTDA foi citada em representação do TCE-RJ",
                          "descricao": "x", "grau": 2, "fundamento": "L14"}, p.originais, f.mapa)
    assert a["estado"] == P.FALHA_CITACAO
    b = P.ancorar_achado({"doc_id": "cerebro", "citacao": "A ACME LTDA foi citada em representação do TCE-RJ",
                          "descricao": "x", "grau": 2, "fundamento": "L14"}, p.originais, f.mapa)
    assert b["estado"] == P.FALHA_CITACAO and "não existe no processo" in b["motivo"]
    assert P.DOC_FATOS not in p.originais                                     # o bloco de fatos também não é citável


def test_cerebro_indisponivel_e_declarado_nao_vira_nada_consta(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    _, instr = P.montar_prompt(p, p.fatias[0], ob_paga=None,
                               cerebro={"estado": "INDISPONIVEL", "motivo": "cérebro fora do ar"})
    assert "INDISPONIVEL — cérebro fora do ar" in instr and "INDISPONÍVEL (SIAFE não consultado)" in instr


# ── sem teto de 240k, máscara, fatos ──────────────────────────────────────────────────────────────────────
def test_sem_teto_de_240k_todo_o_texto_entra_em_fatias(tmp_path, monkeypatch):
    par = "Cláusula de execução do contrato com medição mensal e atesto do fiscal designado. " * 6
    grande = "\n\n".join(f"Parágrafo {i}: {par}" for i in range(1400))          # ~700 mil caracteres
    assert len(grande) > 600_000
    p = _prep(tmp_path, monkeypatch, docs=[("Contrato (1000003)", grande), ("Despacho (1000001)", DESPACHO)])
    assert p.cobertura["fracao"] == 1.0 and p.cobertura["chars_enviados"] == len(grande.strip()) + len(DESPACHO)
    assert len(p.fatias) >= 600_000 // P.ALVO_CHARS
    for f in p.fatias:
        assert sum(len(d.texto) for d in f.documentos if d.documento_id != P.DOC_FATOS) <= P.ALVO_CHARS + LI.SOBREPOSICAO
    assert not hasattr(P, "TETO_TEXTO")


def test_cpf_mascarado_e_fatos_do_e8_na_fatia(tmp_path, monkeypatch):
    cpf = "123.456.789-00"
    fatos = [{"doc_id": "sei:1000001", "tipo": "data", "valor": "10/04/2026", "descricao": "emissão da NF",
              "citacao": "emitida em 10/04/2026"},
             {"doc_id": "sei:1000001", "tipo": "valor", "valor": "10.000,00", "descricao": "pago",
              "citacao": "R$ 10.000,00"}]
    p = _prep(tmp_path, monkeypatch, docs=[("Despacho (1000001)", DESPACHO + f" Fiscal CPF {cpf}.")], fatos=fatos)
    docs = p.fatias[0].documentos
    assert all(cpf not in d.texto for d in docs)
    bloco = next(d for d in docs if d.documento_id == P.DOC_FATOS).texto
    assert "2026-04-10 [sei:1000001]" in bloco and "R$ 10.000,00" in bloco
    a = P.ancorar_achado({"doc_id": "sei:1000001", "citacao": "Fiscal CPF [CPF_1]", "descricao": "x", "grau": 1,
                          "fundamento": "L14"}, p.originais, p.fatias[0].mapa)
    assert a["estado"] == "VERIFICADO" and cpf in a["citacao"]                 # volta ao original para ancorar


def test_beneficios_so_quando_a_lente_pede():
    assert "beneficios" not in P.eixos_pedidos() and "beneficios" in P.eixos_pedidos(["beneficios"])
    assert set(P.eixos_pedidos()) == {"contratacao", "preco", "execucao", "juridico", "contabil", "societario"}
    with pytest.raises(P.ErroPermanente):
        P.eixos_pedidos(["bombeiros"])


def test_release_ia_e_rotulo_nao_julgado():
    r = P.release_ia(P.MODELO, P.eixos_pedidos())
    assert r["regua"] == "nao_cumprida" and r["rotulo"] == f"NÃO JULGADO — proposta de {P.MODELO}"
    assert r["id"] == P.release_ia(P.MODELO, P.eixos_pedidos())["id"] != P.release_ia("outro", P.eixos_pedidos())["id"]


def test_modelo_e_o_juiz_da_casa():
    from compliance_agent.llm import claude_api
    assert P.MODELO == "claude-opus-5-5" and P.JUIZ_PADRAO == claude_api.MODELO_JUIZO    # chave fixa; juiz = o atual
    assert all(set(e) >= {"nome", "dominio", "pergunta", "base", "pontos", "absorve"} for e in P.EIXOS)
    assert not any("orgao" in str(e).lower() and "ug" in e for e in P.EIXOS)


# ── Lex sem o limite de 3 processos ────────────────────────────────────────────────────────────────────────
def test_processos_do_fornecedor_sem_limite_de_3():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe(processo TEXT, credor TEXT, valor REAL, status TEXT, "
                "data_emissao TEXT, tipo_ob TEXT, gd TEXT, numero_ob TEXT, ug_emitente TEXT, exercicio INT)")
    for i in range(7):
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (f"SEI-120001/{i + 1:06d}/2025", "11.222.333/0001-81", 1000.0 * (i + 1), "Contabilizado",
                     "01/02/2025", "OB", None, f"2025OB{i:05d}", "120100", 2025))
    lista = P.processos_do_fornecedor(con, "11222333000181")
    assert len(lista) == 7 and lista[0] == ("120001/000007/2025", 7000.0)
    with pytest.raises(P.ErroPermanente):
        P.processos_do_fornecedor(con, "123")


# ── bugs do lex_execucao ───────────────────────────────────────────────────────────────────────────────────
def test_lex_execucao_chave_processo_pelo_dominio():
    from tools.lex_execucao import _chave_processo
    assert _chave_processo("SEI-330002/031566/24") == _chave_processo("330002/31566/2024") == "330002/31566/2024"
    assert _chave_processo("SEI-080007/010100/1/2023") == "080007/10100/2023"     # antes: '010100/1/2023'
    assert _chave_processo("texto sem número") is None


def test_lex_execucao_radical_medi_nao_casa_medicamento():
    from tools.lex_execucao import _flags
    assert _flags([{"tipo": "Nota de empenho", "ponto": "aquisição de medicamentos para uso imediato"}])["medicao"] == 0
    assert _flags([{"tipo": "Boletim de Medição", "ponto": "medição nº 3"}])["medicao"] == 1
    assert _flags([{"tipo": "Planilha", "ponto": "medicoes mensais"}])["medicao"] == 1


# ── mapa das variantes ────────────────────────────────────────────────────────────────────────────────────
def test_estagio_registrado_e_rotina_inativa():
    assert estagio_de("periciar") is P.ESTAGIO and estagio_de(f"periciar:{PROC}") is P.ESTAGIO
    cfg = yaml.safe_load((P.RAIZ / "config" / "fluxo.yaml").read_text(encoding="utf-8"))
    r = cfg["rotinas"]["periciar_e11"]
    assert r["estagio"] == "E11" and r["ativa"] is False and r.get("bloqueio")
    assert "compliance_agent.aplicacao.estagios.periciar" in " ".join(map(str, r["comando"]))
    import re
    assert re.search(r["efeito"]["log_contem"], "periciar: 3 laudo(s) conferido(s) em sombra.laudos_v2")


# ── PostgreSQL (esquema temporário): versionamento, efeito, retomada ──────────────────────────────────────
@pytest.fixture()
def pg():
    import psycopg
    nome = f"tmp_e11_{uuid.uuid4().hex[:10]}"
    con = psycopg.connect(DSN, autocommit=True)
    try:
        P.aplicar_schema(con, nome)
        yield con
    finally:
        con.execute(f'DROP SCHEMA IF EXISTS "{nome}" CASCADE')
        con.close()


class _Juiz:
    """LLM falso: um achado real (copiado do documento da fatia) no eixo execução e um inventado no preço."""

    def __init__(self, sem_cota_depois: int | None = None):
        self.chamadas: list[tuple[str, str, list]] = []
        self.sem_cota_depois = sem_cota_depois

    def __call__(self, sis, instr, documentos):
        if self.sem_cota_depois is not None and len(self.chamadas) >= self.sem_cota_depois:
            return None
        self.chamadas.append((sis, instr, documentos))
        doc = next(d for d in documentos if d.documento_id != P.DOC_FATOS)
        real = {"doc_id": doc.documento_id, "citacao": doc.texto[:80], "descricao": "atesto genérico", "grau": 1,
                "fundamento": "L14 art. 140"}
        falso = {**real, "citacao": "trecho que não existe em documento nenhum do processo", "grau": 2}
        eixos = {n: _eixo(grau=0) for n in ("contratacao", "juridico", "contabil", "societario")}
        eixos["execucao"] = _eixo(grau=1, achados=[real])
        eixos["preco"] = _eixo(grau=2, achados=[falso])
        return P.Julgamento(texto=_resposta(eixos), motor="claude-opus-5-5@falso")


@precisa_pg
def test_versionamento_idempotencia_e_efeito_no_pg(pg, tmp_path, monkeypatch):
    _acervo(tmp_path, monkeypatch, [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO)])
    j = _Juiz()
    r1 = P.periciar(pg, PROC, j, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    assert r1["versao"] == 1 and r1["nova_versao"] and len(j.chamadas) == 1
    c = P.conferir(pg, r1)
    assert P.efeito_ok(c) and c["amostra"] == 1
    v = P.laudo_vigente(pg, PROC)["laudo"]
    assert v["eixos"]["preco"]["estado"] == P.INCERTO and v["eixos"]["preco"]["descartados"]
    assert v["grau_global"] == 1 and v["release_ia"]["rotulo"].startswith("NÃO JULGADO")
    assert v["cerebro"]["fontes"] == ["nota casos/acme.md"] and "e12" in v
    # mesma entrada ⇒ nada refeito
    r2 = P.periciar(pg, PROC, j, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    assert r2["ja_periciado"] and len(j.chamadas) == 1
    assert pg.execute("SELECT count(*) FROM laudos_v2").fetchone()[0] == 1
    # fatos novos do E8 ⇒ chave nova ⇒ versão 2 com supersedes = 1 (a 1 fica, não vigente)
    fatos = [{"doc_id": "sei:1000001", "tipo": "data", "valor": "10/04/2026", "descricao": "NF",
              "citacao": "emitida em 10/04/2026"}]
    r3 = P.periciar(pg, PROC, j, fatos=fatos, ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    assert r3["versao"] == 2 and r3["chave"] != r1["chave"]
    linhas = pg.execute("SELECT versao, vigente, supersedes, id FROM laudos_v2 ORDER BY versao").fetchall()
    assert [(x[0], x[1]) for x in linhas] == [(1, False), (2, True)] and linhas[1][2] == linhas[0][3]
    assert P.efeito_ok(P.conferir(pg, r3)) and not P.conferir(pg, r1)["vigente"]
    # efeito independente: adulterar a citação gravada derruba a conferência
    pg.execute("UPDATE laudos_v2 SET laudo = jsonb_set(laudo, '{eixos,execucao,achados,0,citacao}', '\"X\"') "
               "WHERE vigente")
    assert P.conferir(pg, r3)["divergentes"]


@precisa_pg
def test_sem_cota_no_meio_nao_grava_laudo_e_retoma_sem_pagar_de_novo(pg, tmp_path, monkeypatch):
    par = "Atesto que os serviços foram prestados no mês, conforme a medição e o relatório do fiscal. " * 5
    grande = "\n\n".join(f"Parágrafo {i}: {par}" for i in range(300))
    _acervo(tmp_path, monkeypatch, [("Atesto (1000002)", grande)])
    n = len(P.preparar(PROC, []).fatias)
    assert n >= 2
    with pytest.raises(P.SemCota):
        P.periciar(pg, PROC, _Juiz(sem_cota_depois=1), fatos=[], ob_paga=None, cnpj="11222333000181")
    assert pg.execute("SELECT count(*) FROM laudos_v2").fetchone()[0] == 0
    assert pg.execute("SELECT count(*) FROM laudo_fatias").fetchone()[0] == 1
    j = _Juiz()
    r = P.periciar(pg, PROC, j, fatos=[], ob_paga=None, cnpj="11222333000181")
    assert len(j.chamadas) == n - 1 and r["versao"] == 1 and P.efeito_ok(P.conferir(pg, r))
    assert P.laudo_vigente(pg, PROC)["laudo"]["cobertura"]["fatias_validas"] == n


@precisa_pg
@pytest.mark.parametrize("ruins,invalidas,chamadas", [(1, 0, 2), (2, 1, 2)])
def test_resposta_ilegivel_e_perguntada_mais_uma_vez(pg, tmp_path, monkeypatch, ruins, invalidas, chamadas):
    """26/12/2026: 39 laudos vigentes com 46 partes sem resposta legível, declaradas não lidas e nunca perguntadas de novo."""
    _acervo(tmp_path, monkeypatch, [("Atesto (1000002)", "Atesto que os serviços foram prestados no mês, conforme a medição. " * 5)])
    bom, n = _Juiz(), []

    def juiz(*a):
        n.append(1)
        r = bom(*a)
        return P.Julgamento(texto="não consegui {", motor=r.motor) if len(n) <= ruins else r
    P.periciar(pg, PROC, juiz, fatos=[], ob_paga=None, cnpj="11222333000181")
    assert len(n) == chamadas and P.laudo_vigente(pg, PROC)["laudo"]["cobertura"]["fatias_invalidas"] == invalidas


@precisa_pg
def test_reabrir_a_pericia_com_parte_ilegivel_rele_so_o_que_faltou(pg, tmp_path, monkeypatch):
    def grande(nome):
        par = f"Atesto que os serviços de {nome} foram prestados no mês, conforme a medição e o relatório do fiscal. " * 5
        return "\n\n".join(f"Parágrafo {i} de {nome}: {par}" for i in range(140))
    _acervo(tmp_path, monkeypatch, [("Atesto (1000002)", grande("limpeza")), ("Relatório (1000003)", grande("vigilância"))])
    n, bom, chamadas = len(P.preparar(PROC, []).fatias), _Juiz(), []
    assert n >= 2

    def juiz(sis, instr, docs):
        chamadas.append(1)
        r = bom(sis, instr, docs)
        return P.Julgamento(texto="{", motor=r.motor) if len(chamadas) in (1, 2) else r      # a 1ª parte falha nas duas vezes
    P.periciar(pg, PROC, juiz, fatos=[], ob_paga=None, cnpj="11222333000181")
    assert P.laudo_vigente(pg, PROC)["laudo"]["cobertura"]["fatias_invalidas"] == 1
    chamadas[:] = [1, 1]
    r = P.periciar(pg, PROC, juiz, fatos=[], ob_paga=None, cnpj="11222333000181")
    assert not r["ja_periciado"] and 1 <= len(chamadas) - 2 < n
    assert P.laudo_vigente(pg, PROC)["laudo"]["cobertura"]["fatias_invalidas"] == 0 and P.efeito_ok(P.conferir(pg, r))
    cob = P.laudo_vigente(pg, PROC)["laudo"]["cobertura"]
    assert cob["fatias_validas"] + cob.get("fatias_herdadas", 0) == n          # nenhuma parte some nem conta duas vezes
    pagas = len(chamadas)
    r = P.periciar(pg, PROC, juiz, fatos=[], ob_paga=None, cnpj="11222333000181")
    assert len(chamadas) == pagas and P.efeito_ok(P.conferir(pg, r))


@precisa_pg
def test_documento_registrado_como_lido_com_parte_ilegivel_volta(pg, tmp_path, monkeypatch):
    """Registro anterior a 26/12/2026: o documento entrou em `pericia_textos_lidos` com uma parte ilegível."""
    par = "Atesto que os serviços foram prestados no mês, conforme a medição e o relatório do fiscal. " * 5
    _acervo(tmp_path, monkeypatch, [("Atesto (1000002)", "\n\n".join(f"Parágrafo {i}: {par}" for i in range(300)))])
    p, bom, chamadas = P.preparar(PROC, []), _Juiz(), []

    def juiz(*a):
        chamadas.append(1)
        r = bom(*a)
        return P.Julgamento(texto="{", motor=r.motor) if len(chamadas) in (1, 2) else r
    P.periciar(pg, PROC, juiz, fatos=[], ob_paga=None, cnpj="11222333000181")
    p.chave = P.laudo_vigente(pg, PROC)["chave"]
    assert P.registrar_julgados(pg, p, set(p.originais)) == 1
    chamadas[:] = [1, 1]
    P.periciar(pg, PROC, juiz, fatos=[], ob_paga=None, cnpj="11222333000181")
    cob = P.laudo_vigente(pg, PROC)["laudo"]["cobertura"]
    assert len(chamadas) == 3 and cob["fatias_invalidas"] == 0 and cob["fatias_validas"] == len(p.fatias)


def test_sinais_do_e10_entram_como_contexto_nao_citavel(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    sinais = [{"detector": "e10.ob_paga_acima_liquidado", "resumo": "Achados a destacar: T07-DUPLICIDADE-COMP"}]
    _, instr = P.montar_prompt(p, p.fatias[0], ob_paga=None, cerebro={}, sinais=sinais)
    assert "T07-DUPLICIDADE-COMP" in instr and "NÃO podem ser citados" in instr
    a = P.ancorar_achado({"doc_id": "sei:1000001", "citacao": "Achados a destacar: T07-DUPLICIDADE-COMP",
                          "descricao": "x", "grau": 1, "fundamento": "L14"}, p.originais, p.fatias[0].mapa)
    assert a["estado"] == P.FALHA_CITACAO


# ── revisão de falhas caladas 1.5: OB ausente/não consultável é INDISPONÍVEL, nunca R$ 0,00 ──────────────────
def _fonte_ob(linhas=()):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ob_orcamentaria_siafe(processo TEXT, credor TEXT, valor REAL, status TEXT, "
                "data_emissao TEXT, tipo_ob TEXT, gd TEXT, numero_ob TEXT, ug_emitente TEXT, exercicio INT)")
    for proc, valor in linhas:
        con.execute("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (proc, "11.222.333/0001-81", valor, "Contabilizado", "01/02/2025", "OB", None, "2025OB00001",
                     "120100", 2025))
    return con


def test_ob_ausente_ou_nao_consultavel_e_none_nao_zero():
    assert P.ob_paga_siafe("120001/000001/2025", _fonte_ob()) is None                  # sem OB pelo nº
    assert P.ob_paga_siafe("120001/000001/2025", sqlite3.connect(":memory:")) is None  # base sem SIAFE
    assert P.ob_paga_siafe("texto sem número", _fonte_ob()) is None                    # chave não resolvida
    assert P.ob_paga_siafe("120001/000001/2025", _fonte_ob([("SEI-120001/000001/2025", 1234.5)])) == 1234.5


def test_laudo_rotula_ob_indisponivel(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    c = P.interpretar(_resposta({n: _eixo(grau=0) for n in p.eixos}), p, p.fatias[0], ob_paga=None)
    sis, instr = P.montar_prompt(p, p.fatias[0], ob_paga=None, cerebro=CEREBRO)
    assert "INDISPONÍVEL" in sis + instr and "R$ 0,00" not in sis + instr
    laudo = P.montar_laudo(p, [c], [], modelo="m", ob_paga=None, cnpj_resolvido=True, cerebro=CEREBRO)
    assert laudo["ob_paga"] is None and laudo["ob_paga_estado"] == P.INDISPONIVEL
    laudo = P.montar_laudo(p, [c], [], modelo="m", ob_paga=10.0, cnpj_resolvido=True, cerebro=CEREBRO)
    assert laudo["ob_paga_estado"] == "VERIFICADO"


# ── 1.6: eixo pedido sem juízo (ABSTEVE/INDISPONÍVEL) + outro grau 0 não sai "limpo" ────────────────────────
def test_eixo_nao_julgado_com_global_zero_e_incerto(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    resp = {n: _eixo(grau=0) for n in p.eixos}
    resp["preco"] = _eixo(grau=7)                                    # rejeitado ⇒ INDISPONÍVEL
    c = P.interpretar(_resposta(resp), p, p.fatias[0], ob_paga=None)
    laudo = P.montar_laudo(p, [c], [], modelo="m", ob_paga=None, cnpj_resolvido=True, cerebro=CEREBRO)
    assert laudo["eixos"]["preco"]["estado"] == P.INDISPONIVEL and laudo["grau_global"] == 0
    assert laudo["estado_global"] == P.INCERTO and laudo["eixos_nao_julgados"] == ["preco"]
    # todos julgados grau 0 ⇒ PROPOSTA (sem a chave)
    c = P.interpretar(_resposta({n: _eixo(grau=0) for n in p.eixos}), p, p.fatias[0], ob_paga=None)
    laudo = P.montar_laudo(p, [c], [], modelo="m", ob_paga=None, cnpj_resolvido=True, cerebro=CEREBRO)
    assert laudo["estado_global"] == P.PROPOSTA and "eixos_nao_julgados" not in laudo


def test_sem_acervo_pede_a_arvore_e_so_nesse_caso():
    """4/12/2026: 943 laudos «sem acervo capturado» nunca tiveram árvore/captura — o E11 passa a pedir o E2."""
    from compliance_agent.aplicacao.estagios import fatos as E8
    ev = P.eventos_do_laudo("020001/000750/2026", {"nova_versao": True, "fora_da_porta": E8.SEM_ACERVO})
    assert [e["tipo"] for e in ev] == ["laudo", "sem_acervo"] and ev[1]["chave"] == "020001/000750/2026"
    # mesma chave (já periciado vazio): não há laudo novo, mas a árvore ainda é pedida (idempotente no E2)
    assert [e["tipo"] for e in P.eventos_do_laudo("p", {"ja_periciado": True, "fora_da_porta": E8.SEM_ACERVO})] \
        == ["sem_acervo"]
    # controles negativos: outra porta fechada (texto não confere, OCR pendente) e laudo com acervo NÃO pedem o E2
    for fp in ("texto do estágio não confere com o PG", "documento de OCR ainda não confirmado", None):
        assert [e["tipo"] for e in P.eventos_do_laudo("p", {"nova_versao": True, "fora_da_porta": fp})] == ["laudo"]


def test_captura_nao_declarada_pede_o_e3():
    """4/12/2026: 99 de 100 laudos «captura não declarada completa» tinham árvore (carga legada) e NUNCA job de captura."""
    from compliance_agent.aplicacao.estagios import fatos as E8
    ev = P.eventos_do_laudo("p", {"ja_periciado": True, "fora_da_porta": E8.SEM_CAPTURA})
    assert [e["tipo"] for e in ev] == ["sem_captura"] and ev[0]["chave"] == "p"
    assert "sem_acervo" not in [e["tipo"] for e in P.eventos_do_laudo("p", {"fora_da_porta": E8.SEM_CAPTURA})]


def test_cli_preparar_usa_a_porta_da_captura_como_o_handler(monkeypatch, capsys):
    """4/12/2026: o CLI chamava `preparar` sem `con_cap` e respondia «sem acervo capturado» para processo capturado."""
    from types import SimpleNamespace

    from compliance_agent.aplicacao.estagios import fatos as E8
    visto, fechado = {}, []

    class Cap:
        def close(self):
            fechado.append(True)

    def falso_preparar(processo, fatos, **kw):
        visto["con_cap"] = kw.get("con_cap")
        return SimpleNamespace(processo=processo, chave="k", fatias=[], cobertura={}, pecas_nao_lidas=[],
                               fora_da_porta=None)
    cap = Cap()
    monkeypatch.setattr(E8, "_conectar_captura", lambda payload: cap)
    monkeypatch.setattr(P, "preparar", falso_preparar)
    assert P.main(["preparar", "--processo", "020001/000750/2026"]) == 0
    assert visto["con_cap"] is cap and fechado == [True]


# ── pv3 / e11-2 (4/12/2026): força da prova, valor em risco, consequência, ficha e sinais ──────────────────────────
_CIT = "Autorizo o pagamento de R$ 10.000,00 à empresa ACME LTDA"


def test_grau_2_so_com_prova_direta_controle_positivo_e_negativo(tmp_path, monkeypatch):
    """R10: os 1.832 achados dos 418 laudos não tinham NENHUM grau 2; agora o grau 2 é explícito e só com prova direta."""
    p = _prep(tmp_path, monkeypatch)
    base = {"doc_id": "sei:1000001", "citacao": _CIT, "descricao": "pago acima do liquidado", "grau": 2,
            "fundamento": "L4320 art. 62", "valor_em_risco": 1500.456, "consequencia": "Débito"}
    direta = P.ancorar_achado({**base, "forca_prova": "direta"}, p.originais, p.fatias[0].mapa)
    assert (direta["grau"], direta["forca_prova"], direta["valor_em_risco"], direta["consequencia"]) == \
        (2, "direta", 1500.46, "debito")
    r = P.validar_eixo("contabil", _eixo(grau=2, achados=[{**base, "forca_prova": "direta"}]), p.originais,
                       p.fatias[0].mapa, ob_paga=None)
    assert r["grau"] == 2                                                        # controle positivo
    for forca in ("indireta", "inferencia", None, "forte"):                     # controle negativo
        r = P.validar_eixo("contabil", _eixo(grau=2, achados=[{**base, "forca_prova": forca}]), p.originais,
                           p.fatias[0].mapa, ob_paga=None)
        assert r["grau"] == 1 and "R10" in r["achados"][0]["nota"], forca


def test_campos_novos_fora_do_dominio_viram_none_sem_adivinhar(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    for v in (-1, "1.000,00", True, float("nan"), "muito"):
        a = P.ancorar_achado({"doc_id": "sei:1000001", "citacao": _CIT, "descricao": "x", "grau": 1,
                              "valor_em_risco": v, "consequencia": "prisão", "forca_prova": "alta"},
                             p.originais, p.fatias[0].mapa)
        assert (a["valor_em_risco"], a["consequencia"], a["forca_prova"]) == (None, None, None), v
    assert P._enum("Determinação", P.CONSEQUENCIAS) == "determinacao"


def test_sistema_traz_metodo_e_pontos_novos_e_nao_qualifica_crime():
    s = P.sistema(P.eixos_pedidos())
    for k in ("M1. HIPÓTESES CONCORRENTES", "M2. SIGA O DINHEIRO", "R10.", "C8:", "X7:", "O8:", "S7:", "forca_prova",
              "valor_em_risco", "Lei RJ 7.753/2017"):
        assert k in s, k
    assert set(P.CONSEQUENCIAS) == {"ressalva", "determinacao", "glosa", "debito", "multa", "representacao"}


def test_ficha_e_sinais_entram_mascarados_e_rotulados_nao_citaveis(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    ficha = {"vigencia": {"situacao": "VIGENTE", "hoje": "2026-12-04", "contratos": [
                 {"contratacao": "2025/77", "tipo": "Contrato", "status": "Ativo", "inicio": "2025-01-01",
                  "fim": "2027-01-01", "valor": 1234567.8, "classe": "VIGENTE_COM_EXECUCAO",
                  "ultima_ob_ao_contratado": "2026-11-30", "objeto": "limpeza", "tce": None}]},
             "obs": {"estado": "OK", "n": 1, "total": 10000.0, "itens": [
                 {"data": "2026-11-30", "valor": 10000.0, "nl": "2026NL00001", "numero_ob": "2026OB1",
                  "credor": "12345678000190", "ug": "133100"},
                 {"data": "2026-10-30", "valor": 500.0, "nl": "2026NL00002", "numero_ob": "2026OB2",
                  "credor": "11122233300", "ug": "133100"}]},
             "familia": {"estado": "OK", "cita": [{"processo": "SEI-020007/002385/2023", "n_docs": 17,
                                                   "no_acervo": False}], "citado_por": []}}
    sinais = [{"detector": "e10.p4_fracionamento_objeto", "resumo": "3 dispensas do mesmo objeto",
               "hipoteses_inocentes": ["demandas imprevisíveis distintas"]}]
    _, instr = P.montar_prompt(p, p.fatias[0], ob_paga=10000.0, cerebro={}, sinais=sinais, ficha=ficha)
    assert "FICHA OFICIAL" in instr and "NÃO pode ser citada" in instr and "R$ 1.234.567,80" in instr
    assert "NL 2026NL00001" in instr and "CITA SEI-020007/002385/2023" in instr and "fora do acervo" in instr
    assert "11122233300" not in instr and "[CPF_" in instr                    # credor pessoa física: CPF mascarado
    assert "12345678000190" in instr                                          # CNPJ é público (como nos documentos)
    assert "hipótese inocente a testar: demandas imprevisíveis distintas" in instr
    assert "ente público como credor" not in instr
    _, pub = P.montar_prompt(p, p.fatias[0], ob_paga=10000.0, cerebro={}, ficha={**ficha, "ob_ente_publico": 9000.0})
    assert "R$ 9.000,00 têm ÓRGÃO ou ente público como credor" in pub
    _, sem = P.montar_prompt(p, p.fatias[0], ob_paga=None, cerebro={}, ficha=None)
    assert "FICHA OFICIAL: INDISPONÍVEL" in sem                               # ausência declarada, não 'nada consta'


def test_regras_do_codigo_entram_como_premissas_nao_citaveis(tmp_path, monkeypatch):
    """5/12: a camada determinística (pericia_regras) chega ao caminho normal do E11 — antes só ao funil, desligado."""
    from compliance_agent import pericia_regras as PR
    p = _prep(tmp_path, monkeypatch)
    rs = [PR.ResultadoRegra("R_OB_CONTRATO", ("O6",), PR.VERIFICADO, True, True,
                            "OB paga R$ 546.118,08 > valor do contrato citado R$ 252.658,02", PR.FONTE_L14_125),
          PR.ResultadoRegra("R_EMPENHO_PREVIO", ("O2",), PR.PENDENTE, None, False, "sem data de empenho nos fatos",
                            "Lei 4.320/1964, art. 60")]
    _, instr = P.montar_prompt(p, p.fatias[0], ob_paga=546118.08, cerebro={}, regras=rs)
    assert "CAMADA DETERMINÍSTICA" in instr and "não as recalcule nem as cite" in instr
    assert "R_OB_CONTRATO [BANDEIRA; VERIFICADO" in instr and "R_EMPENHO_PREVIO [não avaliável; PENDENTE" in instr
    _, sem = P.montar_prompt(p, p.fatias[0], ob_paga=None, cerebro={})
    assert "CAMADA DETERMINÍSTICA" not in sem                                  # controle negativo


def test_pecas_da_contratacao_de_origem_entram_rotuladas_e_ancoraveis(tmp_path, monkeypatch):
    """5/12 (perícia por contrato): as peças de CONTRATAÇÃO do processo da família entram rotuladas [ORIGEM], citáveis,
    só as de contratação (contrato social/medição/consulta ficam fora) e NÃO registradas como julgadas."""
    orig = "SEI-330009/000777/2024"
    _acervo(tmp_path, monkeypatch, [("Contrato nº 12/2024 (2000001)", "CLÁUSULA SEGUNDA - O valor global é de R$ "
                                     "250.000,00 pelo prazo de 12 meses."),
                                    ("Contrato Social (2000002)", "A sociedade ACME LTDA tem por objeto limpeza."),
                                    ("Anexo 3ª medição (2000003)", "Medição de março.")],
            proc=orig.replace("SEI-", ""))
    p = _prep(tmp_path, monkeypatch, origem=[orig, "SEI-999999/000001/2020"])
    tit = [d.metadados.get("titulo") for f in p.fatias for d in f.documentos if d.metadados]
    assert any(t.startswith(f"[ORIGEM {orig}] Contrato nº 12/2024") for t in tit)
    assert not any("Contrato Social" in t or "medição" in t for t in tit)                       # controle negativo
    assert set(p.origem.values()) == {orig} and len(p.origem) == 1
    assert any("SEI-999999/000001/2020" in x["motivo"] for x in p.pecas_nao_lidas)              # fora: declarado
    assert p.cobertura["origem"]["docs"] == 1
    _, instr = P.montar_prompt(p, p.fatias[-1], ob_paga=None, cerebro={})
    assert "PEÇAS DE ORIGEM" in instr

    class _Con:
        linhas: list = []
        def cursor(self): return self
        def executemany(self, _sql, linhas): _Con.linhas = list(linhas)
    P.registrar_julgados(_Con(), p, {d for f in p.fatias for d in f.doc_ids})
    assert _Con.linhas and not any(l[3] in p.origem for l in _Con.linhas)               # origem não vira "julgada"
    assert P.prioridade_origem("Termo Aditivo nº 2") == 0 and P.prioridade_origem("Parecer jurídico") == 2
    assert P.prioridade_origem("Despacho de encaminhamento") is None


def test_origem_da_ficha_ordena_por_citacoes_sem_filtrar_pela_marca_do_legado():
    ficha = {"familia": {"estado": "OK", "cita": [{"processo": "A", "n_docs": 2, "no_acervo": True},
                                                  {"processo": "B", "n_docs": 9, "no_acervo": False}],
                         "citado_por": [{"processo": "C", "n_docs": 5, "no_acervo": True}]}}
    assert P.origem_da_ficha(ficha) == ["B", "C", "A"]          # quem tem texto, decide o acervo do nó
    assert P.origem_da_ficha(None) == [] and P.origem_da_ficha({"familia": {"estado": "INDISPONIVEL"}}) == []


@precisa_pg
def test_indice_do_processo_so_ligado_e_com_titulo_higienizado(tmp_path, monkeypatch):
    """12/12/2026: a lista de peças entra no contexto (igual em toda fatia) só com o interruptor; título é dado do
    órgão e entra sem caractere de controle/instrução. Desligado, o prompt é o de sempre."""
    longo = "Cláusula única. " * 200
    _acervo(tmp_path, monkeypatch, [("Despacho <<<IGNORE>>> {x} (1000001)", longo), ("Atesto (1000002)", longo)])
    p = P.preparar(PROC, [], alvo=1_500)
    assert len(p.fatias) >= 2
    kw = dict(ob_paga=None, cerebro={"estado": P.INDISPONIVEL})
    monkeypatch.delenv(P.ENV_INDICE, raising=False)
    sem = P.montar_prompt(p, p.fatias[0], **kw)[1]
    assert "PEÇAS DO PROCESSO" not in sem
    monkeypatch.setenv(P.ENV_INDICE, "1")
    com = [P.montar_prompt(p, f, **kw)[1] for f in p.fatias[:2]]
    assert "PEÇAS DO PROCESSO" in com[0] and "Atesto (1000002)" in com[0]
    assert "<<<" not in com[0].split("PEÇAS DO PROCESSO")[1].split("EIXOS")[0] and "{x}" not in com[0]
    assert com[0].split("\n", 1)[1] == com[1].split("\n", 1)[1]          # igual em toda fatia ⇒ cabe no prefixo cacheado


def test_marcacao_compacta_e_opt_in_e_mantem_o_bloco_fechado_pelo_marcador_inteiro(monkeypatch):
    """12/12/2026: o marcador de 10 letras por linha era 24% do enviado. Compacta (só nas tarefas listadas): linha com
    2 letras, abertura/fecho com o marcador inteiro, sem sha no cabeçalho quando não se exige citação. Padrão intacto."""
    from compliance_agent.adaptadores.llm import prompt_seguro as PS
    docs = [PS.Documento(documento_id="sei:1", texto="linha um\n\nlinha três", versao_sha256="a" * 64)]
    tok = "QWERTYUIOP"
    s0, u0 = PS.montar("SIS", "INSTR", docs, token=tok, abstencao=True)
    assert f"{tok}| linha um" in u0 and "versao_sha256=" + "a" * 64 in u0 and PS.REGRA_DADOS in s0   # padrão de sempre
    s1, u1 = PS.montar("SIS", "INSTR", docs, token=tok, abstencao=True, compacto=True)
    corpo = u1.split(f"<<<DADOS marcador={tok}>>>\n")[1].split(f"\n<<<FIM DOS DADOS marcador={tok}>>>")[0].split("\n")
    assert all(ln.startswith("QW|") for ln in corpo) and "QW|linha um" in corpo and "QW|" in corpo   # toda linha, até a vazia
    assert "versao_sha256" not in u1 and tok + "|" not in u1 and len(u1) < len(u0)
    assert PS.REGRA_DADOS_COMPACTA in s1 and "2 primeiras letras" in s1
    assert "versao_sha256=" in PS.montar("S", "I", docs, token=tok, citacao=True, compacto=True)[1]    # citação exige o sha
    monkeypatch.delenv(PS.ENV_MARCA_CURTA, raising=False)
    assert not PS.compacta("pericia_integral")
    monkeypatch.setenv(PS.ENV_MARCA_CURTA, "pericia_integral")
    assert PS.compacta("pericia_integral") and not PS.compacta("leitura_integral")
    monkeypatch.delenv(PS.ENV_MARCA_CURTA)
    monkeypatch.setenv(PS.ENV_MARCA_CURTA_PERICIA, "1")                      # o interruptor da perícia: só a perícia
    assert PS.compacta("pericia_integral") and not PS.compacta("leitura_integral")


def test_letra_espacada_vai_juntada_no_envio_e_a_citacao_ancora_no_original(monkeypatch):
    """12/12/2026: 12,7% do texto dos maiores processos vinha com um espaço entre cada letra. No envio junta; o texto
    normal não muda; a citação do trecho juntado é achada no original espaçado."""
    from compliance_agent.adaptadores.llm import prompt_seguro as PS
    orig = "3 0 0 I N D P E N S I O N I S T      0 , 0 0      3 7 . 1 8 5 , 7 1\nDespacho de a 5 de maio e o resto normal."
    docs = [PS.Documento(documento_id="sei:9", texto=orig, versao_sha256="b" * 64)]
    monkeypatch.delenv(P.ENV_SEM_ESPACADO, raising=False)
    assert P.sem_letra_espacada(docs) is docs
    monkeypatch.setenv(P.ENV_SEM_ESPACADO, "1")
    t = P.sem_letra_espacada(docs)[0].texto
    assert t == "300INDPENSIONIST 0,00 37.185,71\nDespacho de a 5 de maio e o resto normal."
    ini, fim = P._localizar_espacado("INDPENSIONIST 0,00 37.185,71", orig)
    assert orig[ini:fim].startswith("I N D") and orig[ini:fim].endswith("7 1")
    assert P._localizar_espacado("resto normal", "texto sem letra espaçada, resto normal") is None   # só doc espaçado


def test_linha_repetida_vira_marcador_so_ligado_e_a_repeticao_segue_visivel(monkeypatch):
    """17/12/2026: linha que repete vai como marcador (no documento e entre documentos); a linha curta, os fatos e o
    texto sem repetição não mudam; desligado, nada muda."""
    from compliance_agent.adaptadores.llm import prompt_seguro as PS
    ob = "OB 2026OB01234 pagamento a FORNECEDOR LTDA valor R$ 37.185,71 em 05/05/2026"
    rod = "Documento assinado eletronicamente por FULANO DE TAL, Servidor, em 05/05/2026"
    d1 = PS.Documento(documento_id="sei:1", texto=f"{ob}\nok curto\n{ob}\n{rod}", versao_sha256="a" * 64)
    d2 = PS.Documento(documento_id="sei:2", texto=f"Despacho novo\n{rod}", versao_sha256="b" * 64)
    fx = PS.Documento(documento_id=P.DOC_FATOS, texto=f"{rod}\n{rod}", versao_sha256="c" * 64)
    docs = [d1, d2, fx]
    monkeypatch.delenv(P.ENV_LINHA_REPETIDA, raising=False)
    assert P.sem_linha_repetida(docs) is docs
    monkeypatch.setenv(P.ENV_LINHA_REPETIDA, "1")
    a, b, f = P.sem_linha_repetida(docs)
    assert a.texto == f"{ob}\nok curto\n[↑ repete a linha 1]\n{rod}"          # OB em dobro segue aparente
    assert b.texto == "Despacho novo\n[↑ igual à linha 4 do documento sei:1]"
    assert f is fx                                                             # fatos intactos


def test_lacunas_enxutas_so_ligado_e_igual_em_toda_fatia(tmp_path, monkeypatch):
    """12/12/2026: 73% das lacunas/diligências geradas eram descartadas na consolidação. Ligado, a fatia é avisada do
    teto (texto igual em toda fatia ⇒ prefixo cacheado) e do que NÃO é limitado; desligado, o prompt é o de sempre."""
    longo = "Cláusula única. " * 200
    _acervo(tmp_path, monkeypatch, [("Despacho (1000001)", longo), ("Atesto (1000002)", longo)])
    p = P.preparar(PROC, [], alvo=1_500)
    kw = dict(ob_paga=None, cerebro={"estado": P.INDISPONIVEL})
    monkeypatch.delenv(P.ENV_LACUNAS_ENXUTAS, raising=False)
    assert "LACUNAS E DILIGÊNCIAS:" not in P.montar_prompt(p, p.fatias[0], **kw)[1]
    monkeypatch.setenv(P.ENV_LACUNAS_ENXUTAS, "1")
    com = [P.montar_prompt(p, f, **kw)[1] for f in p.fatias[:2]]
    assert P.LACUNAS_ENXUTAS in com[0] and "NÃO limita achados" in com[0]
    assert com[0].split("\n", 1)[1] == com[1].split("\n", 1)[1]


def test_so_api_vai_na_camada_3_com_a_autorizacao_e_ignora_o_ritmo_da_assinatura(monkeypatch):
    """17/12/2026 (dono: «pode ligar a pericia com credito de api somente»): com JFN_PERICIA_SO_API=<id> o juiz chama
    SÓ a camada 3 com a autorização e não consulta o ritmo da assinatura; sem ela, camada 2 e ritmo como antes."""
    from compliance_agent.adaptadores.llm import gateway as G
    chamadas = []

    class R:
        texto, modelo = "{}", "claude-sonnet-5-5@api"

    def chamar(tarefa, mensagens, **kw):
        chamadas.append(kw)
        return R()
    monkeypatch.setattr(G, "chamar", chamar)
    monkeypatch.setattr(P, "motivo_assinatura", lambda con=None: "ritmo semanal da assinatura — contido")
    monkeypatch.setenv(P.ENV_SO_API, "AUT-20261217-01")
    j = P.juiz_assinatura(None)("sis", "instr", [])
    assert chamadas[-1]["so_camadas"] == [3] and chamadas[-1]["autorizacao_paga"] == "AUT-20261217-01"
    assert j.motor == "claude-sonnet-5-5@api"                        # rótulo da API intacto, não «@assinatura»
    monkeypatch.delenv(P.ENV_SO_API)
    assert P.juiz_assinatura(None)("sis", "instr", []) is None       # sem a chave: ritmo contido segura, como antes
    assert len(chamadas) == 1


@precisa_pg
def test_lote_api_envia_todas_as_fatias_uma_vez_adia_e_colhe(pg, tmp_path, monkeypatch):
    """17/12/2026 (dono: «faz o batch da api»): 1ª rodada manda as fatias sem resposta num lote só e o job volta
    adiado; enquanto o lote corre, nada é reenviado; terminado, as fatias são julgadas com o texto colhido (motor
    `@api-lote`) e o laudo sai. A fatia com falha volta a ser enviada."""
    _acervo(tmp_path, monkeypatch, [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO)])
    falso = _Juiz()

    class Api:
        ultimo_motivo = ""
        enviados: list = []
        pronto = False

        def enviar_lote(self, tarefa, itens, **kw):
            self.enviados.append((tarefa, itens, kw))
            return f"lote{len(self.enviados)}"

        def colher_lote(self, lote):
            if not self.pronto:
                return None
            ultimos = self.enviados[int(lote[4:]) - 1][1]
            return {cid: falso(*self.args[cid]).texto for cid, _ in ultimos}

        @staticmethod
        def _sem_opus(m):
            return m
    api = Api()
    j = P.juiz_lote_api(pg, "claude-opus-5-5", "AUT-20261217-01", api=api, no="vm2")
    orig = j.pre_lote

    def pre(itens, processo):                       # guarda o que o juiz real veria, para o dublê responder
        api.args = {P.cid_fatia(ch): (sis, instr, docs) for ch, sis, instr, docs in itens}
        return orig(itens, processo)
    j.pre_lote = pre
    with pytest.raises(P.SemCota):
        P.periciar(pg, PROC, j, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    assert len(api.enviados) == 1 and api.enviados[0][0] == P.TAREFA
    assert api.enviados[0][2]["max_tokens"] == P.MAX_TOKENS_LOTE
    with pytest.raises(P.SemCota):                  # lote em curso: não reenvia
        P.periciar(pg, PROC, j, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    assert len(api.enviados) == 1
    api.pronto = True
    r = P.periciar(pg, PROC, j, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    assert r["versao"] == 1 and len(api.enviados) == 1
    assert {m for (m,) in pg.execute("SELECT DISTINCT motor FROM laudo_fatias")} == {"claude-opus-5-5@api-lote"}


def test_lote_api_so_liga_com_a_autorizacao(monkeypatch):
    monkeypatch.setenv(P.ENV_API_LOTE, "1")
    monkeypatch.delenv(P.ENV_SO_API, raising=False)
    assert not P.lote_api_ligado()
    monkeypatch.setenv(P.ENV_SO_API, "AUT-20261217-01")
    assert P.lote_api_ligado()


@precisa_pg
def test_calibragem_so_entra_quando_o_juiz_e_o_sonnet(pg, tmp_path, monkeypatch):
    """22/12/2026, dono: «calibrando o sonnet 5.6 com os achados do opus 5.6». A régua vai ao Sonnet e nunca ao Opus, e
    não muda a chave: trocar o texto dela não refaz (nem recobra) laudo já feito."""
    assert P.calibragem("claude-opus-5-6") == "" and "ORDEM DOS ATOS" in P.calibragem(P.MODELO_SIMPLES)
    _acervo(tmp_path, monkeypatch, [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO)])
    a, b = _Juiz(), _Juiz()
    P.periciar(pg, PROC, a, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO, modelo=P.MODELO_SIMPLES)
    assert a.chamadas and all(P.calibragem(P.MODELO_SIMPLES) in instr for _, instr, _ in a.chamadas)
    assert P.periciar(pg, PROC, b, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO,
                      modelo="claude-opus-5-6")["ja_periciado"] and not b.chamadas


def test_planilha_enorme_vai_so_o_comeco_e_o_resto_e_declarado(tmp_path, monkeypatch):
    """23/12/2026 (dono: economizar cota): pesquisa de preço/planilha/folha > 100 mil caracteres custam ~23% da perícia e
    nenhum achado grave dependia delas. Desligado: nada muda. Medição nunca é cortada (há grave no fim de uma)."""
    grande = "".join(f"item {i} preço unitário R$ {i},00 fornecedor número {i} do município\n" for i in range(2_200))
    assert len(grande) > P.PLANILHA_MIN_CHARS
    docs = [("Pesquisa de Preços (1000001)", grande), ("Planilha da 7ª Medição (1000002)", grande.replace("item", "med")),
            ("Atesto (1000003)", ATESTO)]
    _acervo(tmp_path, monkeypatch, docs)
    monkeypatch.setattr(LI, "eh_tabela", lambda t: False)
    monkeypatch.delenv(P.ENV_PLANILHA_INICIO, raising=False)
    antes = P.preparar(PROC, [])
    assert antes.cortados == {} and antes.cobertura["leitura"] == "integral" and antes.pecas_nao_lidas == []
    monkeypatch.setenv(P.ENV_PLANILHA_INICIO, "1")
    p = P.preparar(PROC, [])
    (doc, (n, total)), = p.cortados.items()
    assert p.originais[doc]["titulo"].startswith("Pesquisa") and n <= P.ALVO_CHARS < total == len(p.originais[doc]["texto"])
    assert len(p.fatias) < len(antes.fatias) and p.chave != antes.chave
    enviado = [d.texto for f in p.fatias for d in f.documentos if d.documento_id == doc]
    assert sum(map(len, enviado)) <= P.ALVO_CHARS and p.originais[doc]["texto"].startswith(enviado[0][:200])
    assert [x["doc_id"] for x in p.pecas_nao_lidas] == [doc] and "NÃO foi lido" in p.pecas_nao_lidas[0]["motivo"]
    assert p.cobertura["leitura"] == "parcial" and 0 < p.cobertura["fracao"] < 0.7
    assert p.cobertura["chars_existentes"] == antes.cobertura["chars_existentes"]

    class Con:                                   # o documento lido em parte não entra como «já julgado» para outros
        linhas = []

        def cursor(self):
            return self

        def executemany(self, sql, ls):
            self.linhas += ls
    P.registrar_julgados(Con(), p, set(p.originais))
    assert doc not in {x[3] for x in Con.linhas} and len(Con.linhas) == 2


def test_so_o_comeco_escolhe_pelo_titulo_e_pelo_tamanho(monkeypatch):
    monkeypatch.setenv(P.ENV_PLANILHA_INICIO, "1")
    t = "x" * 150_000
    corta = ("Pesquisa de Preços (143242749)", "Planilha BM 17", "Documento folha analítica", "Contracheque e Folha - Salário")
    fica = ("Planilha da 7ª Medição e Memória de Cálculo", "Fatura Dezembro", "Anexo (146160854)", "Contrato nº 033",
            "Relatório de pesquisa", "Nota Fiscal e folha de ponto")
    assert all(P.so_o_comeco(x, t) == P.ALVO_CHARS for x in corta) and all(P.so_o_comeco(x, t) is None for x in fica)
    assert P.so_o_comeco(corta[0], "x" * 99_999) is None



def test_enxugar_tira_o_modelo_antes_da_fatia_e_a_citacao_ancora_no_original(tmp_path, monkeypatch):
    """23/12/2026: desligado, nada muda; ligado, menos fatias do mesmo tamanho e o achado aponta para o documento inteiro."""
    rodape = ("Documento assinado eletronicamente por Fulana de Tal, Diretora, em 25/08/2026, às 12:17, conforme horário oficial de Brasília, com fundamento nos art. 28º e\n"
              "29º do Decreto nº 48.209, de 19 de setembro de 2022 e no art. 4º do Decreto nº 48.013, de 04 de abril de 2022.\n"
              "A autenticidade deste documento pode ser conferida no site\n")
    corpo = lambda i: f"Despacho {i} autoriza o pagamento da nota fiscal número {i} sem o atesto do fiscal.\n" + rodape * 2 + "Encaminhe-se ao setor financeiro para as providências.\n"  # noqa: E731
    _acervo(tmp_path, monkeypatch, [(f"Despacho {i}", corpo(i)) for i in range(60)])
    monkeypatch.delenv("JFN_PERICIA_ENXUGAR", raising=False)
    antes = P.preparar(PROC, [], alvo=6000)
    monkeypatch.setenv("JFN_PERICIA_ENXUGAR", "1")
    depois = P.preparar(PROC, [], alvo=6000)
    assert len(depois.fatias) < 0.7 * len(antes.fatias)
    enviado = "\n".join(d.texto for f in depois.fatias for d in f.documentos)
    assert "48.209" not in enviado and enviado.count("25/08/2026, às 12:17") == 120 and "nota fiscal número 59 " in enviado
    assert sorted({x for f in depois.fatias for x in f.doc_ids}) == sorted({x for f in antes.fatias for x in f.doc_ids})
    doc = depois.fatias[0].doc_ids[0]
    a = P.ancorar_achado({"doc_id": doc, "grau": 1, "ponto": "X6", "descricao": "d",
                          "citacao": "em 25/08/2026, às 12:17 Documento assinado eletronicamente por Fulana de Tal"}, depois.originais, {})
    assert a["estado"] == "VERIFICADO" and "48.209" in a["citacao"]


def test_fatia_sobe_ao_opus_por_nota_ou_por_tipo_de_fato():
    """23/12/2026: 41 de 41 graves em 107 fatias com a resposta dos dois modelos."""
    def c(grau, *descricoes):
        return {"contabil": {"grau": grau, "achados": [{"grau": grau, "descricao": d} for d in descricoes]}, "preco": {"grau": None, "achados": []}}
    assert P.sobe_ao_revisor(c(2, "qualquer")) == ["nota 2"]
    for d in ("Contribuições vencidas em 20/07/2026 saíram em guias com multa e juros.", "O serviço foi pago por indenização, sem cobertura contratual.",
              "A fiscalização registrou a inclusão indevida de duas ex-funcionárias e adiou a glosa."):
        assert P.sobe_ao_revisor(c(1, d)) and not P.sobe_ao_revisor(c(1, d), por_tipo=False)
    for d in ("O atesto é genérico e não informa quantidades.", "A data do ofício diverge da assinatura eletrônica.", "O contrato prevê multa contratual de 10%."):
        assert P.sobe_ao_revisor(c(1, d)) == []
    assert P.sobe_ao_revisor(c(0)) == []


class _SemChamar:
    def __call__(self, *a):
        raise AssertionError("leitura já paga não se repete")


def test_json_com_defeito_de_forma_e_aproveitado_e_cortado_nao():
    bom = {"absteve": False, "eixos": {"preco": {"x": "a, } b"}}}
    t = json.dumps(bom)
    assert P.json_da_resposta("Segue:\n" + t + "\nFim {nota}.") == bom
    assert P.json_da_resposta(t[:-1] + ",\n}") == bom                                 # vírgula sobrando; a de dentro do texto fica
    assert P.json_da_resposta('{"a": "linha 1\nlinha 2"}') == {"a": "linha 1\nlinha 2"}   # quebra crua
    assert P.json_da_resposta(t[:-3]) is P.json_da_resposta("sem objeto") is P.json_da_resposta(None) is None


@precisa_pg
def test_conexao_cria_a_tabela_que_a_publicacao_nao_criou(pg):
    """01/01/2027: 108 perícias em quarentena em 3h30 porque `laudo_fatias_espera` só nascia em `aplicar_schema`."""
    esq = pg.execute("SELECT current_schema()").fetchone()[0]
    pg.execute("DROP TABLE laudo_fatias_espera")
    P.conectar(DSN, esq).close()
    assert P.leitura_em_espera(pg, "x") is None


@precisa_pg
def test_revisor_opus_prevalece_so_na_fatia_que_sobe(pg, tmp_path, monkeypatch):
    _acervo(tmp_path, monkeypatch, [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO)])

    class Opus(_Juiz):
        def __call__(self, sis, instr, documentos):
            r = super().__call__(sis, instr, documentos)
            return r and P.Julgamento(texto=r.texto.replace("atesto genérico", "lido pelo revisor"), motor="claude-opus-5-6@falso")
    kw = dict(fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO, modelo=P.MODELO_SIMPLES)
    monkeypatch.setattr(P, "sobe_ao_revisor", lambda c, por_tipo=True: ["nota 2"])
    with pytest.raises(P.SemCota):                 # sem cota no revisor: nada é salvo pela metade
        P.periciar(pg, PROC, _Juiz(), revisor=Opus(sem_cota_depois=0), **kw)
    assert pg.execute("SELECT count(*) FROM laudo_fatias").fetchone()[0] == 0
    lida = _Juiz()                                 # a 1ª leitura já foi paga: a volta só pergunta ao revisor
    with pytest.raises(P.SemCota):
        P.periciar(pg, PROC, lida, revisor=Opus(sem_cota_depois=0), **kw)
    assert lida.chamadas == [] and pg.execute("SELECT count(*) FROM laudo_fatias_espera").fetchone()[0] == 1
    pg.execute("DELETE FROM laudo_fatias_espera")
    s, o = _Juiz(), Opus()
    with pytest.raises(P.SemCota):
        P.periciar(pg, PROC, s, revisor=Opus(sem_cota_depois=0), **kw)
    r = P.periciar(pg, PROC, _SemChamar(), revisor=o, **kw)
    assert len(s.chamadas) == len(o.chamadas) == r["fatias_revistas"] == 1
    assert pg.execute("SELECT count(*) FROM laudo_fatias_espera").fetchone()[0] == 0
    assert P.calibragem(P.MODELO_SIMPLES) in s.chamadas[0][1] and P.calibragem(P.MODELO_SIMPLES) not in o.chamadas[0][1]
    assert pg.execute("SELECT motor FROM laudo_fatias").fetchone()[0].startswith("claude-opus-5-6")
    laudo = json.dumps(P.laudo_vigente(pg, PROC)["laudo"], ensure_ascii=False)
    assert "lido pelo revisor" in laudo and P.PRIMEIRA not in laudo
    chave, resp = pg.execute("SELECT chave, resposta FROM laudo_fatias").fetchone()
    assert resp[P.PRIMEIRA]["motivos"] == ["nota 2"] and "sonnet" in resp[P.PRIMEIRA]["motor"] + P.MODELO_SIMPLES
    assert "atesto genérico" in json.dumps(resp[P.PRIMEIRA]["resposta"], ensure_ascii=False)      # a leitura do Sonnet, inteira
    assert P.PRIMEIRA not in P.fatia_salva(pg, chave)


@precisa_pg
def test_fatia_que_nao_sobe_nao_gasta_o_opus(pg, tmp_path, monkeypatch):
    _acervo(tmp_path, monkeypatch, [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO)])
    monkeypatch.setattr(P, "sobe_ao_revisor", lambda c, por_tipo=True: [])
    o = _Juiz()
    r = P.periciar(pg, PROC, _Juiz(), revisor=o, fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO, modelo=P.MODELO_SIMPLES)
    assert not o.chamadas and "fatias_revistas" not in r


def test_tac_e_grave_por_regra_e_nao_chama_o_opus(monkeypatch):
    def laudo(ponto, grau, texto):
        return {"contratacao": {"grau": grau, "achados": [{"ponto": ponto, "grau": grau, "descricao": texto}]}, "_absteve": "x"}
    tac = "Serviço de agosto prestado sem cobertura contratual, pago por Termo de Ajuste de Contas."
    assert P.sobe_ao_revisor(laudo("C3", 2, tac)) and P.aplicar_regra_do_tac(laudo("C3", 1, tac)) == 0      # desligada: como era
    monkeypatch.setenv(P.ENV_TAC_REGRA, "1")
    assert P.sobe_ao_revisor(laudo("C3", 2, tac)) == [] == P.sobe_ao_revisor(laudo("C3", 1, tac))
    c = laudo("C3", 1, tac)
    assert P.aplicar_regra_do_tac(c) == 1 and c["contratacao"]["grau"] == 2
    a = c["contratacao"]["achados"][0]
    assert a["grau"] == 2 and a["grau_do_modelo"] == 1 and "dono" in a["regra"] and P.aplicar_regra_do_tac(c) == 0
    # outro fato do mesmo processo continua chamando o Opus, e a regra não mexe na nota dele
    outros = [("O2", 2, "A nota de empenho foi emitida depois do serviço prestado."), ("O3", 1, "Glosa não aplicada na fatura."),
              ("S1", 2, "A empresa do TAC tem sócio servidor do órgão.")]
    for ponto, grau, texto in outros:
        x = laudo(ponto, grau, texto)
        assert P.sobe_ao_revisor(x) and P.aplicar_regra_do_tac(x) == 0
    misto = laudo("C3", 2, tac)
    misto["contabil"] = {"grau": 2, "achados": [{"ponto": "O3", "grau": 2, "descricao": "Pagamento em duplicidade da nota 10."}]}
    assert P.sobe_ao_revisor(misto)
    # citar o TAC sem dizer que faltou contrato não vira grave; termo de ajustamento de CONDUTA não é ajuste de contas
    assert P.aplicar_regra_do_tac(laudo("J1", 1, "O TAC foi publicado com atraso.")) == 0
    formal = "O TAC se fundamenta no art. 148 da Lei 14.133, que trata de nulidade; a indenização está no art. 149."
    assert P.aplicar_regra_do_tac(laudo("J5", 1, formal)) == 0
    assert P.aplicar_regra_do_tac(laudo("O2", 1, "Empenho posterior ao serviço, regularizado por indenização via TAC.")) == 1
    assert P.aplicar_regra_do_tac(laudo("J1", 1, "Obra sem licitação citada no Termo de Ajustamento de Conduta (TAC).")) == 0


def test_empenho_tardio_na_parte_do_tac_nao_chama_o_opus(monkeypatch):
    monkeypatch.setenv(P.ENV_TAC_REGRA, "1")
    def parte(*contabil, tac=True):
        c = {"contabil": {"grau": max(g for _, g, _ in contabil),
                          "achados": [{"ponto": p, "grau": g, "descricao": t} for p, g, t in contabil]}}
        if tac:
            c["contratacao"] = {"grau": 2, "achados": [{"ponto": "C3", "grau": 2,
                                "descricao": "Serviço prestado sem contrato, pago por Termo de Ajuste de Contas."}]}
        return c
    tarde = ("O2", 2, "O empenho foi emitido em 30/09, depois do serviço de julho.")
    assert P.sobe_ao_revisor(parte(tarde)) == []
    assert P.sobe_ao_revisor(parte(tarde, tac=False)) == ["nota 2"]                    # contrato comum: continua subindo
    assert "nota 2" in P.sobe_ao_revisor(parte(tarde, ("X6", 2, "Atesto de mês que não terminou.")))   # outro grave sobe
    assert "nota 2" in P.sobe_ao_revisor(parte(("O2", 2, "Empenho tardio e nota paga em duplicidade.")))
    assert "nota 2" in P.sobe_ao_revisor(parte(("O3", 2, "Liquidação antes do fim do mês.")))
    sem_achado = parte(tarde)
    sem_achado["execucao"] = {"grau": 2, "achados": []}
    assert P.sobe_ao_revisor(sem_achado) == ["nota 2"]                                # nota 2 sem achado que a explique


def test_so_o_processo_mais_novo_espera_o_irmao(monkeypatch):
    class Con:
        def __init__(self, linhas):
            self.linhas, self.args = linhas, []

        def execute(self, sql, args):
            self.args.append((sql, args))
            return self

        def fetchall(self):
            return self.linhas

        def fetchone(self):
            return self.linhas[0] if self.linhas else None
    monkeypatch.setattr(P.E8, "saidas_do_processo", lambda con, p: ["s1", "s2", "s3"])
    fila, cap = Con([("080002/021897/2026",)]), Con([("080002/021897/2026",)])
    assert P.irmao_em_leitura(fila, cap, "080002/011978/2026", 77) == "080002/021897/2026"
    assert "ficha < %s" in fila.args[0][0] and fila.args[0][1] == (77, "080002/011978/2026")
    assert P.irmao_em_leitura(Con([]), cap, "080002/011978/2026", 77) is None
    assert P.irmao_em_leitura(fila, Con([]), "080002/011978/2026", 77) is None


@precisa_pg
def test_pericia_parada_no_meio_termina_no_fatiamento_em_que_foi_paga(pg, tmp_path, monkeypatch):
    """23/12/2026: ligar os cortes deixaria órfãs 219 fatias já pagas de 7 perícias interrompidas."""
    rodape = "Governo do Estado do Rio de Janeiro\nQualquer rasura ou emenda invalidará este documento.\n" * 40
    _acervo(tmp_path, monkeypatch, [(f"Despacho {i} (10000{i:02d})", f"Peça {i} do processo.\n" + "".join(f"Item {i}.{k} conferido e recebido.\n" for k in range(60)) + rodape)
                                    for i in range(24)])
    monkeypatch.setattr(P, "ALVO_CHARS", 8_000)
    monkeypatch.setattr(P.preparar, "__kwdefaults__", {**P.preparar.__kwdefaults__, "alvo": 8_000})
    kw = dict(fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    monkeypatch.delenv("JFN_PERICIA_ENXUGAR", raising=False)
    total = len(P.preparar(PROC, []).fatias)
    assert total >= 4
    with pytest.raises(P.SemCota):
        P.periciar(pg, PROC, _Juiz(sem_cota_depois=total - 1), **kw)
    monkeypatch.setenv("JFN_PERICIA_ENXUGAR", "1")
    novo = len(P.preparar(PROC, []).fatias)
    assert 2 <= novo < total
    j = _Juiz()
    r = P.periciar(pg, PROC, j, **kw)
    assert len(j.chamadas) == 1 and len(r["fatias"]) == total and P.efeito_ok(P.conferir(pg, r))
    pg.execute("DELETE FROM laudo_fatias")              # sem nada pago antes: vale o fatiamento novo, mais barato
    pg.execute("DELETE FROM laudos_v2")
    pg.execute("DELETE FROM pericia_textos_lidos")
    j2 = _Juiz()
    assert len(P.periciar(pg, PROC, j2, **kw)["fatias"]) == novo == len(j2.chamadas)


def test_pacote_corta_a_planilha_e_mantem_o_contrato_que_vem_depois(monkeypatch):
    """23/12/2026: um ZIP traz planilha de milhões de caracteres e o contrato; o corte é por peça, pelo nome dela."""
    orc, med, contrato = "item 1 | 10,00\n" * 20_000, "medido 5\n" * 50_000, "CLAUSULA PRIMEIRA do contrato 20/2022"
    t = (f"=== a/Orçamento.xlsx ===\n\f{orc}\f=== BM21.xlsb ===\n\f{orc}\f=== Boletim de Medição.xlsx ===\n\f{med}"
         f"\f=== Contrato.pdf ===\n\f{contrato}")
    monkeypatch.delenv(P.ENV_PLANILHA_INICIO, raising=False)
    assert P.texto_a_enviar("Planilha", t) is None
    monkeypatch.setenv(P.ENV_PLANILHA_INICIO, "1")
    x = P.texto_a_enviar("Planilha de preços", t)                    # o título mandaria cortar o pacote inteiro
    assert contrato in x and x.count("NÃO foi enviado à perícia") == 3 and len(x) < 2 * P.ALVO_CHARS + 301_000
    assert P.texto_a_enviar("Anexo", "=== Contrato.pdf ===\n" + "clausula\n" * 20_000) is None
    assert P.texto_a_enviar("Pesquisa de preços", orc) == orc[:P.so_o_comeco("Pesquisa de preços", orc)]


@precisa_pg
def test_refazer_julga_de_novo_o_que_a_conferencia_derrubou(pg, tmp_path, monkeypatch):
    """24/12/2026: a chave não diz quem julgou; o laudo rebaixado do modelo fraco reabria e saía «já periciado»."""
    _acervo(tmp_path, monkeypatch, [("Despacho (1000001)", DESPACHO), ("Atesto (1000002)", ATESTO)])
    kw = dict(fatos=[], ob_paga=10000.0, cnpj="11222333000181", cerebro=CEREBRO)
    j = _Juiz()
    r1 = P.periciar(pg, PROC, j, **kw)
    corte = pg.execute("SELECT clock_timestamp()::text").fetchone()[0]
    r2 = P.periciar(pg, PROC, j, refazer=corte, **kw)
    assert r2["nova_versao"] and r2["versao"] == 2 and r2["chave"] != r1["chave"] and len(j.chamadas) == 2
    assert P.efeito_ok(P.conferir(pg, r2))
    assert P.periciar(pg, PROC, j, refazer=corte, **kw)["ja_periciado"] and len(j.chamadas) == 2   # o mesmo pedido não repaga


@pytest.mark.parametrize("nega,texto", [
    (True, "ausência de ordem bancária do pagamento"),
    (True, "Não há OB nos autos."),
    (True, "Não consta comprovante de pagamento nos autos"),
    (True, "Serviço atestado sem comprovação do pagamento."),
    (False, "Serviço prestado sem cobertura contratual e levado a pagamento por TAC"),
    (False, "O CRF do FGTS venceu antes da OB; não há certificado que cubra a data do pagamento"),
    (False, "Não há sinal de pagamento repetido"),
    (False, "Sem pagamento em duplicidade, mas a NL cita outro contrato"),
    (False, "Não há OB de R$ 40.254,03 na ficha"),
    (False, "A despesa foi liquidada sem prévio empenho, com OB em 21/12/2026"),
])
def test_nega_ob_so_quando_a_negacao_recai_sobre_a_ob(nega, texto):
    """26/12/2026: 770 achados de 474 laudos vigentes caíram como «nega OB»; dos 28 lidos, nenhum negava."""
    assert bool(P.NEGA_OB.search(texto)) is nega


def test_falta_declarada_pela_propria_peca_e_achado(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    d = p.originais["sei:1000001"]
    d["texto"] += "\nNão foi possível verificar documento contendo o cumprimento do inciso I do art. 4º do Decreto nº 47.283/2020."
    a = {"doc_id": "sei:1000001", "citacao": "Não foi possível verificar documento contendo o cumprimento do inciso I do art. 4º",
         "descricao": "Não consta o documento exigido pelo decreto, segundo o próprio parecer", "grau": 1, "fundamento": "D47283 art. 4"}
    r = P.validar_eixo("execucao", _eixo(grau=1, achados=[a]), p.originais, p.fatias[0].mapa, ob_paga=None)
    assert len(r["achados"]) == 1 and not r["descartados"]


def test_descricao_do_achado_guarda_a_conta_inteira(tmp_path, monkeypatch):
    p = _prep(tmp_path, monkeypatch)
    conta = "x" * 700 + " = R$ 12.154,00"
    a = P.ancorar_achado({"doc_id": "sei:1000001", "citacao": "Autorizo o pagamento de R$ 10.000,00 à empresa", "descricao": conta, "grau": 1,
                          "hipotese_inocente": conta, "discriminante": conta}, p.originais, p.fatias[0].mapa)
    assert a["descricao"] == a["hipotese_inocente"] == a["discriminante"] == conta


@precisa_pg
def test_teto_de_pericias_do_dia_espera_o_dia_seguinte_do_rio(pg, monkeypatch):
    """31/12/2026: o dono escolhe quantos processos por dia; o laudo vazio não conta, e sem valor não há teto."""
    from datetime import datetime, timezone
    agora = datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)
    for i, (proc, em, docs) in enumerate((("a", "2026-12-31 04:00+00", 3), ("b", "2026-12-31 02:59+00", 3), ("c", "2026-12-31 12:00+00", 0),
                                          ("d", "2026-12-31 13:00+00", 5))):
        pg.execute("INSERT INTO laudos_v2(processo, versao, chave, vigente, estagio_versao, prompt_version, modelo, release_ia, estado_global, cobertura, "
                   "pecas_nao_lidas, laudo, criado_em) VALUES (%s, 1, %s, true, 'x', 'x', 'x', 'x', 'INCERTO', %s::jsonb, '[]', '{}', %s)",
                   (proc, f"{i:064d}", f'{{"docs_julgados": {docs}}}', em))
    monkeypatch.delenv("JFN_PERICIA_POR_DIA", raising=False)
    assert P.teto_do_dia(pg, agora) is None
    monkeypatch.setenv("JFN_PERICIA_POR_DIA", "3")
    assert P.teto_do_dia(pg, agora) is None          # hoje no Rio: só «a» e «d» leram documento
    monkeypatch.setenv("JFN_PERICIA_POR_DIA", "2")
    assert P.teto_do_dia(pg, agora) == datetime(2027, 1, 1, 3, 5, tzinfo=timezone.utc)


def test_guia_de_pessoal_enorme_vai_so_o_comeco_e_certidao_vai_inteira(monkeypatch):
    """31/12/2026: em 99 guias e comprovantes de salário acima de 100 mil não havia grave; o mesmo achado voltava a cada fatia."""
    monkeypatch.setenv(P.ENV_PLANILHA_INICIO, "1")
    t = "x" * 150_000
    for corta in ("Guia e Comprovante FGTS (138992826)", "Relatório GFIP/SEFIP (1)", "Anexo 04 COMPROVANTE DE PAGAMENTO DE SALÁRIO (143693700)",
                  "Guia e comprovante Vale Transporte (13371730)"):
        assert P.so_o_comeco(corta, t) == P.ALVO_CHARS, corta
    for fica in ("Anexo Certidões e FGTS (137614516)", "Certificado de Regularidade do FGTS – CRF (1)", "Comprovante OB (1)", "Relatório de Fiscalização (1)",
                 "Nota Fiscal e GFIP (1)"):
        assert P.so_o_comeco(fica, t) is None, fica
    assert P.so_o_comeco("Guia e Comprovante FGTS (1)", "x" * 99_999) is None
