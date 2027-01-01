# -*- coding: utf-8 -*-
"""E5 `ocr` (O3.4): OCR SÓ onde está vazio (página nativa nunca é lida; o carimbo nativo da página escaneada fica,
inteiro e primeiro), VAZIO NÃO É FEITO (sem 2º motor: nada no PG e efeito falha; com 2º motor de outra família:
`vazia_conferida`), erro de inferência é erro, bbox e motor@versão no lateral, idempotência no PG, escolha do
executor (GPU só no it-campo; volta CPU) e a migração das filas legadas (plano puro + replay num esquema temporário
do fluxo, idempotente, 0 perda). Executores FALSOS: nenhum OCR de verdade roda aqui."""
import dataclasses
from pathlib import Path

import pytest

from compliance_agent.aplicacao.estagios import ErroPermanente, estagio_de
from compliance_agent.aplicacao.estagios import ocr as O
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.aplicacao.estagios import texto_ocr_legado as L
from compliance_agent.fluxo.fila import Adiado
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures do fluxo temporário
from tests.test_estagio_texto import PROC, ctx, pdf_de, pg, rodar_e4  # noqa: F401 — fixture do esquema temporário


class Falso:
    def __init__(self, familia, textos=None, erro=False):
        self.familia, self.textos, self.erro, self.pedidas = familia, textos or {}, erro, []

    def motor(self):
        return f"{self.familia}@teste"

    def ler(self, pdf, paginas):
        self.pedidas.append(list(paginas))
        if self.erro:
            raise O.ErroInferencia("bloco com erro de inferência")
        return {n: O.Leitura(self.textos.get(n, ""), [{"texto": "x", "bbox": [1, 2, 3, 4], "conf": 0.9}]
                             if self.textos.get(n) else [], 100, 200) for n in paginas}


def _e4(tmp_path, paginas):
    pdf = pdf_de(tmp_path / "001.pdf", paginas)
    return pdf, T.extrair(pdf)


# ── puro ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_ocr_nao_substitui_texto_existente(tmp_path):
    pdf, e4 = _e4(tmp_path, ["nativa", ("escaneada", "Pag 2"), "branca"])
    g = Falso("gpu", {1: "LIXO QUE NÃO PODE ENTRAR", 2: "Valor total R$ 9.999,00"})
    r = O.ocr_documento(pdf, e4, g, None)
    assert g.pedidas == [[2]]                                          # só a escaneada; nativa e branca nunca
    pags = r["texto_composto"].split(T.QUEBRA)
    assert pags[0] == e4["paginas"][0]["texto"]                         # nativa intacta
    assert pags[1].startswith("Pag 2") and pags[1].endswith("R$ 9.999,00")   # carimbo nativo primeiro, OCR depois
    assert "LIXO" not in r["texto_composto"] and r["paginas"]["2"]["linhas"][0]["bbox"] == [1, 2, 3, 4]
    assert r["paginas"]["2"]["motor"] == "gpu@teste"


def test_vazio_nao_e_feito_sem_segundo_motor(tmp_path):
    pdf, e4 = _e4(tmp_path, ["escaneada"])
    r = O.ocr_documento(pdf, e4, Falso("rapidocr"), None)
    assert r["pendentes"] == [1] and r["paginas"]["1"]["estado"] == O.VAZIA_PENDENTE


def test_vazio_conferido_por_outra_familia_e_resgate_do_segundo(tmp_path):
    pdf, e4 = _e4(tmp_path, ["escaneada", "escaneada"])
    segundo = Falso("tesseract", {2: "NOTA FISCAL 123"})
    r = O.ocr_documento(pdf, e4, Falso("rapidocr"), segundo)
    assert segundo.pedidas == [[1, 2]] and r["pendentes"] == []
    p1 = dict(r["paginas"]["1"])
    assert len(p1.pop("img_sha")) == 64 and p1.pop("perfil") == T.ESCANEADA           # O3.6: hash + perfil por página
    assert p1 == {"estado": O.VAZIA_CONFERIDA, "motor": "rapidocr@teste", "conferido_por": "tesseract@teste",
                  "texto": "", "linhas": []}
    assert r["paginas"]["2"]["motor"] == "tesseract@teste" and r["paginas"]["2"]["primeiro_vazio"] == "rapidocr@teste"
    # mesma família não confere a si mesma
    assert O.ocr_documento(pdf, e4, Falso("rapidocr"), Falso("rapidocr"))["pendentes"] == [1, 2]


def test_erro_de_inferencia_e_erro_nao_vazio(tmp_path):
    pdf, e4 = _e4(tmp_path, ["escaneada"])
    with pytest.raises(O.ErroInferencia):
        O.ocr_documento(pdf, e4, Falso("gpu", erro=True), Falso("rapidocr"))
    with pytest.raises(ErroPermanente):                                 # sem página escaneada: nada a fazer
        O.ocr_documento(pdf, T.extrair(pdf_de(tmp_path / "n.pdf", ["nativa"])), Falso("gpu"), None)


def test_escolha_do_executor_e_volta_cpu(monkeypatch):
    monkeypatch.delenv(O.ENV_EXECUTOR, raising=False)
    # 27/11/2026: isolado do ambiente — no it-campo o servidor PP-OCRv6 real responde e o teste dependia da máquina
    monkeypatch.setattr(O, "_ppocrv6_disponivel", lambda: True)
    p, s = O.escolher("itcampo")
    assert isinstance(p, O.ExecutorPPOCRv6) and isinstance(s, O.ExecutorCPU)      # PP-OCRv6 primeiro no it-campo
    monkeypatch.setattr(O, "_ppocrv6_disponivel", lambda: False)
    with pytest.raises(Adiado) as e:                                   # religando: espera, sem gastar tentativa nem cair no Surya
        O.escolher("itcampo")
    assert e.value.reabre_em is not None
    p, s = O.escolher("vm2")
    assert isinstance(p, O.ExecutorCPU) and isinstance(s, O.ExecutorTesseract)
    monkeypatch.setenv(O.ENV_EXECUTOR, "cpu")                          # it-campo forçado à CPU (ensaio)
    assert isinstance(O.escolher("itcampo")[0], O.ExecutorCPU)
    assert estagio_de("ocr:x") is O.ESTAGIO and O.ESTAGIO.recursos == ["gpu"]  # = estagios.E5 do yaml (a volta à CPU é do yaml)
    assert O.ESTAGIO.volta["nos"] == ["vm3", "vm2"] and O.NOS == ["itcampo"]


def test_plano_da_migracao_legada():
    f = {"fila_gpu": ["integra_270006_000236_2026/001.pdf", "integra_270006_000236_2026/002.pdf"],
         "reserva": {"integra_270006_000236_2026/003.pdf": {"estado": "reservado", "em": "2026-11-20 10:00:00"},
                     "integra_270006_000236_2026/004.pdf": {"estado": "entregue", "em": "2026-11-20 10:00:00"}},
         "aplicado": [{"tag": "270006_000236_2026", "i": 2, "acao": "preenchido", "em": "2026-11-20 11:00:00"},
                      {"tag": "270006_000236_2026", "i": 5, "acao": "descartado_sem_texto", "em": "2026-11-20"}],
         "conferir": [], "ia_conferencia": [
             {"tag": "270006_000236_2026", "i": 2, "tipo": "valor", "norma": "1.00", "estado": "a_conferir",
              "em": "2026-11-21"}], "confirmacao": [], "frio": [], "hd": {}, "listagem": {}}
    proc = {"270006_000236_2026": PROC}
    docs = {(PROC, 1): "sei:1", (PROC, 2): "sei:2"}
    pl = L.planejar(f, proc, docs, "2026-10-25")
    assert sorted(pl["jobs"]) == sorted([
        f"ocr:{PROC}|sei:1|legado", f"ocr:{PROC}|pos:3|legado", f"ocr:{PROC}|pos:4|legado",   # entregue sem aplicar
        f"ocr:{PROC}|pos:5|legado",                                     # descartado vazio volta ao E5
        f"confirmar_ocr:{PROC}|sei:2|legado"])
    assert "legado/fila_gpu_ja_aplicado|integra_270006_000236_2026/002.pdf" in pl["feitos"]
    assert pl["jobs"][f"ocr:{PROC}|pos:3|legado"]["payload"]["sem_identidade"] is True
    assert pl["jobs"][f"ocr:{PROC}|sei:1|legado"]["payload"]["estagio"] == "E5"


@precisa_pg
def test_migracao_aplicada_e_idempotente_e_sem_perda(con):  # noqa: F811
    f = {"fila_gpu": ["integra_270006_000236_2026/001.pdf"], "reserva": {}, "aplicado": [
        {"tag": "270006_000236_2026", "i": 2, "acao": "substituido", "em": "2026-11-20"}], "conferir": [],
         "ia_conferencia": [], "confirmacao": [], "frio": [], "hd": {}, "listagem": {}}
    pl = L.planejar(f, {}, {}, "2026-10-25")
    assert L.aplicar(con, pl) == {"jobs_novos": 1, "eventos_novos": 1}
    assert L.aplicar(con, pl) == {"jobs_novos": 0, "eventos_novos": 0}
    rec = L.reconferir(con, pl)
    assert rec["perdidos"] == 0 and rec["jobs_por_tipo"] == {"ocr": 1}


# ── PostgreSQL ───────────────────────────────────────────────────────────────────────────────────────────────
def _e5(nome, tmp_path, pdf, sha, executores, monkeypatch, ficha=1):
    monkeypatch.setattr(O, "obter_executores", lambda no: executores)
    c = ctx("ocr", "sei:111", sha, ficha)
    pl = {"processo": PROC, "doc_id": "sei:111", "sha256": sha, "arquivo": str(pdf), "dsn": DSN, "esquema": nome,
          "raiz_texto": str(tmp_path / "texto")}
    r = O._handler(pl, c)
    return r, O._efeito(pl, c, r)


@precisa_pg
def test_e5_grava_so_com_todas_resolvidas_e_vazio_nao_vira_feito(pg, tmp_path, monkeypatch):  # noqa: F811
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa", "escaneada"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("rapidocr"), None), monkeypatch)
    assert not ok and not r.efeito["gravado"] and r.eventos == []
    assert con.execute("SELECT count(*) FROM transformacao WHERE tipo = 'ocr'").fetchone()[0] == 0
    texto = {2: "CNPJ 11.222.333/0001-81 valor R$ 1.234,56"}
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("rapidocr", texto), None), monkeypatch, ficha=2)
    assert ok, r.efeito["conferencia"]
    assert [e["tipo"] for e in r.eventos] == ["texto_novo", "numero_ia"]
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("rapidocr", texto), None), monkeypatch, ficha=3)
    assert ok, r.efeito.get("conferencia")
    assert con.execute("SELECT count(*) FROM transformacao WHERE tipo = 'ocr'").fetchone()[0] == 1
    assert con.execute("SELECT ocr FROM versoes WHERE origem = 'sei:e5'").fetchall() == [("rapidocr@teste",)]


@precisa_pg
def test_e5_refeito_com_lateral_novo_confere_e_folha_em_branco_nao_reprova(pg, tmp_path, monkeypatch):  # noqa: F811
    """23/12/2026: 74 OCR presos. O lateral regravado ficava com o sha antigo no PG; e o texto final igual ao nativo (página
    escaneada em branco, conferida por dois motores) nunca tinha a versão com a origem do E5."""
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa", "escaneada"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("rapidocr", {2: "lido"}), None), monkeypatch)
    assert ok, r.efeito["conferencia"]
    con.execute("UPDATE transformacao SET parametros = parametros || '{\"lateral_sha\": \"antigo\"}' WHERE tipo = 'ocr'")
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("rapidocr", {2: "lido"}), None), monkeypatch, ficha=2)
    assert ok, r.efeito["conferencia"]
    assert con.execute("SELECT count(*) FROM transformacao WHERE tipo = 'ocr'").fetchone()[0] == 1
    # o mesmo texto já registrado DEPOIS por outro motor (207 documentos): a releitura volta a ser a linha mais nova
    con.execute("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, motor, versao_motor, parametros, versao_estagio) "
                "SELECT processo, doc_id, tipo, entrada_sha, saida_sha, 'surya', versao_motor, "
                "parametros || '{\"lateral_sha\": \"do outro\"}', versao_estagio FROM transformacao WHERE tipo = 'ocr'")
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("rapidocr", {2: "lido"}), None), monkeypatch, ficha=3)
    assert ok, r.efeito["conferencia"]
    assert con.execute("SELECT count(*) FROM transformacao WHERE tipo = 'ocr'").fetchone()[0] == 2
    con.execute("UPDATE versoes SET origem = 'sei:e4' WHERE origem = 'sei:e5'")
    assert O._efeito({"dsn": DSN, "esquema": nome}, ctx("ocr", "sei:111", sha), r), r.efeito["conferencia"]
    con.execute("DELETE FROM versoes WHERE hash_de = 'texto' AND sha256 = %s", (r.efeito["texto_sha"],))
    assert not O._efeito({"dsn": DSN, "esquema": nome}, ctx("ocr", "sei:111", sha), r)


@precisa_pg
def test_e5_mesmo_arquivo_em_outro_processo_reusa_a_leitura(pg, tmp_path, monkeypatch):  # noqa: F811
    """01/01/2027: 494 mil páginas da fila eram cópia de outra da própria fila. A cópia não abre o PDF nem usa a placa."""
    con, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa", "escaneada"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    r1, ok = _e5(nome, tmp_path, pdf, sha, (Falso("rapidocr", {2: "CNPJ 11.222.333/0001-81 valor R$ 1.234,56"}), None), monkeypatch)
    assert ok, r1.efeito["conferencia"]
    motor = Falso("rapidocr", {2: "não deveria ler"})
    monkeypatch.setattr(O, "obter_executores", lambda no: (motor, None))
    monkeypatch.setattr(O, "localizar_pdf", lambda *a, **k: (_ for _ in ()).throw(AssertionError("abriu o PDF")))
    pl = {"processo": "080007/019877/2022", "doc_id": "sei:999", "sha256": sha, "dsn": DSN, "esquema": nome, "raiz_texto": str(tmp_path / "texto")}
    c = dataclasses.replace(ctx("ocr", "sei:999", sha, 9), chave=T.chave_job("ocr", "080007/019877/2022", "sei:999", sha))
    r2 = O._handler(pl, c)
    assert O._efeito(pl, c, r2), r2.efeito.get("conferencia")
    assert motor.pedidas == [] and r2.efeito["documento_reusado"] and r2.efeito["texto_sha"] == r1.efeito["texto_sha"]
    assert [e["tipo"] for e in r2.eventos] == ["texto_novo", "numero_ia"] and r2.eventos[0]["chave"] == "080007/019877/2022|sei:999"
    # lateral de origem mexido (sha diferente do gravado no PG) não serve de fonte
    Path(r1.efeito["lateral"]).write_text("{}", encoding="utf-8")
    Path(r2.efeito["lateral"]).write_text("{}", encoding="utf-8")
    assert O.reusar_documento(con, "010101/000001/2026", "sei:1", sha, tmp_path / "texto") is None


@precisa_pg
def test_e5_efeito_pega_nativo_trocado_no_lateral(pg, tmp_path, monkeypatch):  # noqa: F811
    import json
    _, nome = pg
    pdf = pdf_de(tmp_path / "001.pdf", [("escaneada", "Pag 1")])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("gpu", {1: "texto lido"}), None), monkeypatch)
    assert ok
    arq = T.caminho_lateral(PROC, "sei:111", sha, "e5", tmp_path / "texto")
    d = json.loads(arq.read_text(encoding="utf-8"))
    d["texto_composto"] = "texto lido"                                  # OCR por cima do carimbo nativo
    arq.write_text(json.dumps(d), encoding="utf-8")
    c = ctx("ocr", "sei:111", sha)
    assert not O._efeito({"dsn": DSN, "esquema": nome}, c, r)


# ── O3.6: img_sha por página e dedup por hash de imagem ─────────────────────────────────────────────────────────
def _pdf_repetido(caminho, cores):
    """Páginas escaneadas com a imagem de cada cor: cores iguais ⇒ pixels idênticos (página repetida)."""
    import pymupdf as fitz
    doc = fitz.open()
    for cor in cores:
        pg = doc.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), 0)
        pix.set_rect(pix.irect, (cor, cor, cor))
        pg.insert_image(fitz.Rect(20, 20, 580, 800), pixmap=pix)
    doc.save(caminho)
    doc.close()
    return caminho


def test_pagina_repetida_le_uma_vez_e_cache_por_motor(tmp_path):
    pdf = _pdf_repetido(tmp_path / "r.pdf", [200, 150, 200])
    e4 = T.extrair(pdf)
    g = Falso("gpu", {1: "NF 1 total R$ 10,00", 2: "outra página", 3: "NÃO PODE SER LIDA"})
    cache = O.CacheImagem(tmp_path / "dedup")
    r = O.ocr_documento(pdf, e4, g, None, cache)
    assert g.pedidas == [[1, 2]]                                         # a 3 é a mesma imagem da 1
    p = r["paginas"]
    assert p["3"]["texto"] == p["1"]["texto"] and p["3"]["dedup_de"] == {"pagina": 1}
    assert p["1"]["img_sha"] == p["3"]["img_sha"] != p["2"]["img_sha"] and len(p["1"]["img_sha"]) == 64
    assert r["dedup"] == {"paginas": 3, "imagens_distintas": 2, "reusadas": [3]} and r["cache_reusadas"] == []
    # outro documento com a mesma imagem: o MESMO motor não relê; outro motor (ou outra versão) relê
    pdf2 = _pdf_repetido(tmp_path / "s.pdf", [150])
    g2 = Falso("gpu", {1: "não pode ser lida de novo"})
    r2 = O.ocr_documento(pdf2, T.extrair(pdf2), g2, None, cache)
    assert g2.pedidas == [] and r2["paginas"]["1"]["texto"] == "outra página"
    assert r2["cache_reusadas"] == [1] and "dedup_de" not in r2["paginas"]["1"]      # lateral igual com e sem cache
    g3 = Falso("rapidocr", {1: "lida pelo outro motor"})
    assert O.ocr_documento(pdf2, T.extrair(pdf2), g3, None, cache)["paginas"]["1"]["texto"] == "lida pelo outro motor"


def test_cache_viaja_em_lote_e_nao_pagina_a_pagina(tmp_path, monkeypatch):
    """27/12/2026: duas conexões de 7–9 s por página faziam o documento de 90 páginas levar 25 min com a placa parada."""
    from types import SimpleNamespace
    raiz = tmp_path / "sei_texto"
    monkeypatch.setattr(T, "raiz_texto", lambda: raiz)
    monkeypatch.setenv("JFN_NO", "itcampo")
    monkeypatch.setenv("JFN_TEXTO_ESPELHO", "vm2-ts:JFN-worker/data/sei_texto")
    pdf = _pdf_repetido(tmp_path / "l.pdf", [200, 150, 100, 50])
    viagens, volta = [], {"rc": 23}

    def _run(cmd, input=None, **k):
        viagens.append((cmd[-2], cmd[-1], len(input.split())))
        return SimpleNamespace(returncode=volta["rc"] if cmd[-1] == f"{raiz.resolve()}/" else 0, stderr="")
    monkeypatch.setattr(T.subprocess, "run", _run)
    cache, la, aqui = O.CacheImagem(raiz / O.PASTA_DEDUP), "vm2-ts:JFN-worker/data/sei_texto/", f"{raiz.resolve()}/"
    r = O.ocr_documento(pdf, T.extrair(pdf), Falso("gpu", {n: f"texto {n}" for n in (1, 2, 3, 4)}), None, cache)
    assert viagens == [(la, aqui, 4), (aqui, la, 4)] and not r["pendentes"]
    # de novo: tudo neste disco, nenhuma conexão
    O.ocr_documento(pdf, T.extrair(pdf), Falso("gpu"), None, cache)
    assert len(viagens) == 2
    # a VM-2 fora do ar não derruba a leitura: a página é lida aqui
    volta["rc"] = 255
    pdf2 = _pdf_repetido(tmp_path / "m.pdf", [30])
    assert not O.ocr_documento(pdf2, T.extrair(pdf2), Falso("gpu", {1: "lido"}), None, cache)["pendentes"]


def test_vazio_nao_entra_no_cache_e_registro_de_outra_imagem_nao_vale(tmp_path):
    pdf = _pdf_repetido(tmp_path / "v.pdf", [90])
    e4 = T.extrair(pdf)
    cache = O.CacheImagem(tmp_path / "dedup")
    assert O.ocr_documento(pdf, e4, Falso("gpu"), None, cache)["pendentes"] == [1]
    assert not list((tmp_path / "dedup").rglob("*.json"))                # vazio nunca é cacheado
    r = O.ocr_documento(pdf, e4, Falso("gpu", {1: "lido"}), None, cache)
    sha = r["paginas"]["1"]["img_sha"]
    arq = cache._arq(sha, "gpu@teste")
    d = T.ler_lateral(arq)[0]
    T.gravar_lateral(arq, d | {"img_sha": "0" * 64})                    # registro de outra imagem no lugar
    g = Falso("gpu", {1: "relido"})
    assert O.ocr_documento(pdf, e4, g, None, cache)["paginas"]["1"]["texto"] == "relido" and g.pedidas == [[1]]


@precisa_pg
def test_e5_efeito_confere_img_sha_e_dedup(pg, tmp_path, monkeypatch):  # noqa: F811
    import json
    _, nome = pg
    pdf = _pdf_repetido(tmp_path / "001.pdf", [120, 120])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    r, ok = _e5(nome, tmp_path, pdf, sha, (Falso("gpu", {1: "lido 1", 2: "lido 2"}), None), monkeypatch)
    assert ok, r.efeito["conferencia"]
    assert r.efeito["conferencia"]["dedup_coerente"] and r.efeito["conferencia"]["img_sha_por_pagina"]
    arq = T.caminho_lateral(PROC, "sei:111", sha, "e5", tmp_path / "texto")
    d = json.loads(arq.read_text(encoding="utf-8"))
    assert d["paginas"]["2"]["dedup_de"] == {"pagina": 1} and d["paginas"]["2"]["texto"] == "lido 1"
    d["paginas"]["2"]["img_sha"] = "f" * 64                              # reuso de página que NÃO é a mesma imagem
    arq.write_text(json.dumps(d), encoding="utf-8")
    c = O.conferir(T.conectar(DSN, nome), r.efeito)
    assert not c["ok"] and not c["dedup_coerente"]


class FalsoIncompleto(Falso):
    """Motor que devolve texto MAS com bloco de texto vazio (o modo de falha do Surya medido na O3.6)."""

    def ler(self, pdf, paginas):
        out = super().ler(pdf, paginas)
        return {n: O.Leitura(le.texto, le.linhas, le.largura, le.altura, blocos_vazios=2) for n, le in out.items()}


def test_incompleta_nao_vira_texto_vai_ao_segundo_e_nao_entra_no_cache(tmp_path):
    pdf = _pdf_repetido(tmp_path / "i.pdf", [77])
    e4 = T.extrair(pdf)
    cache = O.CacheImagem(tmp_path / "dedup")
    g = FalsoIncompleto("gpu", {1: "cabeçalho lido, tabela de valores perdida"})
    r = O.ocr_documento(pdf, e4, g, Falso("rapidocr", {1: "cabeçalho e tabela R$ 1.234,56"}), cache)
    p = r["paginas"]["1"]
    assert p["motor"] == "rapidocr@teste" and p["primeiro_incompleto"] == "gpu@teste" and p["estado"] == O.TEXTO
    assert p["blocos_vazios_do_primeiro"] == 2 and "R$ 1.234,56" in r["texto_composto"]
    assert cache.obter(p["img_sha"], "gpu@teste") is None                # a incompleta nunca é reusada
    # sem 2º motor: pendente (nada vira feito com pedaço faltando)
    r = O.ocr_documento(pdf, e4, FalsoIncompleto("gpu", {1: "parcial"}), None)
    assert r["pendentes"] == [1] and "incompleta" in r["paginas"]["1"]["motivo"]
    # 2º motor sem texto: também pendente, o parcial do 1º não entra
    r = O.ocr_documento(pdf, e4, FalsoIncompleto("gpu", {1: "parcial"}), Falso("rapidocr"))
    assert r["pendentes"] == [1] and r["texto_composto"] == ""


def test_documento_acima_do_teto_e_lido_inteiro_em_lotes(tmp_path, monkeypatch):
    """Achado 1.10: a página acima do teto ficava `vazia_pendente` ⇒ nada no PG, `falhou_efeito` terminal sem evento
    e o E7 preso em `ocr_pendente` para sempre. Agora o teto é o tamanho do LOTE: o documento é lido inteiro, um lote
    por vez (memória limitada), e cada página continua lida uma vez."""
    monkeypatch.setattr(O, "MAX_PAGINAS", 2)
    pdf = _pdf_repetido(tmp_path / "longo.pdf", [10, 20, 30])
    g = Falso("gpu", {1: "um", 2: "dois", 3: "tres"})
    r = O.ocr_documento(pdf, T.extrair(pdf), g, Falso("rapidocr"))
    assert g.pedidas == [[1, 2], [3]] and r["pendentes"] == [] and r["alvo"] == [1, 2, 3]
    assert [r["paginas"][k]["texto"] for k in ("1", "2", "3")] == ["um", "dois", "tres"]
    assert all(len(v["img_sha"]) == 64 for v in r["paginas"].values())


def test_segundo_motor_que_nao_devolve_a_pagina_e_erro_nao_vazia_conferida(tmp_path):
    """Achado 1.9: o 2º motor que omitia a página fazia dela `vazia_conferida` "por dois motores" — o 2º nunca a leu.
    Omissão é erro de inferência (o job tenta de novo), como já era no 1º motor."""
    class Omite(Falso):
        def ler(self, pdf, paginas):
            out = super().ler(pdf, paginas)
            out.pop(2, None)
            return out
    pdf, e4 = _e4(tmp_path, ["escaneada", "escaneada"])
    with pytest.raises(O.ErroInferencia, match="2º motor"):
        O.ocr_documento(pdf, e4, Falso("rapidocr"), Omite("tesseract"))


def test_nativo_com_form_feed_nao_desalinha_as_paginas(tmp_path):
    """O3.6: o texto nativo pode trazer `\\f` (o separador de páginas do composto). O efeito conferia o nativo partindo
    o composto pelo separador e reprovava 5,5% dos mistos reais; agora usa as páginas compostas guardadas."""
    pdf, e4 = _e4(tmp_path, ["nativa", "escaneada"])
    e4["paginas"][0]["texto"] = "cabeçalho\fcorpo nativo"
    r = O.ocr_documento(pdf, e4, Falso("gpu", {2: "lido"}), None)
    assert len(r["compostas"]) == 2 and r["compostas"][0] == "cabeçalho\fcorpo nativo"
    assert T.QUEBRA.join(r["compostas"]) == r["texto_composto"] and len(r["texto_composto"].split(T.QUEBRA)) == 3


@precisa_pg
def test_e5_documento_acima_do_teto_grava_e_emite_os_eventos(pg, tmp_path, monkeypatch):  # noqa: F811
    """Achado 1.10 ponta a ponta: antes, `gravado: False`, efeito reprovado e NENHUM evento (o E7 nunca soltava o
    original e o E8 nunca via o texto). Lido em lotes, grava a transformação e emite os três eventos."""
    con, nome = pg
    monkeypatch.setattr(O, "MAX_PAGINAS", 1)
    pdf = pdf_de(tmp_path / "001.pdf", ["nativa", "escaneada", "escaneada"])
    rodar_e4(nome, tmp_path, pdf)
    sha = T.sha256_arquivo(pdf)
    g = Falso("rapidocr", {2: "NOTA 1", 3: "NOTA 2"})
    r, ok = _e5(nome, tmp_path, pdf, sha, (g, None), monkeypatch)
    assert ok, r.efeito.get("conferencia")
    assert g.pedidas == [[2], [3]] and r.efeito["paginas"] == {O.TEXTO: [2, 3]}
    assert [e["tipo"] for e in r.eventos] == ["texto_novo", "numero_ia"]


def test_bloco_com_erro_do_surya_vira_pagina_incompleta_e_nao_derruba_o_job(monkeypatch):
    """26/11/2026: a GPU voltou e o 1º OCR pelo Surya caiu inteiro: um bloco com `error` e sem texto lançava
    ErroInferencia e o job voltava à fila — com temperatura 0 o resultado se repete, ia à quarentena sem OCR nenhum.
    Bloco com erro conta como bloco vazio: a página fica incompleta e o 2º motor (CPU) a relê."""
    import numpy as np
    from types import SimpleNamespace as NS
    from compliance_agent.aplicacao.estagios import ocr as O
    g = O.ExecutorGPU()
    g._w = NS(_txt=lambda h: h or "", _texto=lambda res: "algum texto útil da página")
    blocos = [NS(html="Contrato 123", bbox=[0, 0, 1, 1], confidence=0.9, label="Text", skipped=False, error=False,
                 reading_order=0),
              NS(html="", bbox=[0, 1, 1, 2], confidence=None, label="Text", skipped=False, error=True, reading_order=1)]
    g._rec = lambda imgs: [NS(blocks=blocos)]
    le = g.ler_imgs([np.zeros((10, 10, 3), dtype=np.uint8)])[0]
    assert le.blocos_vazios == 1                         # incompleta: o lote manda ao 2º motor


# ── 27/11/2026: PP-OCRv6 na GPU vira o motor principal no it-campo (97,07% × 69,42% do Surya no controle nativo) ──
def test_escolher_ppocrv6_no_itcampo_e_espera_sem_ele(monkeypatch):
    from compliance_agent.aplicacao.estagios import ocr as O
    monkeypatch.delenv(O.ENV_EXECUTOR, raising=False)
    monkeypatch.setattr(O, "_ppocrv6_disponivel", lambda url=None: True)
    p, s = O.escolher("itcampo")
    assert isinstance(p, O.ExecutorPPOCRv6) and isinstance(s, O.ExecutorCPU) and p.familia != s.familia
    monkeypatch.setattr(O, "_ppocrv6_disponivel", lambda url=None: False)
    with pytest.raises(Adiado):
        O.escolher("itcampo")
    monkeypatch.setenv(O.ENV_EXECUTOR, "gpu")                                 # Surya só na bancada, forçado
    assert isinstance(O.escolher("itcampo")[0], O.ExecutorGPU)
    monkeypatch.delenv(O.ENV_EXECUTOR)
    monkeypatch.setattr(O, "_ppocrv6_disponivel", lambda url=None: True)
    assert isinstance(O.escolher("vm2")[0], O.ExecutorCPU)                    # fora do it-campo: CPU (volta declarada)


def test_ppocrv6_servidor_fora_e_erro_de_inferencia_nunca_pagina_vazia():
    import numpy as np
    from compliance_agent.aplicacao.estagios import ocr as O
    ex = O.ExecutorPPOCRv6(url="http://127.0.0.1:9")                          # porta sem ninguém
    with pytest.raises(O.ErroInferencia):
        ex.ler_img(np.zeros((10, 10, 3), dtype=np.uint8))


def test_ppocrv6_le_a_resposta_do_servidor():
    import json as J
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import numpy as np
    from compliance_agent.aplicacao.estagios import ocr as O

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            corpo = J.dumps({"texto": "Valor R$ 1.234,56", "linhas": [{"texto": "Valor", "bbox": [1, 2, 3, 4], "conf": 0.99}],
                             "largura": 10, "altura": 10, "motor": "ppocrv6@teste"}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(corpo))); self.end_headers(); self.wfile.write(corpo)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        le = O.ExecutorPPOCRv6(url=f"http://127.0.0.1:{srv.server_port}").ler_img(np.zeros((10, 10, 3), dtype=np.uint8))
        assert le.texto == "Valor R$ 1.234,56" and le.linhas[0]["conf"] == 0.99 and le.largura == 10
    finally:
        srv.shutdown()


def test_migracao_legada_so_aplica_no_fluxo_com_zero_perda(monkeypatch):
    """2/12/2026 (dono: «a fila de OCR tem que funcionar sempre»): a fila legada (16.956 PDFs da GPU + conferências)
    nunca foi aplicada no fluxo — o replay provava 0 perda num esquema temporário e parava. O passo de produção só
    roda com o replay limpo, pela MESMA função idempotente."""
    aplicados = []
    monkeypatch.setattr(L, "aplicar", lambda con, plano: aplicados.append(plano) or {"jobs_novos": 3, "eventos_novos": 1})
    con = type("C", (), {"close": lambda self: None, "commit": lambda self: None})()
    assert L.aplicar_no_fluxo({"perdidos": 2}, {"p": 1}, lambda: con)["recusado"]
    assert aplicados == []
    assert L.aplicar_no_fluxo({"perdidos": 0}, {"p": 1}, lambda: con) == {"jobs_novos": 3, "eventos_novos": 1}
    assert aplicados == [{"p": 1}]


def test_pdf_legado_nao_achado_fora_do_itcampo_espera_em_vez_de_falhar(monkeypatch, tmp_path):
    """2/12/2026 (dono: «a fila de OCR tem que funcionar sempre de algum jeito em alguma máquina»): os PDFs da fila
    legada moram no HD do it-campo. Na volta da VM-2 (it-campo fora) não achar o PDF era falha — 5 e quarentena.
    Fora do it-campo é ESPERA (não gasta tentativa); no it-campo continua sendo erro."""
    from compliance_agent import armazenamento
    from compliance_agent.fluxo.fila import Adiado
    from compliance_agent.aplicacao.estagios import ocr as O
    monkeypatch.setattr(O, "raizes_legado", lambda: [tmp_path])
    monkeypatch.setattr(armazenamento, "obter", lambda p: (_ for _ in ()).throw(FileNotFoundError(str(p))))
    with pytest.raises(Adiado):
        O.localizar_pdf(None, "p", "d", "", {"rel": "integra_x/001.pdf"}, no="vm2")
    with pytest.raises(RuntimeError) as e:
        O.localizar_pdf(None, "p", "d", "", {"rel": "integra_x/001.pdf"}, no="itcampo")
    assert not isinstance(e.value, Adiado)


def test_pdf_legado_sai_do_pacote_tar_do_hd_conferido_pelo_md5(monkeypatch, tmp_path):
    """2/12/2026: o C:\\JFN-Arquivo\\sei_pdfs foi para o HD em .tar; 656 PDFs da fila legada só existem lá. O OCR
    extrai o membro pelo manifesto e confere o md5; md5 diferente é erro permanente, nunca PDF trocado."""
    import hashlib
    import io
    import json
    import tarfile
    from compliance_agent.aplicacao.estagios import ocr as O
    corpo = b"%PDF-1.4 teste"
    pac = tmp_path / "p.tar"
    with tarfile.open(pac, "w") as t:
        ti = tarfile.TarInfo("integra_x/001.pdf")
        ti.size = len(corpo)
        t.addfile(ti, io.BytesIO(corpo))
    man = tmp_path / "man.jsonl"
    linha = {"origem": "it-campo:C:/JFN-Arquivo/sei_pdfs/integra_x/001.pdf", "pacote": str(pac),
             "membro": "integra_x/001.pdf", "md5": hashlib.md5(corpo).hexdigest()}
    man.write_text(json.dumps(linha) + "\n")
    monkeypatch.setattr(O, "MANIFESTO_TAR", man)
    monkeypatch.setattr(O, "EXTRAIDO", tmp_path / "ext")
    monkeypatch.setattr(O, "_PACOTES", None)
    monkeypatch.setattr(O, "raizes_legado", lambda: [tmp_path / "nada"])
    p = O.localizar_pdf(None, "p", "d", "", {"rel": "integra_x/001.pdf"}, no="itcampo")
    assert p.read_bytes() == corpo
    assert O._do_pacote("integra_y/002.pdf") is None
    man.write_text(json.dumps(linha | {"md5": "0" * 32}) + "\n")
    monkeypatch.setattr(O, "_PACOTES", None)
    p.unlink()
    with pytest.raises(O.ErroPermanente):
        O.localizar_pdf(None, "p", "d", "", {"rel": "integra_x/001.pdf"}, no="itcampo")


@precisa_pg
def test_e5_legado_leva_o_rel_no_evento_do_e6(pg, tmp_path, monkeypatch):  # noqa: F811
    """3/12/2026: o item da fila legada não tem aquisição no PG; o `numero_ia` saía sem o `rel` e o E6 (confirmar_ocr)
    procurava o PDF pela aquisição → 2.621 jobs na quarentena. O caminho tem de seguir no detalhe dos eventos."""
    con, nome = pg
    leg = tmp_path / "leg"
    (leg / "integra_x").mkdir(parents=True)
    pdf = pdf_de(leg / "integra_x" / "001.pdf", ["nativa", "escaneada"])
    monkeypatch.setattr(O, "raizes_legado", lambda: [leg])
    monkeypatch.setattr(O, "obter_executores", lambda no: (Falso("rapidocr", {2: "NOTA 1"}), None))
    pl = {"processo": PROC, "doc_id": "sei:111", "sha256": T.sha256_arquivo(pdf), "rel": "integra_x/001.pdf",
          "dsn": DSN, "esquema": nome, "raiz_texto": str(tmp_path / "texto")}
    r = O._handler(pl, ctx("ocr", "sei:111", pl["sha256"], 1))
    assert {e["tipo"]: e["detalhe"].get("rel") for e in r.eventos} == {"texto_novo": "integra_x/001.pdf",
                                                                       "numero_ia": "integra_x/001.pdf"}


def test_pdf_legado_com_outra_versao_numa_raiz_segue_procurando(monkeypatch, tmp_path):
    """3/12/2026: o E6 achava OUTRA versão na mesma `rel` (recaptura) e ia à quarentena. Cópia com sha errado é
    pulada: acha a certa noutra raiz; só sem nenhuma cópia certa é erro permanente."""
    import hashlib
    from compliance_agent.aplicacao.estagios import ocr as O
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "integra_x").mkdir(parents=True)
    (b / "integra_x").mkdir(parents=True)
    (a / "integra_x" / "001.pdf").write_bytes(b"versao nova")
    (b / "integra_x" / "001.pdf").write_bytes(b"versao lida")
    sha = hashlib.sha256(b"versao lida").hexdigest()
    monkeypatch.setattr(O, "raizes_legado", lambda: [a, b])
    monkeypatch.setattr(O, "_do_pacote", lambda rel: None)
    assert O.localizar_pdf(None, "p", "d", sha, {"rel": "integra_x/001.pdf"}) == b / "integra_x" / "001.pdf"
    monkeypatch.setattr(O, "raizes_legado", lambda: [a])
    with pytest.raises(O.ErroPermanente, match="nenhuma cópia"):
        O.localizar_pdf(None, "p", "d", sha, {"rel": "integra_x/001.pdf"})


def test_item_legado_so_nativo_conclui_sem_ocr_e_vai_ao_e7(monkeypatch, tmp_path):
    """3/12/2026: a fila legada mandava ao E5 documento sem página escaneada → quarentena (24/h). Agora conclui com
    `texto/sem_ocr` (→ E7) e a conferência reabre o PDF; controle: PDF com página escaneada não passa nessa via."""
    leg = tmp_path / "leg"
    (leg / "integra_x").mkdir(parents=True)
    pdf = pdf_de(leg / "integra_x" / "001.pdf", ["nativa", "nativa"])
    sha = T.sha256_arquivo(pdf)
    monkeypatch.setattr(O, "raizes_legado", lambda: [leg])
    monkeypatch.setattr(O.T, "conectar", lambda *a, **k: type("C", (), {"close": lambda s: None})())
    monkeypatch.setattr(O, "obter_executores", lambda no: (_ for _ in ()).throw(AssertionError("não lê OCR")))
    pl = {"processo": PROC, "doc_id": "sei:1", "sha256": sha, "rel": "integra_x/001.pdf",
          "raiz_texto": str(tmp_path / "texto")}
    monkeypatch.setattr(O, "reusar_documento", lambda *a: None)
    r = O._handler(pl, ctx("ocr", "sei:1", sha, 1))
    assert [(e["fonte"], e["tipo"], e["detalhe"]["rel"]) for e in r.eventos] == [("texto", "sem_ocr", "integra_x/001.pdf")]
    assert O.conferir(None, r.efeito)["ok"]
    misto = pdf_de(tmp_path / "m.pdf", ["nativa", "escaneada"])
    assert not O.conferir(None, {**r.efeito, "pdf": str(misto), "entrada_sha": T.sha256_arquivo(misto)})["ok"]


def test_hd2_do_itcampo_e_raiz_da_fila_legada():
    # 4/12/2026: os PDFs da fila legada que foram ao frio da VM-2 sem índice voltam ao it-campo pelo HD2 (F:)
    from pathlib import Path
    assert Path("/mnt/f/JFN-Frio/sei_pdfs") in O.raizes_legado()


def test_pdf_legado_sem_sha_e_achado_pelo_rel_no_indice(monkeypatch, tmp_path):
    # 4/12/2026: PDF movido para outro nó sem o job saber — o índice pelo caminho relativo devolve o sha e o buscar traz
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    monkeypatch.setattr(O, "raizes_legado", lambda: [tmp_path / "vazio"])
    monkeypatch.setattr(O, "_do_pacote", lambda rel: None)
    alvo = tmp_path / "trazido.pdf"
    alvo.write_bytes(b"%PDF-1.4")

    class _Con:
        def execute(self, sql, args=()):
            assert args == ("%/integra_x/001.pdf",)
            return [("abc123",)]

    monkeypatch.setattr(BO, "buscar", lambda con, s, raiz, **k: alvo if s == "abc123" else None)
    assert O.localizar_pdf(_Con(), "p", "d", "", {"rel": "integra_x/001.pdf"}, no="itcampo") == alvo


def test_lateral_de_versao_antiga_do_e4_nao_vale(tmp_path):
    """4/12/2026: o E5 no it-campo lia um lateral `e4-1` («branca») da mesma versão binária enquanto o E4 `e4-2` dizia
    «escaneada»: 14 quarentenas/dia. Lateral de outra versão do E4 é ignorado e o documento é reextraído."""
    pdf = pdf_de(tmp_path / "e.pdf", ["escaneada"])
    sha = T.sha256_arquivo(pdf)
    raiz = tmp_path / "texto"
    lat = T.caminho_lateral(PROC, "sei:9", sha, "e4", raiz)
    lat.parent.mkdir(parents=True, exist_ok=True)
    velho = {**T.extrair(pdf), "versao": "e4-1", "perfil": "branca"}
    velho["paginas"] = [{**p, "perfil": "branca"} for p in velho["paginas"]]
    T.gravar_lateral(lat, velho)
    e4 = O.e4_do(None, PROC, "sei:9", sha, pdf, raiz)
    assert e4["e4_implicito"] and e4.get("e4_lateral_antigo") == "e4-1"
    assert any(p["perfil"] == T.ESCANEADA for p in e4["paginas"])
    atual = {**velho, "versao": T.VERSAO}                                     # controle: versão atual vale
    T.gravar_lateral(lat, atual)
    assert O.e4_do(None, PROC, "sei:9", sha, pdf, raiz)["e4_implicito"] is False


def test_evento_sem_pagina_escaneada_conclui_sem_ocr_qualquer_origem(monkeypatch, tmp_path):
    """4/12/2026: a saída `texto/sem_ocr` valia só para a fila legada (`rel`); job vindo de evento ia à quarentena."""
    pdf = pdf_de(tmp_path / "n.pdf", ["nativa"])
    sha = T.sha256_arquivo(pdf)
    monkeypatch.setattr(O, "localizar_pdf", lambda *a, **k: pdf)
    monkeypatch.setattr(O.T, "conectar", lambda *a, **k: type("C", (), {"close": lambda s: None})())
    monkeypatch.setattr(O, "obter_executores", lambda no: (_ for _ in ()).throw(AssertionError("não lê OCR")))
    pl = {"processo": PROC, "doc_id": "sei:2", "sha256": sha, "raiz_texto": str(tmp_path / "texto")}
    monkeypatch.setattr(O, "reusar_documento", lambda *a: None)
    r = O._handler(pl, ctx("ocr", "sei:2", sha, 1))
    assert [(e["tipo"], "rel" in e["detalhe"]) for e in r.eventos] == [("sem_ocr", False)]


def test_ppocrv6_500_leva_o_motivo_do_servidor(monkeypatch):
    """5/12/2026: o 500 do servidor traz {"erro": ...}; a quarentena precisa do motivo, não só «HTTP Error 500»."""
    import io
    import urllib.error
    import urllib.request

    import numpy as np
    import pytest

    from compliance_agent.aplicacao.estagios import ocr as O

    def _falha(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 500, "Internal Server Error", {},
                                     io.BytesIO(b'{"erro": "RuntimeError: CUDA out of memory"}'))
    monkeypatch.setattr(urllib.request, "urlopen", _falha)
    with pytest.raises(O.ErroInferencia, match="HTTP 500: .*CUDA out of memory"):
        O.ExecutorPPOCRv6("http://x").ler_img(np.zeros((8, 8, 3), dtype=np.uint8))


def test_pdf_legado_arquivado_pela_raiz_antiga_do_hd_e_achado_na_porta(monkeypatch, tmp_path):
    """6/12/2026: 801 jobs de OCR do it-campo «não está em nenhuma raiz nem na porta única». O E7 arquivou os PDFs da
    fila legada com a chave do lugar onde ESTAVAM (`/mnt/d/JFN-Frio/sei/integras_cache/…`, o HD1); o OCR só pedia à
    porta `data/sei_cache/<rel>`. Pede também pelas raízes do HD (atual e antiga)."""
    from compliance_agent import armazenamento
    from compliance_agent.aplicacao.estagios import ocr as O
    monkeypatch.setattr(O, "raizes_legado", lambda: [tmp_path / "nada"])
    achado = tmp_path / "cache" / "124.pdf"
    pedidos = []

    def obter(p):
        pedidos.append(str(p))
        if str(p) == "/mnt/d/JFN-Frio/sei/integras_cache/integra_030001_087722_2024/124.pdf":
            return achado
        raise FileNotFoundError(str(p))
    monkeypatch.setattr(armazenamento, "obter", obter)
    assert O.localizar_pdf(None, "p", "d", "", {"rel": "integra_030001_087722_2024/124.pdf"}, no="itcampo") == achado
    assert pedidos[0].endswith("data/sei_cache/integra_030001_087722_2024/124.pdf")      # o caminho de sempre primeiro


def test_pdf_legado_cópia_certa_indexada_mas_fora_de_alcance_espera(monkeypatch, tmp_path):
    """9/12/2026: 63 confirmar_ocr foram à quarentena como «sha256 diferente … nenhuma cópia» (ErroPermanente) com a
    cópia certa indexada no HD2 do it-campo — que estava desligado/montado errado em 6–8/12. Cópia certa CONHECIDA
    e inalcançável é espera (transitório), não falha permanente; sem nenhuma cópia indexada segue permanente."""
    import hashlib
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    from compliance_agent.aplicacao.estagios import ocr as O
    a = tmp_path / "a"
    (a / "integra_x").mkdir(parents=True)
    (a / "integra_x" / "001.pdf").write_bytes(b"versao nova")
    sha = hashlib.sha256(b"versao lida").hexdigest()
    monkeypatch.setattr(O, "raizes_legado", lambda: [a])
    monkeypatch.setattr(O, "_do_pacote", lambda rel: None)
    monkeypatch.setattr(BO, "buscar", lambda con, s, raiz: None)
    monkeypatch.setattr(BO, "do_arquivo", lambda con, s: None)
    monkeypatch.setattr(BO, "copias", lambda con, s: [("itcampo", "/mnt/f/JFN-Frio/sei_pdfs/integra_x/001.pdf")])
    with pytest.raises(RuntimeError, match="indexada") as e:
        O.localizar_pdf(object(), "p", "d", sha, {"rel": "integra_x/001.pdf"})
    assert not isinstance(e.value, O.ErroPermanente)
    monkeypatch.setattr(BO, "copias", lambda con, s: [])
    con = type("C", (), {"execute": lambda s, *a: s, "fetchall": lambda s: []})()          # nem arquivada
    with pytest.raises(O.ErroPermanente, match="nenhuma cópia"):
        O.localizar_pdf(con, "p", "d", sha, {"rel": "integra_x/001.pdf"})


def test_quem_espera_a_placa_entra_na_primeira_vaga_que_abrir(tmp_path, monkeypatch):
    """23/12/2026: com todas cheias, a espera era só pela vaga 0; um PDF longo nela deixava as outras vazias."""
    import threading
    monkeypatch.setenv(O.ENV_TRAVA_GPU, str(tmp_path / "e5.lock"))
    monkeypatch.setenv("JFN_OCR_GPU_VAGAS", "2")
    monkeypatch.setattr(O, "ESPERA_TRAVA_S", 0.01)
    longa, curta, entrou = O._trava_gpu(), O._trava_gpu(), threading.Event()
    longa.__enter__()
    curta.__enter__()

    def terceiro():
        with O._trava_gpu():
            entrou.set()
    t = threading.Thread(target=terceiro, daemon=True)
    t.start()
    assert not entrou.wait(0.1)
    curta.__exit__(None, None, None)                    # a longa (vaga 0) segue ocupada
    assert entrou.wait(3)
    longa.__exit__(None, None, None)


@precisa_pg
def test_copia_certa_so_no_arquivamento_e_lida_e_hd_fora_do_ar_e_espera(pg, monkeypatch, tmp_path):  # noqa: F811
    """24/12/2026: 24 de 30 «nenhuma cópia com o sha certo» tinham a cópia arquivada; só o índice do disco era consultado.
    Arquivada e fora de alcance agora é espera, sem gastar tentativa; permanente só quando não há cópia nenhuma."""
    from compliance_agent import armazenamento
    from compliance_agent.fluxo.fila import Adiado
    con, _ = pg
    (tmp_path / "a" / "integra_x").mkdir(parents=True)
    (tmp_path / "a" / "integra_x" / "001.pdf").write_bytes(b"versao nova")
    certo = tmp_path / "trazido.pdf"
    certo.write_bytes(b"versao lida")
    sha = T.sha256_arquivo(certo)
    monkeypatch.setattr(O, "raizes_legado", lambda: [tmp_path / "a"])
    monkeypatch.setattr(O, "_do_pacote", lambda rel: None)
    pl = {"rel": "integra_x/001.pdf"}
    with pytest.raises(O.ErroPermanente, match="nenhuma cópia"):
        O.localizar_pdf(con, PROC, "sei:1", sha, pl, no="itcampo")
    con.execute("INSERT INTO arquivamento(processo, doc_id, sha256, md5, bytes, destino, chave, origem, apagado, job_chave, "
                "ficha) VALUES (%s,'sei:1',%s,'m',11,'porta_unica','k','/x/integra_x/001.pdf',true,'arquivar:x',1)", (PROC, sha))

    def fora(p, *a, **k):
        raise FileNotFoundError(str(p))
    monkeypatch.setattr(armazenamento, "obter", fora)
    with pytest.raises(Adiado, match="arquivada"):
        O.localizar_pdf(con, PROC, "sei:1", sha, pl, no="itcampo")
    monkeypatch.setattr(armazenamento, "obter", lambda p, *a, **k: certo)
    assert O.localizar_pdf(con, PROC, "sei:1", sha, pl, no="itcampo") == certo


def test_pagina_gigante_e_lida_com_menos_resolucao_e_a_comum_nao_muda(tmp_path):
    """24/12/2026: «Overly large image» (150001/002645/2024) e o teto de 65.535 pontos do leitor de barras (180002/001036/2026)."""
    import pymupdf as fitz
    pdf = tmp_path / "g.pdf"
    d = fitz.open()
    d.new_page(width=14000, height=14000)          # a 200 dpi: 38.889 x 38.889 x 3 = 4,5 GB
    d.new_page(width=595, height=842)
    d.new_page(width=20000, height=20)             # a 300 dpi: 83.334 pontos de largura
    d.save(pdf)
    r = O.Rasterizacao()
    g = r.imagem(pdf, 1)
    assert g.shape[0] * g.shape[1] <= O.MAX_PIXELS and g.shape[0] > 5000
    assert r.imagem(pdf, 2).shape[:2] == (2339, 1653)
    assert max(r.imagem(pdf, 3, dpi=300, cinza=True).shape) <= O.MAX_LADO
    del g
    r.fechar()
    assert next(O._imagens(pdf, [2]))[2:] == (1653, 2339)
    with fitz.open(pdf) as doc:
        assert O.dpi_da_pagina(doc[1], 200) == 200 and O.dpi_da_pagina(doc[0], 200) < 200


def test_lateral_do_e4_que_o_pg_ja_trocou_nao_vale(monkeypatch, tmp_path):
    """26/12/2026: 11 OCR reprovados («o PDF tem página escaneada»): o E4 releu o arquivo noutro nó, e aqui seguia o lateral
    antigo, da mesma versão, dizendo «nativa»."""
    pdf = pdf_de(tmp_path / "001.pdf", ["escaneada"])
    velho = {"versao": T.VERSAO, "paginas": [{"pagina": 1, "perfil": T.NATIVA, "texto": "\x00\x01", "chars": 2}]}
    monkeypatch.setattr(T, "ler_lateral", lambda p: (velho, "sha-velho"))
    pg_diz = {"v": {"parametros": {"lateral_sha": "sha-novo"}}}
    monkeypatch.setattr(T, "transformacao_de", lambda *a, **k: pg_diz["v"])
    assert [p["perfil"] for p in O.e4_do("con", "1/2/2026", "sei:1", "ab", pdf, tmp_path)["paginas"]] == [T.ESCANEADA]
    for v in ({"parametros": {"lateral_sha": "sha-velho"}}, None):
        pg_diz["v"] = v
        assert O.e4_do("con", "1/2/2026", "sei:1", "ab", pdf, tmp_path)["e4_implicito"] is False
