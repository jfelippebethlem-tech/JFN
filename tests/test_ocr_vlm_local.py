"""Leitor de recortes local e gratuito do it-campo (24/12/2026) — servidor, cliente e a regra dos dois modelos."""
import base64
import contextlib
import importlib.util
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from PIL import Image

np = pytest.importorskip("numpy")
from compliance_agent.aplicacao.estagios import ocr_recorte as R  # noqa: E402
from tests.test_ocr_recorte import NUM, LeitorFalso, _e5, _pdf_repetido  # noqa: E402

_ARQ = Path(__file__).resolve().parents[1] / "deploy/itcampo/ocr_gpu/vlm_servidor.py"
_spec = importlib.util.spec_from_file_location("vlm_servidor", _ARQ)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)


def test_um_modelo_na_placa_por_vez_e_nenhum_parado():
    cargas, agora = [], [0.0]
    p = S.Placa(lambda n: cargas.append(n) or (lambda ds: [f"{n}:{len(d)}" for d in ds]), relogio=lambda: agora[0], dorme=lambda s: agora.__setitem__(0, agora[0] + 1))
    assert p.ler("a", [b"12", b"1"]) == ["a:2", "a:1"] and p.ler("a", [b"1"]) == ["a:1"] and p.ler("b", [b""]) == ["b:0"]
    assert cargas == ["a", "b"] and p.nome == "b"
    assert agora[0] == S.PAUSA                                                   # a troca espera a pausa do outro
    assert p.soltar(60) is False
    agora[0] += 61
    assert p.soltar(60) is True and p.nome is None and p.soltar() is False


def test_os_dois_modelos_ficam_na_placa_quando_cabem():
    """28/12/2026: 10 trocas em 17 lotes, 119 de 213 s relendo pesos, com a placa tendo lugar para os dois."""
    cargas, agora = [], [0.0]
    p = S.Placa(lambda n: cargas.append(n) or (lambda ds: [n] * len(ds)), relogio=lambda: agora[0],
                dorme=lambda s: agora.__setitem__(0, agora[0] + 1), cabe=lambda n: True)
    for n in "ababab":
        assert p.ler(n, [b"1"]) == [n]
    assert cargas == ["a", "b"] and p.conta["trocas"] == 2
    assert agora[0] == S.PAUSA                                  # só a 1ª carga do outro espera; depois não há troca a evitar
    assert p.soltar() is True and p._vivos == {} and p.nome is None


def test_lote_preso_e_reconhecido_e_o_normal_nao():
    agora, visto = [0.0], []
    p = S.Placa(lambda n: (lambda ds: visto.append((p.preso(), agora.__setitem__(0, 200.0), p.preso())) or ["x"] * len(ds)), relogio=lambda: agora[0])
    assert p.preso() is False and p.ler("a", [b"1"]) == ["x"]
    assert visto[0][0] is False and visto[0][2] is True and p.preso() is False


def test_pedido_esquecido_na_fila_tambem_e_placa_presa():
    """29/12/2026: preso fora do lote, o servidor passou 23 min «pronto» com pedidos na fila."""
    agora = [0.0]
    p = S.Placa(lambda n: lambda ds: ds, relogio=lambda: agora[0])
    agora[0] = 5000.0
    assert not p.preso()                                     # parado sem pedido é só ocioso
    p._fila.append(S._Pedido("a", [b"1"], agora[0]))
    agora[0] += S.ESQUECIDO
    assert not p.preso()
    agora[0] += 1
    assert p.preso()


def test_o_lote_e_dividido_por_pixels_sem_perder_nem_trocar_a_ordem():
    """28/12/2026: 16 recortes grandes de uma vez estouravam a placa e tudo parava por minutos."""
    assert S.partes([]) == [] and S.partes([10, 10], teto=100) == [(0, 2)]
    assert S.partes([40, 40, 40, 300, 10], teto=100) == [(0, 2), (2, 3), (3, 4), (4, 5)]
    assert S.partes([300], teto=100) == [(0, 1)]


def test_faltou_memoria_com_os_dois_refaz_com_um_so():
    cargas, agora = [], [0.0]

    def carregar(n):
        cargas.append(n)

        def ler(ds):
            if len(p._vivos) > 1:
                raise RuntimeError("CUDA out of memory")
            return [n] * len(ds)
        return ler
    p = S.Placa(carregar, relogio=lambda: agora[0], dorme=lambda s: agora.__setitem__(0, agora[0] + 1), cabe=lambda n: True)
    assert p.ler("a", [b"1"]) == ["a"] and p.ler("b", [b"1"]) == ["b"]
    assert cargas == ["a", "b", "b"] and list(p._vivos) == ["b"]
    assert p.ler("a", [b"1"]) == ["a"] and list(p._vivos) == ["a"]       # segue com um só por SOZINHO segundos


@pytest.mark.parametrize("custo,pausa,espera", [(0, 10, 90), (2, 10, 90), (51, 51, 168), (120, 120, 90)])
def test_a_troca_cara_espera_mais(custo, pausa, espera):
    """26/12/2026: 40 trocas de 51 s em 1 h (65% do tempo) reliam ~2 GB cada e paravam o disco do nó inteiro."""
    agora = [0.0]

    def carregar(n):
        agora[0] += custo
        return lambda ds: ["x"] * len(ds)
    p = S.Placa(carregar, relogio=lambda: agora[0], dorme=lambda s: agora.__setitem__(0, agora[0] + 1))
    p.ler("a", [b"1"])
    assert (p.pausa(), p.espera_max()) == (pausa, espera)
    antes = agora[0]
    p.ler("b", [b"1"])
    assert agora[0] - antes - custo == min(pausa, espera)                # e o pedido cabe no prazo de 300 s do cliente
    assert min(pausa, espera) + custo < S.PRAZO_CLIENTE


def test_cada_lote_devolve_a_memoria_mesmo_quando_falha(monkeypatch):
    vezes = []
    monkeypatch.setattr(S, "devolver_memoria", lambda: vezes.append(1))
    p = S.Placa(lambda n: lambda ds: [str(1 // len(d)) for d in ds])
    assert p.ler("a", [b"1"]) == ["1"] and vezes == [1]
    with pytest.raises(ZeroDivisionError):
        p.ler("a", [b""])
    assert vezes == [1, 1]


def _placa_ocupada(pedidos, agora=None):
    """Um 1º pedido segura a placa; os outros entram na fila enquanto isso. Devolve (lotes lidos, respostas, placa)."""
    lotes, solta, dentro, respostas = [], threading.Event(), threading.Event(), {}

    def carregar(n):
        def ler(ds):
            lotes.append((n, len(ds)))
            dentro.set()
            assert solta.wait(5)
            if b"ruim" in ds:
                raise ValueError("imagem ruim")
            return [f"{n}:{d.decode()}" for d in ds]
        return ler
    p = S.Placa(carregar, dorme=lambda s: threading.Event().wait(0.01), **({"relogio": agora} if agora else {}))

    def pedir(k, n, ds):
        try:
            respostas[k] = p.ler(n, ds)
        except ValueError as e:
            respostas[k] = str(e)
    ts = [threading.Thread(target=pedir, args=(0, "a", [b"0"]))]
    ts[0].start()
    assert dentro.wait(5)
    for k, (n, ds) in enumerate(pedidos, 1):
        ts.append(threading.Thread(target=pedir, args=(k, n, ds)))
        ts[-1].start()
        while len(p._fila) < k:
            threading.Event().wait(0.001)
    solta.set()
    for t in ts:
        t.join(5)
    return lotes, respostas, p


def test_pedidos_do_mesmo_modelo_enchem_o_lote_e_cada_um_recebe_o_seu(monkeypatch):
    monkeypatch.setattr(S, "PAUSA", 0)
    lotes, r, p = _placa_ocupada([("a", [b"1"] * 9), ("b", [b"2"]), ("a", [b"3"] * 5), ("a", [b"4"] * 9), ("b", [b"5", b"6"])])
    assert lotes == [("a", 1), ("a", 14), ("a", 9), ("b", 3)]                    # sem trocar de modelo a cada pedido
    assert r[1] == ["a:1"] * 9 and r[3] == ["a:3"] * 5 and r[4] == ["a:4"] * 9 and r[5] == ["b:5", "b:6"] and r[2] == ["b:2"]
    assert p.conta["trocas"] == 2 and p.conta["imagens"] == 27 and p.conta["pedidos"] == 6 and p._fila == []


def test_quem_espera_demais_passa_na_frente():
    passo = iter(range(0, 100_000, 60))
    lotes, _, _ = _placa_ocupada([("b", [b"1"]), ("a", [b"2"])], agora=lambda: next(passo))
    assert [n for n, _ in lotes] == ["a", "b", "a"]


def test_lote_cheio_do_outro_modelo_nao_espera_a_pausa():
    agora = [0.0]
    p = S.Placa(lambda n: lambda ds: [n] * len(ds), relogio=lambda: agora[0], dorme=lambda s: pytest.fail("não devia esperar"))
    assert p.ler("a", [b"1"]) == ["a"] and p.ler("b", [b"1"] * S.LOTE) == ["b"] * S.LOTE


@pytest.mark.parametrize("recortes,espera", [(S.LOTE, 15), (60, 0)])
def test_troca_cara_so_com_trabalho_que_a_pague(recortes, espera):
    """1º/01/2027: 16 recortes (4 s de leitura) pagavam 15 s de carga; 150 trocas em 4,8 h releram 456 GB do disco."""
    agora = [0.0]

    def carregar(n):
        agora[0] += 15
        return lambda ds: [n] * len(ds)
    p = S.Placa(carregar, relogio=lambda: agora[0], dorme=lambda s: agora.__setitem__(0, agora[0] + 1))
    p.ler("a", [b"1"])
    antes = agora[0]
    assert p.ler("b", [b"1"] * recortes) == ["b"] * recortes
    assert agora[0] - antes - 15 == espera


def test_imagem_ruim_so_derruba_o_pedido_dela():
    _, r, _ = _placa_ocupada([("a", [b"1"]), ("a", [b"ruim"]), ("a", [b"3"])])
    assert r[1] == ["a:1"] and r[2] == "imagem ruim" and r[3] == ["a:3"]


def test_documentos_dividem_a_placa_e_a_prova_fica_sozinha(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    ordem, entrou = [], threading.Event()

    def prova():
        with R.vez_na_placa(sozinho=True):
            ordem.append("prova")
            entrou.set()
    with R.vez_na_placa(), R.vez_na_placa():                                     # dois documentos ao mesmo tempo
        t = threading.Thread(target=prova)
        t.start()
        assert not entrou.wait(0.2)
        ordem.append("documentos")
    t.join(5)
    assert ordem == ["documentos", "prova"]


def test_motor_so_existe_com_o_modelo_no_disco(tmp_path):
    assert S.motores(tmp_path) == {}
    (tmp_path / "PaddleOCR-VL-1.6").mkdir()
    (tmp_path / "PaddleOCR-VL-1.6" / "config.json").write_text("{}")
    (tmp_path / "paddleocr-vl").symlink_to(tmp_path / "PaddleOCR-VL-1.6")
    assert S.motores(tmp_path) == {"paddleocr-vl": "PaddleOCR-VL-1.6"}


@pytest.fixture
def servidor(monkeypatch):
    falas, pedidos = {}, []

    class H(BaseHTTPRequestHandler):
        def _r(self, cod, o):
            b = json.dumps(o).encode()
            self.send_response(cod)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._r(200, {"motores": {"glm-ocr": "GLM-OCR", "paddleocr-vl": "PaddleOCR-VL-1.6"}})

        def do_POST(self):
            imgs = [base64.b64decode(x) for x in json.loads(self.rfile.read(int(self.headers["Content-Length"])))["imagens"]]
            assert 0 < len(imgs) <= S.LOTE == R.VLM_LOTE and all(i[:4] == b"\x89PNG" for i in imgs)
            m = self.path.split("=")[1]
            pedidos.append(m)
            self._r(500, {"erro": "x"}) if falas[m] is None else self._r(200, {"textos": [falas[m]] * len(imgs)})

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv(R.ENV_VLM_URL, f"http://127.0.0.1:{s.server_port}")
    yield falas, pedidos
    s.shutdown()


def _conferir(tmp_path):
    leit = {"tesseract": LeitorFalso("tesseract", "R$ 9,99"), "gpu": LeitorFalso("gpu", "R$ 8,88"), "visao": R.leitor_vlm()}
    return [r for r in R.conferir(_pdf_repetido(tmp_path / "g.pdf", [230]), _e5(motor="ppocrv6@3.4 (CPU)"), NUM[:1], leit)
            if r.get("passo") == 4]


def test_o_segundo_modelo_so_le_o_que_o_primeiro_nao_confirmou(tmp_path, servidor):
    falas, pedidos = servidor
    falas.update({"paddleocr-vl": "Total\nR$ 1.234.56", "glm-ocr": "não devia ler"})     # vírgula lida como ponto
    r = _conferir(tmp_path)
    assert [x["estado"] for x in r] == ["confere"] and "PaddleOCR-VL-1.6" in r[0]["motor"] and pedidos == ["paddleocr-vl"]
    falas.update({"paddleocr-vl": "Total R$ 1.284,56", "glm-ocr": "Total R$ 1.234,56"})
    assert [x["estado"] for x in _conferir(tmp_path)] == ["nao_confere", "confere"]
    falas["glm-ocr"] = "Total R$ 1.284,56"
    assert [x["estado"] for x in _conferir(tmp_path)] == ["nao_confere", "nao_confere"]
    falas["paddleocr-vl"] = None                                                         # caiu: declarado, nunca «não confere»
    assert [x["estado"] for x in _conferir(tmp_path)] == ["sem_leitor"]


def test_erro_do_ocr_so_se_corrige_quando_os_dois_modelos_leem_igual(tmp_path, servidor):
    falas, _ = servidor
    pdf, e5 = _pdf_repetido(tmp_path / "g.pdf", [230]), _e5(motor="ppocrv6@3.4 (CPU)")
    e5["paginas"]["1"]["texto"] = "Total R$ 1.234,56"
    faltam = {(NUM[0]["tipo"], NUM[0]["norma"])}
    for outro, n in (("Total R$ 1.284,56", 1), ("Total R$ 1.294,56", 0)):
        falas.update({"paddleocr-vl": "Total R$ 1.284,56", "glm-ocr": outro})
        assert len(R.correcoes(pdf, e5, _conferir(tmp_path), faltam, R.leitor_vlm().segundo)) == n


def test_relê_de_graca_o_que_o_leitor_pago_nao_confirmou(tmp_path, servidor):
    falas, _ = servidor
    falas.update({"paddleocr-vl": "Total R$ 1.234,56", "glm-ocr": ""})
    pago = {"tipo": NUM[0]["tipo"], "norma": NUM[0]["norma"], "pagina": 1, "passo": 4, "estado": "nao_confere",
            "motor": "visao-folha claude (assinatura)", "texto": "ilegível"}
    faltam = {(NUM[0]["tipo"], NUM[0]["norma"])}
    r = R.completar_visao(_pdf_repetido(tmp_path / "g.pdf", [230]), _e5(motor="ppocrv6@3.4 (CPU)"), [pago], faltam, R.leitor_vlm())
    assert r[0] == pago and [x["estado"] for x in r[1:]] == ["confere"]


def test_no_sem_servidor_fica_sem_o_leitor(monkeypatch):
    monkeypatch.setenv(R.ENV_VLM_URL, "http://127.0.0.1:9")
    assert R.vlm_no_ar(0.2) == {} and R.leitor_vlm() is None


def test_le_em_lotes_e_devolve_o_texto_do_recorte_certo(monkeypatch):
    pedidos = []
    monkeypatch.setattr(R.LeitorVLM, "_pedir", lambda self, pngs: pedidos.append(len(pngs)) or [
        str(np.asarray(Image.open(io.BytesIO(base64.b64decode(p)))).shape[1]) for p in pngs])
    recortes = {f"s{w}": np.zeros((10, w, 3), dtype="uint8") for w in range(50, 10, -1)}
    lidos = {k: v for parte in R.LeitorVLM("glm-ocr", "GLM-OCR").ler_folha(recortes) for k, v in parte.items()}
    assert pedidos == [16, 16, 8] and lidos == {f"s{w}": str(w) for w in range(11, 51)}


def test_prova_de_versao_nova_espera_a_vez_e_libera_a_placa(monkeypatch, tmp_path):
    from tools import atualizar_ocr as A
    ordem = []

    @contextlib.contextmanager
    def vez(sozinho=False):
        ordem.append("entra" if sozinho else "entra junto")
        yield
        ordem.append("sai")
    (tmp_path / "gab.json").write_text("[]")
    (tmp_path / "ocr-vlm").mkdir()
    for m in ("glm-ocr", "ppocrv6"):
        (tmp_path / "ocr-vlm" / f"prova-{m}.json").write_text("{}")
    monkeypatch.setattr(A, "CASA", tmp_path)
    monkeypatch.setattr(A, "GABARITO", tmp_path)
    monkeypatch.setattr(A, "_rodar", lambda *a, **k: ordem.append("prova"))
    monkeypatch.setattr(R, "vez_na_placa", vez)
    monkeypatch.setattr(R, "soltar_vlm", lambda: ordem.append("solta"))
    A.provar(tmp_path, "glm-ocr")
    A.provar(tmp_path, "ppocrv6")                            # este roda na CPU
    assert ordem == ["entra", "solta", "prova", "sai", "prova"]
