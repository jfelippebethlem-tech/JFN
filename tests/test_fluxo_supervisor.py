# -*- coding: utf-8 -*-
"""Supervisor do motor de fluxo (O1.8): o job "eco" ponta a ponta em ESQUEMA TEMPORÁRIO, com o handler em
subprocesso, e a CATRACA — o supervisor nunca roda handler no próprio processo (§3.3, lição do lane contínuo)."""
import ast
import json
import os
import time
from pathlib import Path

import pytest

from compliance_agent.fluxo import fila, governador, supervisor as S
from compliance_agent.fluxo import grafo as grafo_mod
from tests.fluxo_pg import DSN, chave_lock, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures

PACOTE = Path(S.__file__).resolve().parent
# o que roda dentro do processo do supervisor: nenhum destes pode importar a camada de aplicação (os handlers)
DO_SUPERVISOR = ("supervisor.py", "planejador.py", "fila.py", "governador.py", "schema.py", "__main__.py",
                 "__init__.py")


_LEGADO = fila.Job(1, "legado:zelador", "legado:zelador", 1, {"estagio": "E17"}, ["disco"], 1, 5, None, None)


def _importados(caminho: Path) -> set[str]:
    nomes = set()
    for no in ast.walk(ast.parse(caminho.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            nomes.update(a.name for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            nomes.add(no.module)
    return nomes


@pytest.mark.parametrize("arquivo", DO_SUPERVISOR)
def test_catraca_supervisor_nao_importa_handler(arquivo):
    proibidos = {n for n in _importados(PACOTE / arquivo)
                 if n.startswith("compliance_agent.aplicacao") or n.endswith("fluxo.executar")}
    assert not proibidos, f"{arquivo} importa {proibidos}: handler só roda no filho (compliance_agent.fluxo.executar)"


def test_comando_isolado_com_systemd_e_sem():
    lim = S.limites_do_job(["cpu_leve", "cpu_pesado"])
    assert lim == ("3G", 30, 3600)                                         # o mais folgado de memória e tempo
    c = S.montar_comando("rodar", Path("/t/e.json"), Path("/t/s.json"), lim, "systemd", python="/py")
    assert c[:5] == ["systemd-run", "--user", "--scope", "--quiet", "--slice=jfn-coletor.slice"]
    assert "MemoryMax=3G" in c and "CPUWeight=30" in c
    assert "Wants=jfn-egress.service" in c and "After=jfn-egress.service" in c     # O0.4: regra antes do job
    assert c[-6:] == ["/py", "-m", "compliance_agent.fluxo.executar", "rodar", "/t/e.json", "/t/s.json"]
    s = S.montar_comando("rodar", Path("/t/e.json"), Path("/t/s.json"), lim, "subprocesso", python="/py")
    assert "systemd-run" not in s and s[-6] == "/py"
    if s[0] == "timeout":
        assert s[:4] == ["timeout", "-k", "10", "3600"]
    assert S.limites_do_job(["llm"], {"timeout_s": 5})[2] == 5


def _sup(esquema, isolamento="subprocesso", **kw):
    kw.setdefault("renovar_a_cada_s", 0.0)
    kw.setdefault("saude_a_cada_s", 0.0)
    kw.setdefault("repetir_falta_s", 0.0)                                  # voltas seguidas no teste: sem memória de falta
    return S.Supervisor(no="teste", dsn=DSN, esquema=esquema, slots={"cpu_leve": 2}, grafo={},
                        isolamento=isolamento, chave_lideranca=chave_lock(), medir=lambda: governador.Medida(), **kw)


@precisa_pg
def test_eco_ponta_a_ponta_em_subprocesso(con, esquema_tmp):
    fila.enfileirar(con, "eco", "eco:e2e", correlation_id="cid-e2e")
    sup = _sup(esquema_tmp)
    try:
        r = sup.uma_volta()
        assert r["lancados"] == 1
        tot = sup.drenar(120)
    finally:
        sup.fechar()
    assert tot["feito"] == 1, tot
    estado, efeito = con.execute("SELECT estado, efeito FROM jobs WHERE chave = 'eco:e2e'").fetchone()
    assert estado == "feito"
    pid, ficha = con.execute("SELECT (rotulos->>'pid')::int, (rotulos->>'ficha')::bigint FROM metricas "
                             "WHERE id = %s", (efeito["metrica_id"],)).fetchone()
    assert pid != os.getpid()                                              # CATRACA: o handler rodou em outro PID
    assert ficha == con.execute("SELECT ficha FROM jobs WHERE chave = 'eco:e2e'").fetchone()[0]
    assert con.execute("SELECT fonte, chave, detalhe->>'correlation_id' FROM eventos").fetchone() == (
        "eco", "eco:e2e", "cid-e2e")
    no = con.execute("SELECT capacidades->>'isolamento', psi->>'estado' FROM nos WHERE no = 'teste'").fetchone()
    assert no == ("subprocesso", "folga")


@precisa_pg
def test_parcial_com_progresso_continua_sem_gastar_tentativa(con, esquema_tmp):
    """26/11/2026: a captura do SEI é por janela (lotes de 40, 30 min); processo de 868 documentos leva várias voltas,
    e cada volta parcial contava como falha — 5 voltas e ia à quarentena AVANÇANDO. Regra do motor: a conferência que
    diz `continua` (incompleto, mas com progresso nesta posse) reabre o job já, sem gastar tentativa. Sem progresso,
    vale a regra antiga (volta com backoff e esgota)."""
    fila.enfileirar(con, "eco", "eco:parcial", {"parcial_com_progresso": True}, max_tentativas=1)
    sup = _sup(esquema_tmp)
    try:
        for _ in range(3):                                               # 3 voltas parciais com max_tentativas=1
            con.execute("UPDATE jobs SET disponivel_em = now()")
            sup.uma_volta()
            tot = sup.drenar(120)
            assert tot["adiado"] == 1, tot
    finally:
        sup.fechar()
    est, tent, et, er = con.execute("SELECT estado, tentativas, erro_tipo, erro_resumo FROM jobs").fetchone()
    assert (est, tent, et) == ("fila", 0, "adiado") and er.startswith("parcial com progresso")


@precisa_pg
def test_esperando_texto_adia_6h_sem_gastar_tentativa(con, esquema_tmp):
    """29/11/2026 (dono): o E8 "fora da porta" (documento ainda sem texto — OCR a conferir, captura incompleta) não é
    falha. Antes: 5 voltas e falhou_efeito (91 jobs em 1 h inflando a saúde). Agora: volta à fila com o motivo
    "esperando texto", sem gastar tentativa, reabrindo em ESPERA_TEXTO_S."""
    fila.enfileirar(con, "eco", "eco:sem_texto", {"esperando_texto": True}, max_tentativas=1)
    sup = _sup(esquema_tmp)
    try:
        for _ in range(3):                                               # 3 voltas com max_tentativas=1: nunca esgota
            con.execute("UPDATE jobs SET disponivel_em = now()")
            sup.uma_volta()
            tot = sup.drenar(120)
            assert tot["esperando_texto"] == 1 and not tot.get("falhou_efeito"), tot
    finally:
        sup.fechar()
    est, tent, et, er, espera = con.execute(
        "SELECT estado, tentativas, erro_tipo, erro_resumo, extract(epoch FROM disponivel_em - now()) FROM jobs").fetchone()
    assert (est, tent, et) == ("fila", 0, "adiado") and er.startswith("esperando texto")
    assert S.ESPERA_TEXTO_S - 120 < espera <= S.ESPERA_TEXTO_S


@precisa_pg
def test_efeito_nao_conferido_volta_e_esgotado_vira_falhou_efeito(con, esquema_tmp):
    fila.enfileirar(con, "eco", "eco:mente", {"falhar_efeito": True}, max_tentativas=2)
    sup = _sup(esquema_tmp)
    try:
        sup.uma_volta()
        tot = sup.drenar(120)
        assert tot["volta_efeito"] == 1, tot                               # 1.2: volta com backoff
        assert fila.estado_de(con, "eco:mente") == "fila"
        con.execute("UPDATE jobs SET disponivel_em = now()")
        sup.uma_volta()
        tot = sup.drenar(120)
    finally:
        sup.fechar()
    assert tot["falhou_efeito"] == 1, tot
    assert con.execute("SELECT estado, erro_tipo, erro_resumo FROM jobs").fetchone() == (
        "falhou_efeito", "efeito", "efeito não conferido (a conferência não disse por quê)")
    assert con.execute("SELECT count(*) FROM eventos").fetchone()[0] == 0


@precisa_pg
def test_estagio_desconhecido_vai_a_quarentena(con, esquema_tmp):
    fila.enfileirar(con, "nao_existe", "nao_existe:1")
    sup = _sup(esquema_tmp)
    try:
        sup.uma_volta()
        tot = sup.drenar(120)
    finally:
        sup.fechar()
    assert tot["falhou"] == 1
    assert con.execute("SELECT estado, erro_tipo FROM jobs").fetchone() == ("quarentena", "permanente")


@precisa_pg
def test_supervisor_morto_no_meio_nao_perde_o_job(con, esquema_tmp):
    """O nó cai com o job reservado: o lease vence, o planejador (outro nó) devolve à fila e o job termina lá."""
    fila.enfileirar(con, "eco", "eco:queda")
    morto = _sup(esquema_tmp, prazo_s=2)
    morto.uma_volta()
    for f in list(morto.filhos):                                           # a máquina caiu: filho e supervisor somem
        S.Supervisor._matar(f)
    morto.filhos.clear()
    morto.fechar()
    con.execute("UPDATE jobs SET prazo = now() - interval '1 second'")
    vivo = _sup(esquema_tmp)
    try:
        r = vivo.uma_volta()                                               # líder: recupera o lease vencido
        assert r["planejador"]["recuperados"] == 1
        con.execute("UPDATE jobs SET disponivel_em = now()")               # pula o backoff
        vivo.uma_volta()
        tot = vivo.drenar(120)
    finally:
        vivo.fechar()
    assert tot["feito"] == 1
    assert con.execute("SELECT estado, tentativas FROM jobs").fetchone() == ("feito", 2)


@precisa_pg
def test_contido_nao_lanca(con, esquema_tmp):
    fila.enfileirar(con, "eco", "eco:contido")
    sup = S.Supervisor(no="teste", dsn=DSN, esquema=esquema_tmp, slots={"cpu_leve": 2}, grafo={},
                       isolamento="subprocesso", chave_lideranca=chave_lock(),
                       medir=lambda: governador.Medida(cpu_some=90))
    try:
        assert sup.uma_volta()["lancados"] == 0
    finally:
        sup.fechar()
    assert fila.estado_de(con, "eco:contido") == "fila"


@precisa_pg
@pytest.mark.skipif(not S.systemd_disponivel(), reason="systemd do usuário não aceita escopo transitório aqui")
def test_eco_ponta_a_ponta_em_escopo_systemd(con, esquema_tmp, monkeypatch):
    """Na fatia `jfn-coletor` da VM-2 o nftables recusa a porta sorteada do banco descartável do portão: o filho saía
    «adiado» e a publicação reprovava sempre que o teste caía lá (23/12/2026, duas vezes). Aqui a fatia é a do teste."""
    montar = S.montar_comando
    monkeypatch.setattr(S, "montar_comando", lambda *a, **k: [
        x.replace("jfn-coletor.slice", "jfn-teste.slice") for x in montar(*a, **k)])
    fila.enfileirar(con, "eco", "eco:systemd")
    sup = _sup(esquema_tmp, isolamento="systemd")
    try:
        sup.uma_volta()
        tot = sup.drenar(120)
    finally:
        sup.fechar()
    assert tot["feito"] == 1, (tot["adiado"], con.execute("SELECT erro_resumo FROM jobs").fetchall())


def test_escopo_com_nome_e_morto_inteiro(monkeypatch):
    """Religação O9.0 (25/11/2026): o `timeout` matou só o executar e o despachante antigo, lançado destacado por um
    remédio, ficou órfão no escopo (1 GB, horas). O escopo do job ganha nome e é morto INTEIRO ao encerrar o job."""
    lim = S.limites_do_job(["cpu_leve"])
    c = S.montar_comando("rodar", Path("/t/e.json"), Path("/t/s.json"), lim, "systemd", python="/py",
                         unidade="jfn-job-7-3-rodar")
    assert "--unit=jfn-job-7-3-rodar" in c and c.index("--unit=jfn-job-7-3-rodar") < c.index("--")
    chamadas = []
    monkeypatch.setattr(S.subprocess, "run", lambda argv, **k: chamadas.append(argv))
    S.matar_escopo("jfn-job-7-3-rodar")
    assert chamadas == [["systemctl", "--user", "kill", "--signal=SIGKILL", "jfn-job-7-3-rodar.scope"]]
    chamadas.clear()
    S.matar_escopo(None)
    assert chamadas == []


def test_faxina_que_estoura_o_prazo_nao_derruba_o_supervisor():
    """22/12/2026: `systemctl kill` passou de 15 s no it-campo carregado e o supervisor saiu com erro 3 vezes em 6 min."""
    def lento(argv, **k):
        if "list-units" in argv:
            return type("R", (), {"stdout": "jfn-job-1-10-rodar.scope loaded active running x\n"})()
        raise S.subprocess.TimeoutExpired(argv, 15)
    assert S.matar_escopo("jfn-job-1-10-rodar", lento) is False
    assert S.matar_escopos_orfaos(lento) == []                      # na partida também: senão o nó não sobe


@precisa_pg
def test_yaml_mudado_recarrega_a_quente_e_ressincroniza_a_agenda(con, esquema_tmp, tmp_path, monkeypatch):
    """Religação O9.0 (26/11/2026): o supervisor lia o yaml só no boot e a agenda guardava `timeout_s` congelado no
    payload — 8 tetos corrigidos no yaml nunca chegaram às rodadas agendadas (pcrj_sei_ingest 5× rc=124 com 960 s).
    Yaml mudado ⇒ recarrega grafo/contrato/tetos/ritmos e ressincroniza a agenda, sem reiniciar (jobs longos vivos)."""
    from compliance_agent.fluxo import planejador as PL
    arq = tmp_path / "fluxo.yaml"
    arq.write_text(Path(grafo_mod.CAMINHO).read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(grafo_mod, "CAMINHO", arq)
    sup = S.Supervisor(no="vm1", dsn=DSN, esquema=esquema_tmp, isolamento="subprocesso",
                       chave_lideranca=chave_lock(), medir=lambda: governador.Medida())
    try:
        g0 = grafo_mod.carregar(arq)
        PL.sincronizar_agenda(sup.con, g0.agenda_linhas() + g0.agenda_nativa())
        sup.con.execute("UPDATE agenda SET ativo = true")
        assert sup.recarregar_grafo_se_mudou() is None                         # nada mudou
        texto = arq.read_text(encoding="utf-8")
        arq.write_text(texto.replace("timeout_s: 2400 ", "timeout_s: 2401 ", 1), encoding="utf-8")
        r = sup.recarregar_grafo_se_mudou(sincronizar=True)
        assert r and r["agenda"]["atualizadas"] >= 1
        t = con.execute(f'SELECT payload->>\'timeout_s\' FROM "{esquema_tmp}".agenda '
                        "WHERE payload->>'rotina' = 'sei_rj_catalogo'").fetchone()[0]
        assert t == "2461"
        # 26/11: a recarga desativava as agendas dos estágios NATIVOS (e18_observar_*, e17_*) — fora de agenda_linhas()
        assert r["agenda"]["desativadas"] == 0
        assert con.execute(f'SELECT bool_and(ativo) FROM "{esquema_tmp}".agenda').fetchone()[0]
        arq.write_text("isto: [não é yaml válido", encoding="utf-8")                # inválido: mantém o anterior
        assert sup.recarregar_grafo_se_mudou()["erro"]
        assert sup.grafo                                                        # o grafo anterior segue em uso
    finally:
        sup.fechar()


@precisa_pg
def test_teto_adaptativo_vigente_limita_o_do_yaml(con, esquema_tmp):
    """26/11/2026: o teto de logins no SEI é decidido pela medida (fluxo.teto_adaptativo); o supervisor usa o MENOR
    entre o do yaml e o vigente — sem decisão vigente vale o yaml."""
    sup = _sup(esquema_tmp, tetos={"sei_rj_ip": 6})
    try:
        assert sup.tetos_efetivos()["sei_rj_ip"] == 6
        con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (NULL, 'teto_adaptativo', 2, %s)",
                    (json.dumps({"etiqueta": "sei_rj_ip"}),))
        sup._teto_lido_em = 0.0
        assert sup.tetos_efetivos()["sei_rj_ip"] == 2
    finally:
        sup.fechar()


@precisa_pg
def test_fatia_da_captura_deixa_vaga_do_sei_para_a_arvore(con, esquema_tmp):
    """9/12/2026: teto do SEI em 2 com fatia da captura em 3 — as capturas tomavam as 2 vagas e a árvore passou 11 h
    sem rodar. A fatia efetiva fica em teto − 1."""
    sup = _sup(esquema_tmp, tetos={"sei_rj_ip": 6, "sei_captura": 3})
    try:
        assert sup.tetos_efetivos()["sei_captura"] == 3
        con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (NULL, 'teto_adaptativo', 2, %s)",
                    (json.dumps({"etiqueta": "sei_rj_ip"}),))
        sup._teto_lido_em = 0.0
        assert sup.tetos_efetivos()["sei_captura"] == 1
        con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (NULL, 'teto_adaptativo', 1, %s)",
                    (json.dumps({"etiqueta": "sei_rj_ip"}),))
        sup._teto_lido_em = 0.0
        assert sup.tetos_efetivos()["sei_captura"] == 1   # com 1 vaga não há o que dividir: a fatia não zera a captura
    finally:
        sup.fechar()



@precisa_pg
def test_no_publica_a_capacidade_de_presenca(con, esquema_tmp, monkeypatch):
    """26/11/2026: a capacidade `fonte_coleta` entrava só na reserva; o planejador lê as vagas PUBLICADAS em `nos` e
    declarou o E6 BLOQUEADO («nenhum nó vivo oferece»). O nó publica vagas + capacidades."""
    from compliance_agent.fluxo import fonte_coleta as FC
    monkeypatch.setattr(FC, "capacidades", lambda no=None: {"fonte_coleta": FC.VAGAS})
    sup = _sup(esquema_tmp)
    try:
        sup.uma_volta()
    finally:
        sup.fechar()
    assert con.execute("SELECT (slots->>'fonte_coleta')::int FROM nos WHERE no = 'teste'").fetchone()[0] == FC.VAGAS


@precisa_pg
def test_recarga_suave_nao_reserva_e_espera_o_filho(con, esquema_tmp):
    """SIGUSR1 (deploy): o job que roda termina inteiro; job na fila NÃO é pego; pronta só sem filho (4/12/2026)."""
    fila.enfileirar(con, "eco", "eco:rodando")
    sup = _sup(esquema_tmp)
    try:
        assert sup.uma_volta()["lancados"] == 1
        sup.recarregar_suave()
        assert not sup.recarga_pronta()                                     # filho vivo: espera
        fila.enfileirar(con, "eco", "eco:novo")
        tot = sup.drenar(120)
        assert sup.uma_volta()["lancados"] == 0                             # não pega o novo
        assert sup.recarga_pronta()
    finally:
        sup.fechar()
    assert tot["feito"] == 1
    assert con.execute("SELECT estado FROM jobs WHERE chave = 'eco:rodando'").fetchone()[0] == "feito"
    assert con.execute("SELECT estado FROM jobs WHERE chave = 'eco:novo'").fetchone()[0] == "fila"


def test_recarga_suave_com_filho_longo_segue_trabalhando(monkeypatch):
    """Zelador da VM-2 leva ~5 h: com filho longo o nó segue reservando; sem ele, drena e sai."""
    import time as _t
    from types import SimpleNamespace as NS
    sup = S.Supervisor.__new__(S.Supervisor)
    sup._recarga_ate = None
    sup.filhos = [NS(job=_LEGADO, inicio=_t.monotonic() - 2 * S.LONGO_S)]
    assert not sup._drenando()                                              # sem recarga pedida
    sup.recarregar_suave()
    assert not sup._drenando() and not sup.recarga_pronta()                 # filho longo: segue normal
    sup.filhos = [NS(job=_LEGADO, inicio=_t.monotonic())]
    assert sup._drenando() and not sup.recarga_pronta()                     # só curto: drena e espera
    sup.filhos = []
    assert sup.recarga_pronta()


def test_codigo_novo_na_arvore_pede_recarga_suave(monkeypatch):
    """13/12/2026 (it-campo): o deploy de lá é `--sem-recarga` e o supervisor ficou 10 h no código velho com a árvore
    já no commit novo (o ritmo é classificado DENTRO do supervisor: a perícia ficou contida). Árvore ≠ versão em
    memória ⇒ ele mesmo pede a recarga suave; árvore igual ou ilegível ⇒ nada."""
    sup = S.Supervisor.__new__(S.Supervisor)
    sup._recarga_ate, sup.versao, sup._ultima_versao = None, "aaa1111", 0.0
    monkeypatch.setattr(S.Supervisor, "_versao", staticmethod(lambda: "aaa1111"))
    assert sup.recarregar_se_codigo_mudou() is None and sup._recarga_ate is None
    for ilegivel in (None, ""):
        sup._ultima_versao = 0.0
        monkeypatch.setattr(S.Supervisor, "_versao", staticmethod(lambda v=ilegivel: v))
        assert sup.recarregar_se_codigo_mudou() is None and sup._recarga_ate is None
    sup._ultima_versao = 0.0
    monkeypatch.setattr(S.Supervisor, "_versao", staticmethod(lambda: "bbb2222"))
    assert sup.recarregar_se_codigo_mudou() == {"de": "aaa1111", "para": "bbb2222"}
    assert sup._recarga_ate is not None and sup._versao_nova == "bbb2222"
    assert sup.recarregar_se_codigo_mudou() is None                         # dentro do intervalo: não relê o git
    sup._ultima_versao = 0.0                                                # 15/12: árvore andou de novo na espera
    monkeypatch.setattr(S.Supervisor, "_versao", staticmethod(lambda: "ccc3333"))
    assert sup.recarregar_se_codigo_mudou() is None and sup._versao_nova == "ccc3333"


def test_codigo_velho_cede_a_lideranca_so_se_outro_no_ja_roda_o_novo(monkeypatch):
    """14/12/2026: recarga pendente (filho longo) e o nó seguia líder com o planejador velho."""
    from types import SimpleNamespace as NS
    class Con:
        closed = False
        def __init__(s, existe=False): s.existe, s.fechada = existe, False
        def execute(s, *_a): return NS(fetchone=lambda: (s.existe,))
        def close(s): s.fechada = True
    sup = S.Supervisor.__new__(S.Supervisor)
    sup.no, sup.versao, sup._recarga_ate, sup._versao_nova, sup._lider = "vm2", "aaa1111", None, None, True
    sup.con, sup._con_lider = Con(existe=True), Con()
    assert not sup._ceder_lideranca()                                       # sem recarga pendente
    sup._recarga_ate, sup._versao_nova = 1.0, "bbb2222"
    sup.con = Con(existe=False)
    assert not sup._ceder_lideranca()                                       # ninguém no novo: segue liderando
    sup.con = Con(existe=True)
    lider = sup._con_lider
    assert sup._liderar() is False and lider.fechada and sup._lider is False


def test_recarga_suave_nao_e_adiada_por_filho_que_comecou_depois_do_pedido():
    """12/12/2026 (it-campo): jobs de 15–35 min se revezando seguraram a recarga por 2 h+. Só o filho longo que já
    rodava no pedido segura; o que começou depois, mesmo ficando longo, não adia."""
    import time as _t
    from types import SimpleNamespace as NS
    sup = S.Supervisor.__new__(S.Supervisor)
    sup._recarga_ate, sup.filhos = None, [NS(job=_LEGADO, inicio=_t.monotonic() - 2 * S.LONGO_S)]
    sup.recarregar_suave()
    assert not sup._drenando()                                              # controle: o longo de antes segura
    sup._recarga_ate -= 3 * S.LONGO_S                                       # o pedido foi há 3 × LONGO_S…
    sup.filhos = [NS(job=_LEGADO, inicio=_t.monotonic() - 2 * S.LONGO_S)]                # …e este filho começou DEPOIS dele
    assert sup._drenando()


def test_recarga_sai_quando_so_resta_longo_que_comecou_depois_do_pedido():
    """15/12/2026 (it-campo): o pedido veio com um longo antigo no ar; nessa janela o nó lançou o limpar_copias (teto
    3 h). O antigo acabou e o novo, por ter começado DEPOIS do pedido, passou a drenar o nó: 24 núcleos e 10 vagas
    livres sem reservar nada por horas. Drenando e só com longos posteriores ao pedido ⇒ pronta (eles voltam à fila e
    rodam no código novo); longo de ANTES do pedido continua segurando; curto termina antes."""
    import time as _t
    from types import SimpleNamespace as NS
    sup = S.Supervisor.__new__(S.Supervisor)
    sup._recarga_ate, sup.filhos = None, []
    sup.recarregar_suave()
    sup._recarga_ate -= 3 * S.LONGO_S                                       # pedido há 3 × LONGO_S
    agora = _t.monotonic()
    depois_longo = NS(job=_LEGADO, inicio=agora - 2 * S.LONGO_S)                         # começou depois do pedido e já é longo
    sup.filhos = [depois_longo]
    assert sup._drenando() and sup.recarga_pronta()
    sup.filhos = [depois_longo, NS(job=_LEGADO, inicio=agora)]                           # um curto ainda no ar: espera ele
    assert not sup.recarga_pronta()
    sup.filhos = [NS(job=_LEGADO, inicio=agora - 4 * S.LONGO_S)]                         # longo de ANTES do pedido: segue trabalhando
    assert not sup._drenando() and not sup.recarga_pronta()


def test_recarga_suave_tem_teto_e_sinal_so_ao_principal(monkeypatch):
    sup = S.Supervisor.__new__(S.Supervisor)
    from types import SimpleNamespace as NS
    sup._recarga_ate, sup.filhos = None, [NS(job=_LEGADO, inicio=0.0)]
    monkeypatch.setattr(S, "RECARGA_MAX_S", 0.0)
    sup.recarregar_suave()
    assert sup.recarga_pronta()                                             # teto vencido: sai mesmo com filho
    from tools import deploy_worker as D
    chamadas = []
    monkeypatch.setattr(D.subprocess, "run", lambda a, **k: chamadas.append(a))
    D.agendar_recarga("jfn-fluxo@vm2.service", "a" * 40)
    assert "--kill-whom=main" in chamadas[0] and "--signal=SIGUSR1" in chamadas[0] and "try-restart" not in chamadas[0]


@precisa_pg
def test_sessao_de_lideranca_tem_keepalive_curto(con, esquema_tmp):
    """5/12/2026: supervisor morto atrás do NAT segurou o lock 42 por 1,5 h (keepalive padrão de 2 h)."""
    sup = _sup(esquema_tmp)
    try:
        assert sup._liderar()
        if (sup._con_lider.info.host or "/").startswith("/"):
            pytest.skip("conexão por soquete local: o PostgreSQL devolve sempre 0 para tcp_keepalives")
        for k, v in S.KEEPALIVE_LIDER.items():
            assert int(sup._con_lider.execute(f"SHOW {k}").fetchone()[0].rstrip("s")) == v
    finally:
        sup.fechar()


def test_partida_mata_escopos_de_job_do_supervisor_anterior():
    """9/12/2026: o governador congela (SIGSTOP) o grupo do job — o `timeout` junto —; se o serviço do supervisor
    cai nesse intervalo, o escopo (fora do cgroup do serviço) fica congelado para sempre segurando trava e vaga
    (VM-1: pericia_integral 22 h; VM-2: 7 dias). Na partida o supervisor não tem filho: escopo `jfn-job-*` ATIVO
    é órfão. Escopo 'failed'/'inactive' já não tem processo e não é tocado."""
    from compliance_agent.fluxo import supervisor as S
    saida = ("jfn-job-1-10-rodar.scope loaded active running /usr/bin/timeout -k 10 1210 …\n"
             "jfn-job-2-20-conferir.scope loaded failed failed /usr/bin/timeout …\n"
             "jfn-job-3-30-rodar.scope loaded active abandoned /usr/bin/timeout …\n")
    chamadas = []

    def rodar(cmd, **kw):
        chamadas.append(cmd)
        return type("R", (), {"stdout": saida if "list-units" in cmd else "", "returncode": 0})()
    mortos = S.matar_escopos_orfaos(rodar)
    assert mortos == ["jfn-job-1-10-rodar", "jfn-job-3-30-rodar"]
    assert [c[-1] for c in chamadas if "kill" in c] == ["jfn-job-1-10-rodar.scope", "jfn-job-3-30-rodar.scope"]


def test_governador_so_congela_job_de_prazo_longo():
    """9/12/2026: SIGSTOP congela o `timeout` junto, e o relógio dele é de parede — o `observar` (prazo ~16 min)
    congelado às 04:30 estourou às 04:43 sem ter rodado. Job curto não é congelado; entre os longos, o mais pesado."""
    from types import SimpleNamespace as N

    from compliance_agent.fluxo import supervisor as S
    curto_pesado = N(job=N(payload={}), parado=False, tempo_max=975.0)
    longo_leve = N(job=N(payload={}), parado=False, tempo_max=3615.0)
    longo_pesado = N(job=N(payload={}), parado=False, tempo_max=7215.0)
    rss = {id(curto_pesado): 900_000, id(longo_leve): 100_000, id(longo_pesado): 400_000}
    assert S.alvo_da_suspensao([curto_pesado, longo_leve, longo_pesado], rss) is longo_pesado
    assert S.alvo_da_suspensao([curto_pesado], rss) is None
    longo_pesado.parado = True
    assert S.alvo_da_suspensao([curto_pesado, longo_leve, longo_pesado], rss) is longo_leve
    longo_leve.job.payload = {"ritmo": "pericia_integral"}           # 01/01/2027: a chamada paga vencia congelada
    assert S.alvo_da_suspensao([curto_pesado, longo_leve, longo_pesado], rss) is None


def test_volta_quieta_nao_vai_ao_log_info():
    """9/12/2026: boot.log do it-campo com 210 MB de voltas sem nada."""
    from compliance_agent.fluxo.supervisor import volta_com_movimento
    quieta = {"no": "itcampo", "colhidos": {"feito": 0, "falhou": 0}, "leases_perdidos": 0, "estado": "folga",
              "lancados": 0, "rodando": 11, "ritmo_bloqueado": ["triagem"]}
    assert not volta_com_movimento(quieta)
    assert volta_com_movimento({**quieta, "colhidos": {"feito": 1}})
    assert volta_com_movimento({**quieta, "lancados": 2})
    assert volta_com_movimento({**quieta, "leases_perdidos": 1})
    assert volta_com_movimento({**quieta, "planejador": {}})


@precisa_pg
def test_boot_registra_migracao_que_falta_em_vez_de_laco(con, esquema_tmp):
    """15/12/2026 (§96): faltando só a LINHA de uma migração (o objeto já existia), o supervisor subia em laço de
    reinício por horas. Agora aplica a que falta e sobe."""
    con.execute("DELETE FROM migracoes WHERE versao = 'fluxo_007'")
    sup = _sup(esquema_tmp)
    try:
        assert con.execute("SELECT count(*) FROM migracoes WHERE versao = 'fluxo_007'").fetchone()[0] == 1
    finally:
        sup.con.close()


def test_reserva_vazia_nao_se_repete_com_as_mesmas_vagas():
    """16/12/2026: a reserva sem job lia a fila inteira (1,6–1,8 s) sob a trava global, a cada volta de cada nó, e o
    motor reservava ~44 jobs/min. Mesmas vagas (ou menos) dentro da janela: não pergunta de novo; vaga nova: pergunta."""
    falta = (frozenset({"llm", "disco"}), 100.0)
    assert S.falta_recente(falta, {"llm": 3, "disco": 1, "cpu_leve": 0}, 110.0)          # mesmas vagas
    assert S.falta_recente(falta, {"llm": 1}, 110.0)                                     # menos vagas
    assert not S.falta_recente(falta, {"llm": 3, "cpu_leve": 1}, 110.0)                 # um texto terminou
    assert not S.falta_recente(falta, {"llm": 3}, 100.0 + S.REPETIR_FALTA_S)            # janela venceu
    assert not S.falta_recente(None, {"llm": 3}, 110.0)
    assert not S.falta_recente(falta, {"llm": 3}, 110.0, janela_s=0)


@precisa_pg
def test_volta_seguinte_nao_repete_a_busca_vazia(con, esquema_tmp, monkeypatch):
    chamadas = []
    original = fila.reservar_lote
    monkeypatch.setattr(fila, "reservar_lote", lambda *a, **k: chamadas.append(1) or original(*a, **k))
    sup = _sup(esquema_tmp, repetir_falta_s=60.0)
    try:
        assert sup.uma_volta()["lancados"] == 0
        assert sup.uma_volta()["lancados"] == 0
    finally:
        sup.fechar()
    assert len(chamadas) == 1


def test_pericia_so_pela_api_nao_fica_presa_no_ritmo_da_assinatura(monkeypatch):
    """17/12/2026: com JFN_PERICIA_SO_API a reserva não segura o E11 pelo ritmo da assinatura (a perícia vai pela API);
    as outras tarefas de ritmo seguem presas; sem a chave, o E11 também."""
    from types import SimpleNamespace
    from compliance_agent.fluxo import ritmo as R
    monkeypatch.setattr(R, "motivo", lambda con, t: "ritmo semanal da assinatura — contido")
    eu = SimpleNamespace(con=None)
    monkeypatch.setenv("JFN_PERICIA_SO_API", "AUT-20261217-01")
    assert S.Supervisor._motivo_ritmo(eu, "pericia_integral") is None
    assert S.Supervisor._motivo_ritmo(eu, "leitura_integral")
    monkeypatch.delenv("JFN_PERICIA_SO_API")
    assert S.Supervisor._motivo_ritmo(eu, "pericia_integral")


def test_resumo_do_erro_comeca_pela_causa():
    from compliance_agent.fluxo.supervisor import causa_primeiro
    err = ("aviso: import fitz\nTraceback (most recent call last):\n  File \"x.py\", line 1\n    f()\n"
           "json.decoder.JSONDecodeError: Expecting value: line 1\n")
    assert causa_primeiro(err).startswith("json.decoder.JSONDecodeError: Expecting value")
    assert causa_primeiro("morto pelo limite de memória\n") == "morto pelo limite de memória\n"


def test_troca_de_codigo_nao_espera_o_que_recomeca_sem_perda():
    """21/12/2026: 22 vagas vazias no it-campo à espera de 8 confirmar_ocr. Passado DRENO_S o nó sai; job que gasta
    cota (`llm`) e rotina legada continuam segurando."""
    import time as _t
    from types import SimpleNamespace as NS
    ocr = fila.Job(1, "confirmar_ocr", "c:1", 1, {"estagio": "E6"}, ["cpu_pesado"], 1, 5, None, None)
    pericia = fila.Job(2, "periciar", "p:1", 2, {"estagio": "E11", "ritmo": "pericia"}, ["llm"], 1, 5, None, None)
    sup = S.Supervisor.__new__(S.Supervisor)
    agora = _t.monotonic()
    velho = agora - 2 * S.LONGO_S
    sup._recarga_ate = agora - 10 + S.RECARGA_MAX_S                      # pedida há 10 s
    sup.filhos = [NS(job=ocr, inicio=velho)]
    assert sup._drenando() and not sup.recarga_pronta()
    sup._recarga_ate = agora - S.DRENO_S - 1 + S.RECARGA_MAX_S           # pedida há mais de DRENO_S
    assert sup.recarga_pronta()
    for segura in (pericia, _LEGADO):
        sup.filhos = [NS(job=ocr, inicio=velho), NS(job=segura, inicio=velho)]
        assert not sup.recarga_pronta()


def test_recarga_nao_mata_rotina_de_horas_mesmo_que_comece_depois_do_pedido():
    """22/12/2026: 5 publicações mataram 5 backups do compliance.db (2 h 30 cada), todos iniciados com a recarga pedida."""
    import time as _t
    from types import SimpleNamespace as NS
    backup = fila.Job(1, "legado:backup_compliance", "b:1", 1, {"timeout_s": 10860}, ["disco"], 1, 5, None, None)
    curta = fila.Job(2, "legado:lembrete", "l:1", 2, {"timeout_s": 600}, ["cpu_leve"], 1, 5, None, None)
    sup = S.Supervisor.__new__(S.Supervisor)
    agora = _t.monotonic()
    sup._recarga_ate = agora - 3 * S.LONGO_S + S.RECARGA_MAX_S           # pedida há 3 × LONGO_S
    for inicio in (agora - 5, agora - 2 * S.LONGO_S):                    # começou agora há pouco, ou já é longo
        sup.filhos = [NS(job=backup, inicio=inicio)]
        assert not sup._drenando() and not sup.recarga_pronta()          # o nó segue trabalhando e o backup termina
    sup.filhos = [NS(job=curta, inicio=agora - 2 * S.LONGO_S)]
    assert sup.recarga_pronta()
    sup._recarga_ate, sup.filhos = agora - 1, [NS(job=backup, inicio=agora - 5)]
    assert sup.recarga_pronta()                                          # o teto de 6 h continua valendo


@precisa_pg
def test_laco_preso_nao_mata_trabalho_vivo(con, esquema_tmp, caplog):
    """23/12/2026: laço parado 108 s com lease de 120 s matou 31 jobs vivos (13 perícias). O pulso renova por fora."""
    import threading
    import time
    fila.enfileirar(con, "eco", "eco:preso")
    sup = _sup(esquema_tmp, prazo_s=1.0)
    sup.renovar_a_cada_s = 0.2
    job = fila.reservar_lote(con, "teste", {"cpu_leve": 1}, 1.0)[0]
    sup.filhos.append(S.Filho.__new__(S.Filho))
    sup.filhos[0].job = job
    fim = threading.Event()
    t = threading.Thread(target=sup._pulso, args=(fim,), daemon=True)
    t.start()
    try:
        with caplog.at_level("WARNING"):
            time.sleep(2.5)                                            # o «laço» (esta linha) preso 2,5 prazos
        assert fila.heartbeats(con, [job.ficha], 1.0) == {job.ficha}   # segue desta posse
    finally:
        fim.set()
        t.join(5)
        sup.filhos.clear()
        sup.fechar()
    avisos = [r.getMessage() for r in caplog.records if "laço preso" in r.getMessage()]
    assert len(avisos) == 1 and "test_laco_preso" in avisos[0]         # um aviso por trava, com o lugar


@precisa_pg
@pytest.mark.parametrize("recuperado", [True, False])
def test_posse_vencida_no_congelamento_e_retomada(con, esquema_tmp, recuperado):
    """26/12/2026: o it-campo congelou 3 min sem memória e, ao voltar, matou ~35 filhos vivos que ninguém tinha pegado."""
    import time
    for n in ("a", "b"):
        fila.enfileirar(con, "eco", f"eco:{n}")
    sup = _sup(esquema_tmp, prazo_s=60.0)
    mortos = []
    sup._matar = lambda f: mortos.append(f.job.chave)
    try:
        for _ in range(2):
            f = S.Filho.__new__(S.Filho)
            f.job = fila.reservar_lote(con, "teste", {"cpu_leve": 1}, 0.2, maximo=1)[0]
            f.unidade, f.pasta, f.fase = None, "/nao/existe", "rodar"
            sup.filhos.append(f)
        time.sleep(0.4)
        if recuperado:
            assert fila.recuperar_vencidos(con) == 2
            con.execute("UPDATE jobs SET disponivel_em = now() WHERE chave = 'eco:b'")
            outra = fila.reservar_lote(con, "outro", {"cpu_leve": 1}, 60, maximo=1)[0]      # este, outro nó pegou
            assert outra.chave == "eco:b"
        sup._encerrar = lambda f: sup.filhos.pop(next(i for i, x in enumerate(sup.filhos) if x is f))
        assert sup._renovar() == (1 if recuperado else 0)
        assert mortos == (["eco:b"] if recuperado else [])
        assert fila.heartbeats(con, [f.job.ficha for f in sup.filhos], 60) == {f.job.ficha for f in sup.filhos}
    finally:
        sup.filhos.clear()
        sup.fechar()


def test_recarga_deixa_a_corrente_entrar():
    """28/12/2026: a corrente do OCR (prazo de 2 h 30) era adiada durante toda a recarga, e a placa parava. Ela fecha documento
    por documento; a rotina que recomeça do zero (backup) continua esperando."""
    def job(tipo):
        return fila.Job(1, tipo, "x:1", 1, {"timeout_s": 9000, "estagio": "E17"}, ["cpu_leve"], 1, 5, None, None)
    assert not S.custa_horas(job("legado:ocr_corrente_itcampo"))
    assert not S.custa_horas(job("legado:confirmar_ocr_corrente_itcampo"))
    assert S.custa_horas(job("legado:backup_compliance"))


def test_recarga_espera_a_conferencia_que_esta_no_fim():
    import time as _t
    from types import SimpleNamespace as NS
    ocr = fila.Job(1, "ocr", "o:1", 1, {"estagio": "E5"}, ["cpu_pesado"], 1, 5, None, None)
    sup = S.Supervisor.__new__(S.Supervisor)
    agora = _t.monotonic()
    sup._recarga_ate = agora - 2 * S.DRENO_S + S.RECARGA_MAX_S
    sup.filhos = [NS(job=ocr, inicio=agora - 5, fase="conferir")]
    assert not sup.recarga_pronta()
    sup.filhos = [NS(job=ocr, inicio=agora - S.DRENO_S - 1, fase="conferir")]      # conferência presa não segura o nó
    assert sup.recarga_pronta()


@precisa_pg
def test_recarga_pendente_nao_pega_rotina_longa_nova(con, esquema_tmp):
    """23/12/2026: zelador e inventário se revezavam no it-campo e seguravam a troca de código por mais de 1 h."""
    fila.enfileirar(con, "eco", "eco:curto")
    fila.enfileirar(con, "legado:zelador", "legado:zelador:1", {"timeout_s": 7200})
    sup = _sup(esquema_tmp)
    lancados = []
    sup._lancar = lambda job, modo: lancados.append(job.tipo)
    sup.recarregar_suave()
    sup._drenando = lambda: False                          # um filho longo antigo ainda segura a recarga
    try:
        sup.uma_volta()
    finally:
        sup.fechar()
    assert lancados == ["eco"]
    estado, tentativas, espera = con.execute("SELECT estado, tentativas, disponivel_em > now() + interval '10 minutes' FROM jobs "
                                             "WHERE tipo = 'legado:zelador'").fetchone()
    assert (estado, espera) == ("fila", True) and tentativas == 0


def test_recarga_nao_espera_a_leitura_de_fatos():
    """26/12/2026: a leitura grava cada parte e retoma dali; uma de 70 partes segurava o nó inteiro. A perícia segue esperada."""
    import time as _t
    from types import SimpleNamespace as NS
    sup = S.Supervisor.__new__(S.Supervisor)
    agora = _t.monotonic()
    sup._recarga_ate = agora - 3 * S.LONGO_S + S.RECARGA_MAX_S
    fatos = NS(tipo="fatos", recursos=["llm"], payload={"estagio": "E8", "ritmo": "leitura_integral"})
    pericia = NS(tipo="periciar", recursos=["llm"], payload={"estagio": "E11", "ritmo": "pericia_integral"})
    for inicio in (agora - 2 * S.LONGO_S, agora - 5 * S.LONGO_S):           # começou depois e antes do pedido
        sup.filhos = [NS(job=fatos, inicio=inicio)]
        assert sup._drenando() and sup.recarga_pronta()
    sup.filhos = [NS(job=fatos, inicio=agora - 2 * S.LONGO_S)] + [NS(job=pericia, inicio=agora - 2 * S.LONGO_S)] * 2
    assert not sup.recarga_pronta()


def test_recarga_nao_para_o_no_pela_ultima_pericia():
    """26/12/2026: o it-campo ficou 28 min com 12 vagas do Claude e 1 perícia, começada depois do pedido. As partes lidas
    ficam em `laudo_fatias`: sobrando até um quarto das vagas, passados LONGO_S, ela volta à fila e retoma dali."""
    import time as _t
    from types import SimpleNamespace as NS
    sup = S.Supervisor.__new__(S.Supervisor)
    agora = _t.monotonic()
    pericia = NS(tipo="periciar", recursos=["llm"], payload={"estagio": "E11", "ritmo": "periciar"})
    conferir = NS(tipo="conferir", recursos=["llm"], payload={"estagio": "E12", "ritmo": "conferir"})
    sup.slots = {"llm": 12}
    novo = agora - 60
    sup._recarga_ate = agora - 2 * S.LONGO_S + S.RECARGA_MAX_S
    sup.filhos = [NS(job=pericia, inicio=novo)] * 3
    assert sup.recarga_pronta()
    sup.filhos = [NS(job=pericia, inicio=novo)] * 4
    assert not sup.recarga_pronta()                                         # ainda são muitas: espera
    sup.filhos = [NS(job=conferir, inicio=novo)]
    assert not sup.recarga_pronta()                                         # a conferência não guarda partes: espera
    sup._recarga_ate = agora - S.LONGO_S / 2 + S.RECARGA_MAX_S
    sup.filhos = [NS(job=pericia, inicio=novo)]
    assert not sup.recarga_pronta()                                         # pedido recente: espera


def test_recarga_espera_a_pericia_terminar():
    """23/12/2026: 4 perícias de 10–21 min morreram na recarga da VM-2 por terem começado depois do pedido."""
    import time as _t
    from types import SimpleNamespace as NS
    sup = S.Supervisor.__new__(S.Supervisor)
    agora = _t.monotonic()
    sup._recarga_ate = agora - 3 * S.LONGO_S + S.RECARGA_MAX_S
    pericia = NS(tipo="periciar", recursos=["llm"], payload={"estagio": "E11", "ritmo": "periciar"})
    leitura = NS(tipo="confirmar_ocr", recursos=["cpu_leve"], payload={"estagio": "E6"})
    sup.filhos = [NS(job=pericia, inicio=agora - 2 * S.LONGO_S)] * 2
    assert sup._drenando() and not sup.recarga_pronta()
    sup.filhos = [NS(job=leitura, inicio=agora - 2 * S.LONGO_S)]
    assert sup.recarga_pronta()
    sup.filhos = [NS(job=pericia, inicio=agora - 2 * S.LONGO_S)]
    sup._recarga_ate = agora - 1                                            # teto: sai mesmo assim
    assert sup.recarga_pronta()


def test_a_pergunta_a_assinatura_nao_vai_ao_banco_a_cada_volta(monkeypatch):
    """23/12/2026: uma ida ao PG por tarefa a cada volta segurava o laço que lança os trabalhos."""
    from types import SimpleNamespace

    from compliance_agent.fluxo import ritmo, supervisor as S
    idas, agora = [], [1000.0]
    monkeypatch.setattr(ritmo, "motivo", lambda con, t: idas.append(t) or ("fechada" if len(idas) == 1 else None))
    monkeypatch.setattr(S, "motivo_ritmo", lambda t: None)
    monkeypatch.setattr(S.time, "monotonic", lambda: agora[0])
    s = SimpleNamespace(con=None)
    assert [S.Supervisor._motivo_ritmo(s, "triagem") for _ in range(5)] == ["fechada"] * 5 and len(idas) == 1
    agora[0] += S.RITMO_VALE_S
    assert S.Supervisor._motivo_ritmo(s, "triagem") is None and len(idas) == 2          # vencida, pergunta de novo


@precisa_pg
def test_morte_por_memoria_da_maquina_nao_gasta_tentativa(con, esquema_tmp, monkeypatch):
    """24/12/2026: 33 leituras de arquivos comuns presas; a memória que faltou era da MÁQUINA. Seis mortes seguidas: segue na
    fila com as tentativas intactas, espera 30–60 min e, da 5ª em diante, 6 h."""
    from types import SimpleNamespace
    monkeypatch.setattr(S, "_rss_grupo_kb", lambda pid: governador.MATAR_MIN_KB)
    monkeypatch.setattr(S.Supervisor, "_matar", staticmethod(lambda f: None))
    fila.enfileirar(con, "eco", "eco:pesado")
    sup = _sup(esquema_tmp)
    esperas = []
    try:
        for _ in range(6):
            con.execute("UPDATE jobs SET disponivel_em = now()")
            job = fila.reservar(con, "teste", {"cpu_leve": 1})
            sup.filhos.append(S.Filho(job=job, fase="rodar", proc=SimpleNamespace(pid=1), pasta=Path("/nao/existe"), inicio=0.0,
                                      tempo_max=9e9, resultado=None, unidade=None))
            sup._aplicar_acao(governador.Decisao("contido", {}, "matar", ["mem_full 9"]))
            assert sup.filhos == []
            estado, tent, motivo, em_s, mortes = con.execute(
                "SELECT estado, tentativas, erro_resumo, extract(epoch FROM disponivel_em - now())::int, "
                "(payload->>'mortes_memoria')::int FROM jobs").fetchone()
            assert (estado, tent) == ("fila", 0) and "morto pelo governador" in motivo
            esperas.append((mortes, round(em_s / 60)))
    finally:
        sup.fechar()
    assert esperas == [(1, 30), (2, 60), (3, 60), (4, 60), (5, 360), (6, 360)]


def test_job_que_passa_do_proprio_teto_diz_memoria_e_nao_sinal(monkeypatch, tmp_path):
    """25/12/2026: `pessoas_tac_cruzar` morreu 11 vezes por passar de 1 GB e o motivo gravado era só «rc=-15»."""
    ditos = []
    monkeypatch.setattr(S.fila, "falhar", lambda con, ficha, erro, transitorio, tipo: ditos.append((erro, tipo)) or "fila")
    tetos = []
    monkeypatch.setattr(S.fila, "subir_teto_memoria", lambda con, ficha, teto: tetos.append(teto))
    monkeypatch.setattr(S, "matar_escopo", lambda *a, **k: True)
    for resultado in ("oom-kill\n", "success\n"):
        monkeypatch.setattr(S.subprocess, "run", lambda *a, _r=resultado, **k: S.subprocess.CompletedProcess(a, 0, _r, ""))
        sup = object.__new__(S.Supervisor)
        sup.con = None
        job = fila.Job(1, "legado:x", "legado:x", 1, {}, ["cpu_leve"], 1, 5)
        proc = type("P", (), {"poll": lambda self: -15})()
        sup.filhos = [S.Filho(job, "rodar", proc, tmp_path / "nada", time.monotonic(), 1e9, unidade="jfn-job-1-1-rodar")]
        assert sup._colher()["falhou"] == 1
    assert ditos[0][1] == "memoria" and "passou do próprio teto de 1G" in ditos[0][0]
    assert ditos[1][1] == "erro" and ditos[1][0].startswith("rc=-15")
    assert tetos == ["2048M"]                      # só a morte por memória aumenta o teto da volta


@pytest.mark.parametrize("pct,esperado", [
    ("50", {"gpu": 4, "navegador": 3, "disco": 1, "llm": 0}), ("1", {"gpu": 1, "navegador": 1, "disco": 1, "llm": 0}),
    ("", {"gpu": 8, "navegador": 6, "disco": 1, "llm": 0}), ("100", {"gpu": 8, "navegador": 6, "disco": 1, "llm": 0}),
    ("lixo", {"gpu": 8, "navegador": 6, "disco": 1, "llm": 0})])
def test_vagas_na_porcentagem_do_dono(monkeypatch, pct, esperado):
    """25/12/2026, dono usando o it-campo: «até 50% dele». Todo recurso que existe fica com ao menos 1 vaga."""
    from compliance_agent.fluxo import supervisor as S
    monkeypatch.setenv("JFN_VAGAS_PCT", pct)
    assert S.vagas_do_no({"gpu": 8, "navegador": 6, "disco": 1, "llm": 0}) == esperado
    assert S.vagas_do_no({"llm": 16})["llm"] == 16      # 26/12: 40% levou a perícia de 16 vagas a 6; quem a corta é `vagas_claude`


def test_commit_que_o_supervisor_nao_carrega_nao_para_o_no(monkeypatch):
    """26/12/2026: cada publicação esvaziava o it-campo (14 vagas, carga 0,22) por meia hora, até por mudança em `tools/`. O filho é processo
    novo e já roda a árvore nova; o yaml recarrega a quente. Só módulo carregado aqui (ou o que não se sabe) pede a recarga."""
    sup = S.Supervisor.__new__(S.Supervisor)
    monkeypatch.setattr(S.Supervisor, "_versao", staticmethod(lambda: "bbb2222"))
    for mudou, recarrega in ((["tools/arquivo_que_ninguem_importa.py", "config/fluxo.yaml", "tests/test_x.py"], False), ([], False), (None, True),
                             (["tools/arquivo_que_ninguem_importa.py", "compliance_agent/fluxo/fila.py"], True), (["config/propagacao.yaml"], True)):
        sup._recarga_ate, sup.versao, sup._ultima_versao = None, "aaa1111", 0.0
        monkeypatch.setattr(S, "_mudou_entre", lambda a, b, m=mudou: m)
        r = sup.recarregar_se_codigo_mudou()
        assert (r is not None) is recarrega and (sup._recarga_ate is not None) is recarrega
        assert sup.versao == ("aaa1111" if recarrega else "bbb2222")        # o nó se anuncia na versão da árvore


def test_mudou_entre_le_o_git_e_versao_desconhecida_e_none():
    assert S._mudou_entre("HEAD", "HEAD") == [] and S._mudou_entre("0000000", "HEAD") is None


def test_teto_de_memoria_dobra_ate_o_maximo_e_vale_na_volta():
    assert [S.teto_seguinte(m) for m in ("1G", "2048M", "4G")] == ["2048M", "4096M", "4096M"]
    assert S.limites_do_job(["cpu_leve"], {"teto_memoria": "2048M"})[0] == "2048M"
    assert S.limites_do_job(["cpu_pesado"], {"teto_memoria": "2048M"})[0] == "3G"          # nunca abaixo do recurso


@pytest.mark.parametrize("diario, esperado", [("Failed with result 'oom-kill'.", True), ("Consumed 1min CPU time.", False)])
def test_escopo_ja_recolhido_e_reconhecido_pelo_diario(diario, esperado):
    """29/12/2026: com --collect o `show` do escopo morto responde «success», e a morte por memória ia como «rc=-9»."""
    from types import SimpleNamespace

    def rodar(cmd, **_):
        return SimpleNamespace(stdout="success\n" if cmd[0] == "systemctl" else diario)
    assert S.passou_do_teto("jfn-job-1-2-rodar", rodar) is esperado


@precisa_pg
def test_subir_teto_grava_no_payload_sem_perder_o_resto(con, esquema_tmp):
    fila.enfileirar(con, "eco", "eco:teto", {"processo": "P"})
    job = fila.reservar_lote(con, "teste", {"cpu_leve": 1}, 60, maximo=1)[0]
    fila.subir_teto_memoria(con, job.ficha, "2048M")
    assert con.execute("SELECT payload FROM jobs WHERE chave = 'eco:teto'").fetchone()[0] == {"processo": "P", "teto_memoria": "2048M"}


@precisa_pg
def test_parada_devolve_tambem_os_documentos_da_corrente(con, esquema_tmp):
    """29/12/2026: cada publicação gastava uma tentativa dos documentos que as correntes tinham na mão."""
    for n in ("meu", "vizinho"):
        fila.enfileirar(con, "eco", f"eco:{n}")
    assert fila.reservar_lote(con, "teste", {"cpu_leve": 1}, 60, maximo=1) and fila.reservar_lote(con, "outro", {"cpu_leve": 1}, 60, maximo=1)
    sup = _sup(esquema_tmp)
    try:
        sup.encerrar_filhos()
    finally:
        sup.fechar()
    assert con.execute("SELECT count(*) FROM jobs WHERE estado = 'fila' AND tentativas = 0 AND erro_tipo = 'parada'").fetchone()[0] == 1
    assert con.execute("SELECT dono FROM jobs WHERE estado = 'reservado'").fetchall() == [("outro",)]


def test_corrente_nao_segura_a_troca_de_codigo_e_o_backup_segura():
    def job(tipo):
        return fila.Job(1, tipo, tipo, 1, {"estagio": "E17", "timeout_s": 2460}, ["cpu_leve"], 1, 5)
    assert S.recomeca_sem_perda(job("legado:ocr_corrente_itcampo"))
    assert not S.recomeca_sem_perda(job("legado:backup_db"))


def test_corrente_de_varios_bracos_declara_a_propria_memoria():
    """31/12/2026, it-campo: 4 a 8 braços no teto de UM documento (1 GB): 5,7 mil páginas por segundo de troca, 53% do tempo em
    espera de disco e a placa a 27%. Com a folga: 494, 10% e 52%. VM-3 inclusa: todo `--paralelo` maior que 2 declara o seu."""
    g = grafo_mod.carregar()
    vistas = 0
    for rid, r in g.rotinas.items():
        c = r.comando or []
        if "compliance_agent.fluxo.corrente" not in c or not r.ativa:
            continue
        vistas += 1
        if int(c[c.index("--paralelo") + 1]) > 2:
            assert r.teto_memoria, rid
            mem = S.limites_do_job(g.contrato_da_rotina(rid)["recursos"], g.payload(rid))[0]
            assert S._bytes(mem) >= 2 << 30, (rid, mem)
    assert vistas >= 5
