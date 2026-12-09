"""9/12/2026: com o host da Câmara fora do ar, cada ano esperava 2 × 60 s (18 min no orquestrador da folha, que
estourava o teto antes do TJRJ e do Estado) e o resumo não dizia ok=False."""
import requests

from compliance_agent.pcrj import camara_servidores as C


def test_sem_conexao_desiste_dos_outros_anos_e_declara(tmp_path, monkeypatch):
    tentados = []

    def baixar(ano, session, timeout=60):
        tentados.append(ano)
        raise requests.ConnectTimeout("connect timeout")
    monkeypatch.setattr(C, "baixar_ano", baixar)
    r = C.coletar(ano_min=2018, ano_max=2026, db_path=tmp_path / "pcrj.db", pausa=0)
    assert tentados == [2018]
    assert r["ok"] is False and "sem conexão" in r["erro"] and r["anos"] == 0


def test_erro_que_nao_e_de_conexao_segue_degradando_por_ano(tmp_path, monkeypatch):
    class _S:
        def get(self, url, **kw):
            raise requests.ReadTimeout("read timeout")
    assert C.baixar_ano(2020, _S()) == []
