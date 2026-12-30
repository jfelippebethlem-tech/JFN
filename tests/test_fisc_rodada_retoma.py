"""30/12/2026: a coleta semanal recomeçava do zero a cada reinício, e a pausa da Prefeitura não pode calar o Estado."""
import asyncio
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fisc_coletar_tudo as F  # noqa: E402

OK = {"verificado": True, "itens": []}


def test_retoma_na_semana_e_recomeca_depois(tmp_path):
    arq, hoje = tmp_path / "r.json", date(2026, 12, 28)
    r = F.Rodada(arq, "--incremental", hoje)
    assert not r.retomada
    r.marcar("pix")
    r = F.Rodada(arq, "--incremental", date(2026, 12, 30))
    assert r.retomada and r.feita("pix") and not r.feita("pncp:20260701")
    assert not F.Rodada(arq, "--incremental", date(2027, 1, 4)).retomada          # a segunda seguinte
    assert not F.Rodada(arq, "", hoje).retomada                                    # outro modo
    r.encerrar()
    assert not F.Rodada(arq, "--incremental", hoje).retomada
    arq.write_text("{cortado")
    assert not F.Rodada(arq, "--incremental", hoje).retomada


class Con:
    def execute(self, *_):
        return self

    def fetchall(self):
        return [("estado",), ("orgao_da_prefeitura",)]

    def __iter__(self):
        return iter(self.fetchall())


def _rodar(monkeypatch, tmp_path, prefeitura, falha=()):
    vistos = []

    async def contratos(di, df, cnpj_orgao="PREFEITURA"):
        vistos.append(cnpj_orgao)
        return {"verificado": cnpj_orgao not in falha, "itens": []}

    async def licitacoes(di, df):
        vistos.append("licitacoes")
        return OK

    async def termos(con, limite):
        vistos.append("termos")
        return {"consultados": 0, "com_termo": 0, "termos": 0, "falhas": 0}
    monkeypatch.setattr(F.pncp, "coletar_contratos_pcrj", contratos)
    monkeypatch.setattr(F.pncp, "coletar_contratacoes_municipio_rio", licitacoes)
    monkeypatch.setattr(F.pncp, "coletar_termos_municipio", termos)
    monkeypatch.setattr(F, "gravar_contratos", lambda *_: 0)
    monkeypatch.setattr(F, "gravar_licitacoes", lambda *_: 0)
    monkeypatch.setattr(F, "_semestres", lambda *_: [("20260701", "20261230")])
    monkeypatch.setattr(F, "_no_escopo", lambda con, c, esferas=("estado", "prefeitura"): c == "estado" or "prefeitura" in esferas)
    asyncio.run(F._pncp(Con(), 2026, F.Rodada(tmp_path / "r.json", "x"), prefeitura=prefeitura))
    return vistos


def test_sem_prefeitura_o_estado_continua(monkeypatch, tmp_path):
    assert _rodar(monkeypatch, tmp_path, False) == ["licitacoes", "estado"]


def test_com_prefeitura_vem_tudo_e_so_o_incompleto_volta(monkeypatch, tmp_path):
    assert _rodar(monkeypatch, tmp_path, True, falha=("estado",)) == ["PREFEITURA", "licitacoes", "estado", "orgao_da_prefeitura", "termos"]
    assert _rodar(monkeypatch, tmp_path, True) == ["estado", "termos"]
