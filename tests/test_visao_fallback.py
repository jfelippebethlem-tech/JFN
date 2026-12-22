"""Fallback de visão: ordem, teto, kill-switch e o motivo dizível. Tudo offline."""
import pytest

from compliance_agent.llm import visao

IMG = b"\xff\xd8\xff\xe0fake-jpeg"


@pytest.fixture(autouse=True)
def _zera(monkeypatch):
    """Cada teste começa com o contador limpo e as chaves controladas."""
    visao._gastas = 0
    for k in ("JFN_VISAO_OFF", "JFN_VISAO_TETO", "JFN_VISAO_PROVEDORES"):
        monkeypatch.delenv(k, raising=False)
    for k in ("OPENROUTER_API_KEY", "NVIDIA_API_KEY", "GEMINI_API_KEY", "GEMINI_API_KEYS",
              "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
        monkeypatch.setenv(k, "chave-de-teste")
    monkeypatch.setattr(visao, "anthropic_autorizado", lambda: False)   # API paga só onde o teste liga


def _falha_todos(monkeypatch):
    monkeypatch.setattr(visao, "_via_openai_compat", lambda *a, **k: (None, None))
    monkeypatch.setattr(visao, "_via_gemini", lambda *a, **k: (None, None))


def test_kill_switch_desliga_sem_gastar(monkeypatch):
    monkeypatch.setenv("JFN_VISAO_OFF", "1")
    r = visao.descrever(IMG, "oi")
    assert not r["ok"] and "desligado" in r["motivo"]
    assert visao.requisicoes_gastas() == 0


def test_teto_para_antes_de_chamar(monkeypatch):
    monkeypatch.setenv("JFN_VISAO_TETO", "2")
    _falha_todos(monkeypatch)
    for _ in range(3):
        visao.descrever(IMG, "oi")
    r = visao.descrever(IMG, "oi")
    assert not r["ok"] and "teto" in r["motivo"]


def test_primeiro_provedor_que_responde_encerra(monkeypatch):
    monkeypatch.setenv("JFN_VISAO_PROVEDORES", "openrouter,nvidia")
    chamados = []

    def _oc(base, chave, modelos, img, prompt, mt):
        chamados.append(base)
        return "descrição", modelos[0]

    monkeypatch.setattr(visao, "_via_openai_compat", _oc)
    r = visao.descrever(IMG, "oi")
    assert r["ok"] and r["provedor"] == "openrouter"
    assert len(chamados) == 1, "não pode seguir consultando depois de obter resposta"


def test_cai_para_o_proximo_provedor(monkeypatch):
    """OpenRouter falha, NVIDIA responde — é o fallback fazendo o trabalho."""
    monkeypatch.setenv("JFN_VISAO_PROVEDORES", "openrouter,nvidia")
    def _oc(base, chave, modelos, img, prompt, mt):
        return (None, None) if "openrouter" in base else ("veio da nvidia", modelos[0])

    monkeypatch.setattr(visao, "_via_openai_compat", _oc)
    r = visao.descrever(IMG, "oi")
    assert r["ok"] and r["provedor"] == "nvidia"
    assert visao.requisicoes_gastas() == 2


def test_restringir_provedores_respeita_a_lista(monkeypatch):
    """`JFN_VISAO_PROVEDORES=openrouter` é como ficar só no $0 estrutural."""
    monkeypatch.setenv("JFN_VISAO_PROVEDORES", "openrouter")
    _falha_todos(monkeypatch)
    visao.descrever(IMG, "oi")
    assert visao.requisicoes_gastas() == 1, "consultou provedor fora da lista pedida"


def test_sem_chave_nenhuma_diz_sem_provedor(monkeypatch):
    for k in ("OPENROUTER_API_KEY", "NVIDIA_API_KEY", "GEMINI_API_KEY", "GEMINI_API_KEYS",
              "CLOUDFLARE_API_TOKEN"):
        monkeypatch.setenv(k, "")
    r = visao.descrever(IMG, "oi")
    assert not r["ok"] and r["motivo"] == "sem provedor com chave"


def test_falha_de_todos_nao_se_confunde_com_ausencia(monkeypatch):
    """INDISPONÍVEL ≠ 0: 'todos falharam' e 'sem provedor' são estados diferentes."""
    _falha_todos(monkeypatch)
    r = visao.descrever(IMG, "oi")
    assert not r["ok"] and r["motivo"] == "todos os provedores falharam"


def test_nunca_levanta_excecao(monkeypatch):
    """Visão é enriquecimento — não pode derrubar a análise que a chamou."""
    def _explode(*a, **k):
        raise RuntimeError("provedor caiu")

    monkeypatch.setattr(visao, "_via_openai_compat", _explode)
    monkeypatch.setattr(visao, "_via_gemini", _explode)
    with pytest.raises(RuntimeError):
        visao._via_openai_compat()          # confirma que o dublê realmente levanta
    r = visao.descrever(IMG, "oi")
    assert r["ok"] is False


def test_modelos_openrouter_sao_todos_free():
    """Regra absoluta: no OpenRouter, SEMPRE `:free`."""
    assert all(m.endswith(":free") for m in visao.OPENROUTER_VISAO)


def test_gemini_vem_primeiro_e_sem_ids_mortos():
    """09/11/2026: dono aceitou o free do Gemini; a lista de 25/07 tinha 4 ids que sumiram dos catálogos."""
    # 17/12/2026: o Haiku pago vem antes, mas só com autorização do livro (`anthropic_autorizado`); entre os grátis
    # o Gemini segue 1º.
    assert visao.ORDEM_PADRAO[:2] == ("anthropic", "gemini")
    todos = visao.OPENROUTER_VISAO + visao.NVIDIA_VISAO + visao.GEMINI_VISAO + visao.CLOUDFLARE_VISAO
    for morto in ("gemini-2.0-flash", "nemotron-nano-12b-v2-vl", "llama-3.2-11b-vision"):
        assert not any(morto in m for m in todos), morto
    assert all(m.endswith(":free") for m in visao.OPENROUTER_VISAO)


def test_haiku_pela_api_vem_primeiro_quando_autorizado(monkeypatch):
    """17/12/2026: com autorização do livro para `ocr_visao`, o Haiku com visão responde antes dos grátis."""
    from compliance_agent.llm import claude_api
    monkeypatch.setattr(visao, "anthropic_autorizado", lambda: True)
    monkeypatch.setattr(claude_api, "ler_imagem", lambda t, img, p, **k: ("12.345,67", "claude-haiku-5-5", 0.00003))
    monkeypatch.setattr(visao, "_via_gemini", lambda *a, **k: pytest.fail("grátis não deveria ser chamado"))
    r = visao.descrever(IMG, "leia")
    assert r == {"ok": True, "texto": "12.345,67", "provedor": "anthropic", "modelo": "claude-haiku-5-5@api"}


def test_sem_resposta_da_api_cai_nos_gratis(monkeypatch):
    from compliance_agent.llm import claude_api
    monkeypatch.setattr(visao, "anthropic_autorizado", lambda: True)
    monkeypatch.setattr(claude_api, "ler_imagem", lambda *a, **k: None)
    monkeypatch.setattr(visao, "_via_gemini", lambda *a, **k: ("99", "gemini-x"))
    r = visao.descrever(IMG, "leia")
    assert r["ok"] and r["provedor"] == "gemini"


def test_sem_autorizacao_do_livro_a_api_fica_de_fora(monkeypatch):
    """A perna paga só entra com o id do livro cobrindo `ocr_visao` — sem ele, recusa honesta, nada chamado."""
    from compliance_agent.llm import autorizacao_paga as AP
    monkeypatch.delenv("JFN_LLM_AUTORIZACAO_PAGA", raising=False)
    assert AP.motivo_recusa(AP.id_do_ambiente(), tarefa="ocr_visao", provedor="api_anthropic")


def test_cota_diaria_esgotada_nao_e_pedida_de_novo_no_processo(monkeypatch):
    """22/12/2026: 33 recusas por número prendiam a conferência de OCR por 35 min."""
    import httpx
    monkeypatch.setattr(visao, "_sem_cota_no_dia", set())
    monkeypatch.setenv("GEMINI_API_KEYS", "k1 k2")
    pedidos = []

    def post(url, params, **_):
        pedidos.append((params["key"], url))
        corpo = "GenerateRequestsPerDayPerProjectPerModel-FreeTier" if params["key"] == "k1" else "PerMinute"
        return httpx.Response(429, text=corpo)
    monkeypatch.setattr(httpx, "post", post)
    n = len(visao.GEMINI_VISAO)
    assert visao._via_gemini(b"x", "p", 10) == (None, None) and len(pedidos) == 2 * n
    assert visao._via_gemini(b"x", "p", 10) == (None, None)
    assert [k for k, _ in pedidos[2 * n:]] == ["k2"] * n            # por minuto volta a tentar; por dia, não
