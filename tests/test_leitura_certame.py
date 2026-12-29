# -*- coding: utf-8 -*-
"""Leitura única do certame (24/12/2026): o que vai ao modelo e a régua do código sobre a resposta. Dados fictícios."""
from compliance_agent.editais import sessao_siga as S
from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture
from tests.test_sessao_siga import ITEM, LOTE, VENC
from tools import leitura_certame as L

ATA = "A comissão decidiu pela inabilitação da empresa BETA por não apresentar o balanço patrimonial no prazo de duas horas. " * 3
REC = "A recorrente BETA alega que a vencedora ALFA também deixou de apresentar o balanço e recebeu novo prazo de três dias. " * 3
EDITAL = "Objeto comum. " * 200 + "Exige-se atestado de capacidade técnica com quantitativo mínimo de 90% do objeto. " + "Foro da capital. " * 200


def _pecas():
    return [{"doc_id": "sei:1", "titulo": "Anexo sessão", "texto": LOTE}, {"doc_id": "sei:2", "titulo": "Ata de Reunião", "texto": ATA},
            {"doc_id": "sei:3", "titulo": "Recurso BETA", "texto": REC, "ocr_pendente": True},
            {"doc_id": "sei:4", "titulo": "Edital 16/24", "texto": EDITAL}, {"doc_id": "sei:5", "titulo": "Nota de Empenho", "texto": "valor " * 80}]


def test_monta_so_o_que_decide():
    quadro, docs = L.montar(_pecas())
    assert [d.documento_id for d in docs] == ["sei:2", "sei:3", "sei:4"] and any("BETA" in x for x in quadro)
    ed = docs[-1].texto
    assert "90% do objeto" in ed and len(ed) < 1500 and "[OCR não conferido]" in docs[1].texto


def _resp(**k):
    s1 = {"fato": "x", "doc_id": "sei:2", "citacao": "não apresentar o balanço patrimonial no prazo de duas horas"}
    s2 = {"fato": "y", "doc_id": "sei:3", "citacao": "também deixou de apresentar o balanço e recebeu novo prazo"}
    h = {"padrao": "régua dupla", "sinal1": s1, "sinal2": s2, "inocente": {"situacao": "não demonstrada"}, "grau": 7, **k}
    return {"julgamento": "com indício", "hipoteses": [h], "clausulas_restritivas": [
        {"clausula": "atestado", "doc_id": "sei:4", "citacao": "atestado de capacidade técnica com quantitativo mínimo de 90%"},
        {"clausula": "inventada", "doc_id": "sei:4", "citacao": "exige-se sede própria no município do Rio de Janeiro"}]}


def test_dois_sinais_provados_mantem_o_grau():
    r = L.conferir(_resp(), _pecas())
    assert r["hipoteses"][0]["grau"] == 7 and r["julgamento"] == "com indício" and len(r["clausulas_restritivas"]) == 1


def test_citacao_inventada_ou_inocente_demonstrada_derruba():
    for k in ({"sinal2": {"doc_id": "sei:3", "citacao": "frase que não existe em peça nenhuma dos autos"}},
              {"inocente": {"situacao": "demonstrada"}}):
        r = L.conferir(_resp(**k), _pecas())
        assert r["hipoteses"][0]["grau"] == 3 and r["julgamento"] == "falha a verificar"


def test_despacho_sem_nome_entra_pelo_que_diz_e_peca_pedida_e_entregue():
    desp = "Determino a reabertura de fase para inabilitação da licitante BETA. A inabilitação decorre de sanção vigente no cadastro. " * 2
    ps = _pecas() + [{"doc_id": "sei:777000777", "titulo": "Despacho de Encaminhamento", "texto": desp},
                     {"doc_id": "sei:888000888", "titulo": "Catálogo", "texto": "catálogo do produto ofertado " * 20}]
    lidas = {d.documento_id for d in L.montar(ps)[1]}
    assert "sei:777000777" in lidas and "sei:888000888" not in lidas
    r = {"hipoteses": [{"falta": "o catálogo sei:888000888 e o despacho 777000777; o ofício 999000999"}]}
    assert [d.documento_id for d in L.pedidas(r, ps, lidas)] == ["sei:888000888"]


def test_peca_grande_leva_o_fim_onde_esta_o_motivo():
    t = "Relatório da sessão. " * 2000 + "A empresa BETA foi inabilitada por falta de certidão."
    c = L._caber(t)
    assert "falta de certidão" in c and len(c) <= L.TETO_PECA + 2000


def test_fila_escolhe_por_dinheiro_e_ignora_sem_vencedor():
    venc = VENC.replace("PE 003/25", S.ler(ITEM)["pregao"])
    assert L.alvos({"p1": [("sei:1", ITEM), ("sei:2", venc)], "p2": [("sei:3", LOTE)]}) == [(59_000.0, "p1")]


@precisa_pg
def test_nao_rele_o_ja_lido_mas_rele_quando_chega_a_peca_que_faltava(esquema_tmp):  # noqa: F811
    from compliance_agent.fluxo import fila
    con = fila.conectar(DSN, esquema_tmp)
    con.execute(L.DDL)
    con.execute("CREATE TABLE transformacao(processo text, doc_id text, criada_em text)")
    for p in ("a", "b"):
        L.gravar(con, {"processo": p, "julgamento": "correto", "hipoteses": [{"falta": "despacho sei:123456789"}]}, 10.0)
    con.execute("INSERT INTO transformacao VALUES ('b', 'sei:123456789', (now() + interval '1 minute')::text), "
                "('a', 'sei:999999999', (now() + interval '1 minute')::text)")
    assert L.ja_lidos(con) == {"a"}
    con.close()


_CHAT = ("13/06/2025 10:00:00 - Sistema : Proponente ALFA LTDA Inabilitado para o(s) Lote(s) 1 . Justificativa: a pedido da empresa. "
         "13/06/2025 11:00:00 - Sistema : Proponente BETA LTDA Inabilitado para o(s) Lote(s) 1 . Justificativa: {motivo}. ")


def test_retirada_em_sequencia_chega_ao_quadro_da_leitura():
    peca = {"doc_id": "sei:1", "titulo": "Histórico do Chat", "texto": _CHAT.format(motivo="declínio do licitante")}
    quadro, _ = L.montar([peca])
    assert any("RETIRADA EM SEQUÊNCIA" in x and "ALFA LTDA" in x and "BETA LTDA" in x for x in quadro)


def test_uma_desistencia_e_uma_reprovacao_nao_entram_no_quadro():
    peca = {"doc_id": "sei:1", "titulo": "Histórico do Chat", "texto": _CHAT.format(motivo="proposta reprovada pela área técnica")}
    quadro, _ = L.montar([peca])
    assert not any("RETIRADA" in x for x in quadro)
