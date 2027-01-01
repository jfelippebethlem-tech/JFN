"""Catraca: rotina com `so_rc` (só o código de saída) não pode nascer; o número só cai. 29/12/2026: três rotinas saíam
«feitas» sem trazer dado por 7 dias (Guias de Devolução, folha, sócios). E os roteiros que ganharam linha final de
efeito continuam imprimindo o que o `log_contem` procura."""
import re
import subprocess
from pathlib import Path

from compliance_agent.fluxo.grafo import carregar

RAIZ = Path(__file__).resolve().parents[1]
TETO_SO_RC = 81          # baixar junto ao declarar efeito; nunca subir


def test_rotina_nova_nao_nasce_so_rc():
    g = carregar(str(RAIZ / "config" / "fluxo.yaml"))
    fracas = sorted(r for r, v in g.rotinas.items() if not (v.efeito.arquivo or v.efeito.log_contem))
    assert len(fracas) <= TETO_SO_RC, f"{len(fracas)} rotinas sem prova de resultado (teto {TETO_SO_RC}): declare log_contem ou arquivo"
    assert len(fracas) == TETO_SO_RC, f"caiu para {len(fracas)}: baixe TETO_SO_RC"


def test_resumo_de_etapas_casa_o_efeito_e_reprova_a_etapa_quebrada(tmp_path):
    g = carregar(str(RAIZ / "config" / "fluxo.yaml"))
    rx = g.rotinas["cruzador"].efeito.log_contem

    def rodar(rc: int) -> str:
        log = tmp_path / f"{rc}.log"
        log.write_text("[2026-12-28 23:00:00] antiga rc=1\n", encoding="utf-8")       # rodada anterior não conta
        corpo = (f'. "{RAIZ}/tools/lib/resumo_etapas.sh"; LOG="{log}"; resumo_etapas cruzador "$LOG"\n'
                 f'echo "[x] a rc=0" >>"$LOG"; echo "[x] b rc=124" >>"$LOG"; echo "[x] c rc={rc}" >>"$LOG"')
        return subprocess.run(["bash", "-c", corpo], capture_output=True, text=True, check=True).stdout

    assert re.search(rx, rodar(0))
    assert not re.search(rx, rodar(1))


def test_efeito_da_corrente_reprova_rodada_so_de_falha():
    rx = carregar(str(RAIZ / "config" / "fluxo.yaml")).rotinas["texto_corrente_vm3"].efeito.log_contem
    assert re.search(rx, '{"presos": 1, "quebrados": 1, "feito": 685}')
    assert re.search(rx, '{"presos": 0, "quebrados": 0}')                                   # fila vazia
    assert not re.search(rx, '{"presos": 0, "quebrados": 0, "quarentena": 40, "fila": 3}')


def test_aviso_de_sucesso_nao_vira_item_da_automelhoria():
    import time

    from tools.automelhoria_geral import avaliar_avisos
    agora = time.strftime("%Y-%m-%d %H:%M:%S")
    def linha(origem, inicio):
        return {"t": agora, "origem": origem, "inicio": inicio}
    ok = [linha("zelador", "🗄️ Zelador vm2 — OK (aplicar)\nDisco 50% → 49%"),
          linha("update-hermes-safe", "✅ Hermes atualizado com sucesso (a → b)")]
    assert avaliar_avisos(ok, {}, time.time()) == []
    assert avaliar_avisos([linha("zelador", "🗄️ Zelador vm2 — ABORTADO (aplicar)")], {}, time.time())
