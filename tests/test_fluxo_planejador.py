# -*- coding: utf-8 -*-
"""Planejador do motor de fluxo (O1.8): cron mínimo (puro), agenda → jobs, eventos → dependentes, liderança única
por advisory lock e saúde honesta — os de banco em ESQUEMA TEMPORÁRIO (tests/fluxo_pg.py)."""
from datetime import datetime

import time
import pytest

from compliance_agent.fluxo import fila, planejador as P
from compliance_agent.fluxo.fila import Resultado
from tests.fluxo_pg import DSN, chave_lock, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures

BR = P.FUSO


def _br(*a):
    return datetime(*a, tzinfo=BR)


# ── cron (puro) ──
@pytest.mark.parametrize("expr,depois,esperado", [
    ("*/15 * * * *", _br(2026, 11, 24, 13, 7), _br(2026, 11, 24, 13, 15)),
    ("0 3 * * *", _br(2026, 11, 24, 3, 0), _br(2026, 11, 25, 3, 0)),            # estritamente depois
    ("30 2 1 * *", _br(2026, 11, 24, 0, 0), _br(2026, 12, 1, 2, 30)),
    ("0 19 * * 6", _br(2026, 11, 24, 12, 0), _br(2026, 11, 28, 19, 0)),         # sábado (dia da virada)
    ("0 19 * * 7", _br(2026, 11, 24, 12, 0), _br(2026, 11, 29, 19, 0)),         # 7 = domingo
    ("0 8 1-5 * 1-5/2", _br(2026, 11, 24, 12, 0), _br(2026, 11, 25, 8, 0)),     # dia OU semana (Vixie): qua
    ("5,35 9-10 * * *", _br(2026, 11, 24, 9, 35), _br(2026, 11, 24, 10, 5)),
    ("0 0 29 2 *", _br(2026, 3, 1, 0, 0), _br(2028, 2, 29, 0, 0)),              # bissexto
])
def test_cron_proximo(expr, depois, esperado):
    assert P.Cron(expr).proximo(depois) == esperado


def test_cron_converte_utc_para_brasilia():
    from datetime import timezone
    utc = datetime(2026, 11, 24, 5, 0, tzinfo=timezone.utc)                    # 05:00 UTC = 02:00 em Brasília
    assert P.Cron("0 3 * * *").proximo(utc) == _br(2026, 11, 24, 3, 0)


@pytest.mark.parametrize("expr", ["* * * *", "60 * * * *", "* 24 * * *", "*/0 * * * *", "5-1 * * * *", "x * * * *"])
def test_cron_invalido_recusa(expr):
    with pytest.raises(ValueError):
        P.Cron(expr)


# ── banco ──
@precisa_pg
def test_agenda_nova_so_calcula_e_vencida_vira_um_job(con):
    con.execute("INSERT INTO agenda(id, cron_expr, tipo_job, payload) VALUES ('eco5', '*/5 * * * *', 'eco', "
                "'{\"a\": 1}')")
    assert P.materializar_agenda(con) == 0                               # recém-criada: não dispara
    proximo = con.execute("SELECT proximo FROM agenda").fetchone()[0]
    assert proximo is not None and con.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
    con.execute("UPDATE agenda SET proximo = now() - interval '2 hours'")    # 24 horários atrasados
    assert P.materializar_agenda(con, {"eco": {"recursos": ["llm"], "prioridade": 7}}) == 1   # UMA execução
    tipo, chave, payload, rec, pri = con.execute("SELECT tipo, chave, payload, recursos, prioridade FROM jobs"
                                                 ).fetchone()
    assert tipo == "eco" and chave.startswith("eco:agenda:eco5:") and payload == {"a": 1}
    assert rec == ["llm"] and pri == 7
    assert con.execute("SELECT proximo > now() FROM agenda").fetchone()[0]
    assert P.materializar_agenda(con) == 0                               # nada vencido de novo


@precisa_pg
def test_agenda_inativa_nao_dispara(con):
    con.execute("INSERT INTO agenda(id, cron_expr, tipo_job, proximo, ativo) VALUES ('x', '* * * * *', 'eco', "
                "now() - interval '1 hour', false)")
    assert P.materializar_agenda(con) == 0


@precisa_pg
def test_lider_mudo_e_deposto_e_outro_assume(esquema_tmp):
    """13/12/2026: o WSL do it-campo travou com o kernel vivo — a sessão do líder respondia ao keepalive, o lock 42
    ficou preso 8 h e 120 horários da agenda venceram. Sessão parada além do limite é derrubada por quem espera."""
    chave = chave_lock()
    a, b = fila.conectar(DSN, esquema_tmp), fila.conectar(DSN, esquema_tmp)
    try:
        assert P.tentar_lideranca(a, chave) is True
        assert P.depor_lider_mudo(b, chave, mudo_s=600) is None            # líder com atividade recente: fica
        assert P.tentar_lideranca(b, chave) is False
        pid = a.execute("SELECT pg_backend_pid()").fetchone()[0]
        assert P.depor_lider_mudo(a, chave, mudo_s=0) is None              # ninguém se depõe
        assert P.depor_lider_mudo(b, chave, mudo_s=0) == pid
        for _ in range(50):
            if P.tentar_lideranca(b, chave):
                break
            time.sleep(0.1)
        assert P.tentar_lideranca(b, chave) is True
    finally:
        for c in (a, b):
            if not c.closed:
                c.close()


@precisa_pg
def test_lideranca_unica_e_passa_adiante_quando_o_lider_cai(esquema_tmp):
    chave = chave_lock()
    a, b = fila.conectar(DSN, esquema_tmp), fila.conectar(DSN, esquema_tmp)
    try:
        assert P.tentar_lideranca(a, chave) is True
        assert P.tentar_lideranca(b, chave) is False
        assert P.tentar_lideranca(a, chave) is True                       # reentrante para o próprio líder
        a.close()                                                         # o líder morreu: o lock de sessão cai
        # 15/12/2026: o servidor solta o lock quando o processo da sessão termina, um instante DEPOIS do close do
        # cliente — perguntar na hora falhava 1 em 4. Espera curta (até 5 s) pela queda, como o supervisor faz no ciclo.
        fim = time.monotonic() + 5
        while not P.tentar_lideranca(b, chave) and time.monotonic() < fim:
            time.sleep(0.05)
        assert P.tentar_lideranca(b, chave) is True
    finally:
        for c in (a, b):
            if not c.closed:
                c.close()


@precisa_pg
def test_evento_vira_job_do_dependente_e_reabre_depois_do_feito(con):
    grafo = {"teste:origem": [{"tipo": "eco", "debounce_s": 0}]}
    fila.emitir(con, "teste:origem", "mudou", "proc:1")
    fila.emitir(con, "teste:origem", "mudou", "proc:1")                   # dois eventos, mesma chave ⇒ 1 job
    assert P.propagar_eventos(con, grafo) == 2
    assert con.execute("SELECT count(*), max(chave) FROM jobs").fetchone() == (1, "eco:proc:1")
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    fila.emitir(con, "teste:origem", "mudou", "proc:1")                   # chega DURANTE a execução
    assert P.propagar_eventos(con, grafo) == 0                            # fica pendente, não se perde
    fila.concluir(con, j.ficha, Resultado(efeito_conferido=True))
    assert P.propagar_eventos(con, grafo) == 1                            # agora reabre o job
    assert fila.estado_de(con, "eco:proc:1") == "fila"
    assert con.execute("SELECT count(*) FROM eventos WHERE processado_em IS NULL").fetchone()[0] == 0


@precisa_pg
def test_agrupado_em_quarentena_reabre_so_se_a_rotina_ja_voltou_a_funcionar(con):
    """14/12/2026: legado:deploy_vm2 agrupado em quarentena desde 9/12 descartava todo codigo_commit."""
    grafo = {"codigo_commit": [{"tipo": "dep", "debounce_s": 0, "agrupar": True}]}
    con.execute("INSERT INTO jobs(tipo, chave, estado, concluido_em) VALUES ('dep', 'dep', 'quarentena', "
                "now() - interval '1 day')")
    fila.emitir(con, "codigo_commit", "mudou", None)
    assert P.propagar_eventos(con, grafo) == 1
    assert fila.estado_de(con, "dep") == "quarentena"                    # sem prova de cura: segue com gente
    con.execute("INSERT INTO jobs(tipo, chave, estado, concluido_em) VALUES ('dep', 'dep:agenda:x', 'feito', now())")
    fila.emitir(con, "codigo_commit", "mudou", None)
    assert P.propagar_eventos(con, grafo) == 1
    assert fila.estado_de(con, "dep") == "fila"
    assert con.execute("SELECT tentativas, erro_resumo FROM jobs WHERE chave = 'dep'").fetchone() == (0, None)


@precisa_pg
def test_evento_sem_dependente_fica_pendente_e_a_saude_diz_bloqueado(con):
    """1.1 (revisão 25/11): evento que ninguém consome NÃO é marcado processado — some calado era o defeito."""
    _no(con, "vm2", None)
    fila.emitir(con, "ninguem:depende", "x")
    assert P.propagar_eventos(con, P.GRAFO_EXEMPLO) == 0
    assert con.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM eventos WHERE processado_em IS NULL").fetchone()[0] == 1
    s = P.saude(con, grafo=P.GRAFO_EXEMPLO)
    assert s["estado"] == "BLOQUEADO" and any("evento sem consumidor: ninguem:depende/x" in m for m in s["motivos"])
    assert P.propagar_eventos(con, P.GRAFO_EXEMPLO, terminais={"ninguem:depende/x": "fim"}) == 1   # terminal: marca
    assert P.saude(con, grafo=P.GRAFO_EXEMPLO)["estado"] == "SAUDAVEL"


def _no(con, no, slots, idade_s=0):
    con.execute("INSERT INTO nos(no, slots, heartbeat_em) VALUES (%s, %s, now() - make_interval(secs => %s))",
                (no, '{"cpu_leve": 2}' if slots is None else slots, idade_s))


@precisa_pg
def test_saude_indisponivel_sem_no_vivo(con):
    _no(con, "vm2", None, idade_s=900)
    assert P.saude(con)["estado"] == "INDISPONIVEL"


@precisa_pg
def test_saude_saudavel_degradado_atrasado_bloqueado(con):
    _no(con, "vm2", None)
    assert P.saude(con)["estado"] == "SAUDAVEL"
    assert P.saude(con, ("vm2", "itcampo"))["estado"] == "DEGRADADO"      # nó esperado fora
    fila.enfileirar(con, "eco", "eco:q")
    fila.falhar(con, fila.reservar(con, "vm2", ["cpu_leve"]).ficha, "x", transitorio=False)
    s = P.saude(con)
    assert s["estado"] == "DEGRADADO" and any("quarentena" in m for m in s["motivos"])
    con.execute("UPDATE jobs SET criado_em = now() - interval '3 days', concluido_em = now() - interval '3 days'")
    assert P.saude(con)["estado"] == "DEGRADADO"                          # 1.3: toda quarentena aberta, sem janela
    fila.enfileirar(con, "eco", "eco:velho")
    con.execute("UPDATE jobs SET disponivel_em = now() - interval '1 hour' WHERE chave = 'eco:velho'")
    s = P.saude(con)
    assert s["estado"] == "ATRASADO" and any("a mais antiga há 60 min: «eco»" in m for m in s["motivos"])
    fila.enfileirar(con, "eco", "eco:feito")                             # alguém do tipo anda: é estoque, não fila parada
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() WHERE chave = 'eco:feito'")
    assert P.saude(con)["estado"] == "DEGRADADO"
    con.execute("DELETE FROM jobs WHERE chave = 'eco:feito'")
    fila.enfileirar(con, "ocr", "ocr:1", recursos=["gpu"])               # só o it-campo tem GPU, e está fora
    s = P.saude(con)
    assert s["estado"] == "BLOQUEADO" and any("gpu" in m for m in s["motivos"])


@precisa_pg
def test_ciclo_recupera_lease_vencido(con):
    fila.enfileirar(con, "eco", "eco:l")
    fila.reservar(con, "vm1", ["cpu_leve"])
    con.execute("UPDATE jobs SET prazo = now() - interval '1 second'")
    r = P.ciclo(con, grafo={})
    assert r["recuperados"] == 1 and fila.estado_de(con, "eco:l") == "fila"


@precisa_pg
def test_linha_nova_de_estagio_ja_liberado_entra_ativa(con):
    """26/11/2026: linha nova da agenda entrava SEMPRE desativada (a liberação é quem ativa) — rotina criada depois da
    religação, num estágio já liberado, ficava parada para sempre. Estágio liberado ⇒ a linha nova já entra ativa."""
    con.execute("INSERT INTO liberacao(estagio, por) VALUES ('E18', 't')")
    linhas = [{"id": "nova_e18", "cron_expr": "*/15 * * * *", "tipo_job": "legado:x", "payload": {"estagio": "E18"}},
              {"id": "nova_e10", "cron_expr": "*/15 * * * *", "tipo_job": "legado:y", "payload": {"estagio": "E10"}}]
    P.sincronizar_agenda(con, linhas)
    at = dict(con.execute("SELECT id, ativo FROM agenda WHERE id IN ('nova_e18', 'nova_e10')").fetchall())
    assert at == {"nova_e18": True, "nova_e10": False}


@precisa_pg
def test_contrato_novo_vale_para_quem_ainda_espera_na_fila(con):
    """26/11/2026: recurso, prioridade e nós do E6 mudaram no yaml 4 vezes no dia, e os jobs JÁ na fila seguiam com o
    contrato da criação (payload.nos=['vm2'] congelado — o it-campo nunca pegava o E6); corrigi à mão com UPDATE 4×.
    Regra: na recarga do yaml o líder reaplica o contrato atual a quem está em 'fila' (reservado/feito não mudam)."""
    from compliance_agent.fluxo import grafo as G
    g = G.carregar()
    ek = next(k for k, e in g.estagios.items() if e.tipo == "confirmar_ocr")
    velho = {**g.payload_do_estagio(ek), "nos": ["vm2"], "x": 1}
    fila.enfileirar(con, "confirmar_ocr", "confirmar_ocr:a", velho, prioridade=99, recursos=["cpu_leve"])
    fila.enfileirar(con, "confirmar_ocr", "confirmar_ocr:b", velho, prioridade=99, recursos=["cpu_leve"])
    con.execute("UPDATE jobs SET estado = 'reservado' WHERE chave = 'confirmar_ocr:b'")
    fila.enfileirar(con, "confirmar_ocr", "confirmar_ocr:urgente", dict(g.payload_do_estagio(ek)), prioridade=28,
                    recursos=["cpu_leve"])                    # 23/12/2026: adiantado de propósito, a publicação não desfaz
    n = P.reaplicar_contrato(con, g)
    assert n.get("confirmar_ocr") == 2
    assert con.execute("SELECT prioridade FROM jobs WHERE chave = 'confirmar_ocr:urgente'").fetchone()[0] == 28
    c = g.contrato_do_estagio(ek)
    pr, rec, pay = con.execute("SELECT prioridade, recursos, payload FROM jobs WHERE chave = 'confirmar_ocr:a'").fetchone()
    assert pr == c["prioridade"] and rec == c["recursos"] and pay["nos"] == c["nos"] and pay["x"] == 1
    assert con.execute("SELECT prioridade FROM jobs WHERE chave = 'confirmar_ocr:b'").fetchone()[0] == 99
    assert P.reaplicar_contrato(con, g) == {}                        # idempotente: nada mais a mudar


def test_documento_leva_rel_e_arquivo_do_evento_ao_job():
    """3/12/2026: o `numero_ia` do OCR legado trazia o `rel` no detalhe, mas o job do E6 nascia só com
    processo/doc_id/sha256 — 3.179 confirmar_ocr à quarentena («sem aquisição no PG»). Sem `rel`, nada muda."""
    from compliance_agent.fluxo import planejador as P
    sha = "a" * 64
    dep = {"tipo": "confirmar_ocr", "forma": "documento"}
    [(t, ch, pl)] = P.jobs_nativos(dep, "330001/000497/2024|sei:1", {"sha256": sha, "rel": "integra_x/210.pdf",
                                                                    "texto_sha": "b" * 64})
    assert pl == {"processo": "330001/000497/2024", "doc_id": "sei:1", "sha256": sha, "rel": "integra_x/210.pdf"}
    [(_, _, pl2)] = P.jobs_nativos(dep, "330001/000497/2024|sei:1", {"sha256": sha})
    assert pl2 == {"processo": "330001/000497/2024", "doc_id": "sei:1", "sha256": sha}


@precisa_pg
def test_saude_fora_de_alcance_e_lista_do_dono_nao_degrada(con):
    """5/12/2026: SEI RESTRITO sem rota pública vai à quarentena marcado `[fora_de_alcance]` — não é falha."""
    _no(con, "vm2", None)
    fila.enfileirar(con, "eco", "eco:restrito")
    fila.falhar(con, fila.reservar(con, "vm2", ["cpu_leve"]).ficha, "[fora_de_alcance] SEI respondeu RESTRITO",
                transitorio=False)
    s = P.saude(con)
    assert s["estado"] == "SAUDAVEL" and s["fora_de_alcance"] == 1
    fila.enfileirar(con, "eco", "eco:falha")
    fila.falhar(con, fila.reservar(con, "vm2", ["cpu_leve"]).ficha, "x", transitorio=False)
    s = P.saude(con)
    assert s["estado"] == "DEGRADADO" and any("1 tarefa(s) em quarentena" in m for m in s["motivos"])


@precisa_pg
def test_rotina_faminta_sobe_a_frente_da_fila_de_massa_e_roda_uma_vez(con):
    """16/12/2026 (medido): o texto (58, sem nó fixo, 124 mil na fila) ocupava toda vaga de cpu_leve dos 4 nós; rotina
    com prioridade maior nunca reservava (sei_cpf parado desde 10/12). Rotina elegível há mais de FOME_S sobe para
    PRIORIDADE_FOME; a recente, a do governador (`ritmo`) e o job de estágio (fila de massa) ficam onde estão."""
    for tipo, chave, pri, payload in (("legado:sei_cpf", "a", 70, {}), ("legado:nova", "b", 70, {}),
                                      ("legado:pericia", "c", 90, {"ritmo": "pericia_integral"}),
                                      ("texto", "d", 58, {}), ("legado:urgente", "e", 15, {})):
        fila.enfileirar(con, tipo, chave, payload, prioridade=pri, recursos=["cpu_leve"])
    con.execute("UPDATE jobs SET disponivel_em = now() - make_interval(secs => %s) WHERE chave <> 'b'",
                (P.FOME_S + 60,))
    assert P.socorrer_famintos(con, forcar=True) == 1
    pri = dict(con.execute("SELECT chave, prioridade FROM jobs").fetchall())
    assert pri == {"a": P.PRIORIDADE_FOME, "b": 70, "c": 90, "d": 58, "e": 15}
    assert P.PRIORIDADE_FOME < 58
    job = fila.reservar(con, "vm1", {"cpu_leve": 1})
    assert job.chave == "e"                          # quem já estava à frente continua à frente
    assert fila.reservar(con, "vm1", {"cpu_leve": 1}).chave == "a"      # e a faminta passa à frente do texto
    assert P.socorrer_famintos(con, forcar=True) == 0                   # idempotente
    assert P.socorrer_famintos(con) == 0                                # e espaçado: a 2ª chamada logo depois não varre


@precisa_pg
def test_rotina_que_espera_horas_passa_a_frente_do_texto_pedido_com_urgencia(con):
    """25/12/2026 (medido na VM-1): em 42 a faminta seguia atrás dos textos urgentes (20 a 34) e das rotinas curtas (<= 30), que
    não acabam: sei_cpf esperava havia 20 h, conformidade 4 h. Passadas FOME_LONGA_S ela entra na regra da fila para quem
    esperou demais. A que espera há pouco mais de 1 h continua no primeiro degrau."""
    for tipo, chave, pri, horas in (("legado:sei_cpf", "longa", 70, 4), ("legado:certeza", "ja_em_42", 42, 4),
                                    ("legado:padroes", "curta", 70, 1.5), ("texto", "urgente", 20, 4)):
        fila.enfileirar(con, tipo, chave, {}, prioridade=pri, recursos=["cpu_leve"])
        con.execute("UPDATE jobs SET disponivel_em = now() - make_interval(secs => %s) WHERE chave = %s", (horas * 3600, chave))
    assert P.socorrer_famintos(con, forcar=True) == 3
    pri = dict(con.execute("SELECT chave, prioridade FROM jobs").fetchall())
    assert pri == {"longa": P.PRIORIDADE_FOME_LONGA, "ja_em_42": P.PRIORIDADE_FOME_LONGA, "curta": P.PRIORIDADE_FOME, "urgente": 20}
    assert [fila.reservar(con, "vm1", {"cpu_leve": 1}).chave for _ in range(4)][2:] == ["urgente", "curta"]


@precisa_pg
def test_reaplicar_contrato_nao_apaga_a_restricao_do_proprio_trabalho(con):  # noqa: F811
    """29/12/2026: o Word que só a VM-1 lê voltava ao it-campo porque a publicação repunha os nós do contrato."""
    from compliance_agent.fluxo import grafo as G
    g = G.carregar()
    ek = next(k for k, e in g.estagios.items() if e.tipo == "texto")
    base = g.payload_do_estagio(ek)
    fila.enfileirar(con, "texto", "texto:so", {**base, "nos": ["vm1"], "so_nos": ["vm1"]})
    fila.enfileirar(con, "texto", "texto:livre", {**base, "nos": ["vm2"]})
    P.reaplicar_contrato(con, g)
    nos = dict(con.execute("SELECT chave, payload->'nos' FROM jobs").fetchall())
    assert nos == {"texto:so": ["vm1"], "texto:livre": g.contrato_do_estagio(ek)["nos"]}
    assert P.reaplicar_contrato(con, g) == {}
