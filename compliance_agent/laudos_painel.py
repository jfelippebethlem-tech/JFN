"""LAUDOS DO MOTOR (E11, `laudos_v2` no PG) para o painel — só leitura, sem LLM.

POR QUE EXISTE (22/12/2026, dono: «queremos ter os detalhamentos dos casos, nao apenas os graves»): Casos › Perícias só
lia a tabela antiga `pericia_integral` (parou em 28/11). Os laudos do motor atual, por processo e com cada achado
ancorado na citação literal, existiam só no PG. Aqui eles saem no MESMO formato da lista e da
ficha antigas, para uma tela só.

Honestidade: o estado é o do laudo (PROPOSTA/INCERTO); CONFERIDO só quando o E12 (Opus) conferiu ESTE laudo, depois de
gravado, e confirmou; se rebaixou ou contestou, sai REBAIXADO NA CONFERÊNCIA com a justificativa; eixo sem peça nos autos fica com grau nulo e o motivo, nunca «sem sinal»; grau 0 em eixo INCERTO também vira
nulo (o laudo diz que «sem sinal» não se afirma com peça não lida); OB sem estado VERIFICADO = None.
Laudo SEM LEITURA (nenhum documento julgado: a captura do SEI ainda não chegou — 1.509 de 2.480 em 22/12) não é
perícia: não entra na lista, não cobre a perícia antiga e só aparece contado (`sem_leitura`).
"""
from __future__ import annotations

import re

from compliance_agent.cpf_cnpj import mascarar_payload

_PONTO = {"conforme": "atende", "desconforme": "nao_atende", "nao_se_aplica": "nao_se_aplica", "indeterminado": "indeterminado"}
REBAIXADO = "LAUDO · REBAIXADO NA CONFERÊNCIA"
AJUSTA = "ajusta"                     # caíram achados, mas a nota ficou: conferido
CORTE_ANTIGO = 400                      # `periciar.MAX_TEXTO_ACHADO` dos laudos gravados até 26/12/2026
CONTRA = ("rebaixa", "diverge")       # vereditos da conferência que tiram o laudo dos «conferidos» e o achado dos «graves»
# a última conferência de cada laudo; só vale se for posterior a ele (o laudo refeito ainda não foi conferido)
_CONF = ("(SELECT DISTINCT ON (ref) ref, em, veredito, motivo, resposta FROM \"{esq}\".conferencia_e12 WHERE alvo = 'laudo' AND estado = 'CONFERIDO' "
         "ORDER BY ref, em DESC) c")
# a agregação fica no PG: os laudos vigentes somam ~44 MB de JSON
_LIDO = "coalesce((l.cobertura->>'docs_julgados')::int, 0) > 0"
_SQL_LISTA = """
SELECT l.processo, l.grau_global, l.estado_global, l.modelo, l.prompt_version, l.criado_em::text,
       l.cobertura->>'leitura', (l.cobertura->>'fracao')::float8,
       CASE WHEN l.laudo->>'ob_paga_estado' = 'VERIFICADO' THEN (l.laudo->>'ob_paga')::float8 END,
       e.grau_max, e.graves, e.n,
       coalesce(c.em >= l.criado_em, false), (l.laudo->>'ob_ente_publico')::float8,
       CASE WHEN c.em >= l.criado_em THEN c.veredito END, CASE WHEN c.em >= l.criado_em THEN c.motivo END
FROM "{esq}".laudos_v2 l
LEFT JOIN """ + _CONF + """ ON c.ref = l.processo
CROSS JOIN LATERAL (
    SELECT max(CASE WHEN x.value->>'estado' = 'PROPOSTA' OR (x.value->>'grau')::int > 0 THEN (x.value->>'grau')::int END) AS grau_max,
           string_agg(x.key, ', ' ORDER BY x.key) FILTER (WHERE (x.value->>'grau')::int >= 2) AS graves,
           sum(jsonb_array_length(CASE WHEN jsonb_typeof(x.value->'achados') = 'array' THEN x.value->'achados' ELSE '[]'::jsonb END)) AS n
    FROM jsonb_each(l.laudo->'eixos') x) e
WHERE l.vigente AND """ + _LIDO + " {filtro}"


def _conectar():
    """(conexão, esquema) do motor; quem chama fecha. Sem DSN ou PG fora = exceção (a rota diz INDISPONÍVEL)."""
    from compliance_agent.aplicacao.estagios import conferir
    return conferir.conectar({}), conferir.esquema_vigente()


def _estado(estado: str | None, conferido: bool, veredito: str | None = None) -> str:
    if conferido and veredito in CONTRA:
        return REBAIXADO
    return "LAUDO · " + ("CONFERIDO" if conferido else estado or "INCERTO")


def nota_mantida(processo: str, laudo_eixos: dict, resposta: str | None) -> bool:
    """O «rebaixa» que só tirou achados: a conferência disse quais caíram, todos existem no laudo e a maior nota não mudou (26/12/2026:
    3 laudos com os graves de pé saíam da conta dos graves). Sem a lista, ou com id que não bate, vale o «rebaixa». Puro."""
    from compliance_agent.aplicacao.estagios.conferir import achados_derrubados, id_do_achado
    caiu = {(processo, i, d): "" for i, d in achados_derrubados(resposta)}
    existem = {(processo, id_do_achado(n, i, r), str(a.get("doc_id") or "")) for n, e in laudo_eixos.items()
               for r in (False, True) for i, a in enumerate(e.get("achados_reaproveitados" if r else "achados") or [])}
    if not caiu or not caiu.keys() <= existem:
        return False
    antes, depois = ([g for e in xs.values() if (g := _grau(e)) is not None] for xs in (laudo_eixos, de_pe(processo, laudo_eixos, caiu)))
    return bool(antes) and max(depois, default=None) == max(antes)


def ajustados(con, esq: str, processo: str | None = None) -> set[str]:
    """Processos com `nota_mantida`: seguem conferidos, só sem os achados que caíram."""
    linhas = con.execute(f'SELECT l.processo, l.laudo->\'eixos\', c.resposta FROM "{esq}".laudos_v2 l JOIN {_CONF.format(esq=esq)} ON c.ref = l.processo '
                         "WHERE l.vigente AND c.em >= l.criado_em AND c.veredito = 'rebaixa' AND c.resposta LIKE '%%achados_derrubados%%'"
                         + (" AND l.processo = %s" if processo else ""), (processo,) if processo else ()).fetchall()
    return {p for p, eixos, r in linhas if nota_mantida(p, eixos, r)}


def vereditos(con, esq: str) -> dict[str, tuple[str, str]]:
    """{processo: (veredito, justificativa)} da conferência que vale para o laudo vigente."""
    linhas = con.execute(f'SELECT l.processo, c.veredito, c.motivo FROM "{esq}".laudos_v2 l JOIN {_CONF.format(esq=esq)} ON c.ref = l.processo '
                         "WHERE l.vigente AND c.em >= l.criado_em AND c.veredito IS NOT NULL").fetchall()
    ajuste = ajustados(con, esq)
    return {p: (AJUSTA if p in ajuste else v, mascarar_payload(m)) for p, v, m in linhas}


def contestados(con, esq: str, processo: str | None = None) -> dict[tuple[str, str, float], str]:
    """{(processo, doc_id, valor em risco): porquê} que a conferência vigente contestou (26/12/2026)."""
    from compliance_agent.aplicacao.estagios.conferir import valores_contestados
    linhas = con.execute(f'SELECT l.processo, c.resposta FROM "{esq}".laudos_v2 l JOIN {_CONF.format(esq=esq)} ON c.ref = l.processo '
                         "WHERE l.vigente AND c.em >= l.criado_em AND c.resposta LIKE '%%valores_contestados%%'"
                         + (" AND l.processo = %s" if processo else ""), (processo,) if processo else ()).fetchall()
    return {(p, d, v): mascarar_payload(porque) for p, r in linhas for (d, v), porque in valores_contestados(r).items()}


def derrubados(con, esq: str, processo: str | None = None) -> dict[tuple[str, str, str], str]:
    """{(processo, id do achado, doc_id): porquê} dos achados que caíram na conferência vigente, mesmo com o laudo confirmado."""
    from compliance_agent.aplicacao.estagios.conferir import achados_derrubados
    linhas = con.execute(f'SELECT l.processo, c.resposta FROM "{esq}".laudos_v2 l JOIN {_CONF.format(esq=esq)} ON c.ref = l.processo '
                         "WHERE l.vigente AND c.em >= l.criado_em AND c.resposta LIKE '%%achados_derrubados%%'"
                         + (" AND l.processo = %s" if processo else ""), (processo,) if processo else ()).fetchall()
    return {(p, i, d): mascarar_payload(porque) for p, r in linhas for (i, d), porque in achados_derrubados(r).items()}


# para quem lista achados direto no PG (`e` = eixo, `x(a, i)` = achado e posição): tira os derrubados; recebe `chaves_derrubadas`
SEM_DERRUBADO = " AND NOT (l.processo || '|' || e.key || '/' || (i - 1) || '|' || coalesce(a->>'doc_id', '')) = ANY(%s)"


def chaves_derrubadas(con, esq: str) -> list[str]:
    return ["|".join(k) for k in derrubados(con, esq)]


ROTULO_EIXO = {"contratacao": "Contratação", "preco": "Preço", "execucao": "Execução", "juridico": "Jurídico", "contabil": "Contábil",
               "societario": "Societário", "beneficios": "Benefícios"}


def sem_id_interno(texto: str | None, eixos: dict) -> str | None:
    """Troca o id do achado («contabil/5», «preco/r4») pelo nome do eixo e do ponto: o leitor não tem como abrir um id. Puro."""
    from compliance_agent.aplicacao.estagios.periciar import EIXOS
    pontos = {p["id"]: p["texto"].split(" (")[0] for e in EIXOS for p in e["pontos"]}

    def nome(m) -> str:
        xs = (eixos.get(m[1]) or {}).get("achados_reaproveitados" if m[2] else "achados") or []
        ponto = pontos.get(xs[int(m[3])].get("ponto")) if int(m[3]) < len(xs) else None
        return f"{ROTULO_EIXO[m[1]]}: «{ponto}»" if ponto else f"outro achado de {ROTULO_EIXO[m[1]]}"
    return re.sub(rf"\b({'|'.join(ROTULO_EIXO)})/(r?)(\d+)\b", nome, texto) if texto else texto


def de_pe(processo: str, eixos: dict, caiu: dict) -> dict:
    """{eixo: eixo só com o que ficou de pé na conferência} (`periciar.eixo_de_pe`). O laudo gravado não muda."""
    from compliance_agent.aplicacao.estagios.conferir import id_do_achado
    from compliance_agent.aplicacao.estagios.periciar import eixo_de_pe
    return {n: eixo_de_pe(e, {i for i, a in enumerate(e.get("achados") or []) if (processo, id_do_achado(n, i), str(a.get("doc_id") or "")) in caiu})
            for n, e in eixos.items()}


def contestacao(contra: dict, processo: str, a: dict) -> str | None:
    v = a.get("valor_em_risco")
    return contra.get((processo, str(a.get("doc_id") or ""), round(float(v), 2))) if isinstance(v, (int, float)) else None


def listar(con=None, esq: str | None = None) -> list[dict]:
    proprio = con is None
    if proprio:
        con, esq = _conectar()
    try:
        linhas = con.execute(_SQL_LISTA.format(esq=esq, filtro="")).fetchall()
        caiu, ajuste = derrubados(con, esq), ajustados(con, esq)
        com = con.execute(f'SELECT processo, laudo->\'eixos\' FROM "{esq}".laudos_v2 WHERE vigente AND processo = ANY(%s)',
                          (sorted({k[0] for k in caiu}),)).fetchall() if caiu else []
    finally:
        if proprio:
            con.close()
    itens = [{"processo": p, "rodada": None, "grau_global": g, "grau_max": gm, "eixos_graves": graves or "", "n_achados": int(n or 0),
             "estado": _estado(est, conf, AJUSTA if p in ajuste else ver), "veredito": AJUSTA if p in ajuste else ver, "veredito_motivo": mascarar_payload(vm), "modelo": f"claude:{mod}", "versao_prompt": pv, "valor_pago": ob, "valor_ente_publico": pub, "criado_em": em[:19],
             "leitura": lt, "fracao_lida": fr, "regime": None, "origem": "motor"}
            for p, g, est, mod, pv, em, lt, fr, ob, gm, graves, n, conf, pub, ver, vm in linhas]
    restam = {p: de_pe(p, eixos, caiu) for p, eixos in com}
    for x in itens:                      # achado derrubado não conta em número nenhum; a nota original vai ao lado
        x["grau_original"] = None
        if (eixos := restam.get(x["processo"])) is None:
            continue
        notas = {n: _grau(e) for n, e in eixos.items()}
        resta = max((g for g in notas.values() if g is not None), default=None)
        x.update(grau_original=x["grau_max"] if resta != x["grau_max"] else None, grau_max=resta, grau_global=_global(x["grau_global"], eixos),
                 eixos_graves=", ".join(sorted(n for n, g in notas.items() if (g or 0) >= 2)), n_achados=sum(len(e.get("achados") or []) for e in eixos.values()))
    return itens


def _global(gravado: int | None, eixos: dict) -> int | None:
    """Nota global só pelos achados de pé, nunca acima da gravada; laudo sem nota global continua sem."""
    from compliance_agent.aplicacao.estagios.periciar import grau_global
    resta = grau_global(eixos)
    return gravado if gravado is None or resta is None else min(gravado, resta)


def _grau(e: dict) -> int | None:
    g = e.get("grau")
    return g if g or e.get("estado") == "PROPOSTA" else None


def sem_leitura(con=None, esq: str | None = None) -> int:
    proprio = con is None
    if proprio:
        con, esq = _conectar()
    try:
        return con.execute(f'SELECT count(*) FROM "{esq}".laudos_v2 l WHERE l.vigente AND NOT ({_LIDO})').fetchone()[0]
    finally:
        if proprio:
            con.close()


def texto_cortado(t: str | None) -> str | None:
    """O texto que a gravação cortou em 400 letras (até 26/12/2026) sai com reticências: «OB de R$ 671» era R$ 671.xxx,xx e passava por valor
    inteiro. O que falta não é adivinhado, e o laudo gravado não muda. Puro."""
    if not t or len(t) != CORTE_ANTIGO:
        return t
    if re.search(r"R\$ ?[\d.]*(?:,\d?)?$", t):
        return t.rstrip(".,") + "…"
    return t if re.search(r"[.!?)»\"]$", t) else t + "…"


def _achado(a: dict) -> dict:
    doc = str(a.get("doc_id") or "")
    return {"grau": a.get("grau"), "ponto": a.get("ponto"), "citacao": a.get("citacao"), "descricao": texto_cortado(a.get("descricao")), "fundamento": a.get("fundamento"),
            "documento": (f"Documento SEI {doc[4:]}" if doc.startswith("sei:") else doc) + (f", p. {a['pagina']}" if a.get("pagina") else ""),
            "hipotese_inocente": texto_cortado(a.get("hipotese_inocente")), "discriminante": texto_cortado(a.get("discriminante")), "forca_prova": a.get("forca_prova"),
            "consequencia": a.get("consequencia"), "valor_em_risco": a.get("valor_em_risco"),
            "citacao_conferida": a.get("estado") == "VERIFICADO"}


_SITUACAO_CERTAME = {"correto": "julgamento correto, com prova nos autos", "com indício": "com indício a conferir",
                     "falha a verificar": "falha a verificar", "sem elementos": "sem elementos nos autos lidos"}


def eixo_certame(r: dict) -> dict:
    """A leitura do certame (`tools/leitura_certame`) como mais um eixo da ficha. Grau 2 só com os dois sinais citados nos autos e a
    explicação inocente não demonstrada; o resto é grau 1. Os números das telas não são prova: ficam fora, só a citação entra."""
    achados = []
    for h in r.get("hipoteses") or []:
        s1, s2, ino = h.get("sinal1") or {}, h.get("sinal2") or {}, h.get("inocente") or {}
        if not h.get("sinal1_provado"):
            continue
        achados.append(_achado({
            "grau": 2 if h.get("situacao") == "indício a conferir" and h.get("grau", 0) >= 6 else 1, "ponto": h.get("padrao"),
            "doc_id": s1.get("doc_id"), "citacao": s1.get("citacao"), "estado": "VERIFICADO",
            "descricao": " ".join(x for x in (s1.get("fato"), s2.get("fato"), f"Caiu: {h['quem_caiu']}." if h.get("quem_caiu") else "",
                                              f"Ganhou: {h['quem_ganhou']}." if h.get("quem_ganhou") else "") if x),
            "hipotese_inocente": f"{ino.get('explicacao')} ({ino.get('situacao')})" if ino.get("explicacao") else None,
            "discriminante": h.get("falta")}))
    return {"eixo": "certame", "grau": max((a["grau"] for a in achados), default=0 if r.get("julgamento") == "correto" else None),
            "estado": "PROPOSTA" if r.get("julgamento") != "sem elementos" else "INCERTO",
            "motivo": f"{_SITUACAO_CERTAME.get(str(r.get('julgamento')), r.get('julgamento'))}: {r.get('resumo') or ''}".strip(" :"),
            "pergunta": "Houve direcionamento no edital ou no julgamento desta licitação?", "fundamento": "Lei 14.133/2021, arts. 5º, 9º, 59, § 2º, e 64",
            "achados": achados, "pontos": {}, "lacunas": [], "diligencias": []}


def _certame(con, processo: str) -> dict | None:
    if con.execute("SELECT to_regclass('public.leitura_certame')").fetchone()[0] is None:
        return None
    r = con.execute("SELECT laudo FROM public.leitura_certame WHERE processo = %s", (processo,)).fetchone()
    return eixo_certame(r[0]) if r else None


UNICA = "LEITURA ÚNICA · HIPÓTESES"


def _estado_certame(julgamento) -> str:
    return f"CERTAME · {str(julgamento or 'sem elementos').upper()}"


def _tem_unica(con) -> bool:
    return con.execute("SELECT to_regclass('public.leitura_unica')").fetchone()[0] is not None


def listar_unica(con=None, esq: str | None = None) -> list[dict]:
    """Processos que só têm a leitura única (`tools/leitura_unica`): hipóteses sobre fatos extraídos, sem laudo. Grau sempre nulo: a
    nota 0–10 diz a chance de haver indício grave, não é grau de achado."""
    proprio = con is None
    if proprio:
        con, esq = _conectar()
    try:
        linhas = con.execute("SELECT u.processo, u.nota, jsonb_array_length(u.leitura->'suspeitas'), u.leitura->>'resumo', u.versao, u.lido_em::text FROM "
                             f'public.leitura_unica u WHERE NOT EXISTS (SELECT 1 FROM "{esq}".laudos_v2 l WHERE l.processo = u.processo AND l.vigente '
                             f"AND {_LIDO})").fetchall() if _tem_unica(con) else []
    finally:
        if proprio:
            con.close()
    return [{"processo": p, "rodada": None, "grau_global": None, "grau_max": None, "eixos_graves": "", "n_achados": int(n or 0), "estado": UNICA,
             "nota_leitura": nota, "resumo": mascarar_payload(r), "veredito": None, "veredito_motivo": None, "modelo": "claude:sonnet-5-6", "versao_prompt": v,
             "valor_pago": None, "valor_ente_publico": None, "criado_em": em[:19], "leitura": "única", "fracao_lida": None, "regime": None,
             "origem": "leitura_unica"} for p, nota, n, r, v, em in linhas]


def listar_certame(con=None, esq: str | None = None) -> list[dict]:
    """Processos em que só o julgamento do certame foi lido (`tools/leitura_certame`), no formato de `listar_unica`."""
    proprio = con is None
    if proprio:
        con, esq = _conectar()
    try:
        tem = con.execute("SELECT to_regclass('public.leitura_certame')").fetchone()[0] is not None
        linhas = con.execute("SELECT c.processo, c.julgamento, jsonb_array_length(c.laudo->'hipoteses'), c.laudo->>'resumo', c.versao, c.lido_em::text FROM "
                             f'public.leitura_certame c WHERE NOT EXISTS (SELECT 1 FROM "{esq}".laudos_v2 l WHERE l.processo = c.processo AND l.vigente '
                             f"AND {_LIDO})").fetchall() if tem else []
    finally:
        if proprio:
            con.close()
    return [{"processo": p, "rodada": None, "grau_global": None, "grau_max": None, "eixos_graves": "", "n_achados": int(n or 0), "estado": _estado_certame(j),
             "nota_leitura": None, "resumo": mascarar_payload(r), "veredito": None, "veredito_motivo": None,
             "modelo": "claude:sonnet-5-6", "versao_prompt": v, "valor_pago": None, "valor_ente_publico": None, "criado_em": em[:19],
             "leitura": "certame", "fracao_lida": None, "regime": None, "origem": "leitura_certame"} for p, j, n, r, v, em in linhas]


def _so_certame(con, processo: str) -> dict | None:
    eixo = _certame(con, processo)
    if eixo is None:
        return None
    lau, versao, em = con.execute("SELECT laudo, versao, lido_em::text FROM public.leitura_certame WHERE processo = %s", (processo,)).fetchone()
    lidas = len(lau.get("pecas_lidas") or [])
    return mascarar_payload({"ok": True, "processo": processo, "origem": "leitura_certame", "eixos": [eixo], "pecas_nao_lidas": [], "historico": [],
                             "global": {"grau": eixo["grau"], "estado": _estado_certame(lau.get("julgamento")), "veredito": None, "veredito_motivo": None,
                                        "modelo": "claude:sonnet-5-6", "versao_prompt": versao, "criado_em": em[:19], "valor_pago": None, "valor_ente_publico": None,
                                        "cobertura": {"leitura": "só o julgamento da licitação; o resto do processo não foi periciado", "fracao_lida": None,
                                                      "docs_lidos": lidas, "docs_com_texto": lau.get("pecas_com_texto")}}})


def _so_unica(con, processo: str) -> dict | None:
    r = con.execute("SELECT nota, leitura, versao, lido_em::text, n_fatos FROM public.leitura_unica WHERE processo = %s", (processo,)).fetchone() \
        if _tem_unica(con) else None
    if r is None:
        return _so_certame(con, processo)
    nota, lei, versao, em, n = r
    achados = [_achado({"grau": None, "ponto": "suspeita grave" if s.get("grau") == 2 else "a esclarecer", "doc_id": ", ".join(s["docs"]),
                        "descricao": s.get("o_que"), "estado": "HIPOTESE"}) for s in lei.get("suspeitas") or []]
    eixo = {"eixo": "leitura_unica", "grau": None, "estado": "HIPÓTESE", "motivo": f"nota {nota} de 10: {lei.get('resumo') or ''}".strip(" :"),
            "pergunta": "O que os fatos extraídos de todos os documentos, cruzados numa leitura só, sugerem conferir?", "fundamento": None,
            "achados": achados, "pontos": {}, "lacunas": [], "diligencias": [f"Ler {d}" for d in lei.get("documentos_a_ler") or []]}
    return mascarar_payload({"ok": True, "processo": processo, "origem": "leitura_unica", "eixos": [x for x in (_certame(con, processo), eixo) if x],
                             "pecas_nao_lidas": [], "historico": [],
                             "global": {"grau": None, "estado": UNICA, "veredito": None, "veredito_motivo": None, "modelo": "claude:sonnet-5-6", "versao_prompt": versao,
                                        "criado_em": em[:19], "valor_pago": None, "valor_ente_publico": None,
                                        "cobertura": {"leitura": f"só os {n} fatos extraídos; nenhum documento relido", "fracao_lida": None,
                                                      "docs_lidos": None, "docs_com_texto": None}}})


def detalhe(processo: str, con=None, esq: str | None = None) -> dict | None:
    """A ficha no formato de `pericia_integral_painel.detalhe`, ou None se o motor não periciou nem fez a leitura única."""
    from compliance_agent.aplicacao.estagios.conferir import id_do_achado
    from compliance_agent.aplicacao.estagios.periciar import EIXOS
    proprio = con is None
    if proprio:
        con, esq = _conectar()
    try:
        r = con.execute(_SQL_LISTA.format(esq=esq, filtro="AND l.processo = %s"), (processo,)).fetchone()
        if r is None:
            return _so_unica(con, processo)
        laudo = con.execute(f'SELECT laudo FROM "{esq}".laudos_v2 WHERE processo = %s AND vigente', (processo,)).fetchone()[0]
        hist = con.execute(f'SELECT versao, grau_global, modelo, vigente, prompt_version, criado_em::text FROM "{esq}".laudos_v2 '
                           "WHERE processo = %s ORDER BY id DESC LIMIT 50", (processo,)).fetchall()
        certame = _certame(con, processo)
        contra, caiu = contestados(con, esq, processo), derrubados(con, esq, processo)
        ver = AJUSTA if processo in ajustados(con, esq, processo) else r[14]
    finally:
        if proprio:
            con.close()
    defs = {e["nome"]: e for e in EIXOS}
    restam = de_pe(processo, laudo["eixos"], caiu)
    nota = _global(r[1], restam) if caiu else r[1]
    eixos = []
    for nome in [n for n in defs if n in laudo["eixos"]] + [n for n in laudo["eixos"] if n not in defs]:
        e, d, pe = laudo["eixos"][nome], defs.get(nome, {}), restam[nome]
        textos = {p["id"]: p["texto"] for p in d.get("pontos", ())}
        eixos.append({"eixo": nome, "grau": _grau(pe), "grau_original": _grau(e) if _grau(pe) != _grau(e) else None, "estado": e.get("estado"), "motivo": e.get("motivo"), "pergunta": d.get("pergunta"),
                      "fundamento": d.get("base"), "achados": [{**_achado(a), "valor_contestado": contestacao(contra, processo, a),
                                                                "derrubado": sem_id_interno(caiu.get((processo, id_do_achado(nome, i), str(a.get("doc_id") or ""))), laudo["eixos"])}
                                                               for i, a in enumerate(e.get("achados") or [])],
                      "pontos": {textos.get(k, k): {"status": _PONTO.get(v, v)} for k, v in (pe.get("pontos") or {}).items()},
                      "lacunas": e.get("lacunas") or [], "diligencias": e.get("diligencias") or []})
    if certame:
        eixos.insert(0, certame)
    cob = laudo.get("cobertura") or {}
    nao_lidas = [f"{p.get('titulo') or p.get('doc_id')}: {p.get('motivo')}" for p in laudo.get("pecas_nao_lidas") or []]
    return mascarar_payload({"ok": True, "processo": processo, "origem": "motor", "eixos": eixos, "pecas_nao_lidas": nao_lidas,
                             "global": {"grau": nota, "grau_original": r[1] if nota != r[1] else None, "estado": _estado(r[2], r[12], ver), "veredito": ver, "veredito_motivo": sem_id_interno(r[15], laudo["eixos"]), "modelo": r[3], "versao_prompt": r[4], "criado_em": r[5][:19], "valor_pago": r[8], "valor_ente_publico": r[13],
                                        "cobertura": {"leitura": cob.get("leitura"), "fracao_lida": cob.get("fracao"), "docs_lidos": cob.get("docs_julgados"),
                                                      "docs_com_texto": cob.get("docs_com_texto")}},
                             "historico": [{"rodada": v, "grau": g, "modelo": m, "situacao": "vigente" if vig else "substituída", "versao_prompt": pv, "criado_em": em[:19]}
                                           for v, g, m, vig, pv, em in hist]})
