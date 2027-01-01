# -*- coding: utf-8 -*-
"""Fila do motor de fluxo no PostgreSQL (O1.7/O1.8) — em ESQUEMA TEMPORÁRIO (tests/fluxo_pg.py).

Critério de pronto da O1.7: 3 workers × 1.000 jobs ⇒ 0 duplicado e 0 perdido; lease vencido recuperado; ficha
velha não conclui; idempotência por chave; backoff e quarentena; 'feito' só com efeito conferido."""
import threading

import pytest

from compliance_agent.fluxo import fila
from compliance_agent.fluxo.fila import Resultado
from compliance_agent.fluxo.grafo import NOS
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures

pytestmark = precisa_pg
OK = Resultado(efeito={"x": 1}, efeito_conferido=True)


def _estado(con, chave):
    return con.execute("SELECT estado, tentativas, erro_tipo FROM jobs WHERE chave = %s", (chave,)).fetchone()


def _vencer_lease(con, chave):
    con.execute("UPDATE jobs SET prazo = now() - interval '1 second' WHERE chave = %s", (chave,))


def test_schema_aplicado_e_verificado(con, esquema_tmp):
    from compliance_agent.fluxo import schema
    v = schema.verificar(con, esquema_tmp)
    assert v["ok"], v["faltando"]
    assert schema.aplicar(con, esquema_tmp) == []                     # idempotente: nada novo na 2ª vez


def test_aplicar_nao_reexecuta_migracao_registrada(con, esquema_tmp, monkeypatch):
    """15/12/2026: reaplicar tudo no PG vivo deadlockou; a registrada não roda de novo."""
    from compliance_agent.fluxo import schema
    rodou = []
    monkeypatch.setattr(schema, "renderizar", lambda sql, esq: rodou.append(sql) or "SELECT 1")
    assert schema.aplicar(con, esquema_tmp) == [] and rodou == []


def test_idempotencia_por_chave(con):
    a = fila.enfileirar(con, "eco", "eco:1", {"v": 1})
    assert a is not None
    assert fila.enfileirar(con, "eco", "eco:1", {"v": 2}) is None
    assert con.execute("SELECT count(*), max(payload->>'v') FROM jobs").fetchone() == (1, "1")


def test_pedido_a_frente_vale_para_quem_ja_esperava_e_para_o_reaberto(con):
    """27/12/2026: 21 capturas pedidas com prioridade 1 ficaram em 44–50, sem aviso, porque já estavam na fila."""
    def pr(chave):
        return con.execute("SELECT prioridade FROM jobs WHERE chave = %s", (chave,)).fetchone()[0]
    fila.enfileirar(con, "eco", "eco:f", prioridade=50)
    assert fila.enfileirar(con, "eco", "eco:f", prioridade=1, reabrir=True) is None and pr("eco:f") == 1
    fila.enfileirar(con, "eco", "eco:f", prioridade=50, reabrir=True)
    assert pr("eco:f") == 1                                           # o pedido automático não rebaixa
    fila.enfileirar(con, "eco", "eco:g", prioridade=50)
    fila.enfileirar(con, "eco", "eco:g", prioridade=46)
    assert pr("eco:g") == 50                                          # só o passado à frente (≤ 30) mexe em quem espera
    j = fila.reservar(con, "vm1", {"cpu_leve": 1})
    assert j.chave == "eco:f" and fila.enfileirar(con, "eco", "eco:f", prioridade=0) is None and pr("eco:f") == 1
    assert fila.concluir(con, j.ficha, OK) == "feito"
    con.execute("UPDATE jobs SET prioridade = 50 WHERE chave = 'eco:f'")
    assert fila.enfileirar(con, "eco", "eco:f", prioridade=1, reabrir=True) == j.id and pr("eco:f") == 1


def test_tres_workers_mil_jobs_zero_duplicado_zero_perdido(con, esquema_tmp):
    with con.cursor() as cur:
        cur.executemany("INSERT INTO jobs(tipo, chave) VALUES ('x', %s)", [(f"x:{i}",) for i in range(1000)])
    vistos: list[str] = []
    trava = threading.Lock()
    erros: list[BaseException] = []

    def worker(no: str) -> None:
        c = fila.conectar(DSN, esquema_tmp)                           # conexão própria por worker
        try:
            while True:
                j = fila.reservar(c, no, {"cpu_leve": 1}, prazo_s=300)
                if j is None:
                    # SKIP LOCKED pode devolver vazio enquanto outro segura a linha: só sai com a fila vazia
                    if c.execute("SELECT count(*) FROM jobs WHERE estado = 'fila'").fetchone()[0] == 0:
                        return
                    continue
                with trava:
                    vistos.append(j.chave)
                assert fila.concluir(c, j.ficha, OK) == "feito"
        except BaseException as exc:                                  # noqa: BLE001 — repassa ao teste
            erros.append(exc)
        finally:
            c.close()

    ts = [threading.Thread(target=worker, args=(n,)) for n in ("vm1", "vm2", "itcampo")]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=600)
    assert not erros, erros
    assert len(vistos) == len(set(vistos)) == 1000                    # 0 duplicado
    assert con.execute("SELECT count(*) FROM jobs WHERE estado = 'feito' AND tentativas = 1").fetchone()[0] == 1000
    assert con.execute("SELECT count(DISTINCT ficha) FROM jobs").fetchone()[0] == 1000   # ficha única por reserva
    assert con.execute("SELECT count(DISTINCT dono) FROM jobs").fetchone()[0] >= 2       # concorrência real


def test_lease_vencido_e_recuperado_e_a_ficha_velha_nao_conclui(con):
    fila.enfileirar(con, "eco", "eco:m")
    morto = fila.reservar(con, "itcampo", ["cpu_leve"])
    assert fila.reservar(con, "vm2", ["cpu_leve"]) is None            # ainda reservado
    _vencer_lease(con, "eco:m")
    assert fila.heartbeat(con, morto.ficha) is False                  # lease vencido não se renova
    assert fila.concluir(con, morto.ficha, OK) is None                # nem conclui (fencing pelo prazo)
    assert fila.recuperar_vencidos(con) == 1
    assert _estado(con, "eco:m") == ("fila", 1, "lease_vencido")
    con.execute("UPDATE jobs SET disponivel_em = now() WHERE chave = 'eco:m'")   # pula o backoff
    vivo = fila.reservar(con, "vm2", ["cpu_leve"])
    assert vivo.id == morto.id and vivo.ficha > morto.ficha
    assert fila.concluir(con, morto.ficha, OK) is None                # ficha velha recusada
    assert fila.falhar(con, morto.ficha, "tarde") is None
    assert fila.concluir(con, vivo.ficha, OK) == "feito"


def test_heartbeat_estende_o_lease(con):
    fila.enfileirar(con, "eco", "eco:h")
    j = fila.reservar(con, "vm1", ["cpu_leve"], prazo_s=5)
    p1 = con.execute("SELECT prazo FROM jobs WHERE id = %s", (j.id,)).fetchone()[0]
    assert fila.heartbeat(con, j.ficha, prazo_s=600) is True
    p2 = con.execute("SELECT prazo FROM jobs WHERE id = %s", (j.id,)).fetchone()[0]
    assert (p2 - p1).total_seconds() > 500


def test_backoff_exponencial_e_quarentena_apos_max_tentativas(con):
    fila.enfileirar(con, "eco", "eco:b", max_tentativas=3)
    esperas = []
    for n in range(1, 4):
        j = fila.reservar(con, "vm2", ["cpu_leve"])
        assert j is not None and j.tentativas == n
        estado = fila.falhar(con, j.ficha, "rede caiu", transitorio=True)
        espera = con.execute("SELECT extract(epoch FROM disponivel_em - now()) FROM jobs WHERE id = %s",
                             (j.id,)).fetchone()[0]
        esperas.append(float(espera))
        if n < 3:
            assert estado == "fila"
            assert fila.reservar(con, "vm2", ["cpu_leve"]) is None    # ainda no backoff
            con.execute("UPDATE jobs SET disponivel_em = now() WHERE id = %s", (j.id,))
        else:
            assert estado == "quarentena"
    assert 25 < esperas[0] <= 30 and 55 < esperas[1] <= 60           # 30 s, 60 s
    assert fila.backoff_s(1) == 30 and fila.backoff_s(2) == 60 and fila.backoff_s(30) == fila.BACKOFF_TETO_S
    assert fila.reservar(con, "vm2", ["cpu_leve"]) is None            # quarentena não volta sozinha


def test_erro_permanente_vai_direto_a_quarentena(con):
    fila.enfileirar(con, "eco", "eco:p")
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    assert fila.falhar(con, j.ficha, "documento não existe", transitorio=False, erro_tipo="permanente") == "quarentena"
    assert _estado(con, "eco:p") == ("quarentena", 1, "permanente")


def test_sem_efeito_conferido_volta_com_backoff_e_esgotado_e_falhou_efeito(con):
    """1.2 (revisão 25/11): sem conferência o job VOLTA (o E3 com omitido e o E5 com página pendente contam com
    isso) gastando tentativa, com o motivo no erro_resumo; esgotadas, `falhou_efeito` com concluido_em. Sem evento."""
    fila.enfileirar(con, "eco", "eco:e", max_tentativas=2)
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    r = Resultado(efeito={"metrica_id": 7}, efeito_conferido=False, eventos=[{"fonte": "eco", "tipo": "concluido"}])
    assert fila.concluir(con, j.ficha, r, "omitidos: 3") == "fila"
    assert _estado(con, "eco:e") == ("fila", 1, "efeito")
    espera, resumo, fim = con.execute("SELECT extract(epoch FROM disponivel_em - now()), erro_resumo, concluido_em "
                                      "FROM jobs WHERE chave = 'eco:e'").fetchone()
    assert 25 <= espera <= 31 and resumo == "omitidos: 3" and fim is None        # backoff de 30 s
    con.execute("UPDATE jobs SET disponivel_em = now()")
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    assert fila.concluir(con, j.ficha, r) == "falhou_efeito"
    assert _estado(con, "eco:e") == ("falhou_efeito", 2, "efeito")
    assert con.execute("SELECT concluido_em IS NOT NULL FROM jobs WHERE chave = 'eco:e'").fetchone()[0]
    assert con.execute("SELECT count(*) FROM eventos").fetchone()[0] == 0


def test_rotina_sem_o_resultado_repete_uma_vez_e_estagio_segue_com_o_limite_dele(con):
    """29/12/2026: reprovar o efeito refazia a rotina inteira 5 vezes (fonte, sessão, envio)."""
    r = Resultado(efeito={}, efeito_conferido=False, eventos=[])
    for tipo, esperado in (("legado:coleta", ["fila", "falhou_efeito"]), ("eco", ["fila"] * 4 + ["falhou_efeito"])):
        fila.enfileirar(con, tipo, f"{tipo}:r", max_tentativas=5)
        saiu = []
        while not saiu or saiu[-1] == "fila":
            con.execute("UPDATE jobs SET disponivel_em = now()")
            saiu.append(fila.concluir(con, fila.reservar(con, "vm2", ["cpu_leve"]).ficha, r))
        assert saiu == esperado, tipo


def test_quarentena_grava_concluido_em(con):
    """1.3: a quarentena tem concluido_em (a saúde conta toda quarentena aberta)."""
    fila.enfileirar(con, "eco", "eco:q1")
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    fila.falhar(con, j.ficha, "x", transitorio=False)
    fila.enfileirar(con, "eco", "eco:q2", max_tentativas=1)
    fila.reservar(con, "vm2", ["cpu_leve"])
    _vencer_lease(con, "eco:q2")
    assert fila.recuperar_vencidos(con) == 1
    assert con.execute("SELECT count(*) FROM jobs WHERE estado = 'quarentena' AND concluido_em IS NOT NULL"
                       ).fetchone()[0] == 2


def test_adiado_volta_na_reabertura_sem_gastar_tentativa(con):
    """1.12: espera conhecida (ritmo da assinatura) não leva à quarentena: devolve a tentativa e reabre na hora."""
    from datetime import datetime, timedelta, timezone
    fila.enfileirar(con, "eco", "eco:ad", max_tentativas=1)
    reabre = datetime.now(timezone.utc) + timedelta(hours=2)
    for _ in range(3):                                   # 3 adiamentos com max_tentativas=1: nunca quarentena
        con.execute("UPDATE jobs SET disponivel_em = now()")
        j = fila.reservar(con, "vm2", ["cpu_leve"])
        assert fila.adiar(con, j.ficha, "SemCota: ritmo contido", reabre) == "fila"
    assert _estado(con, "eco:ad") == ("fila", 0, "adiado")
    espera = con.execute("SELECT extract(epoch FROM disponivel_em - now()) FROM jobs").fetchone()[0]
    assert 7100 <= espera <= 7201
    con.execute("UPDATE jobs SET disponivel_em = now()")
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    assert fila.adiar(con, j.ficha, "sem reabertura informada") == "fila"
    espera = con.execute("SELECT extract(epoch FROM disponivel_em - now()) FROM jobs").fetchone()[0]
    assert 880 <= espera <= 901                          # padrão 15 min


def test_parada_do_supervisor_nao_gasta_tentativa(con):
    """26/11/2026: 2 jobs do E6 foram à quarentena com «supervisor parado (SIGTERM)» depois de 5 reinícios de deploy —
    cada reserva gastava uma tentativa e a parada não a devolvia. Interrupção da infraestrutura não é falha do job."""
    fila.enfileirar(con, "eco", "eco:pa", max_tentativas=1)
    for _ in range(5):
        j = fila.reservar(con, "vm2", ["cpu_leve"])
        assert fila.devolver_parada(con, j.ficha, "supervisor parado (SIGTERM)") == "fila"
    assert _estado(con, "eco:pa") == ("fila", 0, "parada")
    assert con.execute("SELECT disponivel_em <= now() FROM jobs").fetchone()[0]     # volta já, sem backoff


def test_feito_grava_os_eventos_na_mesma_transacao(con):
    fila.enfileirar(con, "eco", "eco:ev", correlation_id="cid-1")
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    r = Resultado(efeito={"ok": 1}, efeito_conferido=True, eventos=[{"fonte": "eco", "tipo": "concluido"}])
    assert fila.concluir(con, j.ficha, r) == "feito"
    assert con.execute("SELECT fonte, chave, tipo, detalhe->>'correlation_id' FROM eventos").fetchone() == (
        "eco", "eco:ev", "concluido", "cid-1")


def test_reserva_respeita_recursos_e_prioridade(con):
    fila.enfileirar(con, "ocr", "ocr:gpu", recursos=["gpu"], prioridade=1)
    fila.enfileirar(con, "eco", "eco:baixa", prioridade=200)
    fila.enfileirar(con, "eco", "eco:alta", prioridade=10)
    assert fila.reservar(con, "vm2", {"cpu_leve": 1, "gpu": 0}).chave == "eco:alta"   # gpu sem slot: pula
    assert fila.reservar(con, "itcampo", {"gpu": 1, "cpu_leve": 1}).chave == "ocr:gpu"
    assert fila.reservar(con, "vm2", {"cpu_leve": 0}) is None                          # nenhum slot livre


def test_no_preferido_desempata(con):
    fila.enfileirar(con, "eco", "eco:qualquer")
    fila.enfileirar(con, "eco", "eco:do-itcampo", no_preferido="itcampo")
    assert fila.reservar(con, "itcampo", ["cpu_leve"]).chave == "eco:do-itcampo"


def test_notify_jfn_jobs_no_insert(con, esquema_tmp):
    import psycopg
    escuta = psycopg.connect(DSN, autocommit=True)
    try:
        escuta.execute("LISTEN jfn_jobs")
        fila.enfileirar(con, "eco", "eco:notify")
        recebidos = [n.payload for n in escuta.notifies(timeout=5, stop_after=1)]
    finally:
        escuta.close()
    assert recebidos == ["eco"]


def test_reabrir_devolve_terminado_a_fila_mas_nao_mexe_em_reservado(con):
    fila.enfileirar(con, "eco", "eco:r")
    j = fila.reservar(con, "vm2", ["cpu_leve"])
    assert fila.enfileirar(con, "eco", "eco:r", reabrir=True) is None    # reservado: fica como está
    fila.concluir(con, j.ficha, OK)
    assert fila.enfileirar(con, "eco", "eco:r", {"de_novo": 1}, reabrir=True) == j.id
    assert _estado(con, "eco:r") == ("fila", 0, None)


def test_arquivar_jobs_move_so_feito_antigo(con):
    for k in ("a", "b"):
        fila.enfileirar(con, "eco", f"eco:arq:{k}")
        fila.concluir(con, fila.reservar(con, "vm2", ["cpu_leve"]).ficha, OK)
    fila.enfileirar(con, "eco", "eco:arq:q")
    fila.falhar(con, fila.reservar(con, "vm2", ["cpu_leve"]).ficha, "x", transitorio=False)
    con.execute("UPDATE jobs SET concluido_em = now() - interval '40 days' WHERE chave = 'eco:arq:a'")
    assert con.execute("SELECT arquivar_jobs(30)").fetchone()[0] == 1
    assert con.execute("SELECT chave FROM jobs_arquivo").fetchall() == [("eco:arq:a",)]
    assert con.execute("SELECT count(*) FROM jobs").fetchone()[0] == 2


# A consulta de antes de 21/12/2026 (uma varredura por prioridade): lenta na fila cheia, mas é a DEFINIÇÃO da ordem. Oráculo.
_ANTIGA_CANDIDATO = """  SELECT j.id, j.prioridade, j.no_preferido, j.disponivel_em FROM jobs j, cheias, seguram, vivos, liberados
  WHERE j.estado = 'fila' AND j.disponivel_em <= now()
    AND (%(tipos)s::text[] IS NULL OR j.tipo = ANY(%(tipos)s::text[])) AND j.tipo <> ALL(%(fora)s::text[])
    AND (((NOT (j.payload ? 'nos') OR j.payload->'nos' ? %(no)s) AND j.recursos <@ %(livres)s::text[])
         OR (coalesce(j.volta->'nos' ? %(no)s, false) AND NOT (j.payload->'nos' ?| vivos.nos)
             AND (CASE WHEN jsonb_typeof(j.volta->'recursos') = 'array'
                       THEN ARRAY(SELECT jsonb_array_elements_text(j.volta->'recursos')) ELSE j.recursos END)
                 <@ %(livres)s::text[]))
""" + fila._SQL_FILTROS
_ANTIGA = """
WITH """ + fila._SQL_CONJUNTOS + """pref AS (""" + _ANTIGA_CANDIDATO + """    AND j.no_preferido = %(no)s
  ORDER BY j.prioridade, j.disponivel_em, j.id
  LIMIT 1 FOR UPDATE OF j SKIP LOCKED),
geral AS (""" + _ANTIGA_CANDIDATO + """  ORDER BY j.prioridade, j.disponivel_em, j.id
  LIMIT 1 FOR UPDATE OF j SKIP LOCKED)
UPDATE jobs SET estado = 'reservado', dono = %(no)s, ficha = nextval('fichas'), tentativas = tentativas + 1,
       prazo = now() + make_interval(secs => %(prazo)s), heartbeat_em = now(), iniciado_em = now()
WHERE id = (
  SELECT c.id FROM (SELECT * FROM pref UNION ALL SELECT * FROM geral) c
  ORDER BY c.prioridade, (c.no_preferido IS DISTINCT FROM %(no)s), c.disponivel_em, c.id
  LIMIT 1)
RETURNING id, tipo, chave, ficha, payload,
  CASE WHEN payload ? 'nos' AND NOT (payload->'nos' ? %(no)s) AND jsonb_typeof(volta->'recursos') = 'array'
       THEN ARRAY(SELECT jsonb_array_elements_text(volta->'recursos')) ELSE recursos END,
  tentativas, max_tentativas, correlation_id, volta"""


def _nos_vivos(con, *fora):
    for no in sorted(NOS - set(fora)):
        con.execute("INSERT INTO nos(no, heartbeat_em) VALUES (%s, now()) ON CONFLICT (no) DO UPDATE SET heartbeat_em = now()",
                    (no,))


@pytest.mark.parametrize("no,fora", [("vm2", ()), ("vm2", ("itcampo",)), ("vm3", ("itcampo",)), ("vm1", ("itcampo", "vm2"))])
def test_reserva_por_grupo_escolhe_o_mesmo_job_da_consulta_antiga(con, monkeypatch, no, fora):
    """Fila sorteada (recursos, nó preferido, prioridade, nós, volta, ritmo, teto), com todos os nós vivos e com nó fora: as
    duas consultas dão a MESMA ordem e os mesmos recursos gastos."""
    import random
    sorteio = random.Random(7)
    for i in range(120):
        p, volta = {}, None
        tipo, rec = sorteio.choice([("texto", ["cpu_leve"]), ("arquivar", ["disco"]), ("ocr", ["gpu"]),
                                    ("dossie", ["cpu_leve", "disco"])])
        if tipo == "ocr":                                  # a volta é do contrato do estágio: igual em todo o grupo
            p["nos"], volta = ["itcampo"], {"nos": ["vm3", "vm2"], "recursos": ["cpu_pesado"]}
        elif sorteio.random() < .4:
            p["nos"] = sorteio.sample(sorted(NOS), 2)
            volta = {"nos": ["vm1"]} if tipo == "texto" else None
        if sorteio.random() < .2:
            p["ritmo"] = sorteio.choice(["a", "b"])
        if sorteio.random() < .2:
            p["concorrencia"] = ["sei"]
        fila.enfileirar(con, tipo, f"{tipo}:{i}", p, prioridade=sorteio.choice([10, 50, 50, 80]), recursos=rec, volta=volta,
                        no_preferido=sorteio.choice([None, "vm2", "itcampo"]))
    _nos_vivos(con, *fora)

    def ordem(antiga: bool) -> list[tuple]:
        saiu = []
        with con.transaction(force_rollback=True):
            if antiga:
                monkeypatch.setattr(fila, "_SQL_RESERVAR", _ANTIGA)
            for _ in range(120):
                j = fila.reservar(con, no, {"cpu_leve": 9, "disco": 9, "cpu_pesado": 9}, tetos={"sei": 3}, ritmo_bloqueado=["a"])
                if j is None:
                    break
                saiu.append((j.chave, j.recursos))
        monkeypatch.undo()
        return saiu
    nova = ordem(False)
    assert len(nova) > 20 and nova == ordem(True)
    assert any(k.startswith("ocr:") for k, _ in nova) == ("itcampo" in fora and no != "vm1")


def test_rotina_que_espera_demais_passa_a_frente_do_volume(con):
    """23/12/2026: textos na prioridade 20 seguraram por 75 min as rotinas da VM-1 (25), inclusive a que leva o código."""
    fila.enfileirar(con, "texto", "texto:a", prioridade=20)
    fila.enfileirar(con, "texto", "texto:b", prioridade=20)
    fila.enfileirar(con, "legado:ponte", "legado:ponte:agenda:1", prioridade=25)
    assert fila.reservar(con, "vm1", {"cpu_leve": 1}).chave == "texto:a"             # nova: respeita a prioridade
    con.execute("UPDATE jobs SET disponivel_em = now() - interval '11 minutes' WHERE tipo = 'legado:ponte'")
    assert fila.reservar(con, "vm1", {"cpu_leve": 1}).chave == "legado:ponte:agenda:1"


def test_elo_curto_que_espera_passa_a_frente_do_volume_e_atras_da_rotina(con):
    """28/12/2026: `detectar` e `caso` não rodavam desde 09/12, atrás de um volume de leitura que nunca acaba."""
    for i in range(3):
        fila.enfileirar(con, "texto", f"texto:{i}", prioridade=20)
    fila.enfileirar(con, "caso", "caso:1", prioridade=60)
    fila.enfileirar(con, "legado:ponte", "legado:ponte:agenda:1", prioridade=25)
    assert fila.reservar(con, "vm2", {"cpu_leve": 1}).chave == "texto:0"            # novo: respeita a prioridade
    con.execute("UPDATE jobs SET disponivel_em = now() - interval '2 hours' WHERE tipo IN ('caso', 'texto', 'legado:ponte')")
    assert [fila.reservar(con, "vm2", {"cpu_leve": 1}).chave for _ in range(3)] == ["legado:ponte:agenda:1", "caso:1", "texto:1"]


def test_lote_leva_os_iguais_ate_as_vagas_e_nao_passa_na_frente_da_prioridade(con):
    _nos_vivos(con)
    for i in range(6):
        fila.enfileirar(con, "texto", f"texto:{i}", {}, prioridade=50, recursos=["cpu_leve"])
    fila.enfileirar(con, "texto", "texto:depois", {}, prioridade=60, recursos=["cpu_leve"])
    fila.enfileirar(con, "periciar", "periciar:1", {"ritmo": "a"}, prioridade=40, recursos=["cpu_leve"])
    assert [j.chave for j in fila.reservar_lote(con, "vm2", {"cpu_leve": 4})] == ["periciar:1"]    # com ritmo: um a um
    lote = fila.reservar_lote(con, "vm2", {"cpu_leve": 4})
    assert len(lote) == 4 and len({j.ficha for j in lote}) == 4 and {j.tipo for j in lote} == {"texto"}
    assert sorted(j.chave for j in fila.reservar_lote(con, "vm2", {"cpu_leve": 4})) == ["texto:4", "texto:5"]
    assert _estado(con, "texto:depois")[0] == "fila"


def test_no_que_roda_a_corrente_nao_pega_o_avulso_do_mesmo_tipo(con):
    from compliance_agent.fluxo.supervisor import em_corrente
    _nos_vivos(con)
    fila.enfileirar(con, "texto", "texto:1", {}, prioridade=50, recursos=["cpu_leve"])
    fila.enfileirar(con, "ocr", "ocr:1", {}, prioridade=60, recursos=["cpu_leve"])
    assert em_corrente(["ocr", "legado:deploy_itcampo"]) == []
    fora = em_corrente(["ocr", "legado:texto_corrente_itcampo"])
    assert fora == ["texto"]
    assert [j.chave for j in fila.reservar_lote(con, "vm2", {"cpu_leve": 4}, fora=fora)] == ["ocr:1"]
    assert [j.chave for j in fila.reservar_lote(con, "vm2", {"cpu_leve": 4})] == ["texto:1"]


def test_renovacao_em_lote_devolve_so_as_fichas_desta_posse(con):
    for i in range(3):
        fila.enfileirar(con, "eco", f"eco:{i}", recursos=["cpu_leve"])
    a, b, c = (fila.reservar(con, "vm2", ["cpu_leve"], prazo_s=5) for _ in range(3))
    _vencer_lease(con, b.chave)
    assert fila.heartbeats(con, [a.ficha, b.ficha, c.ficha], 600) == {a.ficha, c.ficha}
    assert fila.heartbeats(con, []) == set()


def test_triagem_ve_o_feito_depois_so_em_agenda_e_religar(con):
    from compliance_agent.fluxo import triagem_quarentena as T
    for chave in ("legado:x:agenda:1", "legado:x:agenda:2", "texto:1", "texto:2"):
        fila.enfileirar(con, chave.split(":agenda")[0] if "agenda" in chave else "texto", chave)
    con.execute("UPDATE jobs SET estado = 'quarentena', concluido_em = now() - interval '3 hours' WHERE chave LIKE '%:1'")
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() WHERE chave LIKE '%:2'")
    achou = {r[2]: r[5] for r in T.candidatos(con, 60)}
    assert achou == {"legado:x:agenda:1": True, "texto:1": False}


def test_processo_passado_a_frente_leva_a_vez_ate_a_leitura(con):
    """25/12/2026: a captura e o texto de um processo adiantado nasciam com a prioridade do contrato e iam ao fim da fila."""
    fila.enfileirar(con, "arvore", "arvore:080002/000001/2026", {"processo": "080002/000001/2026"}, prioridade=20)
    fila.enfileirar(con, "arvore", "arvore:080002/000002/2026", {"processo": "080002/000002/2026"}, prioridade=46)
    for n in (1, 2):
        for tipo in ("capturar", "texto", "ocr", "confirmar_ocr", "arquivar"):
            p = f"080002/00000{n}/2026"
            fila.enfileirar(con, tipo, f"{tipo}:{p}", {"processo": p}, prioridade=60)
    r = dict(con.execute("SELECT chave, prioridade FROM jobs WHERE tipo <> 'arvore'").fetchall())
    assert r["texto:080002/000001/2026"] == 20
    assert r["capturar:080002/000001/2026"] == 19                    # no empate a árvore, mais antiga, tomava as vagas
    assert r["confirmar_ocr:080002/000001/2026"] == 19 < r["ocr:080002/000001/2026"]   # a mesma vaga pesada na VM-2
    assert r["arquivar:080002/000001/2026"] == 60                    # arquivar não é leitura
    assert {v for k, v in r.items() if "000002" in k} == {60}        # urgente comum segue o contrato


def test_prioridade_1_nao_passa_a_peca_burocratica(con):
    """26/12/2026: despacho de encaminhamento, e-mail e certidão de um processo em prioridade 1 seguravam o texto dos demais."""
    for n, pr in ((1, 1), (2, 3)):
        p = f"080002/00000{n}/2026"
        fila.enfileirar(con, "arvore", f"arvore:{p}", {"processo": p}, prioridade=pr)
        for doc, marca in (("contrato", {"prova": True}), ("anexo", {}), ("email", {"burocratica": True})):
            fila.enfileirar(con, "texto", f"texto:{p}|{doc}|a", {"processo": p, **marca}, prioridade=60)
            for tipo in ("ocr", "confirmar_ocr"):
                fila.enfileirar(con, tipo, f"{tipo}:{p}|{doc}|a", {"processo": p}, prioridade=35)
        fila.enfileirar(con, "fatos", f"fatos:{p}", {"processo": p}, prioridade=45)
    r = dict(con.execute("SELECT chave, prioridade FROM jobs WHERE tipo <> 'arvore'").fetchall())
    p = "080002/000001/2026"
    for doc in ("contrato", "anexo"):                                # título vago pode ser OB ou medição: herda
        assert {r[f"{t}:{p}|{doc}|a"] for t in ("texto", "ocr", "confirmar_ocr")} == {1}
    assert (r[f"texto:{p}|email|a"], r[f"ocr:{p}|email|a"], r[f"confirmar_ocr:{p}|email|a"]) == (60, 35, 35)
    assert r[f"fatos:{p}"] == 1
    assert r["texto:080002/000002/2026|email|a"] == 3                # a ordem vale para a prioridade 1


def test_adiado_com_o_no_certo_muda_a_preferencia_e_sobrevive_ao_contrato(con):
    """27/12/2026: 14.184 originais da VM-2 preferiam o it-campo, que reservava, não achava e devolvia a cada 15 min."""
    from compliance_agent.fluxo import planejador as P
    from compliance_agent.fluxo.grafo import carregar
    g = carregar()
    ek = next(k for k, e in g.estagios.items() if e.tipo == "arquivar")
    c = g.contrato_do_estagio(ek)
    fila.enfileirar(con, "arquivar", "arquivar:a", dict(g.payload_do_estagio(ek)), prioridade=c["prioridade"],
                    recursos=c["recursos"], volta=c["volta"], no_preferido="itcampo")
    j = fila.reservar(con, "itcampo", c["recursos"])
    assert fila.adiar(con, j.ficha, "está no nó vm2", no="vm2") == "fila"
    np = lambda: con.execute("SELECT no_preferido FROM jobs WHERE chave = 'arquivar:a'").fetchone()[0]  # noqa: E731
    assert np() == "vm2"
    P.reaplicar_contrato(con, g)
    assert np() == "vm2" and P.reaplicar_contrato(con, g) == {}
    con.execute("UPDATE jobs SET disponivel_em = now()")
    j = fila.reservar(con, "vm2", c["recursos"])
    assert fila.adiar(con, j.ficha, "outra espera") == "fila" and np() == "vm2"      # sem nó: não mexe


def test_reabrir_traz_o_recurso_do_contrato_atual(con):
    """1º/01/2027: o job agrupado das regras pedia `cpu_pesado` desde novembro, com o yaml dizendo `remoto`."""
    def rec():
        return con.execute("SELECT recursos, volta, no_preferido FROM jobs WHERE chave = 'eco:c'").fetchone()
    i = fila.enfileirar(con, "eco", "eco:c", recursos=["cpu_pesado"], no_preferido="vm1")
    con.execute("UPDATE jobs SET estado = 'feito' WHERE id = %s", (i,))
    assert fila.enfileirar(con, "eco", "eco:c", recursos=["remoto"], volta={"nos": ["vm2"]}, reabrir=True) == i
    assert rec() == (["remoto"], {"nos": ["vm2"]}, "vm1")
    con.execute("UPDATE jobs SET estado = 'feito' WHERE id = %s", (i,))
    assert fila.enfileirar(con, "eco", "eco:c", reabrir=True) == i and rec()[0] == ["remoto"]       # sem declarar, fica o que tinha
