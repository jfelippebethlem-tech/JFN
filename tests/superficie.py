# -*- coding: utf-8 -*-
"""Leitor único da SUPERFÍCIE do front — o que as duas catracas de rota consideram "alcançável".

POR QUE ESTE MÓDULO EXISTE. As duas catracas mediam a mesma coisa de jeitos diferentes, e **ambos
rasos**:

  • `test_rotas_sem_orfa` lia `static/*.html` — glob **NÃO recursivo** — mais `static/assets/*.js`.
  • `test_rotas_sem_superficie` lia **só** `static/jfn-painel.html`.

Hoje isso funciona porque o painel é um monolito de 504 KB com CSS e JS inline. No momento em que o
JS sair para `static/js/painel.js` (é o plano, para o painel parar de mandar 504 KB sem compressão),
**as duas desabam no mesmo commit**: as chamadas `J('/api/...')` deixam de estar no texto lido, o teto
de órfãs (0) estoura e o de sem-superfície também. E aí não há como saber se quebrou a extração ou se
entrou uma regressão real — duas variáveis mudando ao mesmo tempo.

Então a superfície passa a ser lida de forma RECURSIVA, por aqui, pelas duas. Enquanto o monolito
está intacto os números são idênticos (há teste provando); depois da extração eles continuam
significando a mesma coisa.

`escopo="painel"` = o painel e os arquivos que ele carrega (é o que a catraca de superfície mede).
`escopo="front"` = todo o front servido (é o que a catraca de órfãs mede).
"""
from __future__ import annotations

from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]

# Rotas cujo ponto de entrada é o PAINEL v2 — bundle do ~/jfn-site, OUTRO repositório, que estas catracas não leem.
# Fonte ÚNICA para as duas (órfãs e sem-superfície): nominal, uma a uma, com o arquivo consumidor — não é padrão
# que engole rota nova. Rota sai daqui quando o painel antigo também a usar ou quando o consumidor for removido.
PAINEL_V2_ROTAS = {
    "/api/doerj/tac_irregularidades": "jfn-site src/painel/colunas.json (Fornecedores › Diário e notícias › TAC termo a termo)",
    "/api/pericia/integrais": "jfn-site src/painel/vistas/pericias.js (Casos › Perícias, lista)",
    "/api/pericia/integral": "jfn-site src/painel/vistas/pericias.js (ficha da perícia: 10 eixos + histórico)",
    "/api/pericia/ilicitos": "jfn-site src/painel/vistas/pericias.js (Casos › Perícias › O que falta provar)",
    "/api/pericia/reincidencia": "jfn-site src/painel/vistas/pericias.js (Casos › Perícias › Quem repete)",
    "/api/fluxo/esteira": "jfn-site src/painel/vistas/esteira.js (Sistema › Esteira E1–E18)",
    "/api/materia/meta": "jfn-site src/painel/ui/materia.js (cena de todas as abas: versão, totais e órgãos)",
    "/api/materia/pontos": "jfn-site src/painel/ui/materia.js (cena de todas as abas: uma OB paga por ponto de luz)",
    "/api/materia/ob": "jfn-site src/painel/ui/materia.js (cena de todas as abas: a OB do ponto tocado)",
    "/api/materia/detalhe": "jfn-site src/painel/ui/mergulho.js (a Ordem Bancária por dentro, no último nível do zoom)",
    "/api/materia/recebido": "jfn-site src/painel/vistas/casos.js (ficha do caso: quanto o CNPJ recebeu do Estado)",
    "/api/teto": "jfn-site src/painel/vistas/teto.js (Órgãos › Acima do teto)",
    "/api/universidades/bolsas": "jfn-site src/painel/vistas/universidades.js (Órgãos › Universidades)",
    "/api/credor_sem_beneficiario": "jfn-site src/painel/vistas/recebedor.js (Órgãos › Quem recebeu?)",
    "/api/materia/credor": "jfn-site src/painel/ui/materia.js (cena de todas as abas: siga o dinheiro)",
    "/api/fluxo/motores": "jfn-site src/painel/vistas/motores.js (Sistema › Esteira: barra de metal, em dia e atrasados)",
    "/api/fluxo/evolucao": "jfn-site src/painel/vistas/esteira.js (Sistema › Esteira: evolução dos motores e filas)",
    "/api/fluxo/estagio/{eid}": "jfn-site src/painel/ui/estagio.js (Sistema › Esteira e Coletas: o toque no estágio)",
    "/api/fornecedores/explorador": "jfn-site src/painel/vistas/explorar.js (Fornecedores: a lista com todos os filtros)",
    "/api/recorte/governos": "jfn-site src/painel/recorte.js (barra Governo · Período no alto de toda folha)",
    "/api/orgaos/ranking": "jfn-site src/painel/vistas/orgaos.js e vistas/achados.js (lista de Órgãos; Início › O que o JFN achou)",
    "/api/achados": "jfn-site src/painel/vistas/orgaos.js e vistas/achados.js (ficha do órgão; cartões de achado)",
}
_STATIC = _RAIZ / "static"

PAINEL = _STATIC / "jfn-painel.html"

# Extensões que podem conter uma chamada de rota.
_EXT = (".html", ".js", ".mjs")

# Fora da superfície: backup e material aposentado não são ponto de entrada de ninguém.
_IGNORAR = (".bak", "_arquivo", "_antes-v")


def _elegivel(p: Path) -> bool:
    s = str(p)
    return p.suffix in _EXT and not any(k in s for k in _IGNORAR)


def arquivos_do_painel() -> list[Path]:
    """O painel + os assets que ele passa a carregar quando o monolito for quebrado.

    `static/js/` e `static/css/` ainda não existem — e é exatamente por isso que entram aqui agora:
    quando existirem, a catraca já os lê, em vez de acusar 40 rotas órfãs de uma vez.
    """
    achados = [PAINEL] if PAINEL.exists() else []
    for sub in ("js", "css"):
        d = _STATIC / sub
        if d.is_dir():
            achados += sorted(p for p in d.rglob("*") if p.is_file() and _elegivel(p))
    return achados


def fonte_do_painel() -> str:
    """Casca + CSS + JS-FONTE do painel, concatenados — SEM o bundle.

    POR QUE ISTO EXISTE. Todo teste que le "o painel inteiro" ja foi reapontado a mao uma vez por
    mudanca de arquitetura: `test_painel_css_integro`, `tools/painel_abas`, `test_painel_vida_viva`
    (quando o CSS e o JS sairam do HTML, na v49) e `test_painel_modo_sobrio_para_os_canvas` (quando
    o painel.js virou `src/` + bundle, na v58). Quatro reapontamentos manuais, quatro rodadas
    vermelhas pela MESMA causa e nenhuma delas uma regressao de produto. A partir daqui a
    resolucao mora num lugar so.

    O bundle fica de FORA de proposito, por dois motivos: ele duplicaria todo o texto do fonte
    (quebrando qualquer assercao de CONTAGEM, do tipo `texto.count(x) == 1`), e ler o derivado
    esconderia justamente o caso "editei o fonte e nao reconstrui".
    """
    partes = [PAINEL] if PAINEL.exists() else []
    css = _STATIC / "css" / "painel.css"
    if css.exists():
        partes.append(css)
    src = _STATIC / "js" / "src"
    if src.is_dir():
        partes += sorted(p for p in src.rglob("*.js"))
    else:
        mono = _STATIC / "js" / "painel.js"
        if mono.exists():
            partes.append(mono)
    return "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in partes)


def arquivos_do_front() -> list[Path]:
    """Todo o front servido, RECURSIVO — inclui `static/assets/*.js` e qualquer subpasta futura."""
    return sorted(p for p in _STATIC.rglob("*") if p.is_file() and _elegivel(p))


def _juntar(paths: list[Path]) -> str:
    return "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in paths)


def superficie_texto(escopo: str = "front") -> str:
    if escopo == "painel":
        return _juntar(arquivos_do_painel())
    if escopo == "front":
        return _juntar(arquivos_do_front())
    raise ValueError(f"escopo desconhecido: {escopo!r} (use 'painel' ou 'front')")
