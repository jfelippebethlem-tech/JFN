"""
Configuração de coleta do pytest.

Auto-marca como `network` os módulos de teste que tocam serviços externos
(PNCP/SEI/Receita/SIAFE/Chrome) — eles podem pendurar quando a VM (IP GCP) é
barrada por WAF/DNS. Assim a suíte rápida do dia a dia roda limpa:

    pytest -m "not network and not integration"

e os de rede ficam disponíveis explicitamente:

    pytest -m network

Marcar num lugar só evita poluir 6 arquivos com decorators e mantém o critério
auditável. Ver docs/PLANO-BENCHMARKS-E-CODIFICACAO-2026-06-09.md.
"""
import os
import sys
from pathlib import Path

import pytest

# O0.3 (24/11/2026): o painel é falha-fechado — `testclient` (TestClient in-process) só conta como
# localhost com JFN_ENV=teste. Fixado ANTES de qualquer `import server` dos módulos de teste.
os.environ.setdefault("JFN_ENV", "teste")


def _sem_o_motor(env) -> list[str]:
    """Tira do ambiente o que o supervisor entrega aos jobs (`deploy/fluxo/producao.env` e os interruptores). 31/12/2026: a sessão
    aberta pelo motor herdava `JFN_INDICE_CENTRAL=1`, e os testes gravaram 637 pacotes de mentira no índice central real; a busca de
    070002/021988/2025 passou a responder «não vieram agora». O DSN fica: os testes de PostgreSQL usam esquema próprio."""
    import json
    from pathlib import Path
    fora = {"JFN_INTERRUPTORES", "JFN_INDICE_CENTRAL", "JFN_NO", "JFN_CLAUDE_VAGAS"}
    producao = Path(__file__).resolve().parent.parent / "deploy" / "fluxo" / "producao.env"
    if producao.exists():
        fora |= {ln.split("=", 1)[0].strip() for ln in producao.read_text(encoding="utf-8").splitlines() if "=" in ln and ln[:1] != "#"}
    try:
        fora |= set(json.loads(env.get("JFN_INTERRUPTORES") or "{}"))
    except ValueError:
        pass
    tirados = sorted(k for k in fora if k in env)
    for k in tirados:
        del env[k]
    return tirados


_sem_o_motor(os.environ)


def _bind_na_faixa(bind, portas):
    """`socket.bind` que troca a porta aleatória de 127.0.0.1 pela primeira livre de `portas`."""
    import socket

    def novo(s, fim):
        if s.type == socket.SOCK_STREAM and tuple(fim[:2]) == ("127.0.0.1", 0):
            for p in portas:
                try:
                    return bind(s, ("127.0.0.1", p))
                except OSError:
                    continue
        return bind(s, fim)
    return novo


def _na_fatia_do_motor() -> bool:
    try:
        return "jfn-coletor.slice" in Path("/proc/self/cgroup").read_text(encoding="utf-8")
    except OSError:
        return False


if _na_fatia_do_motor():
    # 01/01/2027: a suíte da VM-2 roda na fatia cujo filtro de saída só libera portas fixas; o servidor que o teste sobe usa
    # a faixa do `proxy_cache` (do fim para o começo), sem abrir nada no filtro
    import socket as _socket

    from compliance_agent.llm.proxy_cache import PORTAS as _PORTAS
    _socket.socket.bind = _bind_na_faixa(_socket.socket.bind, _PORTAS[::-1])

# `tests/` no sys.path para que os módulos de teste possam importar `helpers_ambiente`
# (o "este ambiente tem os dados?" de um lugar só). Sem isto o import falha na COLETA, que é
# pior que a falha original: derruba o arquivo inteiro.
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Módulos cujos testes batem em rede (apurado por grep httpx/playwright/portais
# + os hangs documentados no handoff 2026-06-09: PNCP/SEI/Receita).
_MODULOS_REDE = {
    "test_jfn2_onda6",       # PNCP
    "test_jfn2_onda8",       # integração externa
    "test_jfn2_onda12",      # integração externa
    "test_jfn2_sei",         # SEI (WAF)
    "test_relatorio_riscos",  # consulta externa
    "test_offline",          # exercita caminhos de fallback de rede
}


def pytest_addoption(parser):
    """`--update-rotas`: regrava o inventário de rotas do server.

    A opção estava DOCUMENTADA em `tests/test_server_snapshot.py` e não existia — o pytest
    recusava a linha de comando e a única saída era "apagar o golden e rodar de novo", que é
    armadilha: o golden se regenera com o que estiver lá, inclusive uma rota perdida no meio de
    um refactor, e o teste volta ao verde sem ninguém ter olhado o diff. (2026-08-03)
    """
    parser.addoption("--update-rotas", action="store_true", default=False,
                     help="regrava tests/golden/server_rotas.txt após mudança INTENCIONAL de rotas")


def pytest_collection_modifyitems(config, items):
    for item in items:
        nome = item.module.__name__.split(".")[-1]
        if nome in _MODULOS_REDE:
            item.add_marker(pytest.mark.network)


# Módulos cujos testes ESCREVEM no DB criando os próprios dados (OBs, memória, hipóteses) → isolar num
# tmp DB para NÃO poluir a `compliance.db` de produção ("TESTE LTDA"/"missão de teste") nem disputar o write
# lock com o jfn.service vivo. Resolvido via env JFN_DB (compliance_agent.database.models._resolver_db).
_MODULOS_ISOLAR_DB = {"test_offline", "test_goal_modes_smoke", "test_dossie_smoke",
                      "test_anomalia_receita"}


@pytest.fixture(autouse=True)
def _isola_db(request, tmp_path, monkeypatch):
    nome = request.module.__name__.split(".")[-1]
    if nome in _MODULOS_ISOLAR_DB:
        monkeypatch.setenv("JFN_DB", str(tmp_path / "test_compliance.db"))
    # 11/11/2026: o trace do LLM (free_llm._trace) passou a gravar cada tentativa do Gemini — teste com
    # HTTP mockado não pode entrar no `data/llm_trace.db` real e inflar a medição de volume (§4.1).
    monkeypatch.setenv("JFN_LLM_COOLDOWN", str(tmp_path / "llm_cooldown_teste.json"))   # cooldown entre processos
    # 24/12/2026: no it-campo o 4º leitor do OCR está NO AR; o teste que não o dubla mede como se ele não existisse
    monkeypatch.setenv("JFN_OCR_VLM_URL", "http://127.0.0.1:9")
    # 25/12/2026: saber se um nó está no ar abre conexão de verdade; quem testa a queda troca a resposta
    from compliance_agent import no_fora
    from compliance_agent.aplicacao.estagios import binario_onde
    monkeypatch.setattr(no_fora, "fora", lambda host: False)
    monkeypatch.setattr(binario_onde, "adiar_sem_alcance", lambda *a, **k: 0)      # mexeria na fila do PG do ambiente
    # 29/11/2026: porta «só com captura completa» (perícia de execução e conferência do Opus) lê o acervo REAL; os
    # testes que não são dela rodam sem ela. Os da porta ligam com "1" (test_conferencia_captura_completa e cia).
    monkeypatch.setenv("JFN_CONFERENCIA_SO_CAPTURA_COMPLETA", "0")
    monkeypatch.setenv("JFN_PERICIA_SO_CAPTURA_COMPLETA", "0")
    # 29/11/2026: o complemento do E3 pela pesquisa PÚBLICA abriria a rede; testes o ligam com um navegador falso
    monkeypatch.setenv("JFN_E3_COMPLEMENTO_PUBLICO", "0")
    monkeypatch.setenv("JFN_RECORTE_GPU", "0")       # 3ª leitura na GPU e 4º passo por IA com visão: só com leitor falso
    monkeypatch.setenv("JFN_RECORTE_VISAO", "0")
    if not __import__("os").environ.get("JFN_LLM_TRACE_DB"):
        monkeypatch.setenv("JFN_LLM_TRACE_DB", str(tmp_path / "llm_trace_teste.db"))
    # 22/11/2026: a fila de íntegras grava o tempo por etapa de cada processo — processo de teste não entra na medição.
    monkeypatch.setenv("JFN_INTEGRA_ETAPAS", str(tmp_path / "sei_integra_etapas_teste.jsonl"))
    # 22/11/2026: a porta PAGA do OpenRouter (`llm/openrouter_pago`) nunca enxerga a chave real em teste — sem arquivo
    # de chave ela fica desligada; quem testa a porta aponta para um arquivo falso. Livro de gasto também desviado.
    monkeypatch.setenv("JFN_OR_PAGO_ENV", str(tmp_path / "sem_chave_paga.env"))
    monkeypatch.setenv("JFN_OR_PAGO_GASTO", str(tmp_path / "openrouter_pago_gasto_teste.json"))
    # 24/11/2026 (O7.1): as rotas migradas leem a visão materializada (E15) — teste nunca lê a de produção
    # (data/visoes): pasta vazia por teste, a rota cai no cálculo legado sobre a base do próprio teste.
    monkeypatch.setenv("JFN_VISOES_DIR", str(tmp_path / "visoes_teste"))
    # 24/11/2026: crédito pago só com autorização do dono (`llm/autorizacao_paga`) — teste nunca herda o id do shell
    # nem lê o livro real; quem testa a camada paga grava um livro temporário (tests/autorizacao_paga_dubles.py).
    monkeypatch.delenv("JFN_LLM_AUTORIZACAO_PAGA", raising=False)
    monkeypatch.setenv("JFN_LLM_AUTORIZACOES", str(tmp_path / "sem_autorizacoes.yaml"))
    # 4/12/2026: teste rodado num nó do fluxo não herda as chaves que tiram o Claude da tarefa (`porta_assinatura`)
    for k in ("JFN_SEM_ASSINATURA", "JFN_OPUS_FORA_PERICIA"):
        monkeypatch.delenv(k, raising=False)
    # 4/12/2026: o `obter` que não acha baixa os índices dos outros nós (rclone real, ~/.zelador de produção) e grava a
    # marca da tentativa ao lado deles — teste nunca: pasta vazia por teste e sincronização que não baixa nada; quem
    # testa a sincronização a substitui por um dublê (tests/test_armazenamento_zelador.py)
    from compliance_agent import armazenamento as _A
    monkeypatch.setattr(_A, "sincronizar_indices", lambda rc=None: {})
    monkeypatch.setattr(_A, "dir_indices_outros", lambda: tmp_path / "indices_outros_teste")
    yield


# ─────────────────────────────────────────────────────────────────────────────
# Falha de AMBIENTE não é regressão (2026-08-02)
#
# O runner do GitHub não tem a `compliance.db` (2,6 GB, não versionada) — mas ELA APARECE lá,
# vazia, criada por testes que escrevem. Guard por existência de arquivo (`Path(_DB).exists()`)
# passa, o teste roda contra um banco sem tabelas e morre com "no such table". O `ci_delta` lê
# isso como REGRESSÃO NOVA e reprova o CI; foi assim que 4 testes viraram alarme falso num dia,
# cada um exigindo uma linha na BASE-FALHAS-CI.txt — remendo que não escala.
#
# Aqui a falha vira SKIP, mas SÓ quando o ambiente comprovadamente não tem a base utilizável.
# Na VM (base completa) `_BASE_UTILIZAVEL` é True e qualquer "no such table" continua FALHANDO,
# como tem de ser: é o mesmo princípio da casa — INDISPONÍVEL ≠ 0, e ambiente ≠ código.
# ─────────────────────────────────────────────────────────────────────────────
def _base_utilizavel() -> bool:
    import sqlite3
    from pathlib import Path
    try:
        from compliance_agent.reporting.intel_base import _DB
    except Exception:
        return False
    p = Path(_DB)
    if not p.exists() or p.stat().st_size < 1_000_000:      # base vazia/embrionária não conta
        return False
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            n = con.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return False
    return n > 20        # a base real tem dezenas de tabelas; a criada por teste, poucas


_BASE_UTILIZAVEL = _base_utilizavel()
# 11/11/2026: no runner a base criada por teste passou a sair CORROMPIDA (dois criadores concorrentes) em vez
# de vazia — 20 "regressões" no delta (gabarito, filial, leitura dupla, OBs coerentes, osint) que na VM passam.
_SINTOMAS_SEM_BASE = ("no such table", "no such column", "unable to open database file",
                      "disk i/o error", "file is not a database", "malformed database schema")


def _de_outro_banco(call) -> bool:
    """A conexão que estava em uso na falha é de um banco do próprio teste? 31/12/2026: os 11 testes de `nuvens_para_hd2` quebraram
    com «no such table: copias» no índice do armazenamento e passaram dois dias como «AMBIENTE sem compliance.db»."""
    import sqlite3
    from pathlib import Path
    for quadro in reversed(getattr(call.excinfo, "traceback", None) or []):
        for v in list(quadro.frame.f_locals.values()):
            if isinstance(v, sqlite3.Connection):
                try:
                    arq = v.execute("PRAGMA database_list").fetchone()[2]
                except sqlite3.Error:
                    continue
                return Path(arq).name != "compliance.db"      # '' = banco em memória, também do teste
    return False


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_runtest_makereport(item, call):
    rel = yield
    rep = rel.get_result()
    if _BASE_UTILIZAVEL or rep.when != "call" or rep.outcome != "failed":
        return
    texto = str(getattr(call, "excinfo", "") or "").lower() + str(rep.longrepr or "").lower()
    if any(s in texto for s in _SINTOMAS_SEM_BASE) and not _de_outro_banco(call):
        rep.outcome = "skipped"
        rep.longrepr = (__file__, 0,
                        "AMBIENTE sem compliance.db utilizável (tabelas ausentes) — "
                        "não é regressão de código; roda na VM com a base real")


@pytest.fixture(scope="module")
def servidor_sem_boot_externo():
    """Para teste que abre `with TestClient(app)`: o ciclo de vida do `server` subia o agente SIAFE
    (navegador + LOGIN real com as credenciais do `.env`; fora do boot desde 30/12/2026) e aquece o relatório consultando Receita/PNCP.
    Teste não faz login no SIAFE (sessão única por IP: disputa a sessão do coletor) nem bate em site."""
    import server
    from compliance_agent.reporting import inteligencia

    async def _sem_agente():
        raise RuntimeError("agente SIAFE desligado em teste")

    async def _sem_rede(*_a, **_k):
        return {}

    mp = pytest.MonkeyPatch()
    mp.setattr(server, "get_agent", _sem_agente)
    mp.setattr(inteligencia, "_enriquecer", _sem_rede)
    # O4.2: o boot barra /api/* com 503 se o schema Alembic não estiver em head — o banco do ambiente de
    # teste não é o vivo carimbado. A trava em si tem teste próprio (tests/test_migrar_alembic.py).
    from compliance_agent.database import migrar
    mp.setattr(migrar, "verificar_schema", lambda *_a, **_k: {"ok": True, "atual": "teste", "head": "teste"})
    yield
    mp.undo()


@pytest.fixture(autouse=True)
def _foco_meio_a_meio(tmp_path_factory, monkeypatch):
    """A suíte não lê o config/foco.yaml VIVO: o dono liga/desliga o `exclusivo` (9/12/2026, «só o período Couto») e
    os testes medem a reserva padrão de 50%. Quem testa o yaml real passa o caminho a `foco.config(caminho)`."""
    from compliance_agent import foco
    cfg = tmp_path_factory.mktemp("foco") / "foco.yaml"
    cfg.write_text("periodo_couto:\n  ligado: true\n  fracao: 0.5\n", encoding="utf-8")
    monkeypatch.setattr(foco, "CONFIG", cfg)


@pytest.fixture(autouse=True)
def _soma_global_da_api_sem_pg(monkeypatch):
    """17/12/2026: a trava global do crédito do mês (`claude_api._soma_global`) lê o PG real; sob pytest a soma dos
    outros nós é zero, salvo o teste que a troca de propósito."""
    from compliance_agent.llm import claude_api
    monkeypatch.setattr(claude_api, "_soma_global", lambda no, ciclo, meu: meu)
    monkeypatch.setenv("JFN_CLAUDE_ORCAMENTO_LIVRE", "0")   # 23/12/2026: sem o env, `orcamento.livre` lê o PG real
    # 18/12/2026 (dono: «use somente batch na api»): a regra nasce LIGADA; os testes do caminho síncrono o exercitam
    # com ela desligada, e `test_so_lote_*` a liga de propósito
    monkeypatch.setenv("JFN_API_SO_LOTE", "0")
