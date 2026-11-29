"""Cooldown da cascata entre PROCESSOS (29/11/2026): cada job da esteira é um processo novo; a recusa de cota
diária do Gemini tem de valer para o job seguinte, não só para o processo que a recebeu."""
import time

from compliance_agent.llm import free_llm as F


class _E(Exception):
    pass


def test_cota_diaria_pausa_30_min_e_rate_limit_comum_45_s():
    assert F._classificar_erro(_E("429 generate_content_free_tier_requests;GenerateRequestsPerDayPerProjectPerModel-FreeTier")) == ("cota-diaria", 1800.0)
    assert F._classificar_erro(_E("429 Too Many Requests")) == ("rate-limit", 45.0)


def test_pausa_longa_atravessa_processos_e_limpa():
    F._COOLDOWN.clear()
    F._marcar_cooldown("gemini", _E("429 ... PerDayPerProjectPerModel-FreeTier"))
    F._COOLDOWN.clear()                                   # "outro processo": memória vazia
    assert F._em_cooldown("gemini")                       # o arquivo lembra
    F._limpar_cooldown("gemini")
    assert not F._em_cooldown("gemini")


def test_pausa_curta_fica_so_na_memoria_e_vencida_nao_vale():
    F._COOLDOWN.clear()
    F._marcar_cooldown("groq", _E("timed out"))           # 20 s: não compartilha
    F._COOLDOWN.clear()
    assert not F._em_cooldown("groq")
    F._cooldown_gravar({"cohere": time.time() - 5})       # prazo vencido no arquivo não pausa
    assert not F._em_cooldown("cohere")


def test_arquivo_ilegivel_nao_quebra_a_cascata(tmp_path, monkeypatch):
    arq = tmp_path / "ruim.json"
    arq.write_text("{não é json", encoding="utf-8")
    monkeypatch.setenv("JFN_LLM_COOLDOWN", str(arq))
    F._COOLDOWN.clear()
    assert not F._em_cooldown("gemini")
