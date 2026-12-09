"""27/11/2026 (dono: «não há margem nenhuma para erros de confiabilidade»): competência da folha do Estado só é
COMPLETA com todas as páginas de todos os cargos lidas e o total batendo com o da API; senão não ganha o marcador
ok_ e é refeita — o casador de benefícios só lê competência marcada."""
import gzip
import json

from tools import folha_estado_historico as H


def _api(monkeypatch, total_api, erro_no_cargo=None, linhas_por_cargo=3, sem_cargo=0):
    def get(_c, params):
        if "codTipoVinculo" in params:                    # pensão: 2 sem cargo (entram) + 1 com cargo (já veio)
            regs = [{"nomeServidor": f"PENS{k}", "cpf": "", "orgao": "RIOPREVIDENCIA PENSÕES", "funcaoCargo": None,
                     "vinculo": "PENSÃO", "totalVantagens": 10.0} for k in range(sem_cargo)]
            regs.append({"nomeServidor": "DUP", "funcaoCargo": "ASSESSOR", "vinculo": "PENSÃO"})
            return {"remuneracoes": regs, "totalPages": 1}
        if "codCargo" not in params:
            return {"totalElements": total_api}
        if params["codCargo"] == erro_no_cargo:
            return None
        regs = [{"nomeServidor": f"P{params['codCargo']}{k}", "cpf": "***.456.789-**", "orgao": "SEEDUC",
                 "funcaoCargo": "ASSESSOR", "vinculo": "CARGO COMISSAO", "totalVantagens": 1000.0} for k in range(linhas_por_cargo)]
        return {"remuneracoes": regs, "totalPages": 1}
    monkeypatch.setattr(H.F, "_get", get)
    monkeypatch.setattr(H.F, "_cargos", lambda c: [1, 2])
    monkeypatch.setattr(H, "pensoes", lambda c: [22])
    monkeypatch.setattr(H, "PAUSA", 0)
    monkeypatch.setattr(H, "ESPERA_PAGINA_S", 0)


def test_pagina_com_erro_nao_marca(tmp_path, monkeypatch):
    _api(monkeypatch, 6, erro_no_cargo=2)
    r = H.competencia(tmp_path, "2020-01")
    assert "erro" in r and not (tmp_path / "ok_2020-01").exists()


def test_total_da_api_diferente_nao_marca(tmp_path, monkeypatch):
    _api(monkeypatch, 100)                                # API diz 100, a partição trouxe 6
    r = H.competencia(tmp_path, "2020-01")
    assert "erro" in r and r["diferenca_api"] == 94 and not (tmp_path / "ok_2020-01").exists()


def test_competencia_integra_marca_e_nao_e_refeita(tmp_path, monkeypatch):
    _api(monkeypatch, 6)
    r = H.competencia(tmp_path, "2020-01")
    assert "erro" not in r and r["linhas"] == 6 and (tmp_path / "ok_2020-01").exists()
    linha = json.loads(gzip.open(tmp_path / "gesperj_2020-01.jsonl.gz", "rt").readline())
    assert linha["cpf"] == "XX456789XXX"                  # a máscara no formato da casa (janela 4–9)
    monkeypatch.setattr(H.F, "_get", lambda *a: (_ for _ in ()).throw(AssertionError("refez mês completo")))
    assert H.competencia(tmp_path, "2020-01")["linhas"] == 6


def test_segunda_instancia_nao_grava_por_cima(tmp_path, monkeypatch, capsys):
    """27/11/2026: duas execuções gravaram os mesmos arquivos de mês após o reboot da VM-1."""
    import fcntl
    _api(monkeypatch, 6)
    tmp_path.mkdir(exist_ok=True)
    trava = open(tmp_path / ".lock", "w")
    fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)                  # a "outra" execução
    assert H.main([str(tmp_path), "--de", "2020-01", "--ate", "2020-01"]) == 1
    assert "OUTRA EXECUÇÃO" in capsys.readouterr().out and not (tmp_path / "gesperj_2020-01.jsonl.gz").exists()


def test_incompleta_nao_imprime_ok(tmp_path, monkeypatch, capsys):
    _api(monkeypatch, 100)                                             # total da API diverge ⇒ incompleta
    assert H.main([str(tmp_path), "--de", "2020-01", "--ate", "2020-01"]) == 1
    assert "folha_estado_historico: INCOMPLETO" in capsys.readouterr().out


def test_pensionista_sem_cargo_entra_pela_particao_de_vinculo(tmp_path, monkeypatch):
    """4/12/2026: a partição por cargo nunca alcança pensionista (sem cargo) — 2020-01 ficava 408.363/512.527 e
    era refeita para sempre. Controle negativo: a linha COM cargo da partição de pensão não duplica."""
    _api(monkeypatch, 8, sem_cargo=2)
    r = H.competencia(tmp_path, "2020-01")
    assert "erro" not in r and r["linhas"] == 8 and r["sem_cargo"] == 2 and (tmp_path / "ok_2020-01").exists()


def test_sem_lista_de_pensoes_nao_coleta(tmp_path, monkeypatch):
    _api(monkeypatch, 6)
    monkeypatch.setattr(H, "pensoes", lambda c: [])
    assert "pensões" in H.competencia(tmp_path, "2020-01")["erro"]


def test_pagina_que_falha_e_volta_nao_derruba_a_competencia(tmp_path, monkeypatch):
    """5/12/2026: ~470 de ~1.500 páginas por mês falhavam à noite (4 tentativas curtas do `_get`) e a competência era
    refeita do zero a cada rodada — 0/83 em 8 dias. Página que falha e volta = página lida."""
    _api(monkeypatch, 6)
    original, falhas = H.F._get, {"n": 0}

    def instavel(c, params):
        if params.get("codCargo") == 2 and falhas["n"] < 2:
            falhas["n"] += 1
            return None
        return original(c, params)
    monkeypatch.setattr(H.F, "_get", instavel)
    r = H.competencia(tmp_path, "2020-01")
    assert "erro" not in r and r["linhas"] == 6 and (tmp_path / "ok_2020-01").exists()


def test_pagina_que_falha_e_retomada_no_fim_e_o_mes_fecha(tmp_path, monkeypatch):
    """9/12/2026: 0/83 competências em 13 dias — cada mês tem ~11 mil páginas e 1–2 falhavam; a falha cortava o RESTO
    da partição (≈6 mil linhas a menos) e o mês inteiro era refeito do zero (~3 h). Agora a página que falhou é
    retomada dali ao fim da passada; só o que segue falhando reprova o mês."""
    _api(monkeypatch, 6)
    get_ok = H.F._get
    falhas = {"n": 0}

    def get(c, params):
        if params.get("codCargo") == 2 and falhas["n"] < H.RODADAS_PAGINA:   # a passada principal esgota as rodadas
            falhas["n"] += 1
            return None
        return get_ok(c, params)
    monkeypatch.setattr(H.F, "_get", get)
    r = H.competencia(tmp_path, "2020-01")
    assert "erro" not in r and r["linhas"] == 6 and r["retomadas"] == 1 and (tmp_path / "ok_2020-01").exists()
