"""Rodízio dos detectores de padrões: mais velho primeiro, dentro do orçamento; o primeiro entra sempre (19/11/2026)."""
import json
import os

import pytest

from tools import padroes_varrer as PV


def _saida(d, nome, seg, mtime):
    f = d / f"{nome}.json"
    f.write_text(json.dumps({"segundos": seg}))
    os.utime(f, (mtime, mtime))


def test_rodizio_mais_velho_primeiro_e_respeita_orcamento(tmp_path, monkeypatch):
    monkeypatch.setattr(PV, "SAIDA", tmp_path)
    _saida(tmp_path, "a", 100, 3000)
    _saida(tmp_path, "b", 2000, 1000)      # mais velho, mas longo
    _saida(tmp_path, "c", 300, 2000)
    # "d" nunca rodou → primeiro de todos
    r = PV.rodizio(2500, ["a", "b", "c", "d"])
    assert r[0] == "d" and r[1] == "b" and "c" in r and sum({"a": 100, "b": 2000, "c": 300, "d": 0}[i] for i in r) <= 2500


def test_primeiro_entra_mesmo_maior_que_o_orcamento(tmp_path, monkeypatch):
    monkeypatch.setattr(PV, "SAIDA", tmp_path)
    _saida(tmp_path, "longo", 4000, 1000)
    _saida(tmp_path, "curto", 50, 2000)
    assert PV.rodizio(2700, ["longo", "curto"]) == ["longo"]


def test_paralelo_roda_cada_id_num_processo_e_conta_falhas(monkeypatch):
    import subprocess as sp
    chamados = []

    def run(cmd, **kw):
        i = cmd[cmd.index("--id") + 1]
        chamados.append(i)
        return sp.CompletedProcess(cmd, 1 if i == "b" else 0, json.dumps({"id": i}), "quebrou" if i == "b" else "")

    monkeypatch.setattr(PV.subprocess, "run", run)
    monkeypatch.setattr(PV, "mem_disponivel_gb", lambda: 99.0)
    assert PV.em_paralelo(["a", "b", "c"], 2) == 1
    assert sorted(chamados) == ["a", "b", "c"]


def test_paralelo_com_prazo_comeca_pelo_mais_velho_e_adia_o_que_nao_cabe(tmp_path, monkeypatch, capsys):
    """27/12/2026: em ordem alfabética, a rodada cortada pelo tempo deixou de «kit» em diante dois dias sem rodar."""
    import subprocess as sp
    monkeypatch.setattr(PV, "SAIDA", tmp_path)
    _saida(tmp_path, "a", 10, 3000)
    _saida(tmp_path, "b_longo", 900, 2500)
    _saida(tmp_path, "kit", 50, 1000)
    _saida(tmp_path, "z_longo", 5000, 500)     # mais velho: entra mesmo sem caber
    chamados = []
    monkeypatch.setattr(PV.subprocess, "run", lambda cmd, **kw: chamados.append(cmd[cmd.index("--id") + 1])
                        or sp.CompletedProcess(cmd, 0, "{}", ""))
    monkeypatch.setattr(PV, "mem_disponivel_gb", lambda: 99.0)
    assert PV.em_paralelo(["a", "b_longo", "kit", "z_longo"], 1, orcamento_s=600) == 0
    assert chamados == ["z_longo", "kit", "a"]
    assert '"adiados_por_tempo", "ids": ["b_longo"]' in capsys.readouterr().out


def test_outra_rodada_em_curso_no_itcampo_e_adiado_e_nao_sucesso(tmp_path):
    """27/12/2026 03h50: «padroes_ocupado» saía com 0 e a rotina registrava sucesso sem ter varrido nada."""
    import fcntl
    import subprocess as sp
    from pathlib import Path
    remoto = Path(PV.RAIZ) / "deploy/itcampo/replica/padroes_remoto.sh"
    (tmp_path / "jfn-replica").mkdir()
    with open(tmp_path / "jfn-replica/.padroes.lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        r = sp.run(["bash", str(remoto)], env={**os.environ, "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=30)
    assert r.returncode == 75 and "padroes_ocupado" in r.stdout
    chamada = (Path(PV.RAIZ) / "tools/padroes_no_itcampo.sh").read_text(encoding="utf-8")
    assert chamada.index('[ "$RC" -eq 75 ]') < chamada.index("rodízio local\"")
    # 31/12/2026: o PowerShell do it-campo troca todo código de falha por 1; sem devolver o do Linux, o 75 nunca chega
    assert "FIM='; exit $LASTEXITCODE'" in chamada and chamada.count('$FIM" <') == chamada.count("< deploy/itcampo/replica/") == 2


def test_repetido_e_marcado_sem_sair_da_lista():
    from tools.padroes_varrer import marcar_repetidos
    ne = "doc {} (Nota de Empenho Original - NE {}) — NE 2026NE01069: disponível R$ 3.094.200.525,75"
    a = [{"processo": "SEI-080002/000001/2026", "credor": "X", "prova": ne.format(3, 140000001)},
         {"processo": "SEI-080002/000002/2026", "credor": "X", "prova": ne.format(9, 140000002)},          # a mesma NE: repete
         {"processo": "SEI-080002/000003/2026", "credor": "Y", "prova": ne.format(9, 140000002)},          # outro credor
         {"processo": "SEI-080002/000004/2026", "credor": "X", "prova": "planilha doc 34: igual em 9 de 9 postos"},
         {"processo": "SEI-080002/000005/2026", "credor": "X", "prova": "planilha doc 31: igual em 9 de 9 postos"},   # outro TAC
         {"processo": "SEI-420001/000006/2026", "fato": "420001 62/2021 08/2024", "prova": "a"},
         {"processo": "SEI-420001/000007/2026", "fato": "420001 62/2021 08/2024", "prova": "b"}]
    assert marcar_repetidos(a) == 5 and len(a) == 7
    assert [x.get("repete") for x in a] == [None, "SEI-080002/000001/2026", None, None, None, None, "SEI-420001/000006/2026"]


def test_falta_de_memoria_adia_com_aviso_em_vez_de_esperar_calado(tmp_path, monkeypatch, capsys):
    """31/12/2026: o it-campo tinha 3,5 GB livres e o piso era 5; a rodada ficou 55 min parada, sem uma linha no log e com a trava na mão."""
    monkeypatch.setattr(PV, "SAIDA", tmp_path)
    monkeypatch.setattr(PV, "mem_disponivel_gb", lambda: 0.1)
    monkeypatch.setattr(PV, "ESPERA_MEM_S", 0)
    monkeypatch.setattr(PV.time, "sleep", lambda s: None)
    monkeypatch.setattr(PV.subprocess, "run", lambda *a, **k: pytest.fail("não podia começar sem memória"))
    assert PV.em_paralelo(["a", "b"], 2) == 2, "nada rodou: não é sucesso"
    out = capsys.readouterr().out
    assert '"adiados_por_memoria"' in out and '"a"' in out and '"b"' in out


def test_rodizio_de_reserva_nao_apaga_o_achado_do_acervo_maior(tmp_path, monkeypatch):
    """31/12/2026: o it-campo achou a nota paga duas vezes; o rodízio da VM-1, com metade das pastas, gravou zero por cima."""
    import time
    monkeypatch.setattr(PV, "SAIDA", tmp_path)
    monkeypatch.setattr(PV, "pastas_locais", lambda: 16594)
    agora = time.time()
    for nome, d, idade in (("do_itcampo", {"cobertura": {"pastas": 34953}}, 1), ("do_itcampo_velho", {"acervo_pastas": 34953}, 8),
                           ("daqui", {"funil": {"processos": 16594}, "cobertura": ["x"]}, 1)):
        (tmp_path / f"{nome}.json").write_text(json.dumps(d))
        os.utime(tmp_path / f"{nome}.json", (agora - idade * 86400,) * 2)
    assert PV.rodizio(100, ["do_itcampo", "do_itcampo_velho", "daqui", "nunca"]) == ["nunca", "do_itcampo_velho", "daqui"]


def test_it_campo_devolve_o_que_o_rodizio_de_reserva_apagou(tmp_path, monkeypatch, capsys):
    """31/12/2026: `cotacoes_diferenca_fixa` tinha 96 achados no it-campo e 13 na VM-1, que a rodou com metade das pastas."""
    import io
    import time
    from pathlib import Path
    monkeypatch.setattr(PV, "SAIDA", tmp_path)
    monkeypatch.setattr(PV, "ids", lambda: ["apagado", "igual", "velho", "so_aqui", "nunca_rodou"])
    for nome, dias in (("apagado", 2), ("igual", 2), ("velho", 8), ("so_aqui", 1)):
        (tmp_path / f"{nome}.json").write_text(json.dumps({"cobertura": {"pastas": 34953}}))
        os.utime(tmp_path / f"{nome}.json", (time.time() - dias * 86400,) * 2)
    monkeypatch.setattr(PV.sys, "stdin", io.StringIO(json.dumps({"apagado": 16594, "igual": 34953, "velho": 16594})))
    assert PV.main(["--sobrepostos"]) == 0 and capsys.readouterr().out == "apagado.json\n"
    assert PV.main(["--cobertura"]) == 0 and json.loads(capsys.readouterr().out)["igual"] == 34953
    remoto = (Path(PV.RAIZ) / "deploy/itcampo/replica/padroes_remoto.sh").read_text(encoding="utf-8")
    assert remoto.index("--sobrepostos") < remoto.index('--files-from="$HOME/jfn-replica/.devolver"')
