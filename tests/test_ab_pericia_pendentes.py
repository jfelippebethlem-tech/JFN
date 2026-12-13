"""A/B automático da perícia: pendente sem amostra é defeito ALTO (13/12/2026: `prefixo_cache` entrou sem processo e
sem arquivo de amostra — o ciclo saía «insuficiente»/adiado todo dia, sem rodar nada)."""
from tools import ab_pericia_bracos as AB


def test_pendente_sem_amostra_sai_rc_2_e_nao_adiado(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(AB, "RAIZ", tmp_path)
    monkeypatch.setattr(AB, "PENDENTES", {"prefixo_cache": {"interruptor": "x", "estado": "amostra.json"}})
    assert AB.automatico() == 2
    assert "SEM AMOSTRA" in capsys.readouterr().out


def test_toda_pendente_nova_declara_o_processo_da_amostra():
    # `lacunas_enxutas` usa a amostra-base histórica (5 processos, selecionada à mão em 12/12)
    for braco, cfg in AB.PENDENTES.items():
        assert braco in AB.BRACOS, braco
        assert cfg.get("processo") or braco == "lacunas_enxutas", f"{braco}: sem `processo` — o automático não roda"


def test_corte_que_pesa_mais_que_o_ruido_nao_passa():
    """13/12/2026: prefixo cacheável passou na qualidade com peso +24,3% e o automático ligou o interruptor."""
    def b(peso):
        return {"pares": 6, "iguais": 6, "perdidos": 0, "achados": 2, "prosa": 100, "peso": peso}
    def d(peso):
        return {"itens": [{"bracos": {"ruido": b(0.16), "ruido2": b(0.15), "x": b(peso)}} for _ in range(AB.MIN_FATIAS)]}
    assert AB.decidir(d(0.20), "x")[0] is False
    assert AB.decidir(d(0.14), "x")[0] is True
