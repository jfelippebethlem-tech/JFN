"""Trava: todo acórdão do TCU ou do TCE-RJ citado no código tem de estar conferido pelo ASSUNTO.

24/12/2026: 14 números do TCU usados em alertas, prompts e fichas existiam (ou pareciam existir), mas decidiam sobre
aposentadoria, admissão de pessoal etc.; dez do TCE-RJ não foram localizados. Em julho três deles já tinham sido
descobertos e corrigidos num arquivo só, e os outros arquivos seguiram emitindo. O portão antigo confere se o número
existe; esta trava exige que alguém tenha lido o que o tribunal decidiu.

Falhou? Leia o enunciado (`data/tcu_juris.db`, tabela tcu_acordao, ou os dados abertos do TCU). Se sustenta a frase,
acrescente em `compliance_agent/knowledge/acordaos_conferidos.json` com o que foi decidido. Se não, troque a citação.
"""
import ast
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CONFERIDOS = json.loads((RAIZ / "compliance_agent/knowledge/acordaos_conferidos.json").read_text())
_NUM = r"\d{1,3}(?:\.\d{3})|\d{2,6}"
_COLEG = r"(?:\s*[-–—]?\s*(?:TCU|Plen\w*\.?|P\b|[12]\s*[ªa]?\s*C(?:[âa]m\w*\.?)?))*"
_LISTA = re.compile(
    rf"(?:Ac[óo]rd[ãa]os?|\bAcs?\.|\bTCU\b|\bTCE-RJ\b)(?:[\s*:(—–-]|n[º°o.]*|TCU|TCE-RJ|P\.?ex\.?)*"
    rf"((?:(?:{_NUM})/(?:19|20)\d{{2}}{_COLEG}(?:\s*(?:,|;|\be\b|\*)\s*)*(?:Ac\.\s*)?)+)", re.I)


def citados(texto: str) -> set[str]:
    out = set()
    for m in _LISTA.finditer(texto):
        if re.search(r"(?i)(s[úu]mula|delibera[çc][ãa]o|\bIN|decreto|lei|LC)s?\s*(?:TCU|n[º°o.]*)?\s*$", texto[max(0, m.start() - 14):m.start()]):
            continue
        if re.match(r"(?i)TCU\s*(?:n[º°o.]*)?\s*\d{1,3}/", m[0]) and re.search(r"(?i)s[úu]mulas?", texto[max(0, m.start() - 12):m.start()]):
            continue
        out |= {f"{n.replace('.', '')}/{a}" for n, a in re.findall(rf"({_NUM})/((?:19|20)\d{{2}})", m[1])}
    return out


def _textos(p: Path):
    if p.suffix != ".py":
        yield p.read_text(errors="replace")
        return
    for no in ast.walk(ast.parse(p.read_text())):      # só cadeias: comentário pode contar a história do erro
        if isinstance(no, ast.Constant) and isinstance(no.value, str):
            yield no.value


def _arquivos():
    for pasta in ("compliance_agent", "rotas", "tools", "config"):
        for p in (RAIZ / pasta).rglob("*"):
            # tcu_juris_index traz citação inventada como exemplo do que ele reprova
            if p.suffix in {".py", ".yaml", ".yml", ".md"} and "__pycache__" not in p.parts and p.name != "tcu_juris_index.py":
                yield p


def test_toda_citacao_foi_conferida_pelo_assunto():
    faltam = {}
    for p in _arquivos():
        for t in _textos(p):
            for c in citados(t) - set(CONFERIDOS):
                faltam.setdefault(c, set()).add(str(p.relative_to(RAIZ)))
    assert not faltam, "citação sem conferência do assunto: " + "; ".join(f"{c} em {sorted(a)}" for c, a in sorted(faltam.items()))


def test_extrator_pega_lista_e_formas_abreviadas():
    assert citados("TCU, Acórdãos 1.755/2004, 2.988/2018 Plenário): a") == {"1755/2004", "2988/2018"}
    assert citados("(Ac. TCU 1.755/2004 e 2.714/2015-P)") == {"1755/2004", "2714/2015"}
    assert citados("p.ex. **Acórdãos 3.831/2012, 1.731/2008,\n  11.218/2015-2ª Câmara, 2.291/2021**") == {
        "3831/2012", "1731/2008", "11218/2015", "2291/2021"}
    assert citados("Conflito de interesse (TCU 3.654/2020): cruzar") == {"3654/2020"}
    assert citados("Lei 14.133/2021 e Decreto 48.816/2023; Deliberação TCE-RJ 279/2017") == set()


def test_conferidos_dizem_o_que_foi_decidido():
    for k, v in CONFERIDOS.items():
        assert v["orgao"] in {"TCU", "TCE-RJ"} and v["colegiado"] and len(v["decide"]) > 40 and v["fonte"], k


def test_os_trocados_nao_voltam():
    trocados = {"3243/2020", "2980/2019", "3654/2020", "2244/2021", "1510/2021", "1793/2011", "2988/2018", "1066/2016",
                "1727/2017", "2066/2018", "4021/2022", "6100/2022", "5782/2023", "634/2021",
                "2291/2021", "325/2007"}
    assert not trocados & set(CONFERIDOS)
