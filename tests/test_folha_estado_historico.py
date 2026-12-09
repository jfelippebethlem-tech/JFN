"""27/11/2026 (dono: «não há margem nenhuma para erros de confiabilidade»): competência da folha do Estado só é
COMPLETA com todas as partições lidas, todo CPF desconhecido consultado e a soma das linhas brutas batendo com o total
da API; senão não ganha o marcador ok_ e é refeita — o casador de benefícios só lê competência marcada.
9/12/2026: a paginação JSON da API é quebrada (0/83 em 13 dias); o backfill passou ao CSV por partição."""
import gzip
import json

from tools import folha_estado_historico as H


def _linha(ident, nome, cargo="ASSESSOR", vinculo="CARGO COMISSAO"):
    return ["01/2020", "Mensal", "SEEDUC", ident, nome, vinculo, cargo, "", "", "", "40h", "", "1.000,00", "0,00",
            "1.000,00", "GAB"]


def _api(monkeypatch, total_api, csv_falha=None, cpf=None, sem_cargo=0):
    consultas = []

    def csv_(_c, ano, mes, filtro):
        if csv_falha is not None and filtro.get("codCargo") == csv_falha:
            return None
        if "codTipoVinculo" in filtro:        # pensão: sem cargo (entra) + 1 com cargo (já veio na partição de cargo)
            return [_linha(f"9{k}", f"PENS{k}", cargo="", vinculo="PENSÃO") for k in range(sem_cargo)] + \
                [_linha("11", "P1-0")]
        k = filtro["codCargo"]
        return [_linha(f"{k}1", f"P{k}-0"), _linha(f"{k}2", f"P{k}-1"), _linha(f"{k}3", f"P{k}-2")]

    def cpf_api(_c, ano, mes, ident, nome):
        consultas.append(ident)
        return (cpf or {}).get(ident, ("XX456789XXX", f"{ident}-1"))
    monkeypatch.setattr(H.F, "_csv", csv_)
    monkeypatch.setattr(H.F, "_cpf_api", cpf_api)
    monkeypatch.setattr(H.F, "_total_api", lambda c, a, m: total_api)
    monkeypatch.setattr(H.F, "_cargos", lambda c: [1, 2])
    monkeypatch.setattr(H.F, "_vinculos_sem_cargo", lambda c: [22])
    monkeypatch.setattr(H, "PAUSA", 0)
    return consultas


def test_particao_sem_resposta_nao_marca(tmp_path, monkeypatch):
    _api(monkeypatch, 6, csv_falha=2)
    r = H.competencia(tmp_path, "2020-01", {})
    assert "erro" in r and not (tmp_path / "ok_2020-01").exists()


def test_soma_das_brutas_diferente_do_total_nao_marca(tmp_path, monkeypatch):
    _api(monkeypatch, 100)                                # API diz 100, as partições somam 6
    r = H.competencia(tmp_path, "2020-01", {})
    assert "erro" in r and r["diferenca_api"] == 94 and not (tmp_path / "ok_2020-01").exists()


def test_competencia_integra_marca_grava_distinta_e_nao_e_refeita(tmp_path, monkeypatch):
    _api(monkeypatch, 6)                                  # 3 linhas por cargo
    r = H.competencia(tmp_path, "2020-01", {})
    assert "erro" not in r and r["linhas"] == 6 and (tmp_path / "ok_2020-01").exists()
    linha = json.loads(gzip.open(tmp_path / "gesperj_2020-01.jsonl.gz", "rt").readline())
    assert linha["cpf"] == "XX456789XXX" and linha["bruta"] == 1000.0
    monkeypatch.setattr(H.F, "_csv", lambda *a: (_ for _ in ()).throw(AssertionError("refez mês completo")))
    assert H.competencia(tmp_path, "2020-01", {})["linhas"] == 6


def test_cpf_do_mapa_nao_e_consultado_e_consulta_sem_resposta_nao_marca(tmp_path, monkeypatch):
    consultas = _api(monkeypatch, 6)
    mapa = {("11", "P1-0"): ("XX000001XXX", "11-1")}
    H.competencia(tmp_path, "2020-01", mapa)
    assert "11" not in consultas and ("12", "P1-1") in mapa             # consultado entra no mapa
    monkeypatch.setattr(H.F, "_cpf_api", lambda *a: None)
    r = H.competencia(tmp_path, "2020-02", {})
    assert "erro" in r and not (tmp_path / "ok_2020-02").exists()


def test_pensionista_sem_cargo_entra_pela_particao_de_vinculo(tmp_path, monkeypatch):
    """Controle negativo: a linha COM cargo da partição de vínculo não duplica."""
    _api(monkeypatch, 8, sem_cargo=2)
    r = H.competencia(tmp_path, "2020-01", {})
    assert "erro" not in r and r["linhas"] == 8 and (tmp_path / "ok_2020-01").exists()


def test_segunda_instancia_nao_grava_por_cima(tmp_path, monkeypatch, capsys):
    """27/11/2026: duas execuções gravaram os mesmos arquivos de mês após o reboot da VM-1."""
    import fcntl
    _api(monkeypatch, 6)
    trava = open(tmp_path / ".lock", "w")
    fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)                  # a "outra" execução
    assert H.main([str(tmp_path), "--de", "2020-01", "--ate", "2020-01"]) == 1
    assert "OUTRA EXECUÇÃO" in capsys.readouterr().out and not (tmp_path / "gesperj_2020-01.jsonl.gz").exists()


def test_incompleta_nao_imprime_ok_e_o_mapa_fica_salvo(tmp_path, monkeypatch, capsys):
    _api(monkeypatch, 100)
    monkeypatch.setattr(H, "carregar_mapa", lambda d: {})
    assert H.main([str(tmp_path), "--de", "2020-01", "--ate", "2020-01"]) == 1
    assert "folha_estado_historico: INCOMPLETO" in capsys.readouterr().out
    salvo = json.load(gzip.open(tmp_path / "cpf_por_id.json.gz", "rt"))
    assert salvo["12|P1-1"] == ["XX456789XXX", "12-1"]


def test_particao_com_copias_nao_marca_mesmo_com_a_soma_batendo(tmp_path, monkeypatch):
    """9/12/2026: acima de 1.000 linhas a API troca as que faltam por cópias — o total bate e faltam pessoas."""
    _api(monkeypatch, 6)
    orig = H.F._csv

    def com_copia(c, a, m, f):
        r = orig(c, a, m, f)
        if f.get("codCargo") == 2:
            r[-1] = r[0]                                   # a última linha virou cópia da primeira
        return r
    monkeypatch.setattr(H.F, "_csv", com_copia)
    r = H.competencia(tmp_path, "2020-01", {})
    assert "1.000" in r["erro"] and not (tmp_path / "ok_2020-01").exists()
