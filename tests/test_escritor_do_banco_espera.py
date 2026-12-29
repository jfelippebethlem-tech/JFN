"""29/12/2026: quem grava no banco principal espera o vizinho terminar. Com os 5 s padrão do SQLite, a rotina de benefícios morreu com
«database is locked» e levou à repetição o `sweep_dados` inteiro."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ESCRITORES = ("tools/beneficios_sweep.py", "tools/sweep_integra_contratos_pcrj.py", "tools/ocr_contratos_imagem.py",
              "tools/ingerir_cpf_oficial.py", "tools/tcu_indice_existencia.py", "compliance_agent/anomalias.py",
              "compliance_agent/correlacao_sei.py", "compliance_agent/radar.py", "compliance_agent/sei_corpus.py",
              "compliance_agent/coletar_obs_sessao.py", "compliance_agent/receita/ingest_estabelecimentos.py")


def test_escritor_do_banco_principal_declara_a_espera():
    sem = [f"{f}:{n}" for f in ESCRITORES for n, linha in enumerate((RAIZ / f).read_text(encoding="utf-8").splitlines(), 1)
           if re.search(r"sqlite3\.connect\(", linha) and "mode=ro" not in linha and "timeout" not in linha]
    assert sem == []
