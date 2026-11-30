# -*- coding: utf-8 -*-
"""Fichas de entidade no vault (tools/vault_entidades.py): universo pelas pastas de investigação, frontmatter que o
segundo cérebro lê, links para as notas, achados com estado, incremental no dia."""
from tools import vault_entidades as V


def _vault(tmp_path):
    (tmp_path / "casos").mkdir()
    (tmp_path / "casos" / "a.md").write_text('---\ncnpj: "48479530000190"\nug: "660100"\n---\n# Caso A\n')
    (tmp_path / "hipoteses").mkdir()
    (tmp_path / "hipoteses" / "h.md").write_text("Consórcio 48.479.530/0001-90 pago pela UG 660100.")
    (tmp_path / "jfn").mkdir()
    (tmp_path / "jfn" / "itens.md").write_text("33.049.503/0001-00 fora das pastas de investigação")
    return tmp_path


def test_universo_so_nas_pastas_de_investigacao(tmp_path):
    cn, ug = V.universo(_vault(tmp_path))
    assert cn == {"48479530000190": ["casos/a", "hipoteses/h"]}
    assert ug == {"660100": ["casos/a", "hipoteses/h"]}


def test_ficha_tem_frontmatter_links_e_achados_com_estado(tmp_path, monkeypatch):
    v = _vault(tmp_path)
    monkeypatch.setattr(V, "VAULT", v)
    monkeypatch.setattr(V, "DESTINO", v / "entidades")
    chamadas = []

    def achados_fn(con, entidade, ident, casos=None):
        chamadas.append((entidade, ident))
        return {"nome": "CONSORCIO MUV: SAO GONCALO", "de": "2012-01-01", "ate": "2026-11-30", "achados": [
            {"regra": "origem", "titulo": "De quem recebeu", "estado": "PARCIAL", "valor": 283496432.21,
             "frase": "recebeu R$ 283,50 mi"}]}
    import compliance_agent.achados as A
    monkeypatch.setattr(A, "_casos_por_cnpj", lambda: {})
    r = V.gerar(con=object(), achados_fn=achados_fn)
    assert r["fornecedor"] == 1 and r["orgao"] == 1 and not r["erros"]
    f = (v / "entidades" / "fornecedores" / "48479530000190.md").read_text()
    assert 'cnpj: "48479530000190"' in f and "tipo: entidade" in f
    assert 'nome: "CONSORCIO MUV  SAO GONCALO"' in f                 # dois-pontos não quebram o YAML
    assert "[[casos/a]]" in f and "[[hipoteses/h]]" in f
    assert "**De quem recebeu** (PARCIAL · R$ 283.496.432,21) — recebeu R$ 283,50 mi" in f
    assert 'ug: "660100"' in (v / "entidades" / "orgaos" / "660100.md").read_text()
    r2 = V.gerar(con=object(), achados_fn=achados_fn)                 # mesmo dia: nada refeito
    assert r2["pulados"] == 2 and len(chamadas) == 2


def test_entidade_com_defeito_nao_para_a_carga(tmp_path, monkeypatch):
    v = _vault(tmp_path)
    monkeypatch.setattr(V, "VAULT", v)
    monkeypatch.setattr(V, "DESTINO", v / "entidades")
    import compliance_agent.achados as A
    monkeypatch.setattr(A, "_casos_por_cnpj", lambda: {})

    def achados_fn(con, entidade, ident, casos=None):
        if entidade == "orgao":
            raise ValueError("sem nome")
        return {"nome": "X", "achados": []}
    r = V.gerar(con=object(), achados_fn=achados_fn)
    assert r["fornecedor"] == 1 and r["erros"] and "orgao 660100" in r["erros"][0]
