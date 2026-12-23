# -*- coding: utf-8 -*-
"""Quando duas compras são do MESMO produto e em que unidade o preço das duas se compara.

Pedidos do dono (22/12/2026): «colocar os itens na mesma unidade de medida [...] padronizar todos pela menor unidade
de medida possível que for encontrado» e «tem que comparar itens que sejam equivalentes entre si, tipo carros da
mesma categoria». Medido antes: 931 dos 2.266 itens «comparáveis» tinham preço máximo acima de 10× o mínimo.

1. EQUIVALÊNCIA, do mais forte para o mais fraco: código do catálogo federal (CATMAT, traz medida, material e tipo);
   veículo pela CATEGORIA (popular/passeio, sedã, picape, van, ônibus...) e com/sem motorista; descrição com medida.
   Nome de classe sem especificação ('Seringa', 'Locação de Veículos - Leves / Pesados') não é equivalência: sai.
2. MENOR UNIDADE: litro, galão de 18 L e frasco de 500 mL viram preço por mL; kg e lata de 400 g, por g; rolo de
   50 m, por cm ou m; resma e pacote de 500 folhas, por folha; caixa com 100 e dúzia, por unidade. O grupo mostra a
   menor unidade ENCONTRADA nele. Só converte conteúdo declarado: '100 mL' em 'saco'/'copo'/'seringa' vendido por
   unidade é capacidade do objeto, não conteúdo, e continua sendo especificação.
"""
from __future__ import annotations

import re
from functools import lru_cache

from compliance_agent.preco_normalizado import _RECIPIENTE, _norm, _spec, medidas_texto, normalizar

# recipiente cujo volume citado só na DESCRIÇÃO é o conteúdo comprado
_ENVASE = {"frasco", "ampola", "garrafa", "galao", "bombona", "balde", "tambor", "bolsa"}
# dimensão → unidades de exibição, da menor para a maior, com o tamanho na unidade-base (mL, g, cm, minuto)
UNIDADES = {
    "ml": (("mL", 1.0), ("L", 1000.0)),
    "g": (("mg", 0.001), ("g", 1.0), ("kg", 1000.0)),
    "cm": (("mm", 0.1), ("cm", 1.0), ("m", 100.0)),
    "min": (("minuto", 1.0), ("hora", 60.0)),
}
_DIM_TXT = {"ml": ("ml", 1.0), "mg": ("g", 0.001), "mm": ("cm", 0.1)}   # dimensão de medidas_texto → (base, fator)

_AVISO = re.compile(r"(havendo|em caso de|prezado|caso haja)[^.]{0,40}(diverg|licitant).*", re.I | re.S)


def sem_aviso(d: str | None) -> str:
    """Tira o aviso do Compras.gov colado na descrição ('Havendo divergência entre as especificações...')."""
    return _AVISO.sub("", d or "").strip() or (d or "")


# Descrição do SIGA (Estado): 'PRINCIPIO ATIVO: X, CONCENTRACAO / DOSAGEM: 2, UNIDADE: MG/ML, VOLUME: 4 ML, APRESENTACAO: AMPOLA'
_ENVASE_SIGA = re.compile(r"(?:apresentacao|fornecimento|embalagem|acondicionamento)\s*:\s*(?:em\s+)?"
                          r"(?:frasco|ampola|garrafa|galao|bombona|balde)")


def _por_campos(d: str) -> bool:
    return d.count(":") >= 3


def _numeros(descricao: str | None, m: dict) -> str:
    """Todos os números da descrição, menos o conteúdo já convertido: dose, calibre e tamanho separam produtos."""
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", _norm(descricao)).replace(",", ".")
    conteudo = {m["qtd"], m["qtd"] / 1000} if m["dim"] in ("ml", "g") else set()
    vals = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)}
    return " ".join(f"{v:g}" for v in sorted(vals - conteudo))


def _nativa(texto: str, dim: str) -> str | None:
    """Unidade escrita pelo órgão ('Galão 18 L' → 'L')."""
    pad = {"ml": (("mL", r"\d\s*ml\b|^ml\b|mililitro"), ("L", r"\d\s*(l|lt|lts|litros?)\b|^(l|lt|lts|litros?)\b")),
           "g": (("mg", r"\d\s*mg\b|^mg\b|miligrama"), ("kg", r"\d\s*(kg|quilos?)\b|^(kg|quilo|kilo)|quilograma"),
                 ("g", r"\d\s*(g|gr|gramas?)\b|^(g|gr|gramas?)\b")),
           "cm": (("mm", r"\d\s*mm\b|^mm\b|milimetro"), ("cm", r"\d\s*cm\b|^cm\b|centimetro"),
                  ("m", r"\d\s*m\b|^(m|mt|metros?)\b"))}
    return next((u for u, rx in pad.get(dim, ()) if re.search(rx, texto)), None)


@lru_cache(maxsize=60_000)
def na_menor_unidade(descricao: str | None, unidade: str | None) -> dict:
    """{ok, motivo, dim, qtd, nativa, spec}: `qtd` = unidades-base contidas em UMA unidade de venda (preço ÷ qtd);
    `spec` = medidas da descrição que NÃO são o conteúdo (dose, largura, capacidade) e seguem na chave."""
    # descrição por campos começa com 'MATERIAL: vidro' ou 'EQUIPAMENTO: ...': é especificação, não nome de classe
    campos = _por_campos(descricao or "")
    nz = normalizar(f"item {descricao}" if campos else descricao, unidade)
    if not nz["ok"]:
        return {"ok": False, "motivo": nz["motivo"]}
    tipo, nome, spec = (nz["chave"].split("|") + ["", ""])[:3]
    f = nz["fator"]
    u = _norm(unidade).strip()

    def fim(dim, qtd, nativa, spec):
        return {"ok": True, "motivo": "", "dim": dim, "qtd": qtd, "nativa": nativa, "spec": spec}

    if tipo in ("L", "kg", "m"):
        dim, mult = {"L": ("ml", 1000.0), "kg": ("g", 1000.0), "m": ("cm", 100.0)}[tipo]
        grande = {"ml": "L", "g": "kg", "cm": "m"}[dim]
        return fim(dim, f * mult, _nativa(u, dim) or grande, spec)
    if tipo.startswith("t:"):
        t = tipo[2:]
        return fim("min", 60.0 if t == "hora" else 1.0, t, spec) if t in ("hora", "minuto") else fim(tipo, f, t, spec)
    if tipo == "un":
        if nome == "resma":
            return fim("folha", 500.0, "folha", spec)
        if nome == "par":
            return fim("unidade", 2.0, "unidade", spec)
        n = _norm(descricao)
        ml = {v for d, v, _ in medidas_texto(n) if d == "ml" and v > 0}
        if nome == "unidade" and f == 1 and len(ml) == 1 and _ENVASE_SIGA.search(n):
            return fim("ml", next(iter(ml)), "mL", _spec([x for x in medidas_texto(n) if x[0] != "ml"]))
        return fim(nome, f, nome, spec)
    if tipo == "rc":
        folhas = re.search(r"(?:^|,)fo([\d.]+)|(?:^|,)fl([\d.]+)", spec)
        meds_d, meds_u = medidas_texto(_norm(descricao)), medidas_texto(u)
        if folhas:
            return fim("folha", f * float(folhas[1] or folhas[2]), "folha", _spec(meds_d))
        conteudo = {(d, v) for d, v, _ in meds_u if d in _DIM_TXT and v > 0}
        texto = u
        if not conteudo and nome in _ENVASE:
            conteudo = {(d, v) for d, v, _ in meds_d if d == "ml" and v > 0}
            texto = " ".join(t for d, _, t in meds_d if d == "ml")
        if len(conteudo) == 1:
            (d, v), = conteudo
            dim, mult = _DIM_TXT[d]
            resto = _spec([m for m in meds_d if (m[0], m[1]) != (d, v)])
            return fim(dim, f * v * mult, _nativa(texto, dim), resto)
        if nome not in set(_RECIPIENTE.values()) or not spec:
            return {"ok": False, "motivo": f"embalagem '{unidade}' sem conteúdo declarado: não dá para saber quanto vem dentro"}
        return fim(f"rc:{nome}", f, nz["rotulo"], spec)
    return fim(tipo, f, nz["rotulo"], spec)      # m², m³, km


# Uma só unidade por grandeza no catálogo inteiro: açúcar em R$/g num grupo e R$/kg no outro não se compara (22/12/2026).
# O segundo valor é a leitura usual do mesmo preço. Tempo fica na menor encontrada (hora de serviço em minuto não ajuda).
FIXA = {"g": ("g", ("kg", 1000.0)), "ml": ("mL", ("L", 1000.0)), "cm": ("cm", ("m", 100.0))}


def unidade_do_grupo(dim: str, nativas: set) -> tuple[str, float]:
    """(unidade do preço, tamanho dela na unidade-base): a fixa da grandeza ou, sem fixa, a menor encontrada no grupo."""
    if dim in FIXA:
        return FIXA[dim][0], 1.0
    for nome, tam in UNIDADES.get(dim, ()):
        if nome in nativas:
            return nome, tam
    if dim in UNIDADES:
        return UNIDADES[dim][-1]
    return {"m2": "m²", "m3": "m³"}.get(dim) or sorted(nativas)[0], 1.0


# ── veículo: a categoria É o produto ────────────────────────────────────────
_VEICULO = re.compile(r"\b(veiculos?|automove(?:l|is)|carros?|viaturas?|caminh\w+|onibus|micro.?onibus|vans?|motocicletas?|"
                      r"pick.?ups?|picapes?|ambulancias?)\b")
_NAO_E_VEICULO = re.compile(
    r"\b(pecas?|pneus?|vidros?|manutenc\w+|lavage\w+|seguros?|filtr\w+|elementos?|bateria\w*|acessori\w+|oleos?|rastrea\w+|"
    r"reboques?|guinchos?|condutor\w*|habilitac\w+|adesiv\w+|limpador\w*|lampadas?|correias?|gerenciamento|estacionamento|"
    r"camaras?|farol|bancos?|capas?|tapetes?|amortecedor\w*|brinquedos?|miniaturas?|combustive\w+)\b")
_CATEGORIAS = (
    ("ambulância", r"ambulancia|uti movel"), ("motocicleta", r"motocicleta|\bmotos?\b"),
    ("micro-ônibus", r"micro.?onibus"), ("ônibus", r"(?<!micro)(?<!micro.)\bonibus"),
    ("caminhão", r"caminhao|caminhoes"), ("van", r"\bvans?\b|minibus"), ("furgão", r"furgao|furgoes"),
    ("picape", r"pick.?up|picape|caminhonete|camionete"), ("SUV", r"\bsuv\b|utilitario esportivo"),
    ("sedã", r"\bsedan?\b"), ("hatch", r"\bhatch\w*"),
    ("passeio", r"\bpasseio\b|\bpopular\b|\bcompacto\b"),
)


def categoria_veiculo(texto: str) -> tuple[str | None, str]:
    """(categoria, motivo). None = o texto não diz a categoria, ou diz mais de uma."""
    t = _norm(texto)
    cats = [n for n, rx in _CATEGORIAS if re.search(rx, t)]
    if len(cats) == 2 and cats[1] == "passeio" and cats[0] in ("SUV", "sedã", "hatch"):
        cats = cats[:1]                                   # 'veículo de passeio tipo sedã'
    if len(cats) != 1:
        return None, ("a descrição não diz a categoria do veículo (popular, sedã, van, ônibus...)" if not cats else
                      f"a descrição mistura categorias de veículo ({', '.join(cats)})")
    c = cats[0]
    if "blindad" in t:
        c += " blindado"
    if re.search(r"sem motorista|sem condutor", t):
        c += ", sem motorista"
    elif re.search(r"com motorista|com condutor", t):
        c += ", com motorista"
    return c, ""


_MEDIDO = {"ml", "g", "cm", "m2", "m3", "km", "min"}     # 'Açúcar' por kg identifica; 'Seringa' por unidade, não


# Só o nome, sem especificação nem código de catálogo (22/12/2026: «Verdura in natura» ia de 1 a 26× no mesmo grupo).
_COLETIVO = re.compile(
    r"^\W*(verduras?|legumes?|leguminosas?|frutas?|hortalicas?|hortifruti\w*|sementes?|peixes?|pescados?|frios|embutidos?|carnes?|"
    r"aves?|queijos?|sucos?|polpas?|biscoitos?|paes|pao|massas? alimenticias?|condimentos?|temperos?|dietas?|formulas?|adocantes?|"
    r"corantes?|algicidas?|solu\w+|reagentes?|detergentes?|desinfetantes?|adesivos?|colas?|tintas?|solventes?|gas refrigerante|"
    r"mistura gasosa|adubos?|fertilizantes?|racao|racoes|lubrificantes?|graxas?|fermentos?|batata processada|geleias?)\b")
_REMEDIO = re.compile(r"\b(\w+(?:ina|ona|ol|ato|eto|ida|ilina|azol|pam|lam|globulina)|contraste|glicose|revelador)\b")


def _so_o_nome(n: str, un: str, dim: str) -> str | None:
    """Motivo para não comparar um item descrito só pelo nome, ou None quando o nome basta (açúcar, café, cimento)."""
    if _COLETIVO.search(n):
        return "nome coletivo sem dizer qual produto é (ex.: verdura, peixe, tinta)"
    if dim == "cm":
        return "material vendido por metro sem bitola nem largura na descrição"
    if re.search(r"\b(frasco|ampola|seringa|tubete|bisnaga|bolsa)", un) and _REMEDIO.search(n):
        return "remédio ou reagente sem a concentração na descrição"
    return None


def equivalente(r: dict, chave_desc, m: dict) -> tuple[str | None, str]:
    """(chave de equivalência, como ela foi estabelecida) ou (None, motivo de não comparar). `m` = na_menor_unidade."""
    if r.get("cod_catalogo") and r.get("tipo_catalogo") == "M":
        return f"cat{r['cod_catalogo']}", f"mesmo código do catálogo federal (CATMAT {r['cod_catalogo']})"
    d = sem_aviso(r["d"])
    base = chave_desc(d)
    if not base:
        return None, "descrição vazia após normalização"
    n = _norm(d)
    if _VEICULO.search(n) and not _NAO_E_VEICULO.search(n):
        cat, motivo = categoria_veiculo(f"{d} {r.get('detalhe') or ''}")
        if not cat:
            return None, motivo
        servico = r.get("tipo_catalogo") == "S" or re.search(r"loca|alugue|transporte|freta", n) or re.search(
            r"\b(km|quilometro\w*|kilometro\w*|mes|mensal|diarias?|dias?|horas?)\b", _norm(r.get("un")))
        loc = "locação" if servico else "compra"
        return f"veiculo {loc} {cat}", f"mesma categoria de veículo: {cat} ({loc})"
    numeros = _numeros(d, m)
    if not numeros and not m["spec"] and not base.startswith("agua") and re.search(
            r"\b(ampola|seringa|tubete)", _norm(r.get("un"))):
        return None, "remédio injetável sem a dose na descrição: não dá para saber se é o mesmo"
    if not numeros and not m["spec"] and ":" not in d and len(n.split()) <= 5:
        motivo = _so_o_nome(n, _norm(r.get("un")), m["dim"])
        if motivo:
            return None, motivo
    if numeros or m["spec"] or ":" in d or m["dim"] in _MEDIDO:
        return f"{base} {numeros}".strip(), "mesma descrição e mesmas medidas"
    if r.get("tipo_catalogo") == "S" or re.search(r"servic|locac|contratac|manutenc", n):
        if m["dim"] == "unidade":      # «1 bufê», «1 poda»: a unidade não diz convidados, porte nem tamanho (23/12/2026)
            return None, "serviço cobrado por unidade, sem o tamanho do serviço: não dá para saber se é o mesmo"
        return base, "mesmo serviço, na mesma unidade de tempo ou medida"
    return None, "nome de classe sem especificação: o PNCP não diz qual produto é"
