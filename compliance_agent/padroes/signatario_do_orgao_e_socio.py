# -*- coding: utf-8 -*-
"""Quem assina pelo órgão, ou foi designado fiscal do contrato, é sócio da empresa que o órgão contrata.

ORIGEM (casos do vault): PMERJ × Casa de Saúde Santa Mônica (SEI-350208/001164/2026, contrato 147243990): o extrato do contrato 555/2023 nomeia fiscal
um capitão médico que entrou na sociedade seis meses antes. FSERJ × CMP Campos (SEI-080002/001284/2024, planilha enviada aos fiscais, 97583591): a
fiscal do contrato 365/2024 era sócia da contratada desde 2023. FSERJ × AMQ Rio (SEI-080002/017327/2024, 80460558): a direção da unidade diz que o
serviço foi prestado a contento e pede o pagamento três semanas depois de entrar na sociedade.

SINAL: nome de três termos ou mais que está (a) no quadro de sócios da empresa na Receita, atual ou passado, (b) na folha do Estado com os dígitos
visíveis do CPF iguais aos do quadro e (c) no processo, assinando como agente do órgão ou designado fiscal ou gestor.
Empresa do processo: a que recebeu OB nele. Se o processo ainda não tem OB nenhuma, vale a empresa do contrato no documento que designa.
  · forte = fiscal, atesto, autorização ou direção da unidade enquanto era sócio; e só uma pessoa com aquele nome na folha;
  · medio = qualquer outra assinatura do órgão; ato até um ano antes de entrar ou depois de sair; data não lida; ou nome repetido na folha.
HOMÔNIMO: nome sem CPF comparável não acende. No acervo inteiro (39.963 pastas, 31/12/2026), 63.000 assinaturas e designações levam nome de sócio de
fornecedor; das que não têm par na folha, as lidas eram todas de gente da própria empresa (contrato assinado com certificado digital, habilitação).
FORA (por código): usuário externo e representante, que assinam pela empresa; associação de apoio à escola, cooperativa, fundação, consórcio e estatal, cujo
dirigente é eleito ou nomeado (210 diretores de escola que presidem a associação dela, SEI-030001/083414/2025); pensionista; fiscal do contrato de
OUTRA empresa, em que a dele só participou da cotação (SEI-080002/006218/2024, SEI-080007/000665/2024); quem deixou a sociedade mais de um ano
antes do ato (SEI-080002/015155/2026); e processo que paga outra clínica e só anexa a página do Diário Oficial em que está o contrato da empresa dele (9 dos
13 primeiros achados da medição, como SEI-350208/001153/2026 e SEI-350208/001174/2026).
INOCENTES NÃO EXCLUÍDAS: cota mínima em sociedade de médicos, só para receber plantão; nomeação de fiscais em bloco; designação sem nenhum atesto
assinado; saída da sociedade ainda não levada à Receita. O nome da pessoa não sai no achado: vão o cargo e o documento.
IRMÃS: `diretor_socio` (portaria × TAC da Fundação Saúde), `assina_pela_empresa` (servidor que assina pela contratada), `atesta_e_recebe` (empregado dela).
Norma: Lei 14.133/2021 art. 7º, III, e art. 9º, §1º; Lei 8.666/1993 art. 9º, III; Decreto-Lei RJ 220/1975 art. 40, V.
"""
from __future__ import annotations

import re
from datetime import date

from compliance_agent.dominio import processo_id as PI
from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.identidade_pessoa import COMPATIVEL, comparar_cpf, normalizar_nome, posicoes_folha, posicoes_qsa
from compliance_agent.padroes import _pagamento_comum as C

ID = "signatario_do_orgao_e_socio"
PERTO_DIAS = 365
_NATUREZA_FORA = {"2011", "2038", "2143", "2151"}        # empresa pública, economia mista, cooperativa, consórcio
_ASS = re.compile(r"assinado\s+eletronicamente\s+por\s+([^,;\d]{8,90}),\s*([^;]{0,120}?),?\s*em\s+(\d\d/\d\d/20\d\d)", re.I)
_PELA_EMPRESA = re.compile(r"EXTERN|CIDADA|\bSOCI[OA]\b|REPRESENTANTE|PROCURADOR DA EMPRESA|ADVOGAD|\bCPF\b|IDENTIDADE|PROPRIETARI|EMPRESARI")
_DIRECAO = re.compile(r"\bDIRE(?:TOR|CAO)|SUPERINTEND|PRESIDENTE|SECRETARI[OA]|COMANDANTE")
_ATESTA = re.compile(r"\batest(?:o|amos|ado)\b|prestados? a conten[td]o", re.I)
_AUTORIZA = re.compile(r"\bautorizo\b", re.I)
_TIT_DESIGNA = re.compile(r"portaria|designa|nomea|fisca(?:l|is)|gestor|boletim|\bcontrato\b|publica|di[aá]rio oficial", re.I)
_FISCAL = re.compile(r"\bfisca(?:l|is)\b|\bgestor(?:a|es)?\b", re.I)
# o que vem logo depois do nome de quem é designado: a identidade funcional, a lotação ou a própria função
_IDENTIFICA = re.compile(r"^\W{0,4}(?:(?:FISCAL|GESTOR|SUPLENTE|PPM|HCPM)\b|[\w /.–-]{0,40}?\b(?:ID\b|ID\.|MATR|MAT\.|RG\b)|\d{6,9}\b)", re.I)
_REPRESENTA = re.compile(r"representad|representante|respons[aá]vel legal|s[oó]ci[oa]|contratad[oa] ?:|procurador", re.I)
_CNPJ = re.compile(r"\d{2}\.\d{3}\.\d{3}/\d{4}")
_DATA_ASSINATURA = re.compile(r"assinatura\W{0,4}(\d\d/\d\d/20\d\d)", re.I)
_PALAVRA = re.compile(r"[A-Za-zÀ-ÿ'´`]+")


def _iso(s: str | None) -> date | None:
    s = str(s or "")
    return C.data_ymd(s[:4], s[4:6], s[6:8]) if re.fullmatch(r"\d{8}", s) else None


def _fim_do_mes(s: str | None) -> date | None:
    """'2025-05' (último quadro mensal em que a pessoa aparece) → 28/05/2025."""
    return C.data_ymd(s[:4], s[5:7], 28) if s else None


def servidores_socios(con) -> dict[str, list[dict]]:
    """{nome: [{raiz, empresa, qualificacao, de, ate, socios, orgao, cargo, unico}]}: sócio de empresa comercial cujo CPF visível bate com o da folha."""
    from compliance_agent.socio_na_folha import entidade_nao_comercial
    empresas = {r[0]: r[1] for r in con.execute("SELECT cnpj_basico, razao_social, natureza_cod FROM empresas_min WHERE natureza_cod LIKE '2%'")
                if r[2] not in _NATUREZA_FORA and not entidade_nao_comercial(r[1])}
    quadro: dict[str, dict] = {}
    n_socios: dict[str, int] = {}
    linhas = [(*r, None) for r in con.execute("SELECT cnpj_basico, nome_norm, doc_socio, qualificacao_txt, data_entrada FROM socios_receita WHERE ident = '2'")]
    for r in linhas:
        n_socios[r[0]] = n_socios.get(r[0], 0) + 1
    linhas += con.execute("SELECT cnpj_basico, nome_norm, doc_socio, qualificacao, data_entrada, visto_ate FROM socio_historico "
                          "WHERE status = 'saiu' AND doc_socio LIKE '***%'").fetchall()
    for raiz, nome, doc, qual, de, ate in linhas:      # quem segue no quadro vem antes de quem saiu
        if raiz in empresas and len(nome.split()) >= 3:
            quadro.setdefault(nome, {}).setdefault((raiz, doc), (qual, de, ate))
    nomes, folha = sorted(quadro), {}
    for i in range(0, len(nomes), 500):
        lote = nomes[i:i + 500]
        for f in con.execute("SELECT nome, cpf, fonte, min(competencia), max(competencia), orgao_nome, cargo FROM registros_folha "
                             f"WHERE nome IN ({','.join('?' * len(lote))}) AND orgao_nome NOT LIKE '%PENS%' GROUP BY 1, 2, 3, 6, 7", lote):
            folha.setdefault(f[0], []).append(f)
    out: dict[str, list[dict]] = {}
    for nome, fs in folha.items():
        for (raiz, doc), (qual, de, ate) in quadro[nome].items():
            meus = [f for f in fs if comparar_cpf(posicoes_qsa(doc), posicoes_folha(f[1], f[2], f[3]))[0] == COMPATIVEL]
            if not meus:
                continue
            f = max(meus, key=lambda f: (f[2] == "gesperj_estado", f[4]))
            out.setdefault(nome, []).append({
                "raiz": raiz, "empresa": empresas[raiz], "qualificacao": qual or "sócio", "de": _iso(de), "ate": _fim_do_mes(ate),
                "socios": n_socios.get(raiz, 0), "orgao": f[5], "cargo": f[6] or "", "unico": len({x[1] for x in fs if x[2] == f[2]}) == 1})
    return out


def do_mesmo_ato(t: str, pos: int, socio: dict) -> bool:
    """A empresa citada é a do ato em que o nome aparece? O boletim da PM e a página do Diário trazem dezenas de contratos, cada um com os seus fiscais: vale a
    última empresa antes do nome. Sem empresa antes, vale a citação depois, se o documento não traz outro CNPJ."""
    r = socio["raiz"]
    cnpj = f"{r[:2]}.{r[2:5]}.{r[5:]}"
    comeco = " ".join(socio["empresa"].split()[:3])
    rx = re.compile(re.escape(cnpj) + (r"|" + r"\W+".join(map(re.escape, re.findall(r"\w+", comeco))) if len(comeco) >= 10 else ""), re.I)
    citada = [m.end() for m in rx.finditer(t)]
    antes = [p for p in citada if p <= pos]
    if antes:
        meio = t[antes[-1]:pos]
        return "INSTRUMENTO:" not in meio and all(c.startswith(cnpj) for c in _CNPJ.findall(meio))
    return bool(citada) and all(c.startswith(cnpj) for c in _CNPJ.findall(t))


def data_da_designacao(t: str, pos: int) -> date | None:
    """A data da assinatura escrita no próprio ato (até 1.500 letras depois do nome). Sem ela, a do documento, se é curto: no PDF com dezenas de contratos
    (SEI-350208/001087/2026, 146264149) a última assinatura é de outro ato."""
    m = _DATA_ASSINATURA.search(t, pos, pos + 1500)
    d = C.data_br(m[1]) if m else None
    return d if possivel(d) else C.data_do_atesto(t) if len(t) < 20_000 else None


def assinaturas(texto: str, nomes) -> list[dict]:
    """[{nome, cargo, em, papel}] de quem está em `nomes` e assina como agente do órgão."""
    out = []
    for m in _ASS.finditer(texto):
        nome, cargo, em = normalizar_nome(m[1]), normalizar_nome(m[2]), C.data_br(m[3])
        if nome not in nomes or not cargo or _PELA_EMPRESA.search(cargo) or not possivel(em):
            continue
        antes = texto[max(0, m.start() - 6000):m.start()]
        papel = ("atestou" if _ATESTA.search(antes) else "autorizou" if _AUTORIZA.search(antes) else
                 "assinou na direção da unidade" if _DIRECAO.search(cargo) else "assinou")
        out.append({"nome": nome, "cargo": cargo, "em": em, "papel": papel})
    return out


def designados(t: str, nomes) -> list[tuple[str, int]]:
    """[(nome, posição)] de quem está em `nomes` e aparece como fiscal ou gestor, com a identificação funcional ao lado. `t` = texto em uma linha."""
    out, trechos = [], []
    for m in _FISCAL.finditer(t):                  # janelas que se tocam viram uma só
        ini, fim = max(0, m.start() - 60), m.end() + 700
        if trechos and ini <= trechos[-1][1]:
            trechos[-1][1] = fim
        else:
            trechos.append([ini, fim])
    for ini, fim in trechos:
        janela = t[ini:fim]
        palavras = [(normalizar_nome(p[0]), p.start(), p.end()) for p in _PALAVRA.finditer(janela)]
        for i in range(len(palavras) - 2):
            for k in range(min(8, len(palavras) - i), 2, -1):
                nome = " ".join(p[0] for p in palavras[i:i + k])
                if nome in nomes:
                    a, b = palavras[i][1], palavras[i + k - 1][2]
                    if _IDENTIFICA.match(janela[b:b + 70]) and not _REPRESENTA.search(janela[max(0, a - 60):a]):
                        out.append((nome, ini + a))
                    break
    return out


def na_sociedade(em: date | None, s: dict) -> str | None:
    """'durante', 'perto' (até um ano antes de entrar ou depois de sair), 'sem_data' ou None (longe)."""
    if not em or not s["de"]:
        return "sem_data"
    if s["de"] <= em and (not s["ate"] or em <= s["ate"]):
        return "durante"
    longe = (s["de"] - em).days if em < s["de"] else (em - s["ate"]).days
    return "perto" if longe <= PERTO_DIAS else None


def _grau(ato: dict, quando: str, s: dict) -> str:
    return "forte" if quando == "durante" and ato["papel"] != "assinou" and s["unico"] else "medio"


_SOCIOS: dict[str, list[dict]] = {}          # lidos antes do fork: os processos-filhos herdam
_PAGAS: dict[str, set[str]] = {}             # pasta → raízes que receberam OB no processo
_COM_OB: set[str] = set()                    # pastas de processo que já pagou alguém


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    pagas, atos, cob = _PAGAS.get(pasta.name, set()), {}, {"longe_da_sociedade": 0, "fiscal_de_outra_empresa": 0}
    if not pagas and pasta.name in _COM_OB:        # pagou só empresa de que nenhum servidor é sócio
        return [], cob
    for d in sel:
        designa = _TIT_DESIGNA.search(str(d.get("titulo") or ""))
        if not pagas and not designa:
            continue
        texto = C.ler(pasta, man, d)
        achou = assinaturas(texto, _SOCIOS) if pagas else []
        if designa and len(texto) < 400_000:
            t = " ".join(texto.split())
            achou += [{"nome": n, "cargo": "", "em": data_da_designacao(t, p), "papel": "designado fiscal ou gestor", "pos": p} for n, p in designados(t, _SOCIOS)]
        for a in achou:
            for s in _SOCIOS[a["nome"]]:
                fiscal = "pos" in a
                if (pagas and s["raiz"] not in pagas) or (fiscal and not do_mesmo_ato(t, a["pos"], s)):
                    cob["fiscal_de_outra_empresa"] += fiscal
                    continue
                quando = na_sociedade(a["em"], s)
                if not quando:
                    cob["longe_da_sociedade"] += 1
                    continue
                atos.setdefault((a["nome"], s["raiz"]), []).append({**a, "doc": C.numero_doc(d), "quando": quando, "grau": _grau(a, quando, s), "socio": s})
    return [{"processo": C.processo(pasta.name), "atos": v} for v in atos.values()], cob


def _pastas_das_empresas(con, raizes: set[str]) -> tuple[dict[str, set[str]], dict[str, float], set[str]]:
    """({pasta: raízes pagas nela}, {raiz: total pago por OB}, pastas com alguma OB). Uma varredura só da tabela."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    pastas: dict[str, set[str]] = {}
    total: dict[str, float] = {}
    com_ob: set[str] = set()
    for proc, raiz, valor in con.execute("SELECT processo, CASE WHEN length(credor) = 14 THEN substr(credor, 1, 8) END, sum(valor) "
                                         f"FROM ob_orcamentaria_siafe WHERE {ob_paga_sql(con)} GROUP BY 1, 2"):
        tag = PI.pasta(proc)
        if tag:
            com_ob.add(tag)
        if raiz in raizes:
            total[raiz] = total.get(raiz, 0.0) + float(valor or 0)
            if tag:
                pastas.setdefault(tag, set()).add(raiz)
    return pastas, total, com_ob


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    global _SOCIOS, _PAGAS, _COM_OB
    con = C.con_ro()
    try:
        _SOCIOS = servidores_socios(con)
        _PAGAS, total, _COM_OB = _pastas_das_empresas(con, {s["raiz"] for v in _SOCIOS.values() for s in v})
        brutos, cob, n = C.varrer_acervo(None, _do_processo, so, limite)
        obs = C.obs_pagas(con, [b["processo"] for b in brutos])
    finally:
        con.close()
    cob |= {"servidores_socios_de_fornecedor": len(_SOCIOS), "processos_que_pagam_empresa_deles": len(_PAGAS)}
    achados = []
    for b in brutos:
        atos = sorted(b["atos"], key=lambda a: (a["grau"] != "forte", a["em"] or date.max))
        a, s = atos[0], atos[0]["socio"]
        if not total.get(s["raiz"]):
            cob["empresa_sem_pagamento"] = cob.get("empresa_sem_pagamento", 0) + 1
            continue
        aqui = C.pago([o for o in obs.get(b["processo"], []) if str(o["credor"])[:8] == s["raiz"]])
        docs = "; ".join(dict.fromkeys(f"{x['doc']}: {x['papel']}" + (f" em {x['em']:%d/%m/%Y}" if x["em"] else ", data não lida")
                                       + (f" ({x['cargo'].lower()})" if x["cargo"] else "") for x in atos[:3]))
        achados.append({
            "processo": b["processo"], "grau": a["grau"], "cnpj_raiz": s["raiz"], "empresa": s["empresa"], "valor_pago_ob": aqui, "credor": s["empresa"],
            "fato": f"{s['raiz']}|{s['de']}|{a['papel']}",
            "prova": (f"{docs}. A mesma pessoa é «{s['qualificacao']}» de {s['empresa']} desde {s['de']:%d/%m/%Y}" if s["de"] else
                      f"{docs}. A mesma pessoa é «{s['qualificacao']}» de {s['empresa']}, sem data de entrada")
                     + (f" até {s['ate']:%m/%Y}" if s["ate"] else "")
                     + f"; na folha: {s['cargo'].lower() or 'cargo não informado'}, {s['orgao']}; dígitos visíveis do CPF iguais na Receita e na folha",
            "porque": (f"o agente do órgão não pode participar da execução do contrato nem fiscalizar a própria empresa. Pago à empresa por OB, em todos os "
                       f"processos: R$ {C.fmt(total[s['raiz']])}. Inocentes não excluídas: cota pequena, só para receber plantão (sócios hoje: {s['socios']}); nomeação "
                       "em bloco; designação sem atesto assinado. Pedir os atestos, a ficha funcional e o contrato social"),
            "fonte": "documento nos autos (SEI) × quadro de sócios da Receita × folha do Estado × OB do SIAFE"})
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo × socios_receita/socio_historico × registros_folha × SIAFE")
