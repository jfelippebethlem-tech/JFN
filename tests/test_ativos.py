import pytest

from tools import ativos as A

L = [dict(zip(A.CAMPOS, x)) for x in (
    ("itcampo-win", r"C:\Users\iterj\models\inkling", "Inkling pessoal", "dono", "nao", "provado"),
    ("vm1", "~/JFN", "motor", "tudo", "nao", "provado"))]


def test_acha_o_proprio_o_de_dentro_e_o_pai():
    for c in (r"C:\Users\iterj\models\inkling", r"C:\Users\iterj\models\inkling\x.gguf", r"C:\Users\iterj\models"):
        assert [a["para_que"] for a in A.onde(c, L)] == ["Inkling pessoal"], c
    assert A.onde("/home/ubuntu/JFN/data", L)[0]["caminho"] == "~/JFN"


def test_vizinho_de_nome_parecido_nao_casa():
    assert not A.cobre(L[1], "~/JFN-worker") and A.onde("~/nada-disso", L) == []


def test_linha_torta_e_recusada(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("ativos:\n- vm1 | ~/x | serve | alguem | pode | provado\n")
    with pytest.raises(ValueError):
        A.ler(f)


def test_nota_traz_todos():
    n = A.nota(L)
    assert all(a["caminho"] in n for a in L)


def test_pasta_grande_sem_finalidade_aparece_e_a_registrada_nao():
    pastas = [("vm1", "/home/ubuntu/JFN", 9e9), ("vm1", "/home/ubuntu/novo", 2e9), ("vm2", "/home/ubuntu/JFN", 3e9), ("vm1", None, 1e9)]
    f = A.sem_registro(pastas, L)
    assert f == [("vm1", "/home/ubuntu/novo", 2 * 10**9), ("vm2", "/home/ubuntu/JFN", 3 * 10**9)]
    assert "/home/ubuntu/novo" in A.nota(L, f) and "Nada pendente" in A.nota(L, [])


def test_disco_do_windows_visto_pelo_wsl_e_o_mesmo():
    assert A.cobre({"caminho": r"F:\JFN-Frio"}, "/mnt/f/JFN-Frio/sei")


def test_distribuir_diz_a_maquina_que_nao_recebeu():
    class R:
        def __init__(self, rc):
            self.returncode = rc
    vistos = []

    def rodar(cmd, timeout):
        vistos.append(cmd)
        destino = cmd[-1] if cmd[0] == "scp" else cmd[-2]     # não o comando inteiro: a pasta do portão termina em «-vm3»
        return R(1 if destino.split(":")[0] == "vm3" else 0)
    assert A.distribuir(rodar) == ["vm3"]
    assert any(c[0] == "ssh" and c[-2] == "it-campo" and "wsl" in c[-1] for c in vistos)
