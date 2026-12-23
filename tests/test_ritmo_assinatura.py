"""Ritmo semanal da assinatura (16/11/2026): a conta tem de durar até a virada de sábado 19:00."""
import json
import time
from datetime import datetime

import pytest

from compliance_agent.llm import contingencia as C
from compliance_agent.llm import ritmo_assinatura as R

VOLTA = datetime(2026, 11, 21, 19, 0).timestamp()


def _bruto(pct, volta=VOLTA):
    iso = datetime.fromtimestamp(volta).astimezone().isoformat()
    return {"five_hour": {"utilization": 10.0, "resets_at": iso}, "seven_day": {"utilization": pct, "resets_at": iso}}


@pytest.fixture(autouse=True)
def _dados(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_CLAUDE_DADOS", str(tmp_path))
    monkeypatch.delenv("JFN_CLAUDE_CONTINGENCIA", raising=False)
    monkeypatch.setattr(C, "_uso", lambda: {})
    return tmp_path


def test_linha_cresce_do_piso_ao_alvo():
    assert R.linha(VOLTA, VOLTA - R.SEMANA_S) == pytest.approx(R.PISO)
    assert R.linha(VOLTA, VOLTA) == pytest.approx(R.ALVO_SEMANA)
    assert R.PISO < R.linha(VOLTA, VOLTA - R.SEMANA_S / 2) < R.ALVO_SEMANA


def test_niveis_pela_linha():
    agora = VOLTA - R.SEMANA_S / 2          # linha = 47,5
    m = lambda p: R.extrair(_bruto(p), agora)
    assert R.classificar(m(20), agora)["nivel"] == "normal"
    assert R.classificar(m(44), agora)["nivel"] == "economia"
    assert R.classificar(m(48), agora)["nivel"] == "contido"
    fora = VOLTA - 2 * 86400                # fora do dia da virada: teto duro 90
    assert R.classificar(R.extrair(_bruto(91), fora), fora)["nivel"] == "contido"


def test_medicao_velha_ou_ausente_nao_inventa_restricao():
    agora = VOLTA - R.SEMANA_S / 2
    assert R.classificar(None, agora)["nivel"] == "normal"
    velha = R.extrair(_bruto(99), agora - R.VALIDADE_S - 1)
    r = R.classificar(velha, agora)
    assert r["nivel"] == "normal" and r["medido"] is False


def test_medir_grava_so_numeros(_dados):
    r = R.medir(buscar=lambda: _bruto(45.0))
    salvo = json.loads((_dados / "claude_assinatura_uso.json").read_text())
    assert salvo["semana_pct"] == 45.0 and r["medido"] is True
    linha = json.loads((_dados / "claude_assinatura_uso.jsonl").read_text().splitlines()[-1])
    assert set(linha) == {"em", "sessao_pct", "semana_pct", "linha_pct", "nivel"}


def test_falha_de_rede_mantem_o_ultimo(_dados):
    R.medir(buscar=lambda: _bruto(30.0))
    def falha():
        raise OSError("rede")
    r = R.medir(buscar=falha)
    assert r["erro"] == "OSError" and r["semana_pct"] == 30.0


def test_contido_bloqueia_tudo_menos_canario(monkeypatch):
    monkeypatch.setattr(R, "nivel", lambda agora=None: {"nivel": "contido", "motivo": "m",
                                                        "reavaliar_em": "2026-11-16T18:30:00"})
    assert C.estado()["origem"] == "ritmo_semanal"
    assert C.motivo_bloqueio("canario") is None
    assert C.motivo_bloqueio("verificacao_opus")
    assert C.motivo_bloqueio("pericia_integral")


def test_economia_deixa_so_o_opus_que_confere(monkeypatch):
    monkeypatch.setattr(R, "nivel", lambda agora=None: {"nivel": "economia", "motivo": "m",
                                                        "reavaliar_em": "2026-11-16T18:30:00"})
    assert C.motivo_bloqueio("verificacao_opus") is None
    assert C.motivo_bloqueio("conferencia_opus") is None
    assert C.motivo_bloqueio("pericia_integral")


def test_normal_nao_ativa(monkeypatch):
    monkeypatch.setattr(R, "nivel", lambda agora=None: {"nivel": "normal", "reavaliar_em": "2026-11-16T18:30:00"})
    assert C.estado()["ativa"] is False


def test_dia_da_virada_libera_o_pesado_ate_100():
    """Dono 20/11/2026: pesado no sábado para usar toda a cota da semana antes da virada."""
    volta = datetime(2026, 11, 21, 19, 0).timestamp()          # sábado 19:00
    agora = datetime(2026, 11, 21, 9, 0).timestamp()           # sábado 09:00
    assert not R.dia_da_virada(volta, datetime(2026, 11, 20, 20, 0).timestamp())   # sexta à noite: ainda não
    m = {"medido_ts": agora, "semana_pct": 90.0, "semana_volta": R._iso(volta)}
    c = R.classificar(m, agora)
    assert c["nivel"] == "normal" and c["janela_final"] and c["linha_pct"] == 100.0
    m["semana_pct"] = 97.0
    assert R.classificar(m, agora)["nivel"] == "contido"                          # 09:00: teto 97
    tarde = datetime(2026, 11, 21, 17, 30).timestamp()                             # 17:30: os 3% guardados
    assert R.classificar(dict(m, medido_ts=tarde), tarde)["nivel"] == "normal"
    m["semana_pct"] = 100.0
    assert R.classificar(m, agora)["nivel"] == "contido"
    m.update(semana_pct=91.0, semana_volta=R._iso(agora + 3 * 86400))  # fora do sábado: teto 90 vale
    assert R.classificar(m, agora)["nivel"] == "contido"


def test_vespera_da_virada_motor_vai_ate_90():
    volta = datetime(2026, 11, 21, 19, 0).timestamp()
    sexta = datetime(2026, 11, 20, 12, 0).timestamp()
    m = {"medido_ts": sexta, "semana_pct": 82.0, "semana_volta": R._iso(volta)}
    assert R.classificar(m, sexta)["nivel"] in ("normal", "economia")
    m["semana_pct"] = 90.0
    assert R.classificar(m, sexta)["nivel"] == "contido"


def test_logo_apos_a_virada_a_faixa_de_economia_e_proporcional():
    """21/11: 1% usado logo após a virada (linha ~5%) caía em economia pela faixa fixa de 5 pontos."""
    agora = VOLTA - R.SEMANA_S + 3600       # 1 h depois da virada
    ln = R.linha(VOLTA, agora)
    assert ln < 10
    m = lambda p: R.extrair(_bruto(p), agora)
    assert R.classificar(m(1), agora)["nivel"] == "normal"
    assert R.classificar(m(ln - 0.3), agora)["nivel"] == "economia"
    assert R.classificar(m(ln + 0.5), agora)["nivel"] == "contido"


def test_429_respeita_o_retry_after_e_nao_renova_o_bloqueio(_dados, monkeypatch):
    """26/11/2026 (pré-mortem O9.0 etapa 2): o HTTPError da medição na VM-2 era 429 do `api/oauth/usage` (medido: 5
    chamadas em 5 s → 429 com retry-after 300). O ensaio media a cada ~2 s (antes/depois de cada job): cada nova
    tentativa caía dentro dos 300 s e o bloqueio nunca vencia — a porta do ritmo ficou fechada e 32 conferências do
    E12 foram adiadas. Agora o 429 grava até quando esperar e ninguém no nó chama o endpoint antes disso."""
    import email.message
    import urllib.error
    chamadas = []

    def limitado():
        chamadas.append(1)
        h = email.message.Message()
        h["retry-after"] = "300"
        raise urllib.error.HTTPError(R.URL, 429, "Too Many Requests", h, None)
    agora = [1_000_000.0]
    monkeypatch.setattr(R.time, "time", lambda: agora[0])
    assert R.medir(limitado)["erro"] == "HTTPError 429"
    agora[0] += 120
    r = R.medir(lambda: chamadas.append(1) or _bruto(10.0))
    assert len(chamadas) == 1 and r["erro"].startswith("HTTPError 429") and r["retry_ate"]   # não chamou
    agora[0] += 181
    assert "erro" not in R.medir(lambda: chamadas.append(1) or _bruto(10.0)) and len(chamadas) == 2


def test_http_erro_diz_o_codigo(_dados):
    import urllib.error

    def negado():
        raise urllib.error.HTTPError(R.URL, 401, "Unauthorized", {}, None)
    assert R.medir(negado)["erro"] == "HTTPError 401"


def test_liberacao_do_dono_vale_ate_a_virada_e_depois_some(monkeypatch):
    """27/11/2026: dono liberou até 100% nesta semana. Com 91% (acima do teto 90) o motor volta a andar; depois da data
    `ate` a regra de sempre volta sozinha; a liberação que chega pela medição (PG) vale nos outros nós."""
    monkeypatch.setattr(R, "liberacao_local", lambda: None)
    agora = VOLTA - 86400 * 1.0                                         # véspera
    m = {"medido_ts": agora, "semana_pct": 91.0, "semana_volta": R._iso(VOLTA)}
    assert R.classificar(m, agora)["nivel"] == "contido"
    lib = {"teto_pct": 100, "ate": R._iso(VOLTA)}
    assert R.classificar(dict(m, liberacao=lib), agora)["nivel"] != "contido"
    assert R.classificar(dict(m, semana_pct=100.0, liberacao=lib), agora)["nivel"] == "contido"   # 100% é 100%
    vencida = {"teto_pct": 100, "ate": R._iso(agora - 60)}
    assert R.classificar(dict(m, liberacao=vencida), agora)["nivel"] == "contido"


def test_faixa_do_dono_usa_ate_ela_e_viaja_pela_medicao(monkeypatch):
    """4/12/2026, dono: «não é pra baixar o teto da assinatura e sim ir fazendo até 85%». Teto e linha viram 85: no meio
    da semana a linha de ritmo (baixa) não segura antes; na véspera/virada (90/97) o motor para em 85; a liberação da
    semana não passa dela; a faixa que chega pela medição (PG) vale nos outros nós."""
    monkeypatch.setattr(R, "liberacao_local", lambda: None)
    monkeypatch.setattr(R, "teto_dono_local", lambda: None)
    dono = {"teto_pct": 85}
    meio = VOLTA - 86400 * 5.0                                          # meio da semana: linha bem abaixo de 85
    mm = {"medido_ts": meio, "semana_pct": 60.0, "semana_volta": R._iso(VOLTA)}
    assert R.classificar(mm, meio)["nivel"] == "contido"                # sem a faixa, o ritmo seguraria
    # 11/12/2026 (dono: «24/7 sem gastar toda a cota semanal»): a faixa é o ALVO da linha, não um teto plano — no
    # meio da semana a linha sobe em reta até 85 na virada, e 60% com 2/7 da semana ainda é contido
    c = R.classificar(dict(mm, teto_dono=dono), meio)
    assert c["nivel"] == "contido" and c["linha_pct"] == round(R.PISO + (85 - R.PISO) * 2 / 7, 1)
    agora = VOLTA - 86400 * 1.0                                         # véspera: teto 90
    m = {"medido_ts": agora, "semana_pct": 86.0, "semana_volta": R._iso(VOLTA)}
    assert R.classificar(m, agora)["nivel"] != "contido"
    assert R.classificar(dict(m, teto_dono=dono), agora)["nivel"] == "contido"
    lib = {"teto_pct": 100, "ate": R._iso(VOLTA)}
    assert R.classificar(dict(m, teto_dono=dono, liberacao=lib), agora)["nivel"] == "contido"
    final = VOLTA - 3600
    assert R.classificar(dict(m, medido_ts=final, teto_dono=dono), final)["nivel"] == "contido"
    monkeypatch.setattr(R, "teto_dono_local", lambda: dono)             # sem nada na medição: lê o arquivo local
    assert R.classificar(m, agora)["nivel"] == "contido"


def test_faixa_e_alvo_da_linha_e_trava_de_velocidade(monkeypatch):
    """11/12/2026: abaixo da linha, mas subindo 7 pontos/h com 28 h até a virada ⇒ ECONOMIA (volta sozinho quando a
    velocidade normaliza); a mesma medição sem rajada segue NORMAL."""
    monkeypatch.setattr(R, "liberacao_local", lambda: None)
    monkeypatch.setattr(R, "teto_dono_local", lambda: None)
    agora = VOLTA - 4 * 86400                                          # 3/7 da semana: linha ≈ 39 com alvo 80
    m = {"medido_ts": agora, "semana_pct": 30.0, "semana_volta": R._iso(VOLTA), "teto_dono": {"teto_pct": 80}}
    assert R.classificar(m, agora)["nivel"] == "normal"
    c = R.classificar(dict(m, ritmo_h=7.0), agora)
    assert c["nivel"] == "economia" and "pontos/h" in c["motivo"]
    assert R.classificar(dict(m, ritmo_h=0.8), agora)["nivel"] == "normal"


def test_ritmo_da_ultima_hora_usa_a_medicao_de_50_a_90_min():
    agora = VOLTA - 86400
    h = [{"em": R._iso(agora - 3600), "semana_pct": 51.0}, {"em": R._iso(agora - 600), "semana_pct": 57.0},
         {"em": R._iso(agora - 9000), "semana_pct": 40.0}]
    assert R.ritmo_da_ultima_hora(h, 58.0, agora) == 7.0
    assert R.ritmo_da_ultima_hora(h[1:2], 58.0, agora) is None


def test_freio_pausado_pelo_dono_so_ate_a_hora_e_no_maximo_6h(monkeypatch):
    """Dono 11/12/2026: pausa da trava de VELOCIDADE por interruptor com hora para acabar; faixa/teto seguem."""
    import time as _t
    from compliance_agent.fluxo import interruptores
    from compliance_agent.llm import ritmo_assinatura as R
    agora = _t.mktime(_t.strptime("2026-12-11T22:30", "%Y-%m-%dT%H:%M"))
    monkeypatch.setattr(interruptores, "ler", lambda chave, no, **k: ("2026-12-11T23:30", "interruptor global"))
    assert R.freio_pausado(agora) == "2026-12-11T23:30"
    assert R.freio_pausado(agora + 3601) is None                      # venceu
    monkeypatch.setattr(interruptores, "ler", lambda chave, no, **k: ("2026-12-12T08:00", "interruptor global"))
    assert R.freio_pausado(agora) is None                             # > 6 h à frente: recusa
    monkeypatch.setattr(interruptores, "ler", lambda chave, no, **k: (None, "padrão do código"))
    assert R.freio_pausado(agora) is None
    assert interruptores.normalizar("freio_pausado_ate", "2026-12-11T23:30") == "2026-12-11T23:30"


def test_liberacao_acima_da_faixa_passa_dela_ate_o_prazo(monkeypatch):
    """13/12/2026, dono: «soltar até 25%» com a faixa em 10. Sem a marca a liberação não passa da faixa (4/12); com
    `acima_da_faixa` teto e linha vão ao número dela até `ate`, sem faixa de economia antes; vencida, volta a regra."""
    monkeypatch.setattr(R, "liberacao_local", lambda: None)
    monkeypatch.setattr(R, "teto_dono_local", lambda: None)
    agora = VOLTA - 86400 * 6.0
    m = {"medido_ts": agora, "semana_pct": 19.0, "semana_volta": R._iso(VOLTA), "teto_dono": {"teto_pct": 10}}
    assert R.classificar(m, agora)["nivel"] == "contido"
    sem_marca = {"teto_pct": 25, "ate": R._iso(VOLTA)}
    assert R.classificar(dict(m, liberacao=sem_marca), agora)["nivel"] == "contido"
    lib = dict(sem_marca, acima_da_faixa=True)
    assert R.classificar(dict(m, liberacao=lib), agora)["nivel"] == "normal"
    assert R.classificar(dict(m, semana_pct=25.0, liberacao=lib), agora)["nivel"] == "contido"
    vencida = dict(lib, ate=R._iso(agora - 60))
    assert R.classificar(dict(m, liberacao=vencida), agora)["nivel"] == "contido"


def test_liberacao_com_inicio_gasta_em_linha_reta_ate_a_redefinicao(monkeypatch):
    """21/12/2026, dono: «gastar toda cota em ritmo até 24/12 às 19:30 porque temos uma redefinição». Sem `de`/`pct_de` a
    velocidade mirava a virada do endpoint (26/12) e a cota sobrava em 24/12; com eles a linha é a reta até o prazo."""
    monkeypatch.setattr(R, "liberacao_local", lambda: None)
    monkeypatch.setattr(R, "teto_dono_local", lambda: None)
    monkeypatch.setattr(R, "freio_pausado", lambda *a, **k: None)
    ate = VOLTA - 2 * 86400
    de = ate - 74 * 3600
    lib = {"teto_pct": 100, "ate": R._iso(ate), "acima_da_faixa": True, "de": R._iso(de), "pct_de": 18}

    def nivel(pct, t, ritmo=None, l=lib):
        m = {"medido_ts": t, "semana_pct": pct, "semana_volta": R._iso(VOLTA), "teto_dono": {"teto_pct": 95},
             "ritmo_h": ritmo, "liberacao": l}
        return R.classificar(m, t)
    meio = de + 36 * 3600                                                # metade da reta: 18 + 41 + 1 = 60
    assert nivel(59.0, meio)["nivel"] == "normal" and nivel(59.0, meio)["linha_pct"] == 60.0
    assert nivel(61.0, meio)["nivel"] == "contido"                       # adiantado: espera a linha
    assert nivel(98.0, ate - 3600)["nivel"] == "normal"                  # nas 2 h finais, tudo
    assert nivel(40.0, meio, ritmo=3.0)["nivel"] == "normal"             # atrasado: pode recuperar (2 × 60/38 h)
    assert nivel(40.0, meio, ritmo=5.0)["nivel"] == "normal"             # 22/12: 24 min parados com 12 pontos de atraso
    assert nivel(58.0, meio, ritmo=5.0)["nivel"] == "economia"           # perto da linha, a folga de sempre
    assert nivel(40.0, meio, ritmo=9.0)["nivel"] == "economia"           # rajada segue contida
    solto = dict(lib, sem_freio=True)                                    # 22/12: «pode soltar todo o ritmo até 98%»
    assert nivel(40.0, meio, ritmo=9.0, l=solto)["nivel"] == "normal"
    assert nivel(100.0, meio, ritmo=9.0, l=solto)["nivel"] == "contido"  # o teto segue parando
    sem = {k: v for k, v in lib.items() if k not in ("de", "pct_de")}
    assert nivel(61.0, meio, l=sem)["nivel"] == "normal"                 # liberação antiga: como antes
