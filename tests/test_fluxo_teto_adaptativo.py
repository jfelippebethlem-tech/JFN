"""26/11/2026: quantos logins simultâneos o SEI-RJ aguenta não é chute — o motor mede. AIMD sobre a taxa de falha de
CONEXÃO dos jobs do SEI (árvore e captura): < 2 % sobe 1 (até o teto do yaml), > 5 % corta pela metade (mín. 1); com
amostra pequena não mexe. Medido na janela 1: serial 0 conexão fechada em 74; 6 com login novo, 10 em 45 (22 %)."""
import json

from compliance_agent.fluxo import teto_adaptativo as T
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures


def test_decidir_aimd():
    assert T.decidir(2, 40, 0, maximo=6)[0] == 3                  # saudável: +1
    assert T.decidir(6, 40, 0, maximo=6)[0] == 6                  # já no teto do yaml
    assert T.decidir(6, 45, 10, maximo=6)[0] == 3                 # 22 % de conexão fechada: metade
    assert T.decidir(1, 45, 10, maximo=6)[0] == 1                 # nunca abaixo de 1
    assert T.decidir(3, 40, 1, maximo=6)[0] == 3                  # 2,5 %: zona morta, mantém
    assert T.decidir(3, 5, 0, maximo=6)[0] == 3                   # amostra pequena: não SOBE
    # 26/11 17h15: 3 sessões derrubaram os logins e a vazão caiu a 9 jobs na janela — a amostra mínima travava a
    # DESCIDA. Falha em massa não espera amostra: 3+ falhas de conexão acima de 5 % cortam já.
    assert T.decidir(3, 9, 5, maximo=6)[0] == 1
    assert T.decidir(3, 4, 2, maximo=6)[0] == 3                   # 2 falhas soltas em amostra pequena: mantém


def test_erro_de_conexao_reconhecido():
    assert T.e_erro_de_conexao("RuntimeError: login no SEI falhou — Page.goto: net::ERR_CONNECTION_CLOSED at https://")
    assert T.e_erro_de_conexao("TimeoutError: Page.goto: Timeout 30000ms exceeded")
    assert not T.e_erro_de_conexao("[fora_de_alcance] SEI respondeu RESTRITO")
    assert not T.e_erro_de_conexao("árvore vazia (via 'campo de pesquisa não apareceu')")
    # 4/12/2026: senha recusada pelo SIP derrubou o teto de 6 a 1 como se fosse rede
    assert not T.e_erro_de_conexao("RuntimeError: login no SEI falhou — credencial recusada pelo SEI "
                                   "(alert: 'Usuário ou Senha Inválida.')")


@precisa_pg
def test_medir_e_vigente(con):
    for i in range(30):
        con.execute("INSERT INTO jobs(tipo, chave, estado, payload, concluido_em) VALUES ('arvore', %s, 'feito', %s, now())",
                    (f"arvore:{i}", json.dumps({})))
    con.execute("INSERT INTO jobs(tipo, chave, estado, payload, erro_resumo, iniciado_em) VALUES ('capturar', 'c:x', 'fila', "
                "%s, 'login no SEI falhou — net::ERR_CONNECTION_CLOSED', now())", (json.dumps({}),))
    m = T.medir(con)
    assert m["n"] == 31 and m["erros"] == 1
    assert T.vigente(con, maximo=6) is None
    r = T.rodar(con, maximo=6, atual_padrao=2)
    assert r["novo"] == 2 and T.vigente(con, maximo=6) == 2       # 1/31 = 3,2 %: zona morta, mantém o 2


@precisa_pg
def test_nao_volta_ao_nivel_que_falhou(con):
    """Sem memória o controle oscilava 2→3→corte→2→3 a cada ~45 min, derrubando os logins a cada subida. O nível que
    sofreu corte nas últimas 6 h vira teto: sobe até ele − 1."""
    con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (NULL, 'teto_adaptativo', 1, %s)",
                (json.dumps({"etiqueta": "sei_rj_ip", "corte_de": 3}),))
    con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (NULL, 'teto_adaptativo', 2, %s)",
                (json.dumps({"etiqueta": "sei_rj_ip"}),))
    for i in range(30):
        con.execute("INSERT INTO jobs(tipo, chave, estado, payload, concluido_em) VALUES ('arvore', %s, 'feito', '{}', "
                    "now())", (f"arvore:m{i}",))
    r = T.rodar(con, maximo=6)
    assert r["novo"] == 2 and "falhou" in r["motivo"]



@precisa_pg
def test_motivo_diz_a_memoria_de_corte_mesmo_acima_dela(con):
    """9/12/2026: corte 2→1 às 03:53; o teto voltou a 2 e ficou nele — o log dizia «já no teto do yaml (2)», que é
    falso (o yaml diz 6): quem segura é a memória do corte do nível 2."""
    con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (NULL, 'teto_adaptativo', 1, %s)",
                (json.dumps({"etiqueta": "sei_rj_ip", "corte_de": 2}),))
    con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (NULL, 'teto_adaptativo', 2, %s)",
                (json.dumps({"etiqueta": "sei_rj_ip"}),))
    for i in range(30):
        con.execute("INSERT INTO jobs(tipo, chave, estado, payload, concluido_em) VALUES ('arvore', %s, 'feito', '{}', "
                    "now())", (f"arvore:k{i}",))
    r = T.rodar(con, maximo=6)
    assert r["novo"] == 2 and "nível 2 falhou" in r["motivo"] and "yaml" not in r["motivo"]


@precisa_pg
def test_sem_medida_nao_renova_a_decisao_anterior(con):
    """4/12/2026: o corte 6→1 (falha de credencial contada como conexão) se renovava a cada 15 min por «amostra
    pequena» com ZERO jobs medidos — ficou 6 h vigente. Sem medida a rodada não decide: a decisão anterior vence."""
    con.execute("INSERT INTO metricas(no, nome, valor, quando, rotulos) VALUES (NULL, 'teto_adaptativo', 1, "
                "now() - make_interval(secs => %s), %s)", (T.VALIDADE_S - 60, json.dumps({"etiqueta": "sei_rj_ip"})))
    r = T.rodar(con, maximo=6)
    assert r["novo"] is None and "não é renovada" in r["motivo"]
    assert T.vigente(con, maximo=6) == 1                          # a anterior segue valendo até vencer...
    con.execute("UPDATE metricas SET quando = quando - interval '2 minutes' WHERE nome = 'teto_adaptativo'")
    assert T.vigente(con, maximo=6) is None                       # ...e vence: vale o yaml (a rodada sem medida não conta)


def test_teto_baixo_nao_fica_preso_por_amostra():
    """5/12/2026: em 1 vaga, com captura de ~5 min, a janela de 30 min nunca junta 10 jobs — «amostra pequena: mantém
    1» se renovava a cada 15 min e o E2 ficou 31 h sem vaga. A amostra para SUBIR é proporcional ao teto (3 por vaga)."""
    assert T.decidir(1, 3, 0, maximo=6)[0] == 2
    assert T.decidir(1, 2, 0, maximo=6)[0] == 1
    assert T.decidir(2, 6, 0, maximo=6)[0] == 3 and T.decidir(2, 5, 0, maximo=6)[0] == 2
    assert T.decidir(1, 3, 1, maximo=6)[0] == 1                   # com falha não sobe


@precisa_pg
def test_reservado_com_erro_da_tentativa_anterior_nao_conta(con):
    """5/12/2026: a reserva nova renova iniciado_em e o erro_resumo ainda é o da queda anterior — era recontado."""
    con.execute("INSERT INTO jobs(tipo, chave, estado, payload, erro_resumo, iniciado_em) VALUES ('arvore', 'a:1', "
                "'reservado', %s, 'login no SEI falhou — net::ERR_CONNECTION_CLOSED', now())", (json.dumps({}),))
    assert T.medir(con)["erros"] == 0
