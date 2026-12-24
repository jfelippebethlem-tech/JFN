"""24/12/2026: a OB traz o nome da secretaria-mãe em 38 unidades (Degase como «Educação», Iterj como «Infraestrutura»). A tabela certa
existe desde junho em `ugs.py`, e seis arquivos liam o nome cru. Quem lê `ug_nome` da OB passa pela tabela ou diz aqui por que não."""
import re
import sqlite3
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
LE_CRU = re.compile(r"SELECT[^;]{0,220}?\bug_nome\b[^;]{0,220}?FROM ordens_bancarias", re.S)
USA_TABELA = re.compile(r"nome_canonico|nome_curto|ugs\.rotulo|_ugs\.")
SEM_TELA = {
    "compliance_agent/ug_nomes.py": "monta a própria história de nomes",
    "compliance_agent/conciliacao_ob_tfe.py": "compara a OB com ela mesma",
    "compliance_agent/collectors/tfe_ob.py": "coletor",
    "compliance_agent/calibrar.py": "amostra de calibração, não vai a tela",
    "compliance_agent/eval_groundtruth.py": "amostra de avaliação, não vai a tela",
}


def test_quem_le_o_nome_cru_da_ug_passa_pela_tabela():
    faltam = []
    for p in [*(RAIZ / "compliance_agent").rglob("*.py"), *(RAIZ / "rotas").rglob("*.py")]:
        s = re.sub(r'"\s*\n\s*f?"', "", p.read_text(encoding="utf-8"))
        rel = str(p.relative_to(RAIZ))
        if LE_CRU.search(s) and not USA_TABELA.search(s) and rel not in SEM_TELA:
            faltam.append(rel)
    assert not faltam, f"nome cru da UG sem `ugs.nome_canonico`: {faltam}"


def test_relacoes_mostra_o_degase_e_nao_a_secretaria():
    from compliance_agent.relacoes import _orgaos_de
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ordens_bancarias (ug_codigo TEXT, ug_nome TEXT, favorecido_cpf TEXT, valor REAL)")
    c.executemany("INSERT INTO ordens_bancarias VALUES (?,?,'1',10)",
                  [("210700", "Secretaria de Estado de Educação"), ("999999", "Unidade nova")])
    nomes = {o["ug"]: o["nome"] for o in _orgaos_de(c, "1")}
    assert nomes["210700"].startswith("DEGASE") and nomes["999999"] == "Unidade nova"


def test_galaxia_liga_o_alerta_a_secretaria_e_nao_ao_degase():
    from compliance_agent.galaxia import _norm, _ug_por_nome
    educ = "Secretaria de Estado de Educação"
    por = _ug_por_nome({"180100": educ, "210700": educ, "999999": "Unidade nova"})
    assert por[_norm(educ)] == "180100" and por[_norm("Unidade nova")] == "999999"
    assert por[_norm("DEGASE — Departamento Geral de Ações Socioeducativas")] == "210700"


def test_galaxia_acha_a_fazenda_mesmo_quando_a_ob_dela_traz_outro_nome():
    """Medido nos dados reais em 24/12/2026: «contém o nome» punha a Fazenda numa subsecretaria e tirava a Ciência e Tecnologia do lugar."""
    from compliance_agent.galaxia import _norm, _ug_por_nome
    faz, cti = "Secretaria de Estado de Fazenda", "Secretaria de Estado de Ciência, Tecnologia e Inovação"
    por = _ug_por_nome({"120200": faz, "200100": "Secretaria de Estado de Fazenda e Planejamento", "223200": faz, "320100": cti, "400100": cti})
    assert por[_norm(faz)] == "200100" and por[_norm(cti)] == "400100"
    extinta = "Secretaria de Estado de Desenvolvimento Regional, do Interior, Pesca e Agricultura Familiar"
    assert _norm(extinta) not in _ug_por_nome({"134100": extinta, "135300": extinta})
    uerj = "FUNDACAO UNIV. DO EST. RIO DE JANEIRO"
    assert _ug_por_nome({"404310": uerj, "404340": uerj, "404350": uerj})[_norm(uerj)] == "404310"
