# -*- coding: utf-8 -*-
"""Urgente do dono em toda a cadeia (4/12/2026): o job em fila de processo urgente fica 1 ponto à frente do seu
estágio; o resto, o que já andou e o que o dono ajustou à mão ficam como estão. Esquema TEMPORÁRIO (tests/fluxo_pg)."""
import pytest

from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import priorizar_urgentes as PU

pytestmark = precisa_pg
BASE = {"arvore": 50, "periciar": 40}


@pytest.fixture(autouse=True)
def _nomes_no_lugar_de_numeros(monkeypatch):
    monkeypatch.setattr(fila, "chave_para_pedir", lambda n: n)       # aqui o processo se chama «vig», não 080002/000001/2026


def _pr(con, chave):
    return con.execute("SELECT prioridade FROM jobs WHERE chave = %s", (chave,)).fetchone()[0]


def test_urgente_um_ponto_a_frente_e_controle_negativo(con):
    fila.enfileirar(con, "arvore", "arvore:vig", {"processo": "vig"}, prioridade=50)
    fila.enfileirar(con, "arvore", "arvore:comum", {"processo": "comum"}, prioridade=50)
    fila.enfileirar(con, "periciar", "periciar:vig", {"processo": "vig"}, prioridade=40)
    fila.enfileirar(con, "arvore", "arvore:mao", {"processo": "vig2"}, prioridade=10)       # ajuste do dono à mão
    fila.enfileirar(con, "arvore", "arvore:feito", {"processo": "vig3"}, prioridade=50)
    con.execute("UPDATE jobs SET estado = 'feito' WHERE chave = 'arvore:feito'")
    r = PU.aplicar(con, {"vig", "vig2", "vig3"}, BASE)
    assert r == {"arvore": 1, "periciar": 1}
    assert (_pr(con, "arvore:vig"), _pr(con, "periciar:vig")) == (48, 38)
    assert (_pr(con, "arvore:comum"), _pr(con, "arvore:mao"), _pr(con, "arvore:feito")) == (50, 10, 50)
    assert PU.aplicar(con, {"vig", "vig2", "vig3"}, BASE) == {}                             # idempotente
    assert PU.aplicar(con, {"vig"}, BASE) == {}                     # vig2 (ajuste à mão, 10) não é tocado
    fila.enfileirar(con, "arvore", "arvore:saiu", {"processo": "saiu"}, prioridade=50)
    assert PU.aplicar(con, {"vig", "saiu"}, BASE) == {"arvore": 1}
    assert PU.aplicar(con, {"vig"}, BASE) == {"arvore:devolvidos": 1}   # deixou de ser urgente: volta a 50
    assert _pr(con, "arvore:saiu") == 50
    assert PU.aplicar(con, set(), BASE, desfazer=True) == {"arvore": 1, "periciar": 1}
    assert (_pr(con, "arvore:vig"), _pr(con, "periciar:vig")) == (50, 40)


def test_menos_um_nunca_passa_outro_estagio_e_so_a_cadeia_da_pericia():
    base = PU.prioridades_base()
    assert all(p % 5 == 0 for p in base.values()), base
    assert {"arvore", "capturar", "texto", "fatos", "periciar"} <= set(base) and "arquivar" not in base


def test_citado_por_urgente_tambem_sobe(con):
    """5/12 (perícia passo 1): a contratação de origem mora no processo CITADO pelo de pagamento; com o citado no fim da
    FIFO do E2 (8,6 mil na frente), a família do vigente nunca chegava ao acervo e a perícia lia só o pagamento."""
    fila.enfileirar(con, "arvore", "arvore:origem", {"processo": "orig", "citado_por": "vig"}, prioridade=50)
    fila.enfileirar(con, "arvore", "arvore:alheio", {"processo": "x", "citado_por": "outro"}, prioridade=50)
    assert PU.aplicar(con, {"vig"}, BASE) == {"arvore": 1}
    assert (_pr(con, "arvore:origem"), _pr(con, "arvore:alheio")) == (48, 50)
    assert PU.aplicar(con, {"vig"}, BASE) == {}                                             # idempotente
    assert PU.aplicar(con, set(), BASE) == {"arvore:devolvidos": 1}                        # vig saiu: o citado volta
    assert _pr(con, "arvore:origem") == 50


def test_valor_alto_um_ponto_urgente_dois(con):
    """15/12/2026 (item 26, fila por valor): OB paga ≥ R$ 1 mi sobe 1; urgente sobe 2 mesmo com valor; o resto fica."""
    for p in ("rico", "pobre", "vig"):
        fila.enfileirar(con, "arvore", f"arvore:{p}", {"processo": p}, prioridade=50)
    assert PU.aplicar(con, {"vig"}, BASE, valor={"rico", "vig"}) == {"arvore": 2}
    assert [_pr(con, f"arvore:{p}") for p in ("rico", "pobre", "vig")] == [49, 50, 48]
    assert PU.aplicar(con, {"vig"}, BASE, valor={"rico", "vig"}) == {}                      # idempotente
    assert PU.aplicar(con, set(), BASE, valor={"rico", "vig"}) == {"arvore": 1}             # vig: urgente → valor
    assert _pr(con, "arvore:vig") == 49
    assert PU.aplicar(con, set(), BASE) == {"arvore:devolvidos": 2}
    assert PU.aplicar(con, {"vig"}, BASE, valor={"rico"}) == {"arvore": 2}
    assert PU.aplicar(con, set(), BASE, desfazer=True) == {"arvore": 2}


def test_periodo_couto_passa_a_frente_do_urgente_de_fora_e_nunca_alem_de_menos_4(con):
    """17/12/2026 (dono: «prioridade nas pericias ao periodo governo couto agora»): Couto comum −3 (à frente do urgente
    de fora, −2); Couto com valor ou urgente −4 (teto: −5 empataria com o estágio anterior); desfazer volta tudo."""
    for p in ("couto", "couto_rico", "couto_vig", "vig", "comum"):
        fila.enfileirar(con, "periciar", f"periciar:{p}", {"processo": p}, prioridade=40)
    couto = {"couto", "couto_rico", "couto_vig"}
    r = PU.aplicar(con, {"couto_vig", "vig"}, BASE, valor={"couto_rico"}, couto=couto)
    assert r == {"periciar": 4}
    assert [_pr(con, f"periciar:{p}") for p in ("couto", "couto_rico", "couto_vig", "vig", "comum")] == [37, 36, 36, 38, 40]
    assert PU.aplicar(con, {"couto_vig", "vig"}, BASE, valor={"couto_rico"}, couto=couto) == {}     # idempotente
    assert PU.aplicar(con, set(), BASE, desfazer=True) == {"periciar": 4}
    assert {_pr(con, f"periciar:{p}") for p in ("couto", "couto_rico", "couto_vig", "vig")} == {40}


def test_pericia_nova_leva_a_cadeia_ao_teto_e_reperica_estacionada_nao(con):
    """18/12/2026 (dono: «queremos novas pericias»): a cadeia do processo com E11 elegível vai a contrato − 4; a
    re-perícia estacionada (disponivel_em no futuro) não conta."""
    fila.enfileirar(con, "periciar", "periciar:nova", {"processo": "nova"}, prioridade=40)
    fila.enfileirar(con, "periciar", "periciar:velha", {"processo": "velha"}, prioridade=40, atraso_s=10 ** 6)
    for p in ("nova", "velha"):
        fila.enfileirar(con, "arvore", f"arvore:{p}", {"processo": p}, prioridade=50)
    assert PU.de_pericia_nova(con) == {"nova"}
    PU.aplicar(con, set(), BASE, nova=PU.de_pericia_nova(con))
    assert (_pr(con, "arvore:nova"), _pr(con, "periciar:nova")) == (46, 36)
    assert (_pr(con, "arvore:velha"), _pr(con, "periciar:velha")) == (50, 40)


def test_quem_esta_a_um_documento_de_ficar_pronto_passa_na_frente(con):
    """23/12/2026: 788 processos esperavam UM documento de OCR no meio de 24.683 por ordem de chegada."""
    for p in ("um_ocr", "dois_textos", "longe", "sem_captura"):
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=45)
    fila.enfileirar(con, "ocr", "ocr:um_ocr", {"processo": "um_ocr"}, prioridade=55)
    for i in range(5):
        fila.enfileirar(con, "texto", f"texto:dois_textos:{i}", {"processo": "dois_textos"}, prioridade=60)
    for i in range(121):
        fila.enfileirar(con, "texto", f"texto:longe:{i}", {"processo": "longe"}, prioridade=60)
    fila.enfileirar(con, "texto", "texto:sem_captura", {"processo": "sem_captura"}, prioridade=60)
    fila.enfileirar(con, "capturar", "capturar:sem_captura", {"processo": "sem_captura"}, prioridade=55)
    fila.enfileirar(con, "ocr", "ocr:sem_fatos", {"processo": "sem_fatos"}, prioridade=55)        # ninguém espera por ele
    assert PU.quase_prontos(con) == {30: ["um_ocr"], 31: ["dois_textos"]}
    assert PU.adiantar_quase_prontos(con) == 6
    assert (_pr(con, "ocr:um_ocr"), _pr(con, "texto:dois_textos:0"), _pr(con, "fatos:um_ocr")) == (30, 31, 45)
    assert [_pr(con, f"{t}") for t in ("texto:longe:0", "texto:sem_captura", "ocr:sem_fatos")] == [60, 60, 55]
    assert PU.adiantar_quase_prontos(con) == 0                                                  # idempotente


def test_ocr_conta_por_pagina_e_o_longo_volta_ao_contrato(con):
    """31/12/2026: um documento de mil páginas passava na frente de quem tinha uma só."""
    for p, pags in (("curto", 1), ("medio", 20), ("longo", 1000), ("longo_de_valor", 1000)):
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=13 if p == "longo_de_valor" else 45)
        fila.enfileirar(con, "ocr", f"ocr:{p}", {"processo": p, "paginas_ocr": pags}, prioridade=34 if pags == 1000 else 55)
    assert PU.quase_prontos(con) == {30: ["curto"], 34: ["medio"]}
    assert PU.adiantar_quase_prontos(con) == 3
    assert [_pr(con, f"ocr:{p}") for p in ("curto", "medio", "longo", "longo_de_valor")] == [30, 34, PU.prioridades_base()["ocr"], 34]
    assert PU.adiantar_quase_prontos(con) == 0


def test_faixas_de_quase_pronto_ficam_fora_dos_degraus_do_contrato():
    ultima = PU.FAIXA_QUASE_PRONTO + len(PU.CUSTO_POR_FAIXA) - 1
    base = PU.prioridades_base()
    assert all(ultima < base[t] - PU.TETO_DEGRAUS for t in ("texto", "ocr", "confirmar_ocr"))


def test_leitura_que_terminou_acorda_o_fatos_estacionado(con):
    """23/12/2026: reprovado na porta, o `fatos` dormia 6 h mesmo com a leitura do processo já terminada."""
    for p in ("pronto", "falta", "nada_mudou", "sem_cota"):
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=45, atraso_s=5 * 3600)
        fila.enfileirar(con, "ocr", f"ocr:{p}:1", {"processo": p}, prioridade=55)
    fila.enfileirar(con, "ocr", "ocr:falta:2", {"processo": "falta"}, prioridade=55)
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() - interval '5 minutes' WHERE chave LIKE 'ocr:%:1'")
    con.execute("UPDATE jobs SET iniciado_em = now() - interval '1 hour' WHERE tipo = 'fatos'")
    con.execute("UPDATE jobs SET iniciado_em = now() - interval '1 minute' WHERE chave = 'fatos:nada_mudou'")
    con.execute("UPDATE jobs SET disponivel_em = now() + interval '40 hours' WHERE chave = 'fatos:sem_cota'")
    assert PU.acordar_leitura_completa(con) == 1
    assert {r[0] for r in con.execute("SELECT chave FROM jobs WHERE tipo = 'fatos' AND disponivel_em <= now()")} == {"fatos:pronto"}
    assert PU.acordar_leitura_completa(con) == 0


@precisa_pg
def test_fatos_de_processo_completo_passa_na_frente(con, esquema_tmp):  # noqa: F811
    """23/12/2026: 820 processos completos no meio de 7.278 «esperando texto»; as vagas iam para quem seria barrado."""
    con.execute(f"CREATE TABLE {esquema_tmp}.ocr_conferencia(processo text, estado text)")
    con.execute(f"INSERT INTO {esquema_tmp}.ocr_conferencia VALUES ('numero', 'a_conferir'), ('completo', 'confirmado')")
    con.execute(f"CREATE TABLE {esquema_tmp}.transformacao(processo text)")
    con.execute(f"INSERT INTO {esquema_tmp}.transformacao VALUES ('completo'), ('falta_ocr'), ('numero')")
    for p in ("completo", "falta_ocr", "numero", "sem_nada"):
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=42)
        if p != "sem_nada":
            fila.enfileirar(con, "texto", f"texto:{p}|1|x", {"processo": p})
            fila.enfileirar(con, "ocr", f"ocr:{p}|1|x", {"processo": p})
    con.execute("UPDATE jobs SET estado = 'feito' WHERE tipo IN ('texto', 'ocr') AND chave <> 'ocr:falta_ocr|1|x'")
    assert PU.adiantar_fatos_completos(con, esquema_tmp) == 1
    assert con.execute("SELECT chave FROM jobs WHERE prioridade = %s", (PU.PRIORIDADE_COMPLETO,)).fetchall() == [("fatos:completo",)]
    assert PU.adiantar_fatos_completos(con, esquema_tmp) == 0


@precisa_pg
def test_pericia_livre_passa_a_leitura_nova_e_a_que_espera_nao(con):  # noqa: F811
    """24/12/2026: 52 perícias prontas empatavam em prioridade com 721 leituras e perdiam sempre."""
    for p in ("livre", "espera"):
        fila.enfileirar(con, "periciar", f"periciar:{p}", {"processo": p}, prioridade=36)
    fila.enfileirar(con, "fatos", "fatos:espera", {"processo": "espera"}, prioridade=36)
    assert PU.adiantar_pericia_livre(con) == 1
    assert con.execute("SELECT chave FROM jobs WHERE prioridade = %s", (PU.PRIORIDADE_PERICIA_LIVRE,)).fetchall() == [("periciar:livre",)]
    assert PU.adiantar_pericia_livre(con) == 0
    fila.enfileirar(con, "periciar", "periciar:sem_texto", {"processo": "sem_texto"}, prioridade=36)
    fila.enfileirar(con, "fatos", "fatos:sem_texto", {"processo": "sem_texto"}, prioridade=41)
    con.execute("UPDATE jobs SET erro_resumo = 'esperando texto: x' WHERE chave = 'fatos:sem_texto'")
    assert PU.adiantar_leitura_com_pericia_a_espera(con) == 1
    assert con.execute("SELECT prioridade FROM jobs WHERE chave = 'fatos:espera'").fetchone()[0] == PU.PRIORIDADE_PERICIA_LIVRE + 1


def test_prova_de_processo_pago_sobe_e_so_ela(con):
    """26/12/2026: contrato, atesto, medição e OB de processo pago vêm logo abaixo do que serve perícia pronta (3 a 20)."""
    for chave, proc, pr, extra in (("pago", "p1", 60, {"prova": True}), ("quase", "p1", 34, {"prova": True}), ("frente", "p1", 5, {"prova": True}),
                                   ("despacho", "p1", 60, {}), ("sem_ob", "p2", 60, {"prova": True})):
        fila.enfileirar(con, "texto", f"texto:{chave}", {"processo": proc, **extra}, prioridade=pr)
    assert PU.adiantar_provas(con, {"p1"}) == 2
    assert [_pr(con, f"texto:{c}") for c in ("pago", "quase", "frente", "despacho", "sem_ob")] == [21, 21, 5, 60, 60]
    assert PU.adiantar_provas(con, {"p1"}) == 0


def test_quase_pronto_nao_rebaixa_quem_ja_esta_a_frente(con):
    """A faixa 30–36 era gravada com «diferente de»: o texto posto em 21 (ou 3) voltava para 30 na rodada seguinte."""
    fila.enfileirar(con, "fatos", "fatos:p", {"processo": "p"}, prioridade=45)
    for chave, pr in (("prova", 21), ("mao", 3), ("comum", 60), ("outra_faixa", 36)):
        fila.enfileirar(con, "texto", f"texto:{chave}", {"processo": "p"}, prioridade=pr)
    assert PU.adiantar_quase_prontos(con) == 2
    assert [_pr(con, f"texto:{c}") for c in ("prova", "mao", "comum", "outra_faixa")] == [21, 3, 31, 31]
    assert PU.PRIORIDADE_PROVA < PU.FAIXA_QUASE_PRONTO


def test_reservado_conta_no_quase_pronto_e_segura_o_fatos_estacionado(con):
    """29/12/2026: as duas consultas passaram a buscar por processo; o job RESERVADO continua valendo como pendência."""
    for p in ("le", "captura"):
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=45, atraso_s=5 * 3600)
        fila.enfileirar(con, "texto", f"texto:{p}", {"processo": p}, prioridade=60)
    for chave in ("ocr:le", "capturar:captura"):
        tipo, p = chave.split(":")
        fila.enfileirar(con, tipo, chave, {"processo": p}, prioridade=55)
    con.execute("UPDATE jobs SET estado = 'reservado' WHERE chave IN ('ocr:le', 'capturar:captura')")
    assert PU.quase_prontos(con) == {31: ["le"]}                                    # 1 texto + 1 OCR (peso 3) = 4
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() WHERE chave LIKE 'texto:%'")
    con.execute("UPDATE jobs SET iniciado_em = now() - interval '1 hour' WHERE tipo = 'fatos'")
    assert PU.acordar_leitura_completa(con) == 0


def test_peca_que_decide_o_certame_sobe_e_a_do_julgamento_ja_achado_nao(con, esquema_tmp):  # noqa: F811
    """31/12/2026: 1.042 licitações capturadas esperavam edital e ata atrás de 600 mil textos, por ainda não terem OB paga."""
    from compliance_agent.aplicacao.estagios.texto import marca_do_titulo
    con.execute(f"CREATE TABLE {esquema_tmp}.julgamento_sei (processo text, resultado jsonb)")
    con.execute(f"INSERT INTO {esquema_tmp}.julgamento_sei VALUES ('novo', NULL), ('achado', '{{}}')")
    pecas = {"ata": "Ata de Reunião (1)", "edital": "Edital de Licitação (2)", "risco": "Mapa de Riscos (3)",
             "ob": "Despacho de Classificação de Despesas (4)", "ata_rp": "Pesquisa Ata de Registro de Preço (5)", "contrato": "Contrato (6)"}
    for p in ("novo", "achado"):
        for d, t in pecas.items():
            fila.enfileirar(con, "texto", f"texto:{p}|{d}", {"processo": p, **marca_do_titulo(t)}, prioridade=60)
    assert PU.certames_sem_julgamento(con, esquema_tmp) == {"novo"}
    assert PU.adiantar_provas(con, set(), {"novo"}) == 2
    assert [_pr(con, f"texto:novo|{d}") for d in pecas] == [21, 21, 60, 60, 60, 60] and _pr(con, "texto:achado|ata") == 60
    assert PU.adiantar_provas(con, set(), {"novo"}) == 0


def test_tac_ja_provado_vai_por_ultimo_e_nada_sai_da_fila(con, esquema_tmp):  # noqa: F811
    """31/12/2026: 158 de 169 perícias de TAC gastaram 5.838 fatias para dar o grave que o código já sabia."""
    assert PU.adiar_tac_provado(con, esquema_tmp, esquema_tmp) == 0                          # sem as tabelas, não mexe em nada
    con.execute(f"CREATE TABLE {esquema_tmp}.tac_alvo(processo text, pago numeric)")
    con.execute(f"CREATE TABLE {esquema_tmp}.sinal_regra(processo_dig text, regra text, forca int)")
    so, mais, nao, dono = (f"080002/00000{i}/2026" for i in range(1, 5))
    con.execute(f"INSERT INTO {esquema_tmp}.tac_alvo VALUES (%s, 5), (%s, 5), (%s, 5)", (so, mais, dono))
    con.execute(f"INSERT INTO {esquema_tmp}.sinal_regra VALUES ('0800020000012026', 'pago_por_tac', 3), ('0800020000012026', 'x', 1), ('0800020000012026', 'tac_em_curso', 2), "
                "('0800020000022026', 'diretor_socio', 3)")
    for p, pr in ((so, 33), (mais, 33), (nao, 40), (dono, 6)):
        fila.enfileirar(con, "periciar", f"periciar:{p}", {"processo": p}, prioridade=pr)
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=pr)
    assert PU.adiar_tac_provado(con, esquema_tmp, esquema_tmp) == 2
    assert [_pr(con, f"periciar:{p}") for p in (so, mais, nao, dono)] == [44, 33, 40, 6]       # outro sinal e escolha do dono ficam onde estão
    assert [_pr(con, f"fatos:{p}") for p in (so, mais, nao, dono)] == [56, 33, 40, 6]
    assert con.execute("SELECT count(*) FROM jobs WHERE estado = 'fila'").fetchone()[0] == 8
    assert PU.adiar_tac_provado(con, esquema_tmp, esquema_tmp) == 0
    con.execute(f"INSERT INTO {esquema_tmp}.sinal_regra VALUES ('0800020000012026', 'tac_encomendado', 3)")      # regra nova acendeu depois
    assert PU.adiar_tac_provado(con, esquema_tmp, esquema_tmp) == 2
    base = PU.prioridades_base()
    assert (_pr(con, f"periciar:{so}"), _pr(con, f"fatos:{so}")) == (base["periciar"], base["fatos"])
    assert PU.adiar_tac_provado(con, esquema_tmp, esquema_tmp) == 0


def test_pericia_com_sinal_na_frente_e_sem_ob_atras(con, esquema_tmp):  # noqa: F811
    con.execute(f"CREATE TABLE IF NOT EXISTS {esquema_tmp}.sinal_regra(processo_dig text, regra text, forca int)")
    con.execute(f"DELETE FROM {esquema_tmp}.sinal_regra")
    sinal, pago, sem, fraco, dono = (f"080002/00000{i}/2026" for i in range(1, 6))
    con.execute(f"INSERT INTO {esquema_tmp}.sinal_regra VALUES ('0800020000012026', 'x', 2), ('0800020000042026', 'x', 1), ('0800020000042026', 'pago_por_tac', 3), ('0800020000042026', 'tac_em_curso', 3)")
    antigo = "080002/000006/2023"                                    # até 2023 a OB da nossa cópia vem sem processo: ausência não prova nada
    for p, pr in ((sinal, 33), (pago, 33), (sem, 33), (fraco, 40), (dono, 6), (antigo, 33)):
        fila.enfileirar(con, "periciar", f"periciar:{p}", {"processo": p}, prioridade=pr)
    assert PU.pericia_por_rendimento(con, {pago, fraco}, esquema_tmp) == 2
    assert [_pr(con, f"periciar:{p}") for p in (sinal, pago, sem, fraco, dono, antigo)] == [29, 33, 42, 40, 6, 33]
    assert PU.pericia_por_rendimento(con, set(), esquema_tmp) == 0                      # sem leitura de OB, ninguém recua
    assert PU.pericia_por_rendimento(con, {pago, fraco, sem}, esquema_tmp) == 1                         # a OB apareceu: volta ao lugar
    assert _pr(con, f"periciar:{sem}") == PU.prioridades_base()["periciar"]


def test_contrato_pago_no_processo_da_fatura_conta_como_pago():
    import sqlite3
    f = sqlite3.connect(":memory:")
    f.executescript("""CREATE TABLE ob_orcamentaria_siafe(numero_ob, ug_emitente, nl, processo, valor, status, status_envio, tipo, tipo_ob, finalidade, data_emissao, tipo_regularizacao, gd);
        CREATE TABLE ne_siafe(numero, ug_emitente, processo); CREATE TABLE nl_siafe(numero, ug_emitente, ne);
        INSERT INTO ne_siafe VALUES ('2025NE1', '294200', 'SEI-080002/000996/2024'), ('2025NE2', '294200', 'SEI-080002/000997/2024');
        INSERT INTO nl_siafe VALUES ('2025NL1', '294200', '2025NE1'), ('2025NL2', '180100', '2025NE2');
        INSERT INTO ob_orcamentaria_siafe(numero_ob, ug_emitente, nl, processo, valor, status, status_envio, tipo_ob, data_emissao) VALUES
          ('2025OB1', '294200', '2025NL1', 'SEI-080002/019020/2025', 10.0, 'Contabilizado', 'Enviado', 'Orçamentária', '07/08/2025'),
          ('2025OB2', '180100', '2025NL2', 'SEI-080002/019021/2025', 10.0, 'Contabilizado', 'Enviado', 'Orçamentária', '07/08/2025');""")
    r = PU.pagos_em_outro_processo(f)
    assert "080002/000996/2024" in r and "080002/000997/2024" not in r      # empenho de mesmo número em outra UG não liga
