"""Saúde do it-campo (11/12/2026): GPU travada 27 h sem aviso e reinício forçado verificado só à mão."""
import json
import time
from datetime import datetime

from tools import itcampo_saude as s

AGORA = time.time()
T = datetime.fromtimestamp(AGORA - 60).strftime("%Y-%m-%d %H:%M:%S")
BOM = {"t": T, "ok": True, "boot": "2026-12-11 00:29:24", "gpu_responde": True, "tdr_24h": 0, "tdr_recuperou_24h": 0,
       "discos": [{"nome": "NVMe", "saude": "Healthy"}], "volumes": [{"letra": "C", "rotulo": "Acer", "saude": "Healthy"}],
       "integridade": {"boot": "2026-12-11 00:29:24", "ok": True, "falhas": []}}


def chaves(est):
    return {p["chave"] for p in s.avaliar(est, AGORA)}


def test_saudavel_nao_abre_item():
    assert s.avaliar(BOM, AGORA) == []


def test_gpu_travada_e_tdr_sem_recuperacao():          # controle positivo: o caso real de 09–11/12
    est = {**BOM, "gpu_responde": False, "nvsmi_presos": 3, "tdr_24h": 2}
    assert {"gpu", "tdr"} <= chaves(est)


def test_tdr_recuperado_nao_e_problema():
    assert "tdr" not in chaves({**BOM, "tdr_24h": 1, "tdr_recuperou_24h": 1})


def test_inacessivel_e_indisponivel_nao_saudavel():
    assert chaves({"t": T, "ok": False, "erro": "TimeoutExpired"}) == {"inacessivel"}


def test_sem_medida_ou_velha_e_sensor_cego():
    assert chaves(None) == {"sensor"}
    velho = datetime.fromtimestamp(AGORA - 2 * 3600).strftime("%Y-%m-%d %H:%M:%S")
    assert chaves({**BOM, "t": velho}) == {"sensor"}


def test_boot_novo_sem_verificacao_fica_pendente():
    est = {**BOM, "boot": "2026-12-12 08:00:00", "queda_nao_limpa": True}
    assert "integridade:pendente" in chaves(est)
    assert "QUEDA" in s.avaliar(est, AGORA)[0]["titulo"]


def test_falhas_de_integridade_viram_itens():
    est = {**BOM, "integridade": {**BOM["integridade"], "falhas": ["db /home/iterj/x.db: malformed"]}}
    assert "integridade:db /home/iterj/x.db" in chaves(est)


def test_ler_integridade():
    saida = "ntfs|C|NoErrorsFound\nntfs|F|ScanNeeded\next4|0\ndb|/a.db|ok\ndb|/b.db|*** in database main ***\ngit|/r|ok\n"
    r = s.ler_integridade(saida)
    assert r["verificados"] == 6
    assert len(r["falhas"]) == 2 and r["falhas"][0].startswith("ntfs F")


def test_precisa_verificar_uma_vez_por_boot_e_tentativas_limitadas():
    b = "2026-12-11 00:29:24"
    assert s.precisa_verificar(None, b)
    assert not s.precisa_verificar({"boot": b, "ok": True}, b)
    assert s.precisa_verificar({"boot": "2026-12-09 07:34:25", "ok": True}, b)
    assert s.precisa_verificar({"boot": b, "ok": False, "tentativas": 2}, b)
    assert not s.precisa_verificar({"boot": b, "ok": False, "tentativas": 3}, b)   # sem laço eterno


def test_sensor_da_automelhoria(tmp_path):
    from tools.automelhoria_geral import sensor_itcampo
    arq = tmp_path / "itcampo_saude.json"
    arq.write_text(json.dumps({**BOM, "gpu_responde": False}), encoding="utf-8")
    itens = sensor_itcampo(arq, AGORA)
    assert [i["assinatura"] for i in itens] == ["itcampo:gpu"]
    assert sensor_itcampo(tmp_path / "nao_existe.json", AGORA)[0]["assinatura"] == "itcampo:sensor"


def test_gpu_que_some_dentro_do_wsl_vira_item_com_remedio():
    """11/12/2026: driver trocado com o WSL rodando — Windows ok, NVML do WSL falhando, OCR com CUDA 999."""
    itens = s.avaliar({**BOM, "gpu_wsl": "falha"}, AGORA)
    assert [i["chave"] for i in itens] == ["gpu_wsl"] and "wsl --shutdown" in itens[0]["acao_humana"]
    assert s.avaliar({**BOM, "gpu_wsl": "nao_medido"}, AGORA) == []     # não medido não vira alarme
    assert "gpu_wsl" not in chaves({**BOM, "gpu_responde": False, "gpu_wsl": "falha"})   # GPU travada já é o item «gpu»


def test_wsl_congelado_vira_item_e_remedio_so_na_segunda_passada():
    """13/12/2026: WSL congelado 8 h com o Windows de pé; a sonda estourava o prazo e virava «não medido» (calado)."""
    itens = s.avaliar({**BOM, "gpu_wsl": "sem_resposta", "wsl_mudo": 1}, AGORA)
    assert [i["chave"] for i in itens] == ["wsl"]
    assert not s.deve_religar_wsl(1, None, AGORA)                       # uma passada muda pode ser carga
    assert s.deve_religar_wsl(2, None, AGORA)
    ha_1h = s.datetime.fromtimestamp(AGORA - 3600).strftime("%Y-%m-%d %H:%M:%S")
    ha_3h = s.datetime.fromtimestamp(AGORA - 3 * 3600).strftime("%Y-%m-%d %H:%M:%S")
    assert not s.deve_religar_wsl(5, ha_1h, AGORA)                      # remédio recente não repete (sem laço)
    assert s.deve_religar_wsl(9, ha_3h, AGORA)


def test_estouro_de_prazo_no_wsl_nao_e_nao_medido(monkeypatch):
    def estoura(*a, **k):
        raise s.subprocess.TimeoutExpired("ssh", 60)
    monkeypatch.setattr(s, "_ssh", estoura)
    assert s.sondar_gpu_wsl() == "sem_resposta"


def test_c_quase_cheio_vira_item_e_com_folga_nao():       # 21/12/2026: C: a 0 byte, WSL em erro de E/S, sem aviso
    def com(gb):
        return {**BOM, "volumes": [{"letra": "C", "rotulo": "Acer", "saude": "Healthy", "livre_gb": gb}]}
    assert "disco_c_cheio" in chaves(com(0.0)) and "disco_c_cheio" not in chaves(com(120.0))


def test_memoria_fragmentada_e_abas_orfas_abrem_item():          # os números medidos em 22/12/2026, antes e depois
    ruim = {"falhas_1h": 42, "abas_orfas": 7, "pressao": 16.4, "reserva_kb": 45056}
    bom = {"falhas_1h": 0, "abas_orfas": 0, "pressao": 1.2, "reserva_kb": 786432}
    assert {"memoria_wsl", "abas_orfas"} <= chaves({**BOM, "memoria_wsl": ruim})
    assert chaves({**BOM, "memoria_wsl": bom}) == set() == chaves({**BOM, "memoria_wsl": None})


def test_windows_sem_memoria_vira_problema():
    """22/12/2026: WSL com 25 dos 31,4 GB; Windows com 0,8 GB livres e 35 GB de paginação no C:."""
    assert "memoria_windows" in chaves({**BOM, "ram_livre_gb": 0.8, "paginacao_gb": 35.5})
    assert "memoria_windows" in chaves({**BOM, "ram_livre_gb": 5.0, "paginacao_gb": 35.5})
    assert chaves({**BOM, "ram_livre_gb": 5.0, "paginacao_gb": 9.0}) == set()


def test_servico_no_teto_ou_disco_disputado_abre_item():         # 29/12/2026: leitor de OCR a 500 MB/s no SSD, sem aviso
    bom = {"falhas_1h": 0, "abas_orfas": 0, "pressao": 1.2, "reserva_kb": 786432, "espera_disco": 12.0, "no_teto": ""}
    assert "disco_disputado" not in chaves({**BOM, "memoria_wsl": bom})
    assert "disco_disputado" in chaves({**BOM, "memoria_wsl": {**bom, "no_teto": "jfn-ppocrv6"}})
    assert "disco_disputado" in chaves({**BOM, "memoria_wsl": {**bom, "espera_disco": 48.0}})


def test_pausa_so_mede_nao_verifica_nem_derruba_o_linux(monkeypatch, tmp_path):
    """02/01/2027: o Linux estava sendo importado do HD2 e a rotina varreu o mesmo disco; na 2ª passada mandaria `wsl --shutdown`."""
    import json as _j
    from tools import itcampo_saude as S
    monkeypatch.setattr(S, "ESTADO", tmp_path / "e.json"); monkeypatch.setattr(S, "HIST", tmp_path / "h.jsonl")
    (tmp_path / "e.json").write_text(_j.dumps({"wsl_mudo": 5, "integridade": {"boot": "antigo", "ok": True}}))
    monkeypatch.setattr(S, "_ps", lambda c, prazo=0: type("R", (), {"stdout": _j.dumps({"boot": "2027-01-02 07:32:05", "pausa": True, "gpu_responde": True})})())
    proibido = lambda *a, **k: (_ for _ in ()).throw(AssertionError("não podia"))
    for f in ("sondar_gpu_wsl", "sondar_memoria_wsl", "verificar_integridade", "religar_wsl", "reconferir"):
        monkeypatch.setattr(S, f, proibido)
    monkeypatch.setattr(S.sys if hasattr(S, "sys") else __import__("sys"), "argv", ["x"])
    assert S.main() == 0
    e = _j.loads((tmp_path / "e.json").read_text())
    assert (e["wsl_mudo"], e["integridade"]["boot"]) == (0, "antigo")          # saiu a pausa, o boot novo ainda será verificado
    assert not [p for p in S.avaliar(e) if p["chave"].startswith("integridade")]
