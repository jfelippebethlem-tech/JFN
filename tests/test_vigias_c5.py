# -*- coding: utf-8 -*-
"""02/01/2027: vigias para falhas do catálogo que só tinham regra escrita (C5, pedidos 48 e 68)."""
import json
import os
import re
import subprocess
from pathlib import Path

from compliance_agent import sinais_regras as SR
from tools import automelhoria_geral as A

H = 3600
RAIZ = Path(__file__).resolve().parents[1]


def _resultado(pasta, regra, horas, *processos):
    f = pasta / f"{regra}.json"
    f.write_text(json.dumps({"id": regra, "achados": [{"processo": p, "grau": "medio", "prova": "doc 1"} for p in processos]}))
    os.utime(f, (1e9 - horas * H,) * 2)


def test_regra_com_achado_que_nao_chegou_a_pericia_e_cobrada(tmp_path):
    """catálogo «regra pronta que não chegava a quem decide»
    31/12/2026: 44 regras com achado em 3.250 processos ficavam em arquivo, e a perícia só lia o banco."""
    p = "SEI-080002/000001/2026"
    _resultado(tmp_path, "publicada", 30, p)
    _resultado(tmp_path, "esquecida", 30, p, p, "SEI-080002/000002/2026")
    _resultado(tmp_path, "recem_saida", 2, p)                 # a publicação roda de 3 em 3 horas: ainda não é atraso
    _resultado(tmp_path, "sem_achado", 30)
    assert SR.sem_publicar(tmp_path, {"publicada"}, agora=1e9) == {"esquecida": 2}


def test_sensor_diz_a_regra_e_quantos_processos(monkeypatch):
    monkeypatch.setattr(SR, "sem_publicar", lambda *a, **k: {"esquecida": 2})
    monkeypatch.setattr(SR, "publicadas", lambda: {"outra"})
    (x,) = A.sensor_regras_caladas()
    assert x["assinatura"] == "detector:regra_sem_publicar:esquecida" and "2 processo(s)" in x["titulo"]
    assert "regras_caladas" in A.SENSORES


def test_valor_do_pncp_com_a_virgula_fora_do_lugar():
    """catálogo «Erro de vírgula do PNCP»
    29/12/2026: 10.875.213,58 publicado como 1.087.521.358,00. O estimado potência de dez exata do homologado é digitação, não preço."""
    from compliance_agent.pcrj.valor_do_contrato import virgula_fora_do_lugar as v
    linhas = [("tj", 8_475_000_000.0, 8_475_000.0), ("mp", 752_016.69, 75_201.66), ("homologado", 2_960.30, 2_960_300.0), ("normal", 110.0, 100.0), ("perto", 1_010.0, 100.0),
              ("desconto", 1_000.0, 990.0), ("zero", 100.0, 0.0), ("sem", None, 10.0)]
    assert [(x["certame"], x["vezes"]) for x in v(linhas)] == [("tj", 1000), ("homologado", 1000), ("mp", 10)]


def test_sensor_cobra_so_valor_alto_e_mostra_os_dois_lados(monkeypatch):
    monkeypatch.setattr(A, "_certames_pncp", lambda: [("28538734000148-1-000147/2026", 8_475_000_000.0, 8_475_000.0), ("camisas", 3_200.0, 32.0)])
    (x,) = A.sensor_valor_pncp()
    assert "1 certame(s)" in x["titulo"] and "8.475.000.000,00" in x["detalhe"] and "8.475.000,00" in x["detalhe"] and "valor_pncp" in A.SENSORES


_RX_ENGOLE = re.compile(r"(?<!\|)\|\s*(?:tail|head|tee|cat)\b[^|;&\n]*(?:&&|;\s*then\b)")


def _engole_saida(texto):
    """Linhas em que `comando | tail && …` decide pelo código de saída do `tail`. O `pipefail` do roteiro não vale dentro do comando mandado a outro
    shell (`wsl "…"`, `ssh … "…"`): ali ele tem de estar na própria linha."""
    out = []
    for n, ln in enumerate(texto.splitlines(), 1):
        protegida = "pipefail" in (ln if re.search(r"\b(?:wsl|ssh)\b", ln) else texto)
        if not ln.lstrip().startswith("#") and not protegida and _RX_ENGOLE.search(ln):
            out.append(n)
    return out


def test_roteiro_nao_decide_pelo_codigo_de_saida_do_tail():
    """catálogo «publica mesmo com teste vermelho»
    31/12/2026: `comando | tail && publicar` publicou com teste vermelho."""
    assert _engole_saida("conferir | tail -3 && publicar\n") == [1] and _engole_saida("if conferir | tee x.log; then ok; fi") == [1]
    assert not _engole_saida("set -o pipefail\nconferir | tail -3 && publicar") and not _engole_saida("a | grep -q ok && b\nx || tail y && z\n# a | tail && b")
    assert _engole_saida('set -o pipefail\nwsl "importar | tail -1 && limpar"') == [2] and not _engole_saida('wsl "set -o pipefail; importar | tail -1 && limpar"')
    culpados = {}
    for a in subprocess.run(["git", "ls-files", "*.sh", "deploy/*"], cwd=RAIZ, capture_output=True, text=True, check=True).stdout.splitlines():
        if (RAIZ / a).suffix in ("", ".sh") and (linhas := _engole_saida((RAIZ / a).read_text(encoding="utf-8", errors="ignore"))):
            culpados[a] = linhas
    assert not culpados, f"código de saída engolido pelo `tail`: pôr `set -o pipefail` ou guardar o código antes: {culpados}"
