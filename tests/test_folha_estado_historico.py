"""27/11/2026 (dono: «não há margem nenhuma para erros de confiabilidade»): competência da folha do Estado só é
COMPLETA com todas as partições inteiras (folha_estado.ler) e todo CPF desconhecido consultado; senão não ganha o
marcador ok_ e é refeita — o casador de benefícios só lê competência marcada."""
import gzip
import json

from tools import folha_estado_historico as H


def _linha(ident, nome, cargo="ASSESSOR", vinculo="CARGO COMISSAO"):
    return ["01/2020", "Mensal", "SEEDUC", ident, nome, vinculo, cargo, "", "", "", "40h", "", "1.000,00", "0,00",
            "1.000,00", "GAB"]


def _api(monkeypatch, soma_bate=True, falha=None, cpf=None):
    consultas = []

    def ler(_c, ano, mes, filtro, n, mapa):
        k = filtro["empCodigo"]
        return None if k == falha else [_linha(f"{k}{i}", f"P{k}-{i - 1}") for i in (1, 2, 3)]

    def cpf_api(_c, ano, mes, ident, nome):
        consultas.append(ident)
        return (cpf or {}).get(ident, ("XX456789XXX", f"{ident}-1"))
    monkeypatch.setattr(H.F, "ler", ler)
    monkeypatch.setattr(H.F, "_cpf_api", cpf_api)
    monkeypatch.setattr(H.F, "particoes", lambda c, a, m: {f"e{k}/0": ({"empCodigo": k}, 3) for k in (1, 2)} if soma_bate else None)
    monkeypatch.setattr(H.F, "_contar", lambda *a: None)
    monkeypatch.setattr(H, "PAUSA", 0)
    return consultas


def test_particao_sem_resposta_nao_marca(tmp_path, monkeypatch):
    _api(monkeypatch, falha=2)
    r = H.competencia(tmp_path, "2020-01", {})
    assert "erro" in r and not (tmp_path / "ok_2020-01").exists()


def test_soma_dos_orgaos_diferente_do_total_nao_marca(tmp_path, monkeypatch):
    _api(monkeypatch, soma_bate=False)
    assert "erro" in H.competencia(tmp_path, "2020-01", {}) and not (tmp_path / "ok_2020-01").exists()


def test_competencia_integra_marca_grava_distinta_e_nao_e_refeita(tmp_path, monkeypatch):
    _api(monkeypatch)                                  # 3 linhas por cargo
    r = H.competencia(tmp_path, "2020-01", {})
    assert "erro" not in r and r["linhas"] == 6 and (tmp_path / "ok_2020-01").exists()
    linha = json.loads(gzip.open(tmp_path / "gesperj_2020-01.jsonl.gz", "rt").readline())
    assert linha["cpf"] == "XX456789XXX" and linha["bruta"] == 1000.0
    monkeypatch.setattr(H.F, "ler", lambda *a: (_ for _ in ()).throw(AssertionError("refez mês completo")))
    assert H.competencia(tmp_path, "2020-01", {})["linhas"] == 6


def test_cpf_do_mapa_nao_e_consultado_e_consulta_sem_resposta_nao_marca(tmp_path, monkeypatch):
    consultas = _api(monkeypatch)
    mapa = {("11", "P1-0"): ("XX000001XXX", "11-1")}
    H.competencia(tmp_path, "2020-01", mapa)
    assert "11" not in consultas and ("12", "P1-1") in mapa             # consultado entra no mapa
    monkeypatch.setattr(H.F, "_cpf_api", lambda *a: None)
    r = H.competencia(tmp_path, "2020-02", {})
    assert "erro" in r and not (tmp_path / "ok_2020-02").exists()


def test_segunda_instancia_nao_grava_por_cima(tmp_path, monkeypatch, capsys):
    """27/11/2026: duas execuções gravaram os mesmos arquivos de mês após o reboot da VM-1."""
    import fcntl
    _api(monkeypatch)
    trava = open(tmp_path / ".lock", "w")
    fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)                  # a "outra" execução
    assert H.main([str(tmp_path), "--de", "2020-01", "--ate", "2020-01"]) == 75   # espera conhecida
    assert "OUTRA EXECUÇÃO" in capsys.readouterr().out and not (tmp_path / "gesperj_2020-01.jsonl.gz").exists()


def test_incompleta_nao_imprime_ok_e_o_mapa_fica_salvo(tmp_path, monkeypatch, capsys):
    _api(monkeypatch, falha=2)
    monkeypatch.setattr(H, "carregar_mapa", lambda d: {})
    assert H.main([str(tmp_path), "--de", "2020-01", "--ate", "2020-01"]) == 1
    assert "folha_estado_historico: INCOMPLETO" in capsys.readouterr().out
    salvo = json.load(gzip.open(tmp_path / "cpf_por_id.json.gz", "rt"))
    assert salvo["12|P1-1"] == ["XX456789XXX", "12-1"]


def test_uma_pessoa_sem_resposta_com_a_api_no_ar_nao_descarta_o_mes(tmp_path, monkeypatch):
    """23/12/2026: 20 meses (290 mil linhas cada) refeitos a cada hora por UMA consulta de CPF que a API não responde."""
    _api(monkeypatch, cpf={"12": None})
    monkeypatch.setattr(H.F, "_contar", lambda *a: 6)
    mapa = {}
    r = H.competencia(tmp_path, "2020-01", mapa)
    assert "erro" not in r and (r["linhas"], r["sem_resposta"], r["sem_cpf"]) == (6, 1, 1)
    assert ("12", "P1-1") not in mapa                                   # não vira «consultado»: outro mês pergunta de novo
    linhas = [json.loads(x) for x in gzip.open(tmp_path / "gesperj_2020-01.jsonl.gz", "rt")]
    assert [x["cpf"] for x in linhas if x["nome"] == "P1-1"] == [""]
    monkeypatch.setattr(H, "MAX_SEM_RESPOSTA", 0)                        # muita gente muda = API doente: não marca
    assert "erro" in H.competencia(tmp_path, "2020-02", {}) and not (tmp_path / "ok_2020-02").exists()


def test_so_a_ultima_competencia_pode_esperar_a_publicacao(tmp_path, monkeypatch, capsys):
    """1º/01/2027: 12/2026 ainda não publicada deu cinco falhas e foi à quarentena."""
    from datetime import date
    h = date.today()
    ultima = f"{h.year - 1:04d}-12" if h.month == 1 else f"{h.year:04d}-{h.month - 1:02d}"
    _api(monkeypatch, soma_bate=False)
    assert H.main([str(tmp_path), "--de", ultima]) == 0 and f"aguarda publicação=['{ultima}']" in capsys.readouterr().out
    assert H.main([str(tmp_path), "--de", "2020-01", "--ate", "2020-01"]) == 1
