# -*- coding: utf-8 -*-
"""Travas do freebuff no estilo `claude -p` (tools/freebuff_p.py): aviso de política desliga o dia, teto diário,
pedido diferente a cada chamada, credencial nunca sai (o dado do JFN vai inteiro — dono 30/11), o contrato de `pensar`
da conferência do Opus e o modo sombra (responde sem aplicar)."""
import json

from tools import freebuff_p as F


def _montar(monkeypatch, tmp_path, tela="", resposta='{"ok": 1}'):
    enviados = []
    monkeypatch.setattr(F, "PASTA", tmp_path / "fila")
    monkeypatch.setattr(F, "ESTADO", tmp_path / "estado")
    monkeypatch.setattr(F, "_viva", lambda *a: True)
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    monkeypatch.setenv("JFN_FREEBUFF_INTERVALO", "0")

    def tmux(*a):
        if a[0] == "send-keys":
            enviados.append(a[3])
            if a[3] != "/new" and resposta is not None:
                (tmp_path / "fila" / "resposta.txt").write_text(resposta)
        return tela if a[0] == "capture-pane" else ""
    monkeypatch.setattr(F, "_tmux", tmux)
    return enviados


def test_dado_vai_inteiro_e_credencial_sai(monkeypatch, tmp_path):
    enviados = _montar(monkeypatch, tmp_path)
    monkeypatch.setenv("JFN_TESTE_API_KEY", "valor-secreto-do-env-123")
    prompt = ("sócio 123.456.789-00 do processo; chave gsk_abcdefghijklmnop1234 e valor-secreto-do-env-123; "
              "Authorization: Bearer abcdefghijklmnopqrstu")
    rc, txt = F.perguntar(prompt, "SEI-1")
    assert rc == 0 and txt == '{"ok": 1}'
    tarefa = next((tmp_path / "fila").glob("tarefa_*.txt")).read_text()
    assert "123.456.789-00" in tarefa                       # dado do JFN inteiro (dono 30/11)
    assert "gsk_abcdefghijklmnop1234" not in tarefa and "valor-secreto-do-env-123" not in tarefa
    assert "abcdefghijklmnopqrstu" not in tarefa
    assert "SEI-1" in enviados[1]


def test_pedidos_seguidos_nunca_sao_identicos(monkeypatch, tmp_path):
    enviados = _montar(monkeypatch, tmp_path)
    F.perguntar("a", "X")
    F.perguntar("b", "X")
    pedidos = [e for e in enviados if e != "/new"]
    assert len(pedidos) == 2 and pedidos[0] != pedidos[1]


def test_aviso_de_politica_desliga_o_dia(monkeypatch, tmp_path):
    _montar(monkeypatch, tmp_path, tela="This breaks the usage policy (Scripted or automated use): strike 2",
            resposta=None)
    rc, _ = F.perguntar("a")
    assert rc == 3
    rc2, motivo = F.perguntar("b")
    assert rc2 == 4 and "desligado" in motivo
    assert any("strike 2" in json.loads(f.read_text()).get("tela_aviso", "") for f in (tmp_path / "estado").rglob("*.json"))


def test_teto_do_dia(monkeypatch, tmp_path):
    _montar(monkeypatch, tmp_path)
    monkeypatch.setenv("JFN_FREEBUFF_TETO_DIA", "1")
    assert F.perguntar("a")[0] == 0
    assert F.perguntar("b")[0] == 4


def test_pensar_no_contrato_da_conferencia(monkeypatch, tmp_path):
    from compliance_agent.llm import claude_motor
    _montar(monkeypatch, tmp_path)
    p = F.pensar("conferencia_opus", "entrada", sistema="sis", timeout=30, modelo="x", backend="cli", espera=1)
    assert p.texto == '{"ok": 1}' and p.modelo.startswith("freebuff:")
    for rc in (2, 3, 4):              # sem resposta pode ser fim da cota: para a rodada, não gasta tentativa do item
        monkeypatch.setattr(F, "perguntar", lambda *a, rc=rc, **k: (rc, ""))
        assert F.pensar("t", "e") is None and "passou do prazo" not in claude_motor.ultimo_motivo


def test_remoto_vai_e_volta_por_arquivo_e_mascara_antes_de_sair(monkeypatch, tmp_path):
    chamadas, enviado = [], {}

    class R:
        def __init__(self, rc=0, out=""):
            self.returncode, self.stdout = rc, out

    def rodar(cmd, **kw):
        chamadas.append(cmd)
        if cmd[0] == "scp" and cmd[-1].startswith("it-campo:"):
            enviado["q"] = open(cmd[-2], encoding="utf-8").read()
        elif cmd[0] == "scp":
            open(cmd[-1], "w", encoding="utf-8").write("resposta ção")
        return R(out="RC=0\n" if cmd[0] == "ssh" and "freebuff_p" in cmd[-1] else "")
    rc, txt = F.perguntar_remoto("it-campo", "CPF 123.456.789-00 token=abcdef123456", "pericia/x y", 30, rodar=rodar)
    assert rc == 0 and txt == "resposta ção"
    assert "123.456.789-00" in enviado["q"] and "abcdef123456" not in enviado["q"]
    assert "pericia/x_y" in chamadas[1][-1]


def test_remoto_linux_pelo_stdin_ja_limpo(monkeypatch):
    visto = {}

    class R:
        returncode, stdout, stderr = 0, "ok", ""

    def rodar(cmd, **kw):
        visto["cmd"], visto["input"] = cmd, kw.get("input")
        return R()
    monkeypatch.setenv("JFN_FREEBUFF_TETO_DIA", "150")
    assert F.perguntar_remoto("vm3", "CPF 123.456.789-00 senha=segredo123", "t", 30, rodar=rodar) == (0, "ok")
    assert "JFN_FREEBUFF_TETO_DIA=150 python3" in visto["cmd"][-1]
    assert "--ja-limpo" in visto["cmd"][-1] and "segredo123" not in visto["input"]


def test_sombra_responde_sem_aplicar_e_para_na_falha(monkeypatch, tmp_path):
    import sqlite3
    import zlib
    from compliance_agent.llm import conferencia_opus as CO
    from types import SimpleNamespace
    fila = tmp_path / "fila.db"
    c = sqlite3.connect(fila)
    c.execute("CREATE TABLE fila (id INTEGER PRIMARY KEY, item TEXT, entrada BLOB, sistema TEXT, veredito TEXT, "
              "nivel INTEGER, valor REAL, status TEXT, tarefa TEXT, nivel_opus INTEGER)")
    for i in (1, 2, 3):
        c.execute("INSERT INTO fila VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                  (i, f"sei:P{i}", zlib.compress(b"autos"), "", "v", 1, 0, "pendente", "pericia_execucao"))
    c.commit()
    antes = c.execute("SELECT * FROM fila").fetchall()
    c.close()
    monkeypatch.setattr(CO, "caminho", lambda: fila)
    monkeypatch.setattr(CO, "_normalizar", lambda t, x: ("v", 2))
    monkeypatch.setattr(F, "SOMBRA", tmp_path / "sombra.db")
    monkeypatch.setattr(F, "integrais_do_opus", lambda con: [])
    respostas = iter([SimpleNamespace(texto="{}", modelo=F.MODELO), None])
    r = F.sombra(5, pensar_fn=lambda *a, **k: next(respostas))
    assert [x["item"] for x in r] == ["sei:P1"]                     # a 2ª ficou sem resposta: a rodada parou
    assert sqlite3.connect(fila).execute("SELECT * FROM fila").fetchall() == antes   # nada aplicado
    rel = F.relatorio()
    assert rel["por_dia"][0]["respostas"] == 1 and rel["por_dia"][0]["chamadas_sem_resposta"] == 1


def test_cada_conta_tem_home_sessao_e_estado_proprios(monkeypatch, tmp_path):
    _montar(monkeypatch, tmp_path)
    (tmp_path / "fila").mkdir(parents=True, exist_ok=True)       # o simulador grava a resposta na pasta padrão
    novas = []
    monkeypatch.setattr(F, "_viva", lambda sessao=F.SESSAO: False)
    orig = F._tmux

    def tmux(*a):
        if a[0] == "new-session":
            novas.append(a)
        return orig(*a)
    monkeypatch.setattr(F, "_tmux", tmux)
    pasta, estado, sessao, home = F.lugar("g2")
    assert sessao == "jfn-freebuff-g2" and home.name == "fb-conta-g2" and estado != F.ESTADO
    (pasta).mkdir(parents=True, exist_ok=True)
    rc, _ = F.perguntar("x", conta="g2", timeout=1)
    assert novas and novas[0][3] == "jfn-freebuff-g2" and "HOME=" in novas[0][-1]
    assert F.lugar("") == (F.PASTA, F.ESTADO, F.SESSAO, None)


def test_sombra_dois_freebuffs_nao_pegam_o_mesmo_item(monkeypatch, tmp_path):
    import sqlite3
    import zlib
    from types import SimpleNamespace
    from compliance_agent.llm import conferencia_opus as CO
    fila = tmp_path / "fila.db"
    c = sqlite3.connect(fila)
    c.execute("CREATE TABLE fila (id INTEGER PRIMARY KEY, item TEXT, entrada BLOB, sistema TEXT, veredito TEXT, "
              "nivel INTEGER, valor REAL, status TEXT, tarefa TEXT, nivel_opus INTEGER)")
    for i, tarefa in ((1, "pericia_execucao"), (2, "pericia_integral"), (3, "camada_subjetiva")):
        c.execute("INSERT INTO fila VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                  (i, f"sei:P{i}", zlib.compress(b"autos"), "", "v", 1, 0, "pendente", tarefa))
    c.commit()
    c.close()
    monkeypatch.setattr(CO, "caminho", lambda: fila)
    monkeypatch.setattr(CO, "_normalizar", lambda t, x: ("v", 1))
    monkeypatch.setattr(F, "SOMBRA", tmp_path / "sombra.db")
    monkeypatch.setattr(F, "integrais_do_opus", lambda con: [])
    vistos = []

    def pensar_fn(tarefa, entrada, **k):
        vistos.append(tarefa)
        if len(vistos) == 1:            # enquanto o 1º responde, um 2º freebuff roda em paralelo
            vistos.extend(x["item"] for x in F.sombra(5, pensar_fn=lambda *a, **kk: SimpleNamespace(texto="{}")))
        return SimpleNamespace(texto="{}")
    r = F.sombra(5, pensar_fn=pensar_fn)
    todos = [x["item"] for x in r] + [v for v in vistos if v.startswith("sei:")]
    assert sorted(todos) == ["sei:P1", "sei:P2", "sei:P3"]       # cada item uma vez (integral liberada 30/11 ~9h)


def test_conta_em_uso_nao_toma_a_vez(monkeypatch, tmp_path):
    enviados = _montar(monkeypatch, tmp_path, resposta=None,
                       tela="Limited access without a subscription allows one session across CLI and Desktop.")
    rc, motivo = F.perguntar("a")
    assert rc == 4 and "1 sessão por conta" in motivo
    assert "Enter" not in [e for e in enviados if e not in ("/new",)][1:]       # nunca apertou «take over»


def test_sessao_liberada_pelo_servidor_fecha_e_reabre_na_proxima(monkeypatch, tmp_path):
    """30/11 07h25: a sessão tmux da véspera foi «released» pelo servidor; o script esperava resposta até o prazo."""
    mortos = []
    _montar(monkeypatch, tmp_path, resposta=None,
            tela="This session was released. Choose a model to start a new session.\nEnter: retry  Esc: back to draft")
    tmux = F._tmux
    monkeypatch.setattr(F, "_tmux", lambda *a: (mortos.append(a) if a[0] == "kill-session" else None) or tmux(*a))
    rc, motivo = F.perguntar("a")
    assert rc == 2 and "liberada" in motivo
    assert mortos                                                     # a próxima chamada abre sessão nova


def test_integral_em_sombra_compara_com_o_opus_sem_gravar_no_sistema(monkeypatch, tmp_path):
    """Dono 30/11 ~9h: «pode fazer todas as perícias integrais nele pra comparar também» — sempre em sombra."""
    import sqlite3
    from types import SimpleNamespace
    from compliance_agent import pericia_integral as PI
    monkeypatch.setattr(F, "SOMBRA", tmp_path / "sb.db")
    monkeypatch.setattr(F, "integrais_do_opus", lambda con: [("SEI-1/2/3", {"juridico": 2, "_global": 2}, 10.0)])
    (tmp_path / "1_2_3").mkdir()
    monkeypatch.setattr(PI, "ACERVO", tmp_path)
    monkeypatch.setattr(PI, "montar_entrada", lambda pasta: {"status": "OK"})
    monkeypatch.setattr(PI, "montar_prompt", lambda e: ("sis", "prompt"))
    monkeypatch.setattr(PI, "interpretar", lambda t, f: {n: {"grau": 1 if n == "juridico" else 0} for n in PI.NOMES_EIXOS})
    monkeypatch.setattr(PI, "gravar", lambda *a, **k: (_ for _ in ()).throw(AssertionError("gravou no sistema")))
    out = F.sombra(5, tarefa="pericia_integral", pensar_fn=lambda *a, **k: SimpleNamespace(texto="{}"))
    assert out == [{"item": "SEI-1/2/3", "opus": 2, "freebuff": 1, "segundos": 0}]
    rel = F._rel_integral(F._sombra_con())
    assert rel["por_eixo"]["juridico"]["graves_perdidos"] == 1


def test_memoria_vai_para_o_agents_md_e_a_sombra_grava_a_versao(monkeypatch, tmp_path):
    """Dono 30/11: «ve se consegue ir colocando na memória dele essas lições» — o freebuff lê o AGENTS.md da pasta."""
    from types import SimpleNamespace
    monkeypatch.setattr(F, "MEMORIA_ESTADO", tmp_path / "mem.json")
    enviados = []
    ok = F.instalar_memoria(("vm3", "vm2"), rodar=lambda a, **k: enviados.append((a[-1], k["input"])) or
                            SimpleNamespace(returncode=0))
    assert ok == {"vm3": True, "vm2": True} and F.memoria_instalada() == F.MEMORIA_VERSAO
    arquivos = json.loads(enviados[0][1])
    assert "fila-1" in enviados[0][0] and "GATILHOS FORTES" in arquivos["AGENTS.md"]
    falhou = F.instalar_memoria(("vm3",), remover=True, rodar=lambda a, **k: SimpleNamespace(returncode=1))
    assert falhou == {"vm3": False} and F.memoria_instalada() == F.MEMORIA_VERSAO   # falha não muda o estado


def test_sem_opus_na_pericia_e_conferencia_so_com_a_chave(monkeypatch):
    """Dono 30/11 ~10h30: «evite o opus nas perícias e conferência, de resto pode o claude»."""
    from compliance_agent.llm import claude_motor as CM
    monkeypatch.delenv("JFN_OPUS_FORA_PERICIA", raising=False)
    assert F.opus_fora("pericia_integral", CM.MODELO_JUIZO) is None            # sem a chave: nada muda
    monkeypatch.setenv("JFN_OPUS_FORA_PERICIA", "1")
    assert F.opus_fora("conferencia_opus", CM.MODELO_JUIZO)
    assert F.opus_fora("pericia_integral", CM.MODELO_VOLUME) is None           # Sonnet segue
    assert F.opus_fora("parecer_juridico", CM.MODELO_JUIZO) is None            # fora da perícia: Opus segue
    assert CM.pensar("conferencia_opus", "x", modelo=CM.MODELO_JUIZO, executar=lambda *a, **k: 1 / 0) is None
    assert "Opus fora" in CM.ultimo_motivo                                     # nem o CLI nem a API foram tocados


def test_freebuff_julga_o_e11_pelo_gateway_e_o_e12(monkeypatch):
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.aplicacao.estagios import conferir as E12
    from compliance_agent.llm import claude_motor as CM
    monkeypatch.setenv("JFN_OPUS_FORA_PERICIA", "1")
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "1")
    pedidos = []
    monkeypatch.setattr(F, "pensar", lambda t, p, **k: pedidos.append((t, p)) or SimpleNamespace(texto="{}"))
    r = G._backend_assinatura(tarefa="pericia_integral", sistema="s", prompt="autos", schema=None,
                              modelo_pref=CM.MODELO_JUIZO, max_tokens=10, timeout=60)
    assert r.texto == "{}" and r.modelo == F.MODELO_JUIZ
    texto, modelo, _ = E12.chamar_opus("confira", "freebuff")
    assert modelo == F.MODELO_JUIZ and [t for t, _ in pedidos] == ["pericia_integral", "conferencia_e12"]
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "0")                               # sem a chave: o E12 volta ao Opus
    assert E12.chamar_opus("confira", "vm2")[0] is None and "Opus fora" in CM.ultimo_motivo


from types import SimpleNamespace  # noqa: E402


def test_ritmo_da_assinatura_nao_segura_o_que_o_freebuff_julga(monkeypatch):
    from compliance_agent.fluxo import ritmo
    monkeypatch.setattr(ritmo, "ler", lambda con: (None, 0))                   # sem medição: porta fechada
    assert ritmo.motivo(None, "conferencia_e12")
    monkeypatch.setenv("JFN_OPUS_FORA_PERICIA", "1")
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "1")
    assert ritmo.motivo(None, "conferencia_e12") is None and ritmo.motivo(None, "pericia_integral") is None
    assert ritmo.motivo(None, "leitura_integral")                              # o E8 (Claude) segue no ritmo


def test_intervalo_sorteado_entre_minimo_e_maximo(monkeypatch, tmp_path):
    """Dono 30/11 noite: «usos randômicos entre 1–10 minutos pra ficar menos automatizado»."""
    _montar(monkeypatch, tmp_path)
    esperas = []
    monkeypatch.setattr(F.time, "sleep", lambda s: esperas.append(s))
    monkeypatch.setenv("JFN_FREEBUFF_INTERVALO", "60")
    monkeypatch.setenv("JFN_FREEBUFF_INTERVALO_MAX", "600")
    sorteios = []
    monkeypatch.setattr(F.random, "uniform", lambda a, b: sorteios.append((a, b)) or 300.0)
    F.perguntar("a"); F.perguntar("b")
    assert sorteios and all(s == (60, 600) for s in sorteios)
    assert any(295 <= e <= 300 for e in esperas)          # a 2ª chamada esperou o sorteado, não o mínimo


def test_tempo_na_fila_do_servidor_nao_conta_no_prazo(monkeypatch, tmp_path):
    """1/12 madrugada: 7 de 8 casos da bancada fb-4 voltaram rc=2 — «Still in the queue: #135 (about 250s)» comia o
    prazo de 600 s antes de o modelo começar. A espera na fila (posição mudando) não conta; só o trabalho conta."""
    _montar(monkeypatch, tmp_path, resposta=None)
    relogio = {"t": 1_000_000.0, "telas": 0}
    monkeypatch.setattr(F.time, "time", lambda: relogio["t"])
    monkeypatch.setattr(F.time, "sleep", lambda s: relogio.__setitem__("t", relogio["t"] + s))
    fila = "".join(f"Still in the queue: #{p} (about {p * 2}s)… " for p in range(400, 99, -1))

    def tmux(*a):
        if a[0] != "capture-pane":
            return ""
        relogio["telas"] += 1
        k = relogio["telas"]
        if k <= 300:                                   # ~900 s na fila, posição andando a cada tela
            return fila[: fila.index(f"#{400 - k} ") + 10]
        if k == 340:                                   # ~120 s depois de sair da fila, a resposta chega
            (tmp_path / "fila" / "resposta.txt").write_text('{"ok": 1}')
        return fila + "\n working... "
    monkeypatch.setattr(F, "_tmux", tmux)
    rc, txt = F.perguntar("a", timeout=600)
    assert rc == 0 and txt == '{"ok": 1}'


def test_fila_parada_nao_segura_para_sempre(monkeypatch, tmp_path):
    _montar(monkeypatch, tmp_path, resposta=None)
    relogio = {"t": 1_000_000.0, "k": 0}
    monkeypatch.setattr(F.time, "time", lambda: relogio["t"])
    monkeypatch.setattr(F.time, "sleep", lambda s: relogio.__setitem__("t", relogio["t"] + s))

    def tmux(*a):
        relogio["k"] += 1
        return f"Still in the queue: #{relogio['k']} " if a[0] == "capture-pane" else ""   # fila infinita
    monkeypatch.setattr(F, "_tmux", tmux)
    monkeypatch.setenv("JFN_FREEBUFF_FILA_MAX", "1800")
    t0 = relogio["t"]
    rc, _ = F.perguntar("a", timeout=600)
    assert rc == 2 and relogio["t"] - t0 <= 600 + 1800 + 60


def test_ancoras_vem_do_banco_do_comotor_nas_duas_direcoes(monkeypatch):
    """Dono 1/12: «já temos muita calibração nos nossos bancos… isso já devia fazer parte da automelhoria» — a memória
    do freebuff puxa casos do `cruzamento.exemplo` (perito × modelo que divergiu), dos dois lados do erro."""
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE exemplo (id INTEGER PRIMARY KEY, tarefa TEXT, item TEXT, entrada TEXT, referencia TEXT, "
                "nivel_claude INTEGER, modelo_divergente TEXT, nivel_outro INTEGER, usos INTEGER, em TEXT)")
    for i, (nc, no) in enumerate([(1, 2)] * 6 + [(0, 2)] * 3 + [(1, 0)] * 3):
        con.execute("INSERT INTO exemplo (tarefa, entrada, referencia, nivel_claude, nivel_outro, usos) VALUES "
                    "('pericia_execucao', ?, ?, ?, ?, 0)", (f"caso {i} " + "x" * 900, f"veredito=parcial/nota {nc * 3}", nc, no))
    txt = F.ancoras("pericia_execucao", k=6, con=con, semente="2026-12-01")
    assert txt.count("→ perito:") == 6
    assert "exagerou" in txt and "subestimou" in txt                     # as duas direções do erro
    assert all(len(l) < 700 for l in txt.splitlines())                    # caso curto (o resumo, não o processo)
    assert F.ancoras("pericia_execucao", k=6, con=con, semente="2026-12-01") == txt   # mesmo dia, mesmo bloco
    assert con.execute("SELECT sum(usos) FROM exemplo").fetchone()[0] == 0          # não mexe no rodízio do co-motor


def test_memoria_leva_ancoras_so_da_tarefa_aprovada_e_renovar_nao_instala_versao_nova(monkeypatch, tmp_path):
    monkeypatch.setattr(F, "ancoras", lambda t, **k: f"CASOS CALIBRADOS de {t}")
    monkeypatch.setattr(F, "ANCORAS_NA_MEMORIA", ())
    assert "jfn-pericia-execucao" not in F.memoria_md() and F.skills_md() == {}
    monkeypatch.setattr(F, "ANCORAS_NA_MEMORIA", ("pericia_execucao",))
    sk = "\n".join(F.skills_md().values())
    assert "CASOS CALIBRADOS de pericia_execucao" in sk and "CASOS CALIBRADOS de conferencia_e12" not in sk
    assert "jfn-pericia-execucao" in F.memoria_md()
    monkeypatch.setattr(F, "MEMORIA_ESTADO", tmp_path / "mem.json")
    (tmp_path / "mem.json").write_text('{"versao": "fb-velha"}')
    chamou = []
    monkeypatch.setattr(F, "instalar_memoria", lambda **k: chamou.append(1) or {})
    assert F.main(["--memoria", "renovar"]) == 0 and not chamou          # instalada ≠ código: não instala nada


def test_sessao_gratis_encerrada_no_meio_reabre_e_reenvia_uma_vez(monkeypatch, tmp_path):
    """1/12 0h: «Your free session ended, so the agent stopped here. Send a message to start a new session and
    continue.» — não era reconhecida: esperava o prazo inteiro (20 min) e devolvia rc=2."""
    _montar(monkeypatch, tmp_path, resposta=None)
    estado = {"pedidos": 0, "mortes": 0}
    fim = "Error\nYour free session ended, so the agent stopped here. Send a message to start a new session"

    def tmux(*a):
        if a[0] == "kill-session":
            estado["mortes"] += 1
        if a[0] == "send-keys" and a[3] != "/new":
            estado["pedidos"] += 1
            if estado["pedidos"] == 2:                 # o reenvio responde
                (tmp_path / "fila" / "resposta.txt").write_text('{"ok": 1}')
        if a[0] == "capture-pane":
            return fim if estado["pedidos"] == 1 else "working..."
        return ""
    monkeypatch.setattr(F, "_tmux", tmux)
    monkeypatch.setattr(F, "_viva", lambda *a: estado["mortes"] == 0)
    rc, txt = F.perguntar("a", timeout=600)
    assert rc == 0 and txt == '{"ok": 1}' and estado["pedidos"] == 2 and estado["mortes"] == 1


def test_sessao_gratis_encerrada_de_novo_desiste(monkeypatch, tmp_path):
    _montar(monkeypatch, tmp_path, tela="Your free session ended, so the agent stopped here.", resposta=None)
    rc, txt = F.perguntar("a", timeout=600)
    assert rc == 2 and "liberada" in txt


def test_casos_calibrados_vao_numa_skill_do_freebuff_por_tarefa(monkeypatch, tmp_path):
    """1/12: o freebuff tem skills nativas (`.agents/skills/<nome>/SKILL.md`, frontmatter YAML, ferramenta `skill`).
    O AGENTS.md fica com a lição curta e manda carregar a skill; a skill leva os casos calibrados do banco."""
    from types import SimpleNamespace
    monkeypatch.setattr(F, "MEMORIA_ESTADO", tmp_path / "mem.json")
    monkeypatch.setattr(F, "ancoras", lambda t, k=8, **kw: f"CASOS CALIBRADOS de {t} (k={k})")
    monkeypatch.setattr(F, "ANCORAS_NA_MEMORIA", ("pericia_execucao",))
    enviados = []
    F.instalar_memoria(("local",), rodar=lambda a, **k: enviados.append(k["input"]) or SimpleNamespace(returncode=0))
    arq = json.loads(enviados[0])
    sk = arq[".agents/skills/jfn-pericia-execucao/SKILL.md"]
    assert sk.startswith("---\nname: jfn-pericia-execucao\ndescription: ") and "CASOS CALIBRADOS de pericia_execucao" in sk
    assert "k=16" in sk                                                   # a skill comporta mais casos
    assert "jfn-pericia-execucao" in arq["AGENTS.md"] and "CASOS CALIBRADOS" not in arq["AGENTS.md"]
    assert not any("conferencia" in k for k in arq if k.startswith(".agents"))   # tarefa sem âncoras aprovadas: sem skill
    enviados.clear()
    F.instalar_memoria(("local",), remover=True, rodar=lambda a, **k: enviados.append(a) or SimpleNamespace(returncode=0))
    assert "jfn-" in enviados[0][-1] and "AGENTS.md" in enviados[0][-1]   # tirar apaga AGENTS.md e as skills jfn-*


def test_skill_de_leitura_do_siafe_so_entra_aprovada_e_ensina_os_filtros_da_duplicidade(monkeypatch):
    monkeypatch.setattr(F, "ANCORAS_NA_MEMORIA", ())
    monkeypatch.setattr(F, "SKILLS_NA_MEMORIA", ())
    assert F.skills_md() == {} and "jfn-leitura-siafe" not in F.memoria_md()
    monkeypatch.setattr(F, "SKILLS_NA_MEMORIA", ("jfn-leitura-siafe",))
    sk = F.skills_md()[".agents/skills/jfn-leitura-siafe/SKILL.md"]
    assert sk.startswith("---\nname: jfn-leitura-siafe\ndescription: ")
    for chave in ("Só a OB é pagamento", "Pagamento Complementar", "Retenções", "MESMA NF"):
        assert chave in sk
    assert "jfn-leitura-siafe" in F.memoria_md()


def test_agente_ocioso_sem_resposta_reenvia_em_vez_de_esperar_o_prazo(monkeypatch, tmp_path):
    """1/12 1h, VM-1: o agente terminou com erro de ferramenta e voltou a «Enter a coding task» sem gravar a
    resposta — a chamada esperava os 20 min do prazo. Ocioso por 2 telas seguidas (depois de 30 s) ⇒ reenvia, uma vez."""
    _montar(monkeypatch, tmp_path, resposta=None)
    relogio = {"t": 1_000_000.0}
    monkeypatch.setattr(F.time, "time", lambda: relogio["t"])
    monkeypatch.setattr(F.time, "sleep", lambda s: relogio.__setitem__("t", relogio["t"] + s))
    estado = {"pedidos": 0, "t_envio": 0.0}

    def tmux(*a):
        if a[0] == "send-keys" and a[3] != "/new":
            estado["pedidos"] += 1; estado["t_envio"] = relogio["t"]
            if estado["pedidos"] == 2:
                (tmp_path / "fila" / "resposta.txt").write_text('{"ok": 1}')
        if a[0] == "capture-pane":
            trabalhando = relogio["t"] - estado["t_envio"] < 60
            return "working...\n▍Add to the current task" if trabalhando else "x-guidance erro\n▍Enter a coding task or / for commands"
        return ""
    monkeypatch.setattr(F, "_tmux", tmux)
    t0 = relogio["t"]
    rc, txt = F.perguntar("a", timeout=1200)
    assert rc == 0 and estado["pedidos"] == 2 and relogio["t"] - t0 < 300


def test_fluxo_sem_assinatura_freebuff_atende_o_e8_e_nada_chama_o_claude(monkeypatch):
    """Dono 2/12/2026: «não é pra colocar assinatura no fluxo do JFN agora, e sim fazer ele rodar bem com o freebuff».
    JFN_SEM_ASSINATURA=1 (só no serviço do fluxo): nenhuma tarefa chega ao CLI/API do Claude; no nó com freebuff ele
    atende as tarefas de LLM (inclusive a leitura integral do E8), menos a conferência do Opus (nunca VERIFICADO sem
    o Opus) e o canário."""
    from compliance_agent.llm import claude_motor as CM
    monkeypatch.setenv("JFN_SEM_ASSINATURA", "1")
    monkeypatch.delenv("JFN_OPUS_FORA_PERICIA", raising=False)
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "1")
    assert F.juiz_ligado("leitura_integral") and F.juiz_ligado("pericia_integral")
    assert not F.juiz_ligado("conferencia_opus") and not F.juiz_ligado("canario")
    assert F.opus_fora("leitura_integral", CM.MODELO_VOLUME)                  # Haiku/Sonnet também ficam fora
    assert CM.pensar("lex_execucao", "x", modelo=CM.MODELO_VOLUME, executar=lambda *a, **k: 1 / 0) is None
    assert "assinatura fora do fluxo" in CM.ultimo_motivo
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "0")                              # nó sem freebuff: ninguém atende
    assert not F.juiz_ligado("leitura_integral")


def test_porta_do_ritmo_no_fluxo_sem_assinatura(monkeypatch):
    from compliance_agent.fluxo import ritmo as R
    monkeypatch.setenv("JFN_SEM_ASSINATURA", "1")
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "1")
    assert R.motivo(object(), "leitura_integral") is None and R.motivo_local("leitura_integral") is None
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "0")
    assert "assinatura fora do fluxo" in R.motivo(object(), "leitura_integral")
    assert "assinatura fora do fluxo" in R.motivo_local("leitura_integral")


def test_e8_le_pelo_freebuff_no_fluxo_sem_assinatura(monkeypatch, tmp_path):
    """O leitor do E8 (gateway, só a camada 2) chega ao freebuff, não ao Claude."""
    from compliance_agent.aplicacao.estagios import fatos as E8
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path / "dados"))  # o gateway grava o circuito em data/ real
    monkeypatch.setenv("JFN_SEM_ASSINATURA", "1")
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "1")
    pedidos = []
    monkeypatch.setattr(F, "pensar", lambda t, p, **k: pedidos.append(t) or SimpleNamespace(texto='{"fatos": []}'))
    r = E8.leitor_assinatura(None)("sistema", "texto da fatia")
    assert r is not None and r.texto == '{"fatos": []}' and pedidos == ["leitura_integral"]
    assert r.motor == F.MODELO_JUIZ and "assinatura" not in r.motor            # proveniência: quem leu de verdade


def test_pool_usa_a_conta_livre_e_cada_uma_uma_vez(monkeypatch, tmp_path):
    """Dono 2/12: «use 100% dos freebuffs» — o nó do fluxo usa as contas ao alcance (JFN_FREEBUFF_POOL=local,vm3,vm1),
    uma chamada por conta de cada vez; ocupada a 1ª, vai na seguinte."""
    import fcntl
    monkeypatch.setattr(F, "LOCKS_POOL", tmp_path)
    monkeypatch.setenv("JFN_FREEBUFF_POOL", "local,vm3")
    monkeypatch.delenv("JFN_FREEBUFF_NO", raising=False)
    monkeypatch.setattr(F.random, "shuffle", lambda x: None)                  # ordem fixa no teste
    usados = []
    monkeypatch.setattr(F, "perguntar", lambda p, r, t, conta="": usados.append("local") or (0, "ok local"))
    monkeypatch.setattr(F, "perguntar_remoto", lambda no, p, r, t, conta="": usados.append(no) or (0, f"ok {no}"))
    assert F.pensar("leitura_integral", "x").texto == "ok local"
    with open(tmp_path / "freebuff_pool_local.lock", "w") as ocupada:       # outra chamada segura a conta local
        fcntl.flock(ocupada, fcntl.LOCK_EX)
        assert F.pensar("leitura_integral", "x").texto == "ok vm3"
    assert usados == ["local", "vm3"]


def test_pool_poe_em_resfriamento_a_conta_que_falha(monkeypatch, tmp_path):
    """2/12/2026: a VM-3 recusou ssh (penalidade do sshd) e, sempre «livre», atraiu 508 jobs em rajada. Conta que
    falha sai do pool por um tempo; com todas fora, ninguém é chamado."""
    monkeypatch.setattr(F, "LOCKS_POOL", tmp_path)
    monkeypatch.setenv("JFN_FREEBUFF_POOL", "vm3,vm1")
    monkeypatch.delenv("JFN_FREEBUFF_NO", raising=False)
    monkeypatch.setattr(F.random, "shuffle", lambda x: None)
    chamados = []

    def remoto(no, p, r, t, conta=""):
        chamados.append(no)
        return (2, "ssh: connect to host x port 22: Connection refused") if no == "vm3" else (0, "ok vm1")
    monkeypatch.setattr(F, "perguntar_remoto", remoto)
    assert F.pensar("conferencia_e12", "x") is None                          # vm3 falhou: resfria
    assert F.pensar("conferencia_e12", "x").texto == "ok vm1"                # pula a vm3
    assert chamados == ["vm3", "vm1"]
    monkeypatch.setattr(F, "perguntar_remoto", lambda *a, **k: (2, "falhou"))
    assert F.pensar("conferencia_e12", "x") is None                          # vm1 falha também: as duas fora
    chamados.clear()
    monkeypatch.setattr(F, "perguntar_remoto", remoto)
    assert F.pensar("conferencia_e12", "x") is None and chamados == []        # ninguém chamado
    from compliance_agent.llm import claude_motor
    assert "pool" in claude_motor.ultimo_motivo


def test_canario_da_assinatura_nao_barra_o_e8_no_freebuff(monkeypatch, tmp_path):
    """3/12/2026: o canário reprovou a ASSINATURA («só freebuff») às 07:13 e o pré-teste do gateway pulou a camada 2
    inteira — o E8 ficou com 0 fatos no dia e 125 SemCota com as contas do freebuff livres. O canário mede o Claude;
    a tarefa que o freebuff atende não passa por ele. Controle: nó sem freebuff segue barrado."""
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.aplicacao.estagios import fatos as E8
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path / "dados"))  # o gateway grava o circuito em data/ real
    monkeypatch.setenv("JFN_SEM_ASSINATURA", "1")
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "1")
    monkeypatch.setattr(G, "_pre_assinatura", lambda t: "desligado pelo canário de hoje: assinatura fora do fluxo")
    pedidos = []
    monkeypatch.setattr(F, "pensar", lambda t, p, **k: pedidos.append(t) or SimpleNamespace(texto='{"fatos": []}'))
    r = E8.leitor_assinatura(None)("sistema", "texto da fatia")
    assert r is not None and r.motor == F.MODELO_JUIZ and pedidos == ["leitura_integral"]
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "0")
    assert not G._vai_ao_freebuff("leitura_integral", None)


def test_opus_liberado_volta_a_julgar_e_o_freebuff_sai_da_producao(monkeypatch):
    """Dono 4/12/2026: «coloca os opus e assinaturas pra rodarem. enquanto isso vamos calibrando os 3 freebuffs». Sem
    JFN_OPUS_FORA_PERICIA (e sem JFN_SEM_ASSINATURA), o freebuff NÃO julga no lugar do Opus — nem o E11 nem o E12 —
    mesmo com JFN_FREEBUFF_JUIZ=1 no nó: a produção vai ao Opus e o freebuff fica para a sombra (calibração)."""
    monkeypatch.delenv("JFN_SEM_ASSINATURA", raising=False)
    monkeypatch.delenv("JFN_OPUS_FORA_PERICIA", raising=False)
    monkeypatch.setenv("JFN_FREEBUFF_JUIZ", "1")
    assert not F.juiz_ligado("conferencia_e12") and not F.juiz_ligado("pericia_integral")
    monkeypatch.setenv("JFN_OPUS_FORA_PERICIA", "1")                         # Opus barrado: o freebuff julga
    assert F.juiz_ligado("conferencia_e12") and F.juiz_ligado("pericia_integral")


def test_aviso_nao_casa_o_proprio_arquivo_e_casa_o_aviso_real():
    """4/12/2026: o agente leu freebuff_p.py, a doc citava o «strike 1» e o detector derrubou VM-2 e VM-3 o dia todo."""
    from pathlib import Path
    texto = Path(F.__file__).read_text(encoding="utf-8")
    assert not any(a in texto for a in F.AVISO)
    real = ("This message breaks the usage policy (Scripted or automated use): the same message sent over and over "
            "counts as strike 1 today. Strikes reset at midnight.")
    assert any(a in real for a in F.AVISO)
    assert not any(a in "strike 1 / usage policy / Scripted or automated" for a in F.AVISO)   # palavra solta: não


def test_nenhum_teste_herda_a_conta_real_do_freebuff():
    """4/12/2026: teste num nó do fluxo mandou o prompt «S»/«p» ao freebuff real da VM-3 (tests/conftest.py limpa)."""
    import os
    for k in ("JFN_FREEBUFF_JUIZ", "JFN_FREEBUFF_POOL", "JFN_FREEBUFF_CONTA", "JFN_FREEBUFF_NO"):
        assert k not in os.environ
    assert not F.juiz_ligado("leitura_integral") and F._membros_pool() == []


def test_remoto_com_copia_velha_envia_este_arquivo_e_repete(monkeypatch):
    """4/12/2026: a cópia da VM-2 divergia e o conserto do aviso foi copiado à mão — a cópia do nó segue este arquivo."""
    passos = []

    class R:
        def __init__(self, rc, out=""):
            self.returncode, self.stdout, self.stderr = rc, out, ""

    def rodar(cmd, **kw):
        passos.append(cmd[0] if cmd[0] == "scp" else ("mv" if " mv " in cmd[-1] else "chamada"))
        if passos[-1] == "chamada":
            return R(F.RC_COPIA_VELHA) if passos.count("chamada") == 1 else R(0, "ok")
        if cmd[0] == "scp":
            assert cmd[-2] == F.__file__ and cmd[-1] == "vm3:freebuff-teste/freebuff_p.py.novo"
        return R(0)
    assert F.perguntar_remoto("vm3", "p", "t", 30, rodar=rodar) == (0, "ok")
    assert passos == ["chamada", "scp", "mv", "chamada"]


def test_remoto_que_nao_atualiza_a_copia_nao_finge_resposta():
    class R:
        def __init__(self, rc):
            self.returncode, self.stdout, self.stderr = rc, "", ""
    rc, txt = F.perguntar_remoto("vm3", "p", "t", 30,
                                 rodar=lambda cmd, **kw: R(F.RC_COPIA_VELHA if cmd[0] == "ssh" else 1))
    assert rc == 2 and "não deu para atualizar" in txt


def test_log_da_sombra_tem_hora_no_e_motivo(monkeypatch, capsys):
    """4/12/2026: o log só tinha «[]» — 22 rodadas mortas passaram caladas."""
    from compliance_agent.llm import claude_motor
    monkeypatch.setattr(F, "sombra", lambda n: [])
    monkeypatch.setattr(claude_motor, "ultimo_motivo", "freebuff parado (rc 4): desligado")
    monkeypatch.setenv("JFN_FREEBUFF_NO", "vm2")
    monkeypatch.setenv("JFN_FREEBUFF_CONTA", "1")
    assert F.main(["--sombra", "3"]) == 0
    linha = json.loads(capsys.readouterr().out)
    assert linha["no"] == "vm2/1" and linha["feitos"] == [] and "rc 4" in linha["motivo"] and linha["em"]
    assert F.main(["--sombra", "3", "--ate", "2000-01-01"]) == 0
    assert "vencido" in json.loads(capsys.readouterr().out)["motivo"]
