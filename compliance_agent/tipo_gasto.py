"""TIPO DE CONTRATAÇÃO de cada Ordem Bancária (dono, 27/12/2026: «filtro tambem por tipo de servico/contratacao: medicamentos,
equipamentos, pessoal, etc»). Cada OB sai com o tipo E a prova dele, da mais forte à mais fraca:
  empenho  — natureza da despesa da NE ligada à OB pela liquidação (ou do único empenho daquele processo);
  contrato — objeto do contrato do MESMO processo (SIGA/TCE-RJ);
  credor   — dedução: ao menos 80% dos contratos daquele CNPJ são de um tipo só. É indício do ramo, não do pagamento;
  ramo     — dedução: a atividade principal do CNPJ na Receita (CNAE). Também é indício do ramo, não do pagamento;
  natureza_do_credor — folha, ente público, unidade do Estado e pessoa física, que o próprio credor já diz.
Sem nenhuma delas, «nao_identificado»: aparece no filtro com o valor dele, nunca some nem vira «outros»."""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

TIPOS = (
    ("medicamentos", "Medicamentos e insumos de saúde"), ("saude", "Serviços de saúde"), ("equipamentos", "Equipamentos e veículos"),
    ("obras", "Obras e reformas"), ("mao_de_obra", "Mão de obra terceirizada"), ("tecnologia", "Tecnologia e telefonia"),
    ("alimentacao", "Alimentação"), ("aluguel", "Aluguéis"), ("transporte", "Transporte, viagens e combustível"),
    ("agua_luz", "Água, luz e gás"), ("publicidade", "Publicidade e eventos"), ("materiais", "Materiais em geral"),
    ("manutencao", "Manutenção"), ("outros_servicos", "Outros serviços"), ("indenizacoes", "Indenizações e restituições"),
    ("pessoal", "Folha, previdência e encargos"), ("repasses", "Repasses a municípios e entidades"),
    ("entre_orgaos", "Entre órgãos do Estado"), ("pessoa_fisica", "Pessoas físicas (diárias, bolsas, serviços)"),
    ("divida", "Dívida, tributos e sentenças"), ("nao_identificado", "Tipo não identificado"),
)
PROVAS = ("empenho", "contrato", "credor", "natureza_do_credor", "nenhuma", "ramo")
ID = {t: i for i, (t, _) in enumerate(TIPOS)}
MIN_DOMINIO = 0.80
LARGOS = ("materiais", "outros_servicos")

# a ordem importa: o objeto específico vem antes do genérico («locação de equipamento médico» é aluguel, «manutenção predial» não é obra)
_OBJETO = tuple((t, re.compile(rx)) for t, rx in (
    ("medicamentos", r"medicament|farmac|\bsoro\b|vacina|insumos? (?:medic|hospitalar|laborator)|material (?:medic|hospitalar|cirurgic)|"
                     r"reagente|orteses?|proteses?|\bopme\b|gases medicinais|oxigenio|curativo|seringa|luvas? (?:de proced|cir)|formula (?:infantil|nutric)|dieta enteral"),
    ("aluguel", r"locacao|aluguel|arrendamento"),
    ("obras", r"\bobras?\b(?! de arte)|reforma|pavimenta|construcao d|drenagem|canaliza|contencao d|urbaniza|desassoreamento|recuperacao estrutural|projeto (?:basico|executivo)"),
    ("alimentacao", r"refeic|alimentacao|generos aliment|merenda|quentinha|\blanche|coffee|hortifruti|carnes?\b|cesta basica|\bagua mineral"),
    ("manutencao", r"manutencao|conserto|reparos?\b|assistencia tecnica"),
    ("tecnologia", r"software|licencas? de uso|informatica|computador|notebook|servidor(?:es)? de rede|tecnologia da informa|data ?center|"
                   r"internet|telefon|telecomunica|link de dados|\bnuvem\b|outsourcing de impress|sistema (?:informatizado|integrado|de gest)|\bti\b"),
    ("mao_de_obra", r"mao[- ]de[- ]obra|terceiriza|limpeza|conservacao predial|vigilancia|seguranca (?:patrimonial|desarmada|armada)|recepc|portaria|brigad|apoio (?:administrativo|operacional)|copeir|jardinagem"),
    ("saude", r"gestao (?:da|de) (?:unidade|hospital|upa)|servicos? (?:medic|hospitalar|de saude|laboratori|de anestesi|de enfermagem)|exames?\b|hemodialise|terapia renal|\buti\b|leitos?\b|radioterapia|home care|analises clinicas"),
    ("transporte", r"passage(?:m|ns)|transporte|combustive|gasolina|diesel|frete|agenciamento de viagen|pneus?\b|vale[- ]transporte"),
    ("agua_luz", r"energia eletrica|fornecimento de (?:agua|gas)|abastecimento de agua|esgoto"),
    ("publicidade", r"publicidade|propaganda|\beventos?\b|cerimonial|assessoria de imprensa|material grafico|impressao grafica"),
    ("equipamentos", r"equipamento|veiculo|viatura|ambulancia|mobiliario|move(?:l|is)\b|ar[- ]condicionado|armament|munic|helicoptero|aeronave|aparelho|maquina"),
    ("materiais", r"material|materiais|aquisicao|fornecimento|uniforme|fardamento|livros?\b|papel\b"),
    ("outros_servicos", r"servico|consultoria|curso|treinamento|contratacao"),
))
# natureza da despesa (Portaria STN/SOF 163/2001: categoria, grupo, modalidade, elemento) que decide sozinha
_ELEMENTO = {"33": "transporte", "34": "mao_de_obra", "37": "mao_de_obra", "40": "tecnologia", "51": "obras", "52": "equipamentos",
             "47": "divida", "91": "divida", "93": "indenizacoes", "14": "pessoa_fisica", "15": "pessoa_fisica", "18": "pessoa_fisica",
             "20": "pessoa_fisica", "36": "pessoa_fisica", "48": "pessoa_fisica", "08": "pessoal", "46": "pessoal", "49": "pessoal", "59": "pessoal"}
# CNAE da atividade principal (IBGE/CONCLA, CNAE 2.3), do prefixo mais longo ao mais curto. Só o que tem um sentido único;
# banco (64), associação (94), consultoria (70) e administração pública (84) não dizem o que foi comprado: ficam de fora.
_CNAE = {"4644": "medicamentos", "4645": "medicamentos", "4771": "medicamentos", "4773": "medicamentos", "21": "medicamentos", "325": "medicamentos",
         "41": "obras", "42": "obras", "43": "obras", "7112": "obras", "2330": "obras", "86": "saude", "87": "saude",
         "4511": "equipamentos", "4512": "equipamentos", "29": "equipamentos", "28": "equipamentos", "30": "equipamentos", "466": "equipamentos", "4754": "equipamentos", "31": "equipamentos",
         "78": "mao_de_obra", "80": "mao_de_obra", "81": "mao_de_obra", "62": "tecnologia", "63": "tecnologia", "61": "tecnologia", "4651": "tecnologia", "4652": "tecnologia", "4751": "tecnologia", "26": "tecnologia",
         "56": "alimentacao", "10": "alimentacao", "11": "alimentacao", "463": "alimentacao", "4711": "alimentacao", "4721": "alimentacao", "4722": "alimentacao", "4724": "alimentacao",
         "77": "aluguel", "68": "aluguel", "49": "transporte", "50": "transporte", "51": "transporte", "52": "transporte", "79": "transporte", "4681": "transporte", "4731": "transporte", "4530": "transporte",
         "35": "agua_luz", "36": "agua_luz", "37": "agua_luz", "73": "publicidade", "8230": "publicidade", "90": "publicidade", "33": "manutencao", "95": "manutencao", "4520": "manutencao",
         "13": "materiais", "14": "materiais", "15": "materiais", "17": "materiais", "18": "materiais", "20": "materiais", "22": "materiais", "25": "materiais", "46": "materiais", "47": "materiais", "58": "materiais"}
_FAZENDA = re.compile(r"MINIST[EÉ]RIO DA FAZENDA|RECEITA FEDERAL|TESOURO NACIONAL|EQUALIZACAO FEDERATIVA|PRECAT[OÓ]RIO|PASEP", re.I)
# o nome diz o ramo quando o CNAE engana (Riocard = «tecnologia», mas vende vale-transporte) ou falta
_NOME = tuple((t, re.compile(rx, re.I)) for t, rx in (
    ("transporte", r"riocard|\bbarcas\b|metrovi[aá]ri|transp\w*\.? ?ferr|ag[eê]ncia de viage"),
    ("saude", r"assist\w*\.? m[eé]dic|\bmutua dos\b|caixa de assist[eê]ncia|plano de sa[uú]de|unimed|hospital e maternidade"),
    ("equipamentos", r"montadora de autom|do brasil autom[oó]veis|ve[ií]culos (?:ltda|s/?a)"),
    ("alimentacao", r"refei[cç][oõ]es|food service|restaurante"),
))
_SAUDE_NO_NOME = re.compile(r"farmac|hospitalar|medicament|cirurgic|laborator|\bmedic", re.I)


@lru_cache(maxsize=200_000)
def do_objeto(objeto: str | None) -> str | None:
    """Tipo pelo objeto do contrato; None quando o texto não diz. Sem acento e sem maiúscula: 172 mil objetos em segundos, não em 1 min."""
    t = "".join(c for c in unicodedata.normalize("NFD", (objeto or "")[:600].lower()) if not unicodedata.combining(c))
    return next((k for k, rx in _OBJETO if rx.search(t)), None)


def da_natureza(natureza: str | None) -> str | None:
    """Tipo que a natureza da despesa decide sozinha. Os elementos 30, 32 (material), 39 (serviço de empresa) e 92 (exercício
    anterior) são largos demais: devolvem None, e o objeto ou o credor decide."""
    n = re.sub(r"\D", "", natureza or "")
    if len(n) < 6:
        return None
    grupo, modalidade, elemento = n[1], n[2:4], n[4:6]
    if grupo in "26":
        return "divida"
    if elemento in ("47", "91"):
        return "divida"
    if grupo == "1":
        return "mao_de_obra" if elemento == "34" else "pessoal"
    if modalidade in ("40", "41", "42", "50", "60", "70") or elemento in ("41", "42", "43"):
        return "repasses"
    if modalidade == "91":
        return "entre_orgaos"
    return _ELEMENTO.get(elemento)


def do_cnae(cnae: str | None) -> str | None:
    c = re.sub(r"\D", "", cnae or "")
    return next((_CNAE[c[:n]] for n in (4, 3, 2) if c[:n] in _CNAE), None) if len(c) == 7 else None


def _proc(s) -> tuple | None:
    """Nº do processo comparável entre fontes («SEI-070002/000123/2026» = «70002/123/2026»)."""
    m = re.search(r"(\d{5,6})/(\d{3,6})/(\d{4})", str(s or ""))
    return (m[1].zfill(6), int(m[2]), m[3]) if m else None


def _digitos(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


_VISTO: dict = {}


def _dos_contratos(con: sqlite3.Connection, q) -> tuple[dict, dict]:
    """(tipo por processo, tipo dominante por raiz de CNPJ). Ler 170 mil objetos custa meio minuto e eles mudam uma vez por dia:
    fica na memória do processo enquanto as duas tabelas não crescerem."""
    tabs = ("contratos_siga", "contratos_tcerj")
    chave = (tuple(q("PRAGMA database_list")[0])[2] or id(con), *(tuple(q(f"SELECT COUNT(*), MAX(rowid) FROM {t}")) for t in tabs))
    if _VISTO.get("chave") == chave:
        return _VISTO["valor"]
    por_proc: dict[tuple, str] = {}
    conta: dict[str, Counter] = defaultdict(Counter)
    for tab in tabs:
        for p, obj, cnpj in q(f"SELECT processo, objeto, cnpj FROM {tab} WHERE objeto <> ''"):
            t = do_objeto(obj)
            if not t:
                continue
            if k := _proc(p):
                por_proc.setdefault(k, t)
            if len(d := _digitos(cnpj)) == 14:
                conta[d[:8]][t] += 1
    do_objeto.cache_clear()
    ramo = {d: t for d, c in conta.items() for t, n in c.most_common(1) if n >= MIN_DOMINIO * sum(c.values())}
    _VISTO.update(chave=chave, valor=(por_proc, ramo))
    return por_proc, ramo


class Classificador:
    """Lê uma vez NL, NE e contratos; depois `de(...)` responde por OB."""

    def __init__(self, con: sqlite3.Connection, ano: int):
        def q(sql: str, par: tuple = ()) -> list:
            try:
                return con.execute(sql, par).fetchall()
            except sqlite3.OperationalError as e:               # base sem a tabela (teste, nó sem espelho): a prova falta, e é dita
                if "no such" not in str(e):
                    raise
                return []
        self.ne_da_nl = {(u, n): ne for n, u, ne in q("SELECT numero, ug_emitente, ne FROM nl_siafe WHERE numero LIKE ? AND ne <> ''", (f"{int(ano)}%",))}
        self.nat_da_ne: dict[tuple, str] = {}
        por_proc: dict[tuple, set] = defaultdict(set)
        for n, u, nat, p in q("SELECT numero, ug_emitente, natureza, processo FROM ne_siafe WHERE natureza <> ''"):
            self.nat_da_ne[(u, n)] = str(nat)
            if k := _proc(p):
                por_proc[k].add(str(nat))
        self.nat_do_proc = {k: next(iter(v)) for k, v in por_proc.items() if len(v) == 1}
        self.obj_do_proc, self.ramo = _dos_contratos(con, q)
        self.cnae = {_digitos(c)[:8]: t for c, x in q("SELECT cnpj, cnae FROM receita_credor WHERE cnae <> ''") if (t := do_cnae(x))}

    def de(self, *, categoria: str, credor: str | None, nome: str | None, ug: str, ug_liquidante: str | None, nl: str | None,
           processo: str | None) -> tuple[int, int]:
        """(posição em TIPOS, posição em PROVAS)."""
        fim = lambda t, p: (ID[t], PROVAS.index(p))  # noqa: E731
        ne = self.ne_da_nl.get((ug_liquidante, nl)) or self.ne_da_nl.get((ug, nl)) if nl else None
        k = _proc(processo)
        nat = (self.nat_da_ne.get((ug_liquidante, ne)) or self.nat_da_ne.get((ug, ne))) if ne else None
        nat = nat or (self.nat_do_proc.get(k) if k else None)
        if t := da_natureza(nat):
            return fim(t, "empenho")
        if _FAZENDA.search(nome or ""):
            return fim("divida", "natureza_do_credor")
        if categoria in ("ente_publico", "unidade_do_estado", "generico", "pessoa_fisica"):
            return fim({"ente_publico": "repasses", "unidade_do_estado": "entre_orgaos", "generico": "pessoal",
                        "pessoa_fisica": "pessoa_fisica"}[categoria], "natureza_do_credor")
        do_contrato, do_credor = self.obj_do_proc.get(k) if k else None, self.ramo.get(_digitos(credor)[:8])
        el = re.sub(r"\D", "", nat or "")[4:6]                    # largo, mas é o empenho quem diz: material ou serviço
        largo = {"30": "materiais", "32": "materiais", "39": "outros_servicos"}.get(el)
        pelo_nome = next((t for t, rx in _NOME if rx.search(nome or "")), None)
        # o tipo específico vence; «materiais» e «outros serviços» só ficam quando nenhuma prova diz mais do que isso
        cadeia = ((do_contrato, "contrato"), (do_credor, "credor"), (pelo_nome, "ramo"), (self.cnae.get(_digitos(credor)[:8]), "ramo"))
        for t, prova in cadeia:
            if t and t not in LARGOS:
                return fim(t, prova)
        if largo == "materiais" and _SAUDE_NO_NOME.search(nome or ""):
            return fim("medicamentos", "ramo")
        for t, prova in ((largo, "empenho"), *cadeia):
            if t:
                return fim(t, prova)
        return fim("nao_identificado", "nenhuma")
