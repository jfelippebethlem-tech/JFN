"""A rotina que traz o arquivo dos próximos da fila do OCR: só busca o que falta, uma falha não para as outras e o prazo vale."""
from pathlib import Path

from compliance_agent.aplicacao.estagios import ocr_adiantar as OA
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures


class Con:
    def __init__(self, n):
        self.linhas = [(f"ocr:p|sei:{i}|x", {"processo": "p", "doc_id": f"sei:{i}", "sha256": f"{i:064x}"}) for i in range(n)]
        self.pedidos, self.voltas, self._r = [], [], []

    def execute(self, sql, par):
        if sql.startswith("UPDATE"):
            self.voltas.append(par[:2])
        else:
            self.pedidos.append(par)
            self._r = [] if "> now()" in sql else self.linhas
        return self

    def fetchall(self):
        return self._r


def _preparar(monkeypatch, aqui=(), quebra=(), lidos=()):
    buscados = []
    monkeypatch.setattr(OA.O, "ja_lido", lambda con, sha: int(sha, 16) in lidos)
    monkeypatch.setattr(OA.BO, "neste_no", lambda con, sha, raiz: Path("x") if int(sha, 16) in aqui else None)

    def localizar(con, processo, doc_id, sha, payload, no):
        if int(sha, 16) in quebra:
            raise RuntimeError("fora do ar")
        buscados.append(doc_id)
    monkeypatch.setattr(OA.O, "localizar_pdf", localizar)
    return buscados


def test_busca_so_o_que_falta_e_segue_depois_da_falha(monkeypatch):
    buscados = _preparar(monkeypatch, aqui={0, 3}, quebra={1})
    con = Con(5)
    c = OA.adiantar(con, "itcampo", 5, 60)
    assert buscados == ["sei:2", "sei:4"] and con.pedidos == [(OA.MARCA, "itcampo", 5), {"no": "itcampo", "n": 5}]
    assert c == {"na_fila": 5, "ja_aqui": 2, "ja_lidos": 0, "trazidos": 2, "falhas": 1}
    # o que veio volta já à fila; o que não veio volta marcado, e o estágio mostra o erro
    assert [v[0] for v in con.voltas] == ["{}", '{"buscar_na_vaga": true}', "{}", "{}", "{}"]


def test_para_no_prazo(monkeypatch):
    buscados = _preparar(monkeypatch)
    t = iter([0, 0, 1, 2, 99, 100])
    assert OA.adiantar(Con(5), "itcampo", 5, 10, relogio=lambda: next(t))["trazidos"] == 2 == len(buscados)


def test_indices_dos_outros_nos_sao_baixados_fora_da_vaga_da_placa(monkeypatch, tmp_path, capsys):
    """28/12/2026: o trabalho de OCR baixava até 890 MB de índices com a vaga da placa na mão (12 min)."""
    import os
    import time
    monkeypatch.setattr(OA.A, "dir_indices_outros", lambda: tmp_path)
    for n in ("vm1", "vm2"):
        (tmp_path / f"{n}.db").write_bytes(b"x")
        os.utime(tmp_path / f"{n}.db", (time.time() - 5.5 * 3600,) * 2)
    baixou = []
    monkeypatch.setattr(OA.A, "sincronizar_indices", lambda rc=None: baixou.append(1) or {"vm1": "x"})
    monkeypatch.setattr(OA.T, "conectar", lambda: type("C", (Con,), {"close": lambda self: None})(0))
    assert not OA.A.indices_velhos()                       # para `obter` ainda valem
    assert OA.main([]) == 0 and OA.main([]) == 0           # aqui já é hora, uma vez só
    assert baixou == [1] and not OA.A.indices_velhos()
    assert "ocr_adiantar: na_fila=0" in capsys.readouterr().out


def test_vaga_da_placa_so_para_quem_ja_tem_o_arquivo(monkeypatch):
    """28/12/2026: a placa esperava pacotes de 1 GB da nuvem com 48.959 documentos da fila já na máquina."""
    import pytest

    from compliance_agent.fluxo.fila import Adiado
    _preparar(monkeypatch, aqui={1})
    aqui, longe = f"{1:064x}", f"{2:064x}"
    OA.O.exigir_aqui(None, aqui, {}, "itcampo")
    with pytest.raises(Adiado, match=OA.O.A_CAMINHO):
        OA.O.exigir_aqui(None, longe, {}, "itcampo")
    for payload, no in (({"rel": "x/1.pdf"}, "itcampo"), ({"buscar_na_vaga": True}, "itcampo"), ({}, "vm3")):
        OA.O.exigir_aqui(None, longe, payload, no)


def test_um_braco_por_processo_cada_um_com_a_sua_conexao(monkeypatch):
    buscados = _preparar(monkeypatch)
    con, abertas = Con(4), []
    con.linhas[2][1]["processo"] = con.linhas[3][1]["processo"] = "q"

    def abrir():
        abertas.append(type("C", (Con,), {"close": lambda self: None})(0))
        return abertas[-1]
    c = OA.adiantar(con, "itcampo", 5, 60, abrir=abrir, paralelo=2)
    assert c["trazidos"] == 4 and len(buscados) == 4 and len(abertas) == 2 and not con.voltas


def test_copia_de_arquivo_ja_lido_volta_a_fila_sem_ser_buscada(monkeypatch):
    buscados = _preparar(monkeypatch, lidos={1})
    con = Con(3)
    c = OA.adiantar(con, "itcampo", 10, 60)
    assert c["ja_lidos"] == 1 and c["trazidos"] == 2 and "sei:1" not in str(buscados)
    assert ("{}", "ocr:p|sei:1|x") in con.voltas


@precisa_pg
def test_a_busca_corta_pela_ordem_da_fila_antes_de_olhar_o_payload(con):  # noqa: F811
    """01/01/2027: com o filtro do payload junto do LIMIT 400 o banco lia e ordenava os 155 mil da fila: 17,7 s por rodada."""
    import json
    for i, (prio, atraso, payload) in enumerate([(5, 1, {"nos": ["itcampo"]}), (1, 1, {"nos": ["itcampo"], "rel": "x"}),
                                                 (1, 1, {"nos": ["vm3"]}), (2, 1, {"nos": ["itcampo"]}), (0, -1, {"nos": ["itcampo"]})]):
        con.execute("INSERT INTO jobs(tipo, chave, estado, prioridade, disponivel_em, payload) VALUES ('ocr', %s, 'fila', %s, "
                    "now() - make_interval(hours => %s), %s)", (f"ocr:{i}", prio, atraso, json.dumps(payload)))
    sql = OA._SQL.replace("fluxo.jobs", "jobs")
    assert [r[0] for r in con.execute(sql, {"no": "itcampo", "n": 2}).fetchall()] == ["ocr:3", "ocr:0"]
    plano = "\n".join(r[0] for r in con.execute("EXPLAIN " + sql, {"no": "itcampo", "n": 2}).fetchall())
    assert plano.count("Limit") == 2 and "payload" not in plano.split("Limit")[-1]
