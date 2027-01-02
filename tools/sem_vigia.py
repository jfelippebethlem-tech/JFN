# -*- coding: utf-8 -*-
"""Lista única do que ainda não tem vigia (pedidos 48 e 68 do dono). Junta, a cada medição e sem IA:

  · as falhas do catálogo (`~/vault/aprendizados/CATALOGO-DE-FALHAS.md`) que não apontam para nenhum teste, sensor ou catraca que EXISTA no repositório
    (pelo nome do teste ou do sensor, pelo commit que trouxe teste, pelo número da família ou por teste que diz `catálogo «trecho do título»`);
  · as rotinas agendadas conferidas só pelo código de saída (`fluxo.sensores.rotinas_sem_vigia`);
  · as regras de código sem teste próprio ou sem ponto da perícia que as calibre.

«Sem vigia» = o catálogo não diz qual é a guarda. Ela pode existir sem ser citada: nesse caso o remédio é citar o teste na entrada. Só leitura.

    .venv/bin/python -m tools.sem_vigia <nota.md>
"""
from __future__ import annotations

import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
CATALOGO = Path.home() / "vault" / "aprendizados" / "CATALOGO-DE-FALHAS.md"
_RX_TITULO = re.compile(r"^#{2,3}\s+(.+)$")
_RX_ITEM = re.compile(r"^- \*\*(.+?)\*\*")
# rótulos que são parte da falha do título, não outra falha
_RX_ROTULO = re.compile(r"(?:(?:causas?|sintoma|regras?|conserto|cura|li[çc][ãa]o|li[çc][õo]es|assinatura|medid[ao]|efeito|prova|trava|corre[çc][ãa]o|rem[ée]dio|alcance|sobra|falta|"
                        r"junto|exemplo|caso|feito|resultado|limite|sensor novo|quase erro|erro meu|tropeço meu|em aberto)(?: \S+)?|o que houve|pergunta do dono|como .{2,20}|por que .{2,40}|"
                        r"§.{1,20})\s*:?", re.I)
_RX_FORA = re.compile(r"^(ver tamb[ée]m|ap[êe]ndice)", re.I)
_RX_DESCARTE = re.compile(r"\b(descartad[ao]|reprovad[ao])\b", re.I)
_GRAVE = ((4, re.compile(r"acus|falso|errad[ao]|dobro|em dobro|\bpag[oa]\b|pagamento|valor|R\$|soma", re.I)),
          (2, re.compile(r"painel|\b(?:tela|celular|mapa|letra|card)s?\b", re.I)),
          (3, re.compile(r"coleta|perd|apag|parad[ao]|parou|morre|calad|\bfila|banco|backup|trav[ao]|disco|vazi[ao]|\bzero", re.I)))


@dataclass(frozen=True)
class Entrada:
    titulo: str
    texto: str


@dataclass(frozen=True)
class Guardas:
    testes: set[str] = field(default_factory=set)       # arquivos e funções de teste, sem `.py`
    sensores: set[str] = field(default_factory=set)
    commits: set[str] = field(default_factory=set)      # SHA inteiro dos commits que mexeram em `tests/`
    familias: set[str] = field(default_factory=set)
    citadas: dict[str, str] = field(default_factory=dict)   # trecho do título citado em teste → teste
    nomes: set[str] = field(default_factory=set)        # arquivos, funções e rotinas do repositório: dizem que a falha é de código
    usadas_em_teste: set[str] = field(default_factory=set)


def entradas(texto: str) -> list[Entrada]:
    """Uma por título e uma por item em negrito que é falha própria; rótulo de estrutura («Causa:») fica com o título."""
    out: list[list] = []
    atual = titulo = None
    for ln in texto.splitlines():
        if m := _RX_TITULO.match(ln):
            titulo = atual = None if _RX_FORA.match(m[1]) else [m[1].strip(), []]
            if titulo:
                out.append(titulo)
        elif titulo is None:
            continue
        elif (m := _RX_ITEM.match(ln)) and not _RX_ROTULO.fullmatch(m[1]):
            atual = [m[1].strip(" .:"), [ln]]
            out.append(atual)
        else:
            atual = titulo if m else atual
            atual[1].append(ln)
    es = [Entrada(t, "\n".join(x).strip()) for t, x in out]
    return [e for e in es if e.texto]                    # título que só agrupa itens não é falha


def citacoes(texto: str, nome: str) -> dict[str, str]:
    """O teste diz de que falha é a guarda: `catálogo «trecho do título»`."""
    return dict.fromkeys(re.findall(r"catálogo «([^»\n]{8,})»", texto), nome)


def guarda(e: Entrada, g: Guardas) -> str:
    """A guarda que a entrada aponta e que existe de verdade; «» quando não há."""
    t = f"{e.titulo}\n{e.texto}"
    for trecho, nome in g.citadas.items():
        if trecho.lower() in e.titulo.lower():
            return f"teste `{nome}`"
    for nome in re.findall(r"\btest_\w+", t):
        if nome in g.testes:
            return f"teste `{nome}`"
    for nome in re.findall(r"sensor(?:_| `| «)(\w+)", t):
        if nome in g.sensores:
            return f"sensor `{nome}`"
    if (m := re.match(r"§?(\d{1,3})\b(?!/)", e.titulo)) and m[1] in g.familias:
        return f"catraca da família {m[1]}"
    for sha in re.findall(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b", t):
        if any(c.startswith(sha) for c in g.commits):
            return f"commit `{sha}` com teste"
    return ""


def _citados(e: Entrada, g: Guardas) -> set[str]:
    t = f"{e.titulo}\n{e.texto}"
    return ({Path(x).name for x in re.findall(r"[\w./-]+\.(?:py|sh|yaml|js|mjs|ps1|cmd)\b", t)} | {x for c in re.findall(r"`([^`\n]+)`", t) for x in re.findall(r"\w*_\w+", c)}) & g.nomes


def talvez(e: Entrada, g: Guardas) -> str:
    """Função citada na falha que algum teste usa: pista de guarda existente, não prova."""
    return min(_citados(e, g) & g.usadas_em_teste, default="")


def classe(e: Entrada, g: Guardas) -> str:
    """«código» cita arquivo, função ou rotina do repositório: cabe vigia. «método» é instrução de leitura ou de trabalho. «descartada» é hipótese que não vingou."""
    if _RX_DESCARTE.search(e.titulo):
        return "descartada"
    return "código" if _citados(e, g) else "método"


def gravidade(e: Entrada) -> int:
    """4 dinheiro ou acusação · 3 coleta ou dado · 2 painel · 1 o resto. Pelo título; o texto só desempata para o título mudo."""
    for alvo in (e.titulo, e.texto):
        for n, rx in _GRAVE:
            if rx.search(alvo):
                return n
    return 1


def ler_guardas(raiz: Path = RAIZ) -> Guardas:
    from tools.automelhoria_geral import SENSORES

    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=raiz, capture_output=True, text=True, check=True).stdout
    arqs = git("ls-files").splitlines()
    testes, familias, citadas, usadas = set(), set(), {}, set()
    for a in arqs:
        if re.match(r"tests/.*test_\w+\.py$", a):
            t = (raiz / a).read_text(encoding="utf-8", errors="replace")
            testes |= {Path(a).stem, *re.findall(r"^\s*(?:async )?def (test_\w+)", t, re.M)}
            if a != "tests/test_sem_vigia.py":
                usadas |= set(re.findall(r"\w*_\w+", t))
                citadas |= citacoes(t, Path(a).stem)
            if "CATALOGO-DE-FALHAS" in t:
                familias |= set(re.findall(r"def test_familia_(\d+)_", t))
    nomes = {Path(a).name for a in arqs} | set(re.findall(r"(\w+)$", git("grep", "-hoE", r"^\s*(async )?(def|class) \w+|^  \w+:$", "--", "*.py", "config/fluxo.yaml").replace(":\n", "\n"), re.M))
    return Guardas(testes, set(SENSORES), set(git("log", "--format=%H", "--", "tests").split()), familias, citadas, nomes, usadas)


def regras_sem_guarda(raiz: Path = RAIZ) -> tuple[list[str], list[str]]:
    """(sem teste que as nomeie, fora do mapa que calibra com a perícia)."""
    from compliance_agent.pericia_retorno import DA_UNIDADE, regras_do_mapa
    from tools.padroes_varrer import ids
    todos = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (raiz / "tests").glob("test_padrao*.py"))
    return [i for i in ids() if not re.search(rf"\b{i}\b", todos)], [i for i in ids() if i not in regras_do_mapa() | DA_UNIDADE]


def nota(es: list[Entrada], g: Guardas, rotinas: list[str], sem_teste: list[str], sem_ponto: list[str]) -> str:
    linhas = [(e, guarda(e, g), classe(e, g)) for e in es]
    c = Counter("com vigia" if gd else cl for _, gd, cl in linhas)
    faltam = {k: sorted((e for e, gd, cl in linhas if not gd and cl == k), key=lambda e: (-gravidade(e), bool(talvez(e, g)), e.titulo)) for k in ("código", "método")}
    nomes = {4: "dinheiro ou acusação", 3: "coleta ou dado", 2: "painel", 1: "outros"}

    def limpo(e: Entrada) -> str:
        t = re.sub(r"^- \*\*(.+?)\*\*", r"\1", e.texto) if e.texto.startswith("- **" + e.titulo) else e.titulo
        return " ".join(t.split()).replace("|", "/")[:200]
    L = ["---", "tipo: nota", "tags: [jfn, automelhoria, vigia]", f"data: {date.today().isoformat()}", "---", "# O que ainda não tem vigia", "",
         "> GERADO por `tools/sem_vigia.py`, não editar à mão. «Sem vigia» = a entrada do catálogo não aponta teste, sensor ou catraca que exista. "
         "A guarda pode existir sem estar citada: então o remédio é citá-la na entrada.", "",
         "## 1. Resumo", "", "| Item | Quantidade |", "|---|---:|", f"| Falhas no catálogo | {len(es)} |", f"| Com vigia que existe | {c['com vigia']} |",
         f"| Sem vigia, em código (cabe teste ou sensor) | {c['código']} |",
         f"| …das quais com teste que usa a função citada (conferir e citar) | {sum(bool(talvez(e, g)) for e in faltam['código'])} |", f"| Sem vigia, de método ou leitura (é instrução) | {c['método']} |",
         f"| Hipótese testada e descartada | {c['descartada']} |", f"| Rotinas agendadas conferidas só pelo código de saída | {len(rotinas)} |",
         f"| Regras sem teste que as nomeie | {len(sem_teste)} |", f"| Regras fora da calibração com a perícia | {len(sem_ponto)} |", "",
         "## 2. Falhas de código sem vigia, da mais grave à menos grave", ""]
    for n in (4, 3, 2, 1):
        bloco = [e for e in faltam["código"] if gravidade(e) == n]
        L += [f"### {nomes[n].capitalize()} ({len(bloco)})", "", *[f"- {limpo(e)}" + (f" (há teste que usa `{x}`: conferir e citar)" if (x := talvez(e, g)) else "") for e in bloco], ""]
    L += ["## 3. Rotinas agendadas conferidas só pelo código de saída", "", ", ".join(f"`{r}`" for r in rotinas) or "Nenhuma.", "",
          "## 4. Regras de código", "", "- Sem teste que as nomeie: " + (", ".join(f"`{r}`" for r in sem_teste) or "nenhuma") + ".",
          "- Fora da calibração com a perícia: " + (", ".join(f"`{r}`" for r in sem_ponto) or "nenhuma") + ".", "",
          "## 5. De método ou leitura: instrução, sem vigia automático", ""]
    L += [f"- ({nomes[gravidade(e)]}) {' '.join(e.titulo.split())[:160]}" for e in faltam["método"]]
    return re.sub(r"\b(?:Witzel|Pez[ãa]o)\b", "governo anterior", "\n".join(L)) + "\n"      # nota não leva nome de pessoa


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    from compliance_agent.fluxo.sensores import rotinas_sem_vigia
    es = entradas(CATALOGO.read_text(encoding="utf-8"))
    Path(args[0]).write_text(nota(es, ler_guardas(), rotinas_sem_vigia().rotulos["rotinas"], *regras_sem_guarda()), encoding="utf-8")
    print(f"sem_vigia: {len(es)} falhas no catálogo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
