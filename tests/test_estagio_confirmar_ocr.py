# -*- coding: utf-8 -*-
"""E6 `confirmar_ocr` (O3.4): número do OCR só vira confirmado com NÍVEL A (leitura independente, SIAFE do mesmo
processo, código de barras decodificado); fonte abaixo de A (outro documento) não confirma; documento confirmado só
com todos; números só das páginas LIDAS por OCR; idempotência; efeito que pega confirmação sem a fonte. Fontes FALSAS."""
from compliance_agent.aplicacao.estagios import confirmar_ocr as C
from compliance_agent.aplicacao.estagios import estagio_de
from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.nfe_verifica import digito_verificador
from tests.fluxo_pg import DSN, precisa_pg
from tests.test_estagio_ocr import Falso
from tests.test_estagio_texto import PROC, ctx, pdf_de, pg, rodar_e4  # noqa: F401 — fixture do esquema temporário

LIDO = "Empresa CNPJ 11.222.333/0001-81 — total R$ 1.234,56 em 10/11/2026"


class FontesFalsas:
    def __init__(self, leitura="", siafe=None, barras=None):
        self.l, self.s, self.b = leitura, siafe or {}, barras

    def leitura(self, pdf, paginas, motores):
        return {"leitura:tesseract": self.l} if self.l else {}

    def barras(self, pdf, paginas):
        if self.b is None:
            return {"disponivel": False, "motivo": "teste", "textos": [], "chaves": []}
        return {"disponivel": True, "textos": self.b, "chaves": sorted(C.chaves_de_barras(self.b))}

    def siafe(self, processo):
        return {"disponivel": True, "chaves": {k: sorted(v) for k, v in self.s.items()}}

    def recorte(self, pdf, e5, numeros):
        return list(getattr(self, "rec", []))

    def completar(self, pdf, e5, recortes, faltam):
        return recortes

    def correcoes(self, pdf, e5, recortes, faltam):
        return []


def _chave_nfe(cnpj: str, numero: str) -> str:
    base = "33" + "2611" + cnpj + "55" + "001" + numero.zfill(9) + "1" + "12345678"
    return base + str(digito_verificador(base))


def test_nivel_a_e_decisao_sem_fonte_b():
    assert C.nivel_a("leitura:tesseract") and C.nivel_a("siafe_ob") and C.nivel_a("barras")
    assert not C.nivel_a("documento_3") and not C.nivel_a(None)
    nums = [{"tipo": "cnpj", "norma": "11222333000181", "literal": "x", "pagina": 1}]
    # o legado aceitava "outro documento do processo": aqui não entra, então fica a conferir
    assert C.decidir(nums, {}, {})[0]["estado"] == C.A_CONFERIR
    assert C.decidir(nums, {}, {"siafe_ob": {("cnpj", "11222333000181")}})[0]["fonte"] == "siafe_ob"


def test_codigo_de_barras_decodificado_da_cnpj_e_nf():
    ch = _chave_nfe("11222333000181", "4321")
    assert C.chaves_de_barras([ch]) == {("cnpj", "11222333000181"), ("nf", "4321")}
    assert C.chaves_de_barras([ch[:-1] + str((int(ch[-1]) + 1) % 10)]) == set()   # DV errado não vale
    assert estagio_de("confirmar_ocr:x") is C.ESTAGIO


def _preparar(nome, tmp_path, monkeypatch, texto=LIDO):
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa", "escaneada"])        # o nativo também tem CNPJ/valor: não conta
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    monkeypatch.setattr(O, "obter_executores", lambda no: (Falso("rapidocr", {2: texto}), None))
    pl = {"processo": PROC, "doc_id": "sei:111", "sha256": sha, "arquivo": str(pdf), "dsn": DSN, "esquema": nome,
          "raiz_texto": str(tmp_path / "texto")}
    r = O._handler(pl, ctx("ocr", "sei:111", sha))
    assert O._efeito(pl, ctx("ocr", "sei:111", sha), r)
    return pl, sha


def _regra_velha(con):
    """O documento foi decidido por regra anterior: a rodada seguinte lê tudo de novo mesmo sem a 4ª leitura no nó."""
    con.execute("UPDATE ocr_conferencia SET fontes = jsonb_set(fontes, '{regra}', '\"r1\"')")


def _e6(pl, sha, fontes, monkeypatch, ficha=1):
    monkeypatch.setattr(C, "obter_fontes", lambda: fontes)
    c = ctx("confirmar_ocr", "sei:111", sha, ficha)
    r = C._handler(pl, c)
    return r, C._efeito(pl, c, r)


@precisa_pg
def test_so_nivel_a_confirma_e_documento_so_com_todos(pg, tmp_path, monkeypatch):  # noqa: F811
    con, nome = pg
    pl, sha = _preparar(nome, tmp_path, monkeypatch)
    r, ok = _e6(pl, sha, FontesFalsas(leitura="total R$ 1.234,56"), monkeypatch)
    assert ok, r.efeito["conferencia"]
    assert r.efeito["estado"] == C.A_CONFERIR and r.efeito["numeros"] == 3 and r.efeito["confirmados"] == 1
    est = dict(con.execute("SELECT tipo, estado FROM ocr_numero").fetchall())
    assert est == {"valor": "confirmado", "cnpj": "a_conferir", "data": "a_conferir"}
    # SIAFE confirma o CNPJ; leitura independente a data ⇒ todos em nível A ⇒ documento confirmado
    f = FontesFalsas(leitura="total R$ 1.234,56 em 10/11/2026", siafe={"siafe_ob": {("cnpj", "11222333000181")}})
    _regra_velha(con)
    r, ok = _e6(pl, sha, f, monkeypatch, ficha=2)
    assert ok and r.efeito["estado"] == C.CONFIRMADO and r.efeito["por_fonte"] == {"leitura": 2, "siafe_ob": 1}
    assert con.execute("SELECT count(*) FROM ocr_numero").fetchone()[0] == 3          # substituído, não duplicado
    assert con.execute("SELECT count(*) FROM ocr_conferencia").fetchone()[0] == 1


@precisa_pg
def test_e6_guarda_paginas_so_ate_o_orcamento_proprio(pg, tmp_path, monkeypatch):  # noqa: F811
    """16/12/2026: 1,5 GB de páginas por job × 5 jobs no it-campo → o governador matava o maior (31 à quarentena)."""
    import contextlib
    _con, nome = pg
    pl, sha = _preparar(nome, tmp_path, monkeypatch)
    pedidos, original = [], O.rasterizacao_unica

    @contextlib.contextmanager
    def espiar(orcamento=None):
        pedidos.append(orcamento)
        with original(orcamento) as ras:
            yield ras
    monkeypatch.setattr(O, "rasterizacao_unica", espiar)
    r, ok = _e6(pl, sha, FontesFalsas(leitura="total R$ 1.234,56"), monkeypatch)
    assert ok and pedidos == [C.ORCAMENTO_RASTER_E6]
    assert C.ORCAMENTO_RASTER_E6 <= 512 << 20 < O.ORCAMENTO_RASTER


@precisa_pg
def test_barras_confirma_cnpj_e_efeito_pega_confirmacao_sem_fonte(pg, tmp_path, monkeypatch):  # noqa: F811
    con, nome = pg
    pl, sha = _preparar(nome, tmp_path, monkeypatch, texto="NF-e emitente 11.222.333/0001-81")
    r, ok = _e6(pl, sha, FontesFalsas(barras=[_chave_nfe("11222333000181", "1")]), monkeypatch)
    assert ok and r.efeito["estado"] == C.CONFIRMADO and r.efeito["por_fonte"] == {"barras": 1}
    con.execute("UPDATE ocr_numero SET fonte = 'siafe_ob'")             # "confirmado" por fonte que não o tem
    c = ctx("confirmar_ocr", "sei:111", sha)
    assert not C._efeito(pl, c, r)


# ── O3.6: SIAFE creditado (concordantes + precedência), recorte como fonte de nível A ─────────────────────────────
def test_siafe_concordante_nao_some_atras_da_leitura():
    """A causa do 'SIAFE 0/1.288': o legado creditava a 1ª fonte (a leitura) e o SIAFE, que também tinha o número,
    não aparecia. Agora todas as fontes ficam em `concordantes` e a gravada é a mais forte."""
    nums = [{"tipo": "cnpj", "norma": "11222333000181", "literal": "x", "pagina": 1},
            {"tipo": "valor", "norma": "1234.56", "literal": "1.234,56", "pagina": 1}]
    leituras = {"leitura:tesseract": "CNPJ 11.222.333/0001-81 total 1.234,56"}
    legado = C.P.confirmar_numeros(nums, leituras, {"siafe_ob": {("cnpj", "11222333000181")}}, None)
    assert {d["fonte"] for d in legado} == {"leitura:tesseract"}          # o defeito, medido no legado
    dec = {d["tipo"]: d for d in C.decidir(nums, leituras, {"siafe_ob": {("cnpj", "11222333000181")}})}
    assert dec["cnpj"]["fonte"] == "siafe_ob" and dec["cnpj"]["concordantes"] == ["siafe_ob", "leitura:tesseract"]
    assert dec["valor"]["fonte"] == "leitura:tesseract" and dec["valor"]["concordantes"] == ["leitura:tesseract"]
    ext = {"barras": {("cnpj", "11222333000181")}, "recorte:rapidocr@x": {("cnpj", "11222333000181")}}
    d = C.decidir(nums[:1], leituras, ext | {"siafe_ob": {("cnpj", "11222333000181")}})[0]
    assert d["concordantes"] == ["barras", "siafe_ob", "recorte:rapidocr@x", "leitura:tesseract"]
    assert C.nivel_a("recorte:rapidocr@x")


def test_siafe_chave_do_processo_pela_tag_do_acervo():
    """A tag do acervo (`030001_087722_2024`) e o número SEI dão a MESMA chave do join com o SIAFE."""
    from compliance_agent.ob_processo import chave_processo
    assert chave_processo("030001_087722_2024") == chave_processo("SEI-030001/087722/2024") == "030001/87722/2024"


@precisa_pg
def test_recorte_confirma_e_efeito_rederiva_do_texto(pg, tmp_path, monkeypatch):  # noqa: F811
    import json
    con, nome = pg
    pl, sha = _preparar(nome, tmp_path, monkeypatch, texto="emitente 11.222.333/0001-81")
    f = FontesFalsas(siafe={"siafe_ob": {("cnpj", "11222333000181")}})
    f.rec = [{"tipo": "cnpj", "norma": "11222333000181", "pagina": 2, "estado": "confere", "motor": "rapidocr@t",
              "bbox": [1, 2, 3, 4], "texto": "11.222.333/0001-81"}]
    r, ok = _e6(pl, sha, f, monkeypatch)
    assert ok, r.efeito["conferencia"]
    assert r.efeito["por_fonte"] == {"siafe_ob": 1} and r.efeito["por_fonte_concordante"] == {"siafe_ob": 1,
                                                                                              "recorte": 1}
    # recorte "confere" sem o número no texto guardado não conta (o efeito re-deriva do texto, não do estado)
    arq = T.caminho_lateral(PROC, "sei:111", sha, "e6", tmp_path / "texto")
    d = json.loads(arq.read_text(encoding="utf-8"))
    d["recortes"][0]["texto"] = "ilegível"
    T.gravar_lateral(arq, d)
    con.execute("UPDATE ocr_conferencia SET fontes = jsonb_set(fontes, '{lateral_sha}', to_jsonb(%s::text))",
                (T.ler_lateral(arq)[1],))
    c = C.conferir(con, r.efeito)
    assert not c["ok"] and not c["concordantes_na_fonte"] and c["confirmado_na_fonte"]


def test_barras_usa_todos_os_decodificadores_a_300dpi(tmp_path, monkeypatch):
    """O3.6: a união dos decodificadores (zxing-cpp + pyzbar) a 300 dpi; sem nenhum, indisponível declarado."""
    ch = _chave_nfe("11222333000181", "4321")
    pdf = pdf_de(tmp_path / "nf.pdf", ["escaneada"])
    vistos = []
    monkeypatch.setattr(C, "_decodificadores", lambda: [("a", lambda img: vistos.append(img.shape) or [ch]),
                                                       ("b", lambda img: [ch, "http://qr"])])
    r = C.barras(pdf, [1])
    assert r["disponivel"] and r["textos"] == [ch, "http://qr"] and r["dpi"] == 300
    assert r["chaves"] == [("cnpj", "11222333000181"), ("nf", "4321")] and len(vistos[0]) == 2   # cinza
    assert abs(vistos[0][0] - 842 * 300 / 72) <= 2                                   # 300 dpi
    monkeypatch.setattr(C, "_decodificadores", lambda: [])
    assert C.barras(pdf, [1])["disponivel"] is False


def test_leitura_independente_por_pagina_nunca_a_mesma_familia(monkeypatch, tmp_path):
    """O3.6: com páginas de motores diferentes (Surya + Tesseract, a volta), a página do Tesseract é relida pelo
    RapidOCR e só as outras pelo Tesseract — antes o Tesseract relia TODAS e confirmava a si mesmo."""
    pedidas = {}

    class CPU:
        def motor(self):
            return "rapidocr@t"

        def ler(self, pdf, paginas):
            pedidas["rapidocr"] = list(paginas)
            return {n: O.Leitura(f"rapid p{n}") for n in paginas}

    monkeypatch.setattr(O, "ExecutorCPU", CPU)
    monkeypatch.setattr(C.P, "ler_pdf", lambda pdf, pags, max_paginas, raster=None: pedidas.setdefault("tesseract", list(pags))
                        and {"leituras": {"tesseract": "tess"}})
    r = C.leitura_independente(tmp_path / "x.pdf", [1, 2, 3], {1: "surya@a", 2: "tesseract@b", 3: "rapidocr@c"})
    assert pedidas == {"rapidocr": [2], "tesseract": [1, 3]}
    assert r == {"leitura:rapidocr@t": "rapid p2", "leitura:tesseract": "tess"}


def test_caminho_do_legado_segue_do_e6_para_o_e7():
    # 4/12/2026: sem o `rel` no evento do E6, o E7 do item legado ia à quarentena («sem aquisição no PG»)
    from compliance_agent.aplicacao.estagios import confirmar_ocr as C
    assert C.caminho_do_legado({"rel": "integra_x/001.pdf", "sha256": "a"}) == {"rel": "integra_x/001.pdf"}
    assert C.caminho_do_legado({"arquivo": "data/x.pdf"}) == {"arquivo": "data/x.pdf"}
    assert C.caminho_do_legado({"sha256": "a"}) == {}


def test_entrega_crua_do_legado_fora_do_itcampo_espera_em_vez_de_ir_a_quarentena(monkeypatch, tmp_path):
    # 4/12/2026: 287 E6 na quarentena — a entrega crua só existe no HD do it-campo; na VM-2 é espera, não falha
    import pytest
    from compliance_agent.fluxo.fila import Adiado
    monkeypatch.setattr(C.O, "raizes_legado", lambda: [tmp_path])
    with pytest.raises(Adiado):
        C.e5_legado("integra_x/001.pdf", no="vm2")
    with pytest.raises(RuntimeError):
        C.e5_legado("integra_x/001.pdf", no="itcampo")
    (tmp_path / "integra_x").mkdir()
    (tmp_path / "integra_x" / "001.ocr_gpu.txt").write_text("[página 1]\nR$ 1.234,56 pagos", encoding="utf-8")
    assert C.e5_legado("integra_x/001.pdf", no="vm2")["paginas"]


def test_pdf_para_os_numeros_fora_do_itcampo_tambem_espera(monkeypatch):
    # 9/12/2026: a 2ª busca do PDF (a das páginas com número) não passava o nó; 20 E6 na VM-2 foram à quarentena com
    # «PDF não está em nenhuma raiz nem na porta única (HD desligado?)» em vez de esperar o it-campo
    import pytest
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    from compliance_agent.fluxo.fila import Adiado

    class _Con:
        def close(self):
            pass
    chamadas = []

    def _localizar(con, processo, doc_id, sha, payload, no=None):
        chamadas.append(no)
        raise Adiado("PDF só no HD do it-campo")
    monkeypatch.setattr(C.T, "alvo_do", lambda payload, ctx: ("300001/003004/2026", "135530824", "abc"))
    monkeypatch.setattr(C.T, "conectar", lambda *a: _Con())
    monkeypatch.setattr(BO, "no_atual", lambda: "vm2")
    monkeypatch.setattr(C.T, "ler_lateral", lambda caminho: ({"paginas": [], "texto_sha": "t"}, ""))
    monkeypatch.setattr(C, "_esperar_4a_leitura", lambda *a: None)
    monkeypatch.setattr(C, "numeros_do_ocr", lambda e5: [{"pagina": 1, "motor": "surya"}])
    monkeypatch.setattr(C, "obter_fontes", lambda: object())
    monkeypatch.setattr(C.O, "localizar_pdf", _localizar)
    with pytest.raises(Adiado):
        C._handler({"rel": "integra_300001_003004_2026/032.pdf"}, None)
    assert chamadas == ["vm2"]


@precisa_pg
def test_leitura_ja_guardada_redecide_sem_abrir_a_imagem(pg, tmp_path, monkeypatch):  # noqa: F811
    """23/12/2026: 2.102 documentos esperavam reler imagem (3 a 20 min cada) só porque a regra de extração mudou."""
    _con, nome = pg
    pl, sha = _preparar(nome, tmp_path, monkeypatch, texto="em 21/05/2026,12:54 total R$ 1.234,56")
    completa = FontesFalsas(leitura="total R$ 1.234,56 em 21/05/2026")
    original = C.P._data_com_hora
    monkeypatch.setattr(C.P, "_data_com_hora", lambda t, m: False)                 # a regra velha: 2026,12 é «valor»
    r, ok = _e6(pl, sha, completa, monkeypatch)
    assert ok and r.efeito["estado"] == C.A_CONFERIR and r.efeito["a_conferir"] == 1
    monkeypatch.setattr(C.P, "_data_com_hora", original)

    class Proibida(FontesFalsas):
        def leitura(self, *a):
            raise AssertionError("releu a imagem")
        barras = recorte = siafe = leitura
    r, ok = _e6(pl, sha, Proibida(), monkeypatch, ficha=2)
    assert ok and r.efeito["estado"] == C.CONFIRMADO and r.efeito["numeros"] == 2


@precisa_pg
def test_leitura_guardada_incompleta_le_tudo_de_novo(pg, tmp_path, monkeypatch):  # noqa: F811
    _con, nome = pg
    pl, sha = _preparar(nome, tmp_path, monkeypatch, texto="total R$ 1.234,56")
    r, ok = _e6(pl, sha, FontesFalsas(leitura="ilegível"), monkeypatch)
    assert ok and r.efeito["estado"] == C.A_CONFERIR
    _regra_velha(_con)
    r, ok = _e6(pl, sha, FontesFalsas(leitura="total R$ 1.234,56"), monkeypatch, ficha=2)
    assert ok and r.efeito["estado"] == C.CONFIRMADO


class Folha:
    """Leitor de folha falso: devolve o mesmo texto para toda faixa e conta as chamadas."""
    familia = "visao"

    def __init__(self, nome, texto):
        self.nome, self.texto, self.faixas = nome, texto, 0

    def motor(self):
        return self.nome

    def ler_folha(self, recortes):
        self.faixas += len(recortes)
        yield {s: self.texto for s in recortes}


class ComFolha(FontesFalsas):
    """Leitura e recorte falsos; completar e corrigir são os de verdade, sobre a imagem do PDF."""
    def __init__(self, um, dois, rec):
        super().__init__(leitura="nada legível")
        self.um, self.dois, self.rec = um, dois, rec

    def completar(self, pdf, e5, recortes, faltam):
        return C.R.completar_visao(pdf, e5, recortes, faltam, self.um)

    def correcoes(self, pdf, e5, recortes, faltam):
        return C.R.correcoes(pdf, e5, recortes, faltam, self.dois)


def _com_linha(nome, tmp_path, monkeypatch, texto):
    """E5 cuja linha lida tem a bbox do texto (o Falso do E5 põe uma bbox de 2 px)."""
    monkeypatch.setattr(C, "_esperar_cota", lambda: None)      # o PG de teste não tem medição da cota: ia esperar
    ler = Falso.ler
    monkeypatch.setattr(Falso, "ler", lambda self, pdf, pags: {
        n: O.Leitura(le.texto, [{"texto": le.texto, "bbox": [10, 10, 80, 60], "conf": 0.9}], 100, 200)
        for n, le in ler(self, pdf, pags).items()})
    return _preparar(nome, tmp_path, monkeypatch, texto=texto)


SEM_4A = [{"tipo": "data", "norma": "2028-06-09", "pagina": 2, "estado": "nao_confere", "motor": "tesseract@x",
           "texto": "09/08/2028"},
          {"tipo": "data", "norma": "2028-06-09", "pagina": 2, "estado": "sem_leitor", "familia_pedida": "visao", "passo": 4}]


@precisa_pg
def test_so_a_quarta_leitura_e_feita_e_o_erro_provado_e_corrigido(pg, tmp_path, monkeypatch):  # noqa: F811
    """Caso real 180001/000198/2024: o PP-OCR leu 2028 numa data de 2026; o processo ficava barrado para sempre."""
    con, nome = pg
    pl, sha = _com_linha(nome, tmp_path, monkeypatch, "Emissão 09/06/2028")
    antigo = con.execute("SELECT saida_sha FROM transformacao WHERE tipo = 'ocr'").fetchone()[0]
    r, ok = _e6(pl, sha, ComFolha(None, Folha("opus", ""), SEM_4A), monkeypatch)
    assert ok and r.efeito["estado"] == C.A_CONFERIR and "corrigidos" not in r.efeito
    monkeypatch.setenv("JFN_OCR_VISAO_ASSINATURA", "1")
    um, dois = Folha("sonnet", "09/06/2026 11:06:31"), Folha("opus", "09/06/2026 11:06:31")
    f = ComFolha(um, dois, None)
    f.recorte = f.leitura = f.barras = lambda *a: (_ for _ in ()).throw(AssertionError("releu o que já tinha lido"))
    r, ok = _e6(pl, sha, f, monkeypatch, ficha=2)
    assert ok, r.efeito["conferencia"]
    assert (um.faixas, dois.faixas) == (1, 1) and r.efeito["estado"] == C.CONFIRMADO and r.efeito["corrigidos"] == 1
    assert con.execute("SELECT norma, estado, nivel FROM ocr_numero").fetchall() == [("2026-06-09", "confirmado", "A")]
    e5 = T.ler_lateral(T.caminho_lateral(PROC, "sei:111", sha, "e5", tmp_path / "texto"))[0]
    assert "09/06/2026" in e5["texto_composto"] and "2028" not in e5["texto_composto"]
    assert e5["texto_sha_original"] == antigo and e5["correcoes"][0]["de"] == "09/06/2028"
    vale = T.transformacao_de(con, PROC, "sei:111", "ocr", sha)["saida_sha"]
    assert vale == e5["texto_sha"] == r.efeito["texto_sha"] != antigo                     # a original segue no histórico
    assert con.execute("SELECT count(*) FROM transformacao WHERE tipo = 'ocr'").fetchone()[0] == 2


@precisa_pg
def test_duas_leituras_que_discordam_nao_corrigem(pg, tmp_path, monkeypatch):  # noqa: F811
    con, nome = pg
    monkeypatch.setenv("JFN_OCR_VISAO_ASSINATURA", "1")
    for i, (t1, t2) in enumerate((("09/06/2026", "09/05/2026"), ("09/06/2026", ""), ("09/06/2026 e 10/06/2026", "09/06/2026"),
                                  ("09/06/202?", "09/06/2026"))):
        d = tmp_path / str(i)
        d.mkdir()
        con.execute("TRUNCATE transformacao, versoes, ocr_numero, ocr_conferencia CASCADE")
        pl, sha = _com_linha(nome, d, monkeypatch, "Emissão 09/06/2028")
        r, ok = _e6(pl, sha, ComFolha(Folha("s", t1), Folha("o", t2), [SEM_4A[0], SEM_4A[1] | {
            "estado": "nao_confere", "texto": t1, "motor": "s"}]), monkeypatch)
        assert ok and r.efeito["estado"] == C.A_CONFERIR and "corrigidos" not in r.efeito, (t1, t2)


def test_nao_corrige_onde_ha_duvida_do_que_trocar(monkeypatch):
    import numpy as np
    monkeypatch.setattr(O, "_imagens", lambda pdf, pags: ((n, np.full((200, 400, 3), 255, "uint8"), 1, 1) for n in pags))
    rec = [{"tipo": "data", "norma": "2028-06-09", "pagina": 1, "estado": "nao_confere", "motor": "s", "passo": 4,
            "texto": "09/06/2026"}]
    faltam = {("data", "2028-06-09")}

    def e5(texto, *linhas):
        return {"paginas": {"1": {"texto": texto, "linhas": [{"texto": t, "bbox": [10, 20 * i + 5, 200, 20 * i + 25]}
                                                              for i, t in enumerate(linhas)]}}}
    certo = C.R.correcoes(None, e5("em 09/06/2028", "em 09/06/2028"), rec, faltam, Folha("o", "09/06/2026"))
    assert [(x["de"], x["para"]) for x in certo] == [("09/06/2028", "09/06/2026")]
    for doc in (e5("09/06/2028 a 09/06/2028", "09/06/2028", "09/06/2028"),            # duas vezes na página
                e5("09/06/2028 a 10/06/2028", "09/06/2028 a 10/06/2028")):            # duas datas na linha
        assert C.R.correcoes(None, doc, rec, faltam, Folha("o", "09/06/2026")) == []


def test_leitura_cortada_ou_de_outro_numero_nao_corrige(monkeypatch):
    """24/12/2026, dos autos: «071.83» lido pelos dois virou 71,83 no lugar de 971,83; e a data tirada de dentro do processo
    E-12/001/11/2015 foi trocada pela data que estava ao lado."""
    import numpy as np
    monkeypatch.setattr(O, "_imagens", lambda pdf, pags: ((n, np.full((200, 400, 3), 255, "uint8"), 1, 1) for n in pags))

    def corrige(tipo, norma, linha, lido, lido2=None):
        pag = {"texto": linha, "linhas": [{"texto": linha, "bbox": [10, 5, 200, 25]}]}
        rec = [{"tipo": tipo, "norma": norma, "pagina": 1, "estado": "nao_confere", "motor": "s", "passo": 4, "texto": lido}]
        return C.R.correcoes(None, {"paginas": {"1": pag}}, rec, {(tipo, norma)}, Folha("o", lido2 or lido))
    assert len(corrige("valor", "3407.09", "3.407,09", "3.407,08")) == 1
    assert corrige("valor", "971.83", "971,83", "071,83") == []
    assert corrige("data", "2015-11-01", "DE 3l/O3 PROC 01/11/2015", "DE 31/03/2015 PROC. E-12/001/11/2015") == []
    assert corrige("data", "2015-11-01", "DE 3l/O3 PROC 01/11/2015", "DE 31/03/2015", "31/03/2015 E-12/001/11/2015") == []


def test_assinatura_contida_faz_o_ocr_esperar_e_nao_le_com_menos_fontes(monkeypatch):
    """23/12/2026: com a cota parada pelo dono, o it-campo seguiu lendo recortes pela assinatura (a trava do motor lê um
    arquivo que só existe na VM-1). Aqui vale a medição do PG, e o documento espera sem gastar tentativa."""
    import pytest

    from compliance_agent.fluxo import fila, ritmo

    class Con:
        def close(self):
            pass
    consultas = []
    monkeypatch.setattr(fila, "conectar", lambda *a, **k: Con())
    monkeypatch.setattr(ritmo, "motivo", lambda con, tarefa: consultas.append(tarefa) or "teto do dono")
    monkeypatch.setenv("JFN_OCR_VISAO_ASSINATURA", "0")
    C._esperar_cota()                                        # nó sem a 4ª leitura: nem consulta o PG
    assert consultas == []
    monkeypatch.setenv("JFN_OCR_VISAO_ASSINATURA", "1")
    with pytest.raises(fila.Adiado, match="teto do dono") as e:
        C._esperar_cota()
    assert e.value.reabre_em is not None and consultas == ["ocr_visao"]
    monkeypatch.setattr(ritmo, "motivo", lambda con, tarefa: None)
    C._esperar_cota()                                        # liberada: segue


def test_contrato_nf_e_pedaco_de_data_ou_cpf_conferem_pelo_recorte():
    """24/12/2026: contrato/ata/NF não tinham recorte e prendiam 749 documentos; «02,04» era a data 02/04/26."""
    R = C.R
    assert R.confirma("contrato", "12/2019", "DE GESTÃO N° 012/2019") and not R.confirma("contrato", "12/2019", "Nº 112/2019")
    assert R.confirma("ata", "7/2025", "ARP 07/25") and not R.confirma("contrato", "15/2022", "15/2023")
    assert R.confirma("nf", "58181", "Nº 58.181 série 1") and not R.confirma("nf", "58181", "158181") and not R.confirma("nf", "28", "28")
    assert R.confirma("valor", "2.04", "em 02/04/26") and not R.confirma("valor", "2.04", "em 02/05/26")
    assert R.confirma("valor", "111222.33", "Cpf.: 111. 222.333-44") and not R.confirma("valor", "7.33", "Cpf.: 111.222.333-44")
    pg = {"linhas": [{"bbox": [1, 2, 30, 40], "texto": "nº 006/2026 firmado"}]}
    assert R.linhas_com(pg, "contrato", "6/2026") == [[1.0, 2.0, 30.0, 40.0]] and R.linhas_com(pg, "nf", "6") == []


def test_numero_sem_4a_leitura_ganha_a_dele_ao_completar(monkeypatch):
    import numpy as np
    monkeypatch.setattr(C.R.O, "_imagens", lambda pdf, pgs: iter([(pgs[0], np.zeros((200, 400, 3), dtype="uint8"), 0, 0)]))

    class Folha:
        familia = "visao"

        def motor(self):
            return "folha"

        def ler_folha(self, recortes):
            yield {s: "Contrato nº 15/2022" for s in recortes}
    e5 = {"paginas": {"1": {"linhas": [{"bbox": [10, 10, 200, 40], "texto": "15/2022"}]}}}
    out = C.R.completar_visao(None, e5, [], {("contrato", "15/2022")}, Folha())
    assert [(r["estado"], r["passo"]) for r in out] == [("confere", 4)]
    assert C.R.chaves_confirmadas(out) == {"recorte:folha": {("contrato", "15/2022")}}
