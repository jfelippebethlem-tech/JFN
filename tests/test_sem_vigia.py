# -*- coding: utf-8 -*-
"""C5 (pedidos 48 e 68): a lista única do que ainda não tem vigia sai do catálogo de falhas e do código."""
from tools import sem_vigia as V

CAT = """# Catálogo
## 1. Falha com teste citado
Texto. **Trava:** `tests/test_existe.py`.
## 2. Família com catraca que a cita pelo número
| a | b |
## 27/12/2026: conserto com commit que trouxe teste
Cura: `abc1234` em `x.py`.
### 28/12/2026: várias falhas no mesmo bloco
- **Causa:** comum, o painel mostrou R$ 1.000,00 a mais.
- **Trava solta morre calada:** a coleta parou em `coletor.py`.
- **Foto velha não prova obra nova.** Ler o original.
### 28/12/2026: detector testado e DESCARTADO
Não vale.
## Ver também
- link
"""
GUARDAS = V.Guardas(testes={"test_existe"}, sensores={"ritmo"}, commits={"abc1234ffff"}, familias={"2"}, nomes={"coletor.py"})


def test_reparte_o_catalogo_em_falhas_e_junta_o_rotulo_de_estrutura_ao_titulo():
    es = V.entradas(CAT)
    assert [e.titulo for e in es] == ["1. Falha com teste citado", "2. Família com catraca que a cita pelo número", "27/12/2026: conserto com commit que trouxe teste",
                                      "28/12/2026: várias falhas no mesmo bloco", "Trava solta morre calada", "Foto velha não prova obra nova",
                                      "28/12/2026: detector testado e DESCARTADO"]
    assert "R$ 1.000,00" in es[3].texto and "coletor.py" not in es[3].texto


def test_guarda_so_vale_se_existe_no_repositorio():
    por = {e.titulo[:12]: V.guarda(e, GUARDAS) for e in V.entradas(CAT)}
    assert por["1. Falha com"] == "teste `test_existe`" and por["2. Família c"] == "catraca da família 2" and por["27/12/2026: "] == "commit `abc1234` com teste"
    assert por["Trava solta "] == "" and V.guarda(V.Entrada("x", "ver `tests/test_sumiu.py` e o sensor `nenhum`"), GUARDAS) == ""
    assert V.guarda(V.Entrada("x", "o sensor `ritmo` avisa"), GUARDAS) == "sensor `ritmo`"


def test_teste_que_cita_a_falha_pelo_titulo_vale_como_guarda():
    g = V.Guardas(citadas={"vírgula do PNCP": "test_vigias_c5"})
    assert V.guarda(V.Entrada("29/12/2026 — Erro de vírgula do PNCP somado", "x"), g) == "teste `test_vigias_c5`"
    assert V.guarda(V.Entrada("Outra falha", "x"), g) == ""
    assert V.citacoes("# catálogo «vírgula do PNCP» e «outra coisa»\n", "t") == {"vírgula do PNCP": "t"}


def test_funcao_citada_que_ja_tem_teste_e_dita_na_nota():
    """A guarda pode existir sem estar citada: a nota aponta onde procurar, sem dar a falha por vigiada."""
    g = V.Guardas(nomes={"ja_tem", "outra_fn"}, usadas_em_teste={"ja_tem"})
    a, b = V.Entrada("Fila furada", "- **Fila furada:** `ja_tem` aceitava vazio"), V.Entrada("Trava", "`outra_fn` prende")
    assert (V.talvez(a, g), V.talvez(b, g), V.guarda(a, g)) == ("ja_tem", "", "")
    n = V.nota([a, b], g, [], [], [])
    assert "- Fila furada: `ja_tem` aceitava vazio (há teste que usa `ja_tem`" in n and "| …das quais com teste que usa a função citada (conferir e citar) | 1 |" in n


def test_nota_nao_leva_nome_de_governante():
    assert "governo anterior com 1 órgão" in V.nota([V.Entrada("Witzel com 1 órgão", "x")], V.Guardas(), [], [], [])


def test_classe_separa_codigo_metodo_e_hipotese_descartada():
    assert [V.classe(e, GUARDAS) for e in V.entradas(CAT)][3:] == ["método", "código", "método", "descartada"]


def test_gravidade_dinheiro_ou_acusacao_antes_de_coleta_e_de_painel():
    g = [V.gravidade(V.Entrada(t, "")) for t in ("empresa acusada com valor errado", "a coleta parou e perdeu documento", "o painel mostra a tela vazia", "nome do arquivo")]
    assert g == [4, 3, 2, 1]
