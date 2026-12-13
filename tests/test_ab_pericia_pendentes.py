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
