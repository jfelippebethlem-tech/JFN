# -*- coding: utf-8 -*-
"""Conferência por recorte (O3.6): o número do OCR é re-lido NO RECORTE da bbox da linha por motor de OUTRA família;
confirma só com o número normalizado igual; bbox fora da página, número sem linha e nó sem o motor da outra família
ficam declarados (nunca confirmados); a família nunca é a mesma do motor da página. Leitor FALSO."""
from compliance_agent.aplicacao.estagios import ocr_recorte as R
from tests.test_estagio_ocr import _pdf_repetido


class LeitorFalso:
    def __init__(self, familia, texto):
        self.familia, self.texto, self.formas = familia, texto, []

    def motor(self):
        return f"{self.familia}@teste"

    def ler_imagem(self, img):
        self.formas.append(img.shape)
        return self.texto


def _e5(motor="surya@0.24 (vLLM)", linhas=None):
    return {"paginas": {"1": {"estado": "texto", "motor": motor, "texto": "x", "linhas": linhas if linhas is not None
                              else [{"texto": "Total R$ 1.234,56", "bbox": [100, 200, 300, 230]},
                                    {"texto": "CNPJ 11.222.333/0001-81", "bbox": [100, 300, 400, 330]}]}}}


NUM = [{"tipo": "valor", "norma": "1234.56", "pagina": 1}, {"tipo": "cnpj", "norma": "11222333000181", "pagina": 1},
       {"tipo": "nf", "norma": "77", "pagina": 1}]


def test_familia_do_recorte_nunca_e_a_da_pagina():
    assert R.familia_para("surya@0.24 (vLLM, GPU it-campo) dpi200") == "rapidocr"
    assert R.familia_para("gpu@teste") == "rapidocr"
    assert R.familia_para("rapidocr@3.10 PP-OCRv5 mobile+latin (CPU) dpi200") == "tesseract"
    assert R.familia_para("reserva:rapidocr@legado") == "tesseract"
    assert R.familia_para("tesseract@5.3 por dpi200") == "rapidocr"


def test_recorte_confirma_so_o_numero_igual_e_amplia(tmp_path):
    pdf = _pdf_repetido(tmp_path / "a.pdf", [230])
    lt = LeitorFalso("rapidocr", "Total R$ 1.234,56  CNPJ 11.222.333/0001-81")
    out = {r["tipo"]: r for r in R.conferir(pdf, _e5(), NUM, {"rapidocr": lt}) if r.get("passo", 1) == 1}
    assert out["valor"]["estado"] == "confere" and out["cnpj"]["estado"] == "confere"
    assert out["nf"]["estado"] == "sem_bbox"                             # NF sem linha que a traga: declarada, nunca confirmada
    assert lt.formas[0][:2] == ((230 - 200 + 2 * R.MARGEM) * R.ESCALA, (300 - 100 + 2 * R.MARGEM) * R.ESCALA)
    assert R.chaves_confirmadas(list(out.values())) == {"recorte:rapidocr@teste": {("valor", "1234.56"),
                                                                                   ("cnpj", "11222333000181")}}
    lt2 = LeitorFalso("rapidocr", "Total R$ 1.284,56")                   # dígito trocado no recorte: não confere
    r = {x["tipo"]: x for x in R.conferir(pdf, _e5(), NUM, {"rapidocr": lt2}) if x.get("passo", 1) == 1}
    assert r["valor"]["estado"] == "nao_confere" and R.chaves_confirmadas(list(r.values())) == {}


def test_declarados_sem_bbox_sem_leitor_e_bbox_fora(tmp_path):
    pdf = _pdf_repetido(tmp_path / "b.pdf", [230])
    lt = LeitorFalso("rapidocr", "1.234,56")
    r = R.conferir(pdf, _e5(linhas=[{"texto": "Total R$", "bbox": [1, 1, 9, 9]}]), NUM[:1], {"rapidocr": lt})
    assert r[0]["estado"] == "sem_bbox" and lt.formas == []
    r = R.conferir(pdf, _e5(), NUM[:1], {"tesseract": LeitorFalso("tesseract", "1.234,56")})
    assert r[0]["estado"] == "sem_leitor" and r[0]["familia_pedida"] == "rapidocr"
    fora = _e5(linhas=[{"texto": "R$ 1.234,56", "bbox": [90000, 90000, 90010, 90010]}])
    r = R.conferir(pdf, fora, NUM[:1], {"rapidocr": lt})
    assert r[0]["estado"] == "nao_confere" and lt.formas == []           # recorte fora da imagem nem é lido
    # "confere" forjado sem o número no texto guardado não vira chave
    assert R.chaves_confirmadas([{"tipo": "valor", "norma": "1234.56", "estado": "confere", "motor": "m",
                                  "texto": "nada"}]) == {}


def test_espaco_colado_no_separador_sai_digito_espaco_digito_fica():
    assert R.compactar("R$ 82.526, 42 e R$ 0 , 00") == "R$ 82.526,42 e R$ 0,00"
    assert R.compactar("18.051,9 8") == "18.051,9 8"                       # não funde dígito com dígito
    assert R.chaves_confirmadas([{"tipo": "valor", "norma": "82526.42", "estado": "confere", "motor": "m",
                                  "texto": "mão de obra R$ 82.526, 42"}]) == {"recorte:m": {("valor", "82526.42")}}


def test_mesma_bbox_lida_uma_vez(tmp_path):
    """Bloco grande do Surya com vários números: o recorte é lido UMA vez e serve a todos."""
    pdf = _pdf_repetido(tmp_path / "c.pdf", [230])
    e5 = _e5(linhas=[{"texto": "Total R$ 1.234,56 CNPJ 11.222.333/0001-81", "bbox": [100, 200, 900, 400]}])
    lt = LeitorFalso("rapidocr", "Total R$ 1.234,56 CNPJ 11.222.333/0001-81")
    out = R.conferir(pdf, e5, NUM, {"rapidocr": lt})
    assert len(lt.formas) == 1 and {r["tipo"]: r["estado"] for r in out} == {"valor": "confere", "cnpj": "confere", "nf": "sem_bbox"}


def test_ppocrv6_tem_familia_de_recorte_e_nao_e_a_do_rapidocr():
    """29/11/2026: 609 dos 1.048 documentos «a_conferir» foram lidos por ppocrv6, que não tinha família de recorte
    (todo número ficava `sem_leitor`). RapidOCR roda modelos PP-OCR — mesma linhagem: o recorte é o Tesseract."""
    assert R.familia_para("ppocrv6@3.4 PP-OCRv6 (CPU) dpi200") == "tesseract"


def test_terceira_leitura_confirma_onde_a_primeira_nao_conferiu(tmp_path):
    """Dono 29/11/2026: «leitura na GPU do it-campo e depois uma IA grátis com visão se necessário». A 3ª família
    (a que não leu a página nem fez o 1º recorte) relê o recorte; só confirma com o número IGUAL ao do OCR."""
    pdf = _pdf_repetido(tmp_path / "c.pdf", [230])
    leitores = {"tesseract": LeitorFalso("tesseract", "Total R$ 1.284,56"),      # 1º recorte: dígito trocado
                "gpu": LeitorFalso("gpu", "Total R$ 1.234,56")}                    # 3ª família: igual ao OCR
    r = R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leitores)
    assert [(x["estado"], x.get("passo", 1)) for x in r] == [("nao_confere", 1), ("confere", 3)]
    assert R.chaves_confirmadas(r) == {"recorte:gpu@teste": {("valor", "1234.56")}}
    # página Surya: 1º recorte RapidOCR, 3ª família Tesseract (roda na VM-1, sem GPU)
    leitores = {"rapidocr": LeitorFalso("rapidocr", "Total R$ 7.234,56"), "tesseract": LeitorFalso("tesseract", "1.234,56")}
    r = R.conferir(pdf, _e5(), NUM[:1], leitores)
    assert [(x["estado"], x.get("passo", 1)) for x in r] == [("nao_confere", 1), ("confere", 3)]
    # sem a GPU no nó: a 3ª leitura fica DECLARADA (familia_pedida), nunca confirmada por omissão
    r = R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], {"tesseract": LeitorFalso("tesseract", "R$ 9,99")})
    r3 = next(x for x in r if x.get("passo") == 3)
    assert r3["estado"] == "sem_leitor" and r3["familia_pedida"] == "gpu"
    assert R.chaves_confirmadas(r) == {}


def test_ia_gratis_com_visao_so_depois_das_tres_leituras_e_so_com_numero_igual(tmp_path):
    """Dono 29/11/2026: «…e depois uma IA grátis com visão se necessário». 4º passo, só onde nenhum motor de OCR
    confirmou; o prompt NÃO leva o número esperado e só confirma com o número IGUAL ao do OCR."""
    pdf = _pdf_repetido(tmp_path / "d.pdf", [230])
    visao = LeitorFalso("visao", "R$ 1.234,56")
    leitores = {"tesseract": LeitorFalso("tesseract", "R$ 1.284,56"), "gpu": LeitorFalso("gpu", "R$ 7.234,56"),
                "visao": visao}
    r = R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leitores)
    assert [(x["estado"], x.get("passo", 1)) for x in r] == [("nao_confere", 1), ("nao_confere", 3), ("confere", 4)]
    assert R.chaves_confirmadas(r) == {"recorte:visao@teste": {("valor", "1234.56")}}
    # confirmou antes: a visão nem é chamada
    visao.formas.clear()
    leitores["gpu"] = LeitorFalso("gpu", "R$ 1.234,56")
    R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leitores)
    assert visao.formas == []


def test_leitor_de_visao_nao_manda_o_numero_esperado(monkeypatch):
    import numpy as np
    pedidos = []
    monkeypatch.setattr("compliance_agent.llm.visao.descrever",
                        lambda img, prompt, **k: pedidos.append(prompt) or {"ok": True, "texto": "1.234,56"})
    assert R.LeitorVisao().ler_imagem(np.zeros((20, 60, 3), dtype="uint8")) == "1.234,56"
    assert "1.234" not in pedidos[0] and "1234" not in pedidos[0]


def test_gpu_que_cai_no_meio_vira_sem_leitor_e_segue_para_a_visao(tmp_path):
    """29/11/2026: o servidor do Surya fora derrubava o job (SpawnError). Agora é passo declarado e a visão segue."""
    class GPUFora(LeitorFalso):
        def ler_imagem(self, img):
            raise R.LeitorIndisponivel("GPU: SpawnError: not reachable")
    pdf = _pdf_repetido(tmp_path / "e.pdf", [230])
    leitores = {"tesseract": LeitorFalso("tesseract", "R$ 1.284,56"), "gpu": GPUFora("gpu", ""),
                "visao": LeitorFalso("visao", "R$ 1.234,56")}
    r = R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leitores)
    assert [(x["estado"], x.get("passo", 1)) for x in r] == [("nao_confere", 1), ("sem_leitor", 3), ("confere", 4)]
    assert "SpawnError" in r[1]["motivo"]


def test_gpu_no_ar_sem_servidor_responde_falso(monkeypatch):
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://127.0.0.1:9/v1")
    assert R.gpu_no_ar(timeout=0.5) is False



def test_visao_sem_chave_fica_declarada_e_nao_vira_nao_confere(tmp_path, monkeypatch):
    """29/11/2026: no it-campo a visão respondia «sem provedor com chave»; o texto vazio era gravado como
    «não confere» (853 vezes). Agora: sem chave o leitor nem entra; resposta sem sucesso = `sem_leitor` declarado."""
    for k in R._CHAVES_VISAO:
        monkeypatch.delenv(k, raising=False)
    assert R.visao_com_chave() is False
    monkeypatch.setattr("compliance_agent.llm.visao.descrever", lambda img, prompt, **k: {"ok": False,
                                                                                          "motivo": "sem provedor"})
    pdf = _pdf_repetido(tmp_path / "f.pdf", [230])
    leitores = {"tesseract": LeitorFalso("tesseract", "R$ 9,99"), "gpu": LeitorFalso("gpu", "R$ 8,88"),
                "visao": R.LeitorVisao()}
    r = R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leitores)
    assert r[-1]["estado"] == "sem_leitor" and r[-1]["passo"] == 4 and "sem provedor" in r[-1]["motivo"]
    del leitores["visao"]
    assert R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leitores)[-1]["estado"] == "sem_leitor"


def test_chaves_de_visao_vem_do_env_do_worker_sem_o_resto(tmp_path, monkeypatch):
    """30/11/2026: o supervisor da VM-2 não carrega o `.env`; lá `visao_com_chave()` dava falso e o 4º passo (IA grátis com
    visão, decisão do dono de 29/11) não rodava. Traz SÓ as chaves da visão, sem sobrescrever o ambiente e sem trazer flag
    nenhuma do `.env` (o supervisor roda outros estágios no mesmo processo)."""
    for k in (*R._CHAVES_VISAO, "CLOUDFLARE_ACCOUNT_ID", "JFN_FLAG_QUALQUER"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / ".env").write_text('GEMINI_API_KEY="g-1"\nNVIDIA_API_KEY=do-arquivo\nJFN_FLAG_QUALQUER=1\n# x=y\n'
                                   "CLOUDFLARE_ACCOUNT_ID=conta\n", encoding="utf-8")
    assert R.visao_com_chave() is False
    monkeypatch.setenv("NVIDIA_API_KEY", "do-ambiente")             # o ambiente do processo vence o arquivo
    trazidas = R.trazer_chaves_visao(tmp_path)
    assert sorted(trazidas) == ["CLOUDFLARE_ACCOUNT_ID", "GEMINI_API_KEY"]
    import os
    assert os.environ["GEMINI_API_KEY"] == "g-1" and os.environ["NVIDIA_API_KEY"] == "do-ambiente"
    assert "JFN_FLAG_QUALQUER" not in os.environ and R.visao_com_chave() is True
    for k in ("GEMINI_API_KEY", "CLOUDFLARE_ACCOUNT_ID"):
        monkeypatch.delenv(k, raising=False)


def test_sem_env_no_worker_nada_muda(tmp_path, monkeypatch):
    for k in R._CHAVES_VISAO:
        monkeypatch.delenv(k, raising=False)
    assert R.trazer_chaves_visao(tmp_path) == [] and R.visao_com_chave() is False


def test_folha_da_assinatura_le_varios_recortes_e_so_confirma_igual(tmp_path, monkeypatch):
    """22/12/2026: 4ª leitura em folha — às cegas, uma chamada; número diferente não confirma e queda fica declarada."""
    from types import SimpleNamespace

    from compliance_agent.llm import claude_motor as M
    pdf = _pdf_repetido(tmp_path / "g.pdf", [230])
    leitores = {"tesseract": LeitorFalso("tesseract", "R$ 9,99"), "gpu": LeitorFalso("gpu", "R$ 8,88"), "visao": R.LeitorFolha()}
    pedidos = []

    def responde(texto):
        def f(tarefa, prompt, **k):
            pedidos.append((prompt, k["imagens"]))
            return SimpleNamespace(texto=texto) if texto else None
        monkeypatch.setattr(M, "pensar", f)
        return R.conferir(pdf, _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leitores)[-1]
    r = responde("#1: Total R$ 1.234,56")
    assert r["estado"] == "confere" and r["passo"] == 4 and r["motor"].startswith("visao-folha")
    assert len(pedidos) == 1 and "1.234" not in pedidos[0][0] and pedidos[0][1][0][:4] == b"\x89PNG"
    assert responde("#1: Total R$ 1.284,56")["estado"] == "nao_confere"
    assert responde("sem faixa nenhuma")["estado"] == "sem_leitor"
    assert responde(None)["estado"] == "sem_leitor"


def test_folhas_quebram_pela_altura_e_nao_perdem_faixa():
    import numpy as np
    rec = {f"s{i}": np.full((70 if i else 900, 600, 3), 255, "uint8") for i in range(40)}
    fs = list(R._folhas(rec))
    assert len(fs) > 1 and [s for _, shas in fs for s in shas] == list(rec)



def test_numero_com_caractere_ilegivel_nao_confirma_o_pedaco_legivel():
    """23/12/2026, prova com gabarito: «?3/05/2025» saía como 3/05/2025 e «?40,00» como 40,00."""
    from compliance_agent.aplicacao.estagios import ocr_recorte as R
    assert R._lidos("?3/05/2025") == set() == R._lidos("?40,00") == R._lidos("R$ 1.2?4,00") == R._lidos("09/06/202?")
    assert R._lidos("Pago? R$ 340,00 em 23/05/2025") == {("valor", "340.00"), ("data", "2025-05-23")}


def test_troca_o_numero_inteiro_nunca_um_pedaco():
    """23/12/2026, produção: «240,44» → «1.240.441.947,45» trocava o pedaço e deixava os restos do número em volta."""
    from compliance_agent.aplicacao.estagios.ocr_recorte import _trecho
    sim = (("valor", "capital de R$ 1.240,441,947,45 dividido", "240,44", "1.240.441.947,45", "1.240,441,947,45"),
           ("valor", "VALOR: R$ 114,480,00 (cento", "480,00", "114.480,00", "114,480,00"),
           ("valor", "Ao Sinoreg. R$ 4,38\nAo Tribunal", "4,38", "4,35", "4,38"),
           ("data", "em 09/06/2028 11:06:31", "09/06/2028", "09/06/2026", "09/06/2028"),
           ("data", "de 9/09/2026 em", "9/09/2026", "19/09/2026", "9/09/2026"),            # dígito perdido
           ("processo", "n SE1-240002/002041/2028.\n130", "240002/002041/2028", "240002/002041/2026", "240002/002041/2028"))
    for tipo, texto, lit, novo, certo in sim:
        assert _trecho(texto, lit, novo, tipo) == certo, texto
    nao = (("R$ 1. 240,44", "240,44", "1.240,44"), ("R$ 240,44 1", "240,44", "240,45"), ("4:393,71", "393,71", "4.393,71"),
           ("R$ 114 480,00", "480,00", "114.480,00"), ("240,44 e 240,44", "240,44", "1.240,44"),
           ("R$ 99.480,00", "480,00", "114.480,00"), ("R$ 66,00", "66,00", "1.679.760,00"))
    for texto, lit, novo in nao:
        assert _trecho(texto, lit, novo, "valor") is None, texto


def test_nenhuma_pagina_fica_na_memoria_enquanto_a_ia_responde(tmp_path):
    """23/12/2026, it-campo: conferências paradas à espera do Claude seguravam 800–930 MB de páginas cada."""
    import gc
    import weakref

    import pymupdf as fitz

    from compliance_agent.aplicacao.estagios import ocr as O
    doc = fitz.open()
    for n in range(6):
        doc.new_page().insert_text((72, 100), f"pagina {n}")
    doc.save(tmp_path / "x.pdf")
    vivas, original = [], O._imagens

    def espiar(pdf, pags):
        for n, img, w, h in original(pdf, pags):
            vivas.append(weakref.ref(img))
            yield n, img, w, h

    class Leitor:
        familia, na_espera = "visao", None

        def motor(self):
            return "falso"

        def ler_folha(self, recortes):
            gc.collect()
            self.na_espera = sum(v() is not None for v in vivas)
            yield {s: "R$ 1,00" for s in recortes}

    e5 = {"paginas": {str(n): {"motor": "ppocrv6@x", "linhas": [{"texto": "R$ 1,00", "bbox": [50, 50, 400, 300]}]}
                      for n in range(1, 7)}}
    # páginas fora de ordem de propósito: o resultado sai na posição original
    alvo = (lambda x: (x["tipo"], x["norma"]))(R.P.extrair("R$ 1,00", tolerante=True)[0])
    rec = [{"tipo": alvo[0], "norma": alvo[1], "pagina": n, "estado": "sem_leitor", "passo": 4} for n in (3, 1, 6, 2, 5, 4)]
    leitor = Leitor()
    O._imagens = espiar
    try:
        with O.rasterizacao_unica(512 << 20):
            out = R.completar_visao(tmp_path / "x.pdf", e5, rec, {alvo}, leitor)
    finally:
        O._imagens = original
    assert len(vivas) == 6 and leitor.na_espera == 0
    assert [r["pagina"] for r in out] == [3, 1, 6, 2, 5, 4] and {r["estado"] for r in out} == {"confere"}


def test_hora_lida_com_os_mesmos_algarismos_confirma_e_a_diferente_nao():
    """24/12/2026: «14:00» da folha de ponto saía do OCR como «14.00», virava valor e barrava o processo."""
    r = {"tipo": "valor", "pagina": 1, "motor": "visao-folha x", "estado": "nao_confere"}
    assert R.chaves_confirmadas([r | {"norma": "14.00", "texto": "14:00"}]) == {
        "recorte:visao-folha x": {("valor", "14.00")}}
    assert R.chaves_confirmadas([r | {"norma": "8.00", "texto": "08:00"}])
    for norma, texto in (("1.56", "07:56"), ("141.00", "14:00"), ("22.00", "12.00"), ("14.00", "?4:00"),
                         ("14.00", "ilegível"), ("26.10", "26:10"), ("14.00", "12:14:00")):
        assert R.chaves_confirmadas([r | {"norma": norma, "texto": texto}]) == {}, (norma, texto)
    assert R.chaves_confirmadas([{"tipo": "valor", "norma": "14.00", "pagina": 1, "estado": "sem_bbox"}]) == {}


def test_correcao_aceita_a_hora_e_recusa_quando_ha_duas():
    assert R._unico("14:00", "valor")["literal"] == "14:00"
    assert R._unico("Domingo 13:00 17:00", "valor") is None
    assert R._unico("14:00 R$ 20,00", "valor") is None
    assert R._unico("14:00", "data") is None
