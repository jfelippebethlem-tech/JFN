"""A/B automático da perícia: pendente sem amostra é defeito ALTO (13/12/2026: `prefixo_cache` entrou sem processo e
sem arquivo de amostra — o ciclo saía «insuficiente»/adiado todo dia, sem rodar nada)."""
from tools import ab_pericia_bracos as AB


def test_pendente_sem_amostra_sai_rc_2_e_nao_adiado(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(AB, "RAIZ", tmp_path)
    monkeypatch.setattr(AB, "PENDENTES", {"corte_novo": {"interruptor": "x", "estado": "amostra.json"}})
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


def _amostra_por_processo(tmp_path, monkeypatch, comparaveis: dict):
    monkeypatch.setattr(AB, "RAIZ", tmp_path)
    monkeypatch.setattr(AB, "PENDENTES", {"corte": {"interruptor": "x", "estado": "a.json", "processo": "P0", "n": 3}})
    monkeypatch.setattr(AB, "_periciados_recentes", lambda exceto, n=8: [p for p in comparaveis if p != exceto])
    vistos = []

    def selecionar(processo, idx, n):
        vistos.append(processo)
        d = AB._ler()
        d["itens"] += [{"processo": processo, "chave": f"{processo}{i}", "bracos": {}} for i in range(comparaveis.get(processo, 0))][:n]
        AB._gravar(d)
    monkeypatch.setattr(AB, "selecionar", selecionar)
    monkeypatch.setattr(AB, "rodar", lambda *a: None)
    return vistos


def test_processo_da_config_sem_fatia_comparavel_amostra_dos_periciados_recentes(tmp_path, monkeypatch, capsys):
    """16/12/2026: os fatos do processo fixo mudaram depois do laudo — 32 fatias, 0 comparáveis, rc 2 todo dia."""
    vistos = _amostra_por_processo(tmp_path, monkeypatch, {"P0": 0, "P1": 2, "P2": 5, "P3": 9})
    AB.automatico()
    assert vistos == ["P0", "P1", "P2"] and len(AB._ler()["itens"]) == 3
    assert "SEM AMOSTRA" not in capsys.readouterr().out


def test_nenhuma_fatia_comparavel_em_lugar_nenhum_e_adiado_nao_defeito(tmp_path, monkeypatch, capsys):
    _amostra_por_processo(tmp_path, monkeypatch, {"P0": 0, "P1": 0})
    assert AB.automatico() == 75
    assert "próximo ciclo" in capsys.readouterr().out


def test_frase_entra_no_fim_da_regra_certa_e_regra_inexistente_falha():
    import pytest

    from compliance_agent.aplicacao.estagios import periciar as P
    for braco in ("r8_reforco", "r1_formal"):
        (regra, frase), = AB.BRACOS[braco]["regras"].items()
        novo = AB.com_frases(P.REGRAS, {regra: frase})
        linha = next(x for x in novo.split("\n") if x.startswith(f"{regra}. "))
        assert linha.endswith(frase) and len(novo) == len(P.REGRAS) + len(frase) + 1
    assert AB.com_frases(P.REGRAS, {}) == P.REGRAS
    with pytest.raises(KeyError):
        AB.com_frases(P.REGRAS, {"R99": "x"})
