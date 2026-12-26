# -*- coding: utf-8 -*-
"""24/12/2026: 131 processos «feitos» com 4.173 documentos sem PDF e sem motivo — ninguém os pedia com a perícia parada."""
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import capturar as C
from tests.fluxo_pg import precisa_pg
from tests.sei_falso import SEIFalso, arvore_falsa
from tests.test_estagio_arvore import PROC, pg  # noqa: F401 — fixture do esquema temporário
from tests.test_estagio_capturar import _e2, _e3
from tools import capturas_incompletas as CI


@precisa_pg
def test_reabre_so_o_incompleto_sem_explicacao_e_nao_vira_laco(pg, monkeypatch, tmp_path):  # noqa: F811
    con, nome = pg
    sem_anexo = "sem texto: placeholder sem link de download (27 car. no frame, 0 links): «Documento não contém anexo.»"
    nav = SEIFalso(arvore_falsa(6), sem_texto={3: sem_anexo, 4: "download HTTP 500"})
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    _e3(nome, 1, tmp_path)
    e = f'"{nome}"'
    con.execute(f"ALTER TABLE {e}.jobs RENAME TO jobs_toco")             # o da base do teste não tem as colunas da fila
    con.execute(f"CREATE TABLE {e}.jobs (tipo text, chave text, estado text, tentativas int, disponivel_em timestamptz, "
                "erro_tipo text, erro_resumo text, efeito jsonb, dono text, prazo timestamptz, concluido_em timestamptz, "
                "correlation_id text, prioridade int)")
    con.execute(f"INSERT INTO {e}.jobs(tipo, chave, estado, concluido_em, prioridade) VALUES "
                "('capturar', %s, 'feito', now() - interval '5 hours', 45)", (f"capturar:{PROC}",))
    alvo = CI.incompletos(con, e, e)
    assert list(alvo) == [PROC] and len(alvo[PROC]) == 1                 # o sem anexo no SEI está explicado
    base = con.execute(f"SELECT doc_id FROM {e}.versoes WHERE processo = %s AND hash_de = 'binario' LIMIT 1", (PROC,)).fetchone()[0]
    con.execute(f"INSERT INTO {e}.documentos(processo, doc_id, posicao, titulo, visto_em) VALUES (%s, 'pos:90', 90, 'x', ''), (%s, %s, 91, 'y', '')",
                (PROC, PROC, base + "#2"))
    assert CI.incompletos(con, e, e) == alvo                             # sobra da carga antiga não é peça que falta
    assert CI.reabrir(con, [PROC], e) == 1
    assert con.execute(f"SELECT estado, prioridade FROM {e}.jobs").fetchone() == ("fila", 28)
    assert CI.incompletos(con, e, e) == {} and CI.reabrir(con, [PROC], e) == 0       # já na fila
    con.execute(f"UPDATE {e}.jobs SET estado = 'feito', concluido_em = now() - interval '5 hours'")
    for f in (2, 3):
        _e3(nome, f, tmp_path)
    assert con.execute(f"SELECT count(*) FROM {e}.aquisicao WHERE fonte = %s", (C.FONTE,)).fetchone()[0] >= CI.TETO
    assert CI.incompletos(con, e, e) == {}                                # teto de tentativas na semana
