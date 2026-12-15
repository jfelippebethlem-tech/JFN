"""Sensor e remédios da saúde do PG (15/12/2026: snapshot de 1h49 da limpar_copias parou o vacuum e a reserva da fila
foi a 8–14 s em todos os nós). Conexão falsa: nada aqui toca o PG."""
import contextlib
from datetime import datetime

from compliance_agent.fluxo import remedios as R
from compliance_agent.fluxo import sensores as S
from tools import limpar_copias_redundantes as L


class Con:
    """Responde pela 1ª palavra-chave que casar no SQL; guarda o que executou."""
    def __init__(self, respostas):
        self.respostas, self.feitos = respostas, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def transaction(self):
        self.feitos.append("BEGIN")
        return contextlib.nullcontext()

    def execute(self, sql, params=None):
        self.feitos.append((sql, params))
        resp = next((v for k, v in self.respostas.items() if k in sql), [])
        resp = resp(params) if callable(resp) else resp
        return type("R", (), {"fetchone": lambda s: resp[0] if resp else None, "fetchall": lambda s: resp})()


def test_limpeza_tem_teto_no_proprio_pg():
    c = Con({"binario_onde": [("s", "/x", 1, "k")]})
    assert L.candidatos(c, "vm2") == [("s", "/x", 1, "k")]
    assert c.feitos[0] == "BEGIN" and "statement_timeout" in c.feitos[1][0] and "binario_onde" in c.feitos[2][0]


def test_lote_cancelavel_casa_a_consulta_real_da_limpeza():
    """Catraca: se a consulta da limpeza mudar, o remédio deixaria de reconhecê-la em silêncio."""
    assert L.SQL.startswith(R.LOTE_CANCELAVEL)


def test_sensor_aponta_o_snapshot_e_as_mortas():
    c = Con({"pg_stat_activity": [(42, "", "active", 6540.0, "SELECT b.sha256 ...")],
             "pg_stat_user_tables": [(490000, 474000, None, None)]})
    lido = {x.nome: x for x in S.g_pg_saude(S.Ctx(no="vm2", con=c, agora=datetime.now()))}
    assert lido["pg.snapshot_mais_velho_s"].valor == 6540.0 and lido["pg.snapshot_mais_velho_s"].rotulos["pid"] == 42
    assert lido["pg.fluxo_jobs_mortas_pct"].valor == 49.2


def test_remedio_cancela_so_o_lote_nosso():
    cancelados = []
    c = Con({"pg_cancel_backend": lambda p: (cancelados.append(p[0]) or [(True,)]),
             "pg_stat_activity": [(7, 6540.0, L.SQL), (8, 4000.0, "SELECT * FROM outra_coisa")]})
    r = R.pg_snapshot_velho(conectar=lambda: c)
    assert cancelados == [7] and r["acao"] == "escalar" and "8 (" in r["motivo"]
    c = Con({"pg_stat_activity": []})
    assert R.pg_snapshot_velho(conectar=lambda: c)["acao"] == "nada"


def test_vacuum_so_quando_inchado_e_sem_snapshot_velho():
    c = Con({"pg_stat_user_tables": [(1000, 10)]})
    assert R.vacuum_fluxo(conectar=lambda: c)["acao"] == "nada"
    c = Con({"pg_stat_user_tables": [(1000, 900)], "pg_stat_activity": [(1,)]})
    r = R.vacuum_fluxo(conectar=lambda: c)
    assert r["acao"] == "escalar" and not any("VACUUM" in f[0] for f in c.feitos if isinstance(f, tuple))
    c = Con({"pg_stat_user_tables": [(1000, 900)], "pg_stat_activity": [(0,)]})
    assert R.vacuum_fluxo(conectar=lambda: c)["acao"] == "curado"
    assert [f[0] for f in c.feitos if isinstance(f, tuple) and "VACUUM" in f[0]] == ["VACUUM (ANALYZE) jobs",
                                                                                       "VACUUM (ANALYZE) nos"]


def test_atraso_de_codigo_pela_idade_do_primeiro_commit_novo():
    log = {"aaa..HEAD": "1000\n900\n", "bbb..HEAD": ""}.get
    assert S.atraso_codigo_s("aaa", log, 30000) == 29100.0      # o mais antigo depois da versão manda
    assert S.atraso_codigo_s("bbb", log, 30000) == 0.0          # em dia
    assert S.atraso_codigo_s("zzz", log, 30000) is None         # versão que o repositório não conhece: não mediu
