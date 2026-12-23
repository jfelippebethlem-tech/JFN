"""Cópia em corrente (23/12/2026): sem abrir um Python por arquivo, e o original só some com o md5 da cópia conferido."""
import time

from compliance_agent.aplicacao.estagios import arquivar as E7
from compliance_agent.aplicacao.estagios import texto as T
from compliance_agent.fluxo import corrente as C
from compliance_agent.fluxo import fila
from tests.fluxo_pg import DSN, esquema_tmp, precisa_pg  # noqa: F401 — fixture
from tests.test_estagio_arquivar import NuvemFalsa
from tests.test_estagio_texto import PROC, pdf_de, pg, rodar_e4  # noqa: F401 — fixture


class Nuvem(NuvemFalsa):
    def guardar(self, arquivo):
        self.corromper = arquivo.name == "ruim.pdf"
        return super().guardar(arquivo)


@precisa_pg
def test_corrente_guarda_apaga_o_conferido_e_mantem_o_que_nao_confere(pg, esquema_tmp, tmp_path, monkeypatch):  # noqa: F811
    _, cap = pg
    con = fila.conectar(DSN, esquema_tmp)
    con.execute("INSERT INTO liberacao(estagio) VALUES ('E7') ON CONFLICT DO NOTHING")
    nuvem = Nuvem()
    monkeypatch.setattr(E7, "obter_destino", lambda: nuvem)
    monkeypatch.setattr(E7, "obter_fila_legada", lambda: set())
    arqs = {}
    for i, n in enumerate(("bom1.pdf", "ruim.pdf", "bom2.pdf"), 1):
        p = pdf_de(tmp_path / n, ["nativa"] * i)
        rodar_e4(cap, tmp_path, p)
        sha = T.sha256_arquivo(p)
        arqs[n] = (p, f"arquivar:{PROC}|sei:111|{sha[:16]}")
        fila.enfileirar(con, "arquivar", arqs[n][1],
                        {"processo": PROC, "doc_id": "sei:111", "sha256": sha, "arquivo": str(p), "dsn": DSN, "esquema": cap,
                         "raiz_texto": str(tmp_path / "texto"), "estagio": "E7"}, recursos=["disco"])
    r = C.trabalhar("arquivar", "itcampo", time.time() + 60, dsn=DSN, esquema=esquema_tmp, esperar_s=0.1)
    assert r["feito"] == 2, r
    assert not arqs["bom1.pdf"][0].exists() and not arqs["bom2.pdf"][0].exists()
    assert arqs["ruim.pdf"][0].is_file() and fila.estado_de(con, arqs["ruim.pdf"][1]) != "feito"
