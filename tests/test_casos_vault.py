"""Aba Casos: leitura dos dossiês do vault (frontmatter heterogêneo, gravidade, cruzamento com o 360)."""
from compliance_agent import casos_vault as cv


def _nota(d, nome, txt):
    (d / f"{nome}.md").write_text(txt, encoding="utf-8")


def test_gravidade_de_qualquer_campo_e_sem_grau_nao_vira_verde(tmp_path, monkeypatch):
    monkeypatch.setattr(cv, "VAULT_CASOS", tmp_path)
    monkeypatch.setattr(cv, "_DB", tmp_path / "nao-existe.db")
    _nota(tmp_path, "a", "---\nstatus: aberto\ngrau: 🔴 alto\n---\n# Caso A\n\nTexto do caso A. SEI-070002/015404/2022\n")
    _nota(tmp_path, "b", "---\nstatus: concluído\nseveridade: 🟡 médio\nresumo: curto\n---\n# Caso B\n")
    _nota(tmp_path, "c", "---\nstatus: aberto\n---\n# Caso C\n\n**Relacionados:** [[x]]\n\nO que importa.\n")
    r = cv.listar()
    assert r["ok"] and r["total"] == 3
    por = {c["slug"]: c for c in r["casos"]}
    assert por["a"]["nivel_rotulo"] == "alto" and por["a"]["sei"] == ["SEI-070002/015404/2022"]
    assert por["b"]["nivel_rotulo"] == "médio" and por["b"]["situacao"] == "concluído" and por["b"]["resumo"] == "curto"
    assert por["c"]["nivel_rotulo"] == "sem grau"             # sem semáforo: nunca "baixo"
    assert por["c"]["resumo"] == "O que importa."             # pula a linha de links
    assert [c["slug"] for c in r["casos"]][0] == "a"          # gravidade alta primeiro


def test_grau_escrito_por_extenso_vale_como_declarado():
    from compliance_agent.casos_vault import _nivel
    assert _nivel({"grau": "alto"})[:2] == (4, "alto")
    assert _nivel({"gravidade": "medio"})[:2] == (2, "médio")
    assert _nivel({"grau": "🟡 a verificar — rebaixado de 🔴 alto em 19/11"})[:2] == (2, "médio")
    assert _nivel({"grau": "alto custo, a apurar"})[:2] == (0, "sem grau")      # frase não é grau
    assert _nivel({"grau": "⚪"})[0] == 0


def test_nota_recusa_caminho_fora_da_pasta(tmp_path, monkeypatch):
    monkeypatch.setattr(cv, "VAULT_CASOS", tmp_path)
    assert cv.nota("../../etc/passwd")["ok"] is False
    assert cv.nota("nao-existe")["ok"] is False
    _nota(tmp_path, "ok", "---\nstatus: aberto\n---\n# Título\n\ncorpo")
    r = cv.nota("ok")
    assert r["ok"] and r["markdown"].startswith("# Título") and r["meta"]["status"] == "aberto"


def test_parecer_de_contrato_diz_de_quem_se_trata(tmp_path, monkeypatch):
    monkeypatch.setattr(cv, "VAULT_CASOS", tmp_path)
    monkeypatch.setattr(cv, "_DB", tmp_path / "nao-existe.db")
    _nota(tmp_path, "contrato-1", "---\ngrau: \"🔴\"\norgao:\n---\n# Parecer — Contrato 1/2025\n\n| | |\n|---|---|\n| **Órgão** | FUNDACAO X |\n"
          "| **Fornecedor** | FIRMA Y LTDA (02385669000174) |\n| **Objeto** | APOIO LOGÍSTICO |\n\nDimensões: sobrepreco\n")
    c = cv.listar()["casos"][0]
    assert c["entidade"] == "FIRMA Y LTDA" and c["cnpjs"] == ["02.385.669/0001-74"] and c["resumo"] == "FUNDACAO X · APOIO LOGÍSTICO"
