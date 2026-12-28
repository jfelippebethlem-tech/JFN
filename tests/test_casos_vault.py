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


def test_caso_traz_os_dias_em_que_o_processo_foi_pago(tmp_path, monkeypatch):
    """28/12/2026: a data da OB liga o caso ao governo. OB não paga não conta; sem base é None, nunca lista vazia."""
    import sqlite3
    from compliance_agent import ob_processo
    monkeypatch.setattr(cv, "VAULT_CASOS", tmp_path)
    _nota(tmp_path, "a", "---\nstatus: aberto\n---\n# A\n\nSEI-070002/015404/2022\n")
    monkeypatch.setattr(cv, "_DB", tmp_path / "nao-existe.db")
    assert cv.listar()["casos"][0]["pagos_em"] is None
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE ob_orcamentaria_siafe (numero_ob, processo, data_emissao_iso, status, status_envio, valor)")
    con.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?)", [
        ("2026OB1", "SEI-070002/015404/2022", "2026-03-23", "Contabilizado", "Processado e Pago", 1),
        ("2026OB2", "SEI-070002/015404/22", "2024-05-02", "Contabilizado", "Processado e Pago", 1),
        ("2026OB3", "SEI-070002/015404/2022", "2025-01-01", "Contabilizado", "Erro no Pagamento", 1)])
    con.commit()
    con.close()
    monkeypatch.setattr(cv, "_DB", db)
    ob_processo._tortas.clear()
    assert cv.listar()["casos"][0]["pagos_em"] == ["2024-05-02", "2026-03-23"]


def test_so_rele_o_caso_que_mudou_e_a_lista_nao_guarda_o_que_a_rota_acrescenta(tmp_path, monkeypatch):
    """28/12/2026: reler 363 arquivos a cada visita custava mais de 1 s por pedido."""
    monkeypatch.setattr(cv, "VAULT_CASOS", tmp_path)
    monkeypatch.setattr(cv, "_DB", tmp_path / "nao-existe.db")
    lidas, original = [], cv._ler_caso
    monkeypatch.setattr(cv, "_ler_caso", lambda p, t: lidas.append(p.stem) or original(p, t))
    _nota(tmp_path, "a", "---\nstatus: aberto\n---\n# A\n\num\n")
    _nota(tmp_path, "b", "---\nstatus: aberto\n---\n# B\n\num\n")
    cv.listar()["casos"][0]["orgao"] = "posto pela rota"
    assert all("orgao" not in c for c in cv.listar()["casos"]) and sorted(lidas) == ["a", "b"]
    _nota(tmp_path, "a", "---\nstatus: concluído\n---\n# A\n\ndois textos\n")
    por = {c["slug"]: c for c in cv.listar()["casos"]}
    assert lidas[2:] == ["a"] and por["a"]["situacao"] == "concluído"
    (tmp_path / "b.md").unlink()
    assert [c["slug"] for c in cv.listar()["casos"]] == ["a"]
