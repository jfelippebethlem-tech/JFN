# -*- coding: utf-8 -*-
"""P2 · COTAÇÕES COMBINADAS (orçamentos de fachada) (spec V2 do dono, §2/P2).

Mecanismo: a pesquisa de preços que define o valor de referência é montada com cotações de empresas COORDENADAS
(mesmo grupo, mesmo contador, ou simplesmente solicitadas pelo futuro vencedor), inflando o teto do certame. A
IN SEGES 65/2021 manda priorizar painéis e contratações similares; pesquisa só com fornecedores já é desvio.

PARÂMETROS OBJETIVOS (no CÓDIGO — limiar nunca vai ao prompt do LLM, spec §1.3):
  • VÍNCULO entre cotantes: sócio comum (QSA), endereço, telefone ou e-mail compartilhado entre cotantes ... 'forte'
      – um único vínculo de CONTADOR isolado (sem outro) ........................................ 'fraco' (exculpatória regional)
      – vínculo entre cotante e o VENCEDOR ......................................................... 'forte'
      – no caderno de orçamentos, sem item em comum demonstrado: 'medio'; no mapa, em itens diferentes: 'fraco'
  • FILIAIS da mesma empresa em linhas vizinhas do mapa, contadas como cotações distintas ............ 'medio'
  • METADADOS PDF idênticos (Author/Producer/CreateDate iguais entre cotações distintas) ............. agravante
      – Author/CreateDate idênticos (não só Producer) .......................................... 'forte'
      – só Producer idêntico (template de ERP) ................................................. 'fraco' (exculpatória)
  • VENCEDOR ∈ cotantes (quem cotou venceu o próprio teto que ajudou a formar) ..................... 'forte'
      – só com peça de licitação nos autos: na compra direta quem vende é sempre um dos que cotaram. 02/01/2027, VM-1 (16.594 pastas): 26
        processos acendiam «forte» por isso, nenhum com essa peça; 21 apagam e 5 ficam médios por outro motivo. Fica registrado em `vencedor_e_cotante`, sem pontuar
  • CV (coef. de variação) dos valores muito baixo (< 0,05) entre cotações independentes .......... agravante
  • Cotações ≥ 25% acima da referência PNCP/painel ................................................ +0.10 (soma c/ P3)

PARTE SUBJETIVA (LLM-OPCIONAL, degrada honesto), duas rubricas fechadas:
  • SIMILARIDADE visual/textual das cotações [independentes / formato_similar / praticamente_identicas].
    'praticamente_identicas' → forte. Sem LLM → nao_avaliavel (o vínculo objetivo permanece).
  • PLAUSIBILIDADE comercial do cotante (CNAE × item) [fornecedor_real / sem_historico / incompativel].
    'incompativel' → médio.

TESTE EXCULPATÓRIO (spec): MERCADO REGIONAL pequeno (contador comum ISOLADO = 0.3, não sobe sozinho); TEMPLATE
de ERP (Producer idêntico ≠ conluio — confirmar com CreateDate e conteúdo); COMMODITY com preço tabelado (CV
baixo natural — checar se o item tem preço regulado antes de pontuar).

HONESTIDADE JFN: indício ≠ acusação; sem cotações → `nao_avaliavel` (campo ausente ≠ 0); CPF de sócio mascarado;
nunca inventa número.
"""
from __future__ import annotations

import re

from compliance_agent.detectores.base import (
    Detector,
    ResultadoDetector,
    ancora,
    nivel_rubrica,
    perguntar_rubrica,
)

# Rubrica fechada de similaridade das cotações (spec P2).
_RUBRICA_SIMILARIDADE = {
    "independentes": "ausente",
    "formato_similar": "medio",
    "praticamente_identicas": "forte",   # mesmo layout/frases/erros → forte
}

# Rubrica fechada de plausibilidade comercial do cotante (spec P2).
_RUBRICA_PLAUSIBILIDADE = {
    "fornecedor_real": "ausente",
    "sem_historico": "fraco",
    "incompativel": "medio",   # CNAE incompatível com o item → médio
}


def _norm_tel(t) -> str:
    return re.sub(r"\D+", "", str(t or ""))


def _norm_email(e) -> str:
    return str(e or "").strip().lower()


def _norm_end(e) -> str:
    """Endereço comparável: sem acento, sem pontuação, sem tipo de logradouro, espaço único.

    A ORDEM importa e estava errada: a pontuação era removida DEPOIS (na verdade, nunca), então
    `\\b(...|r\\.|,|-)\\b` não casava nem a abreviação "R." nem a vírgula — `,` e `.` não são
    caracteres de palavra, e o `\\b` exigido dos dois lados impedia o match. Resultado: "Rua São
    João, nº 100" normalizava para "sao joao, 100" e "R. Sao Joao 100" para "r. sao joao 100" —
    o MESMO endereço não casava, e o vínculo por sede compartilhada (um dos sinais mais fortes de
    cotação orquestrada) passava batido. Agora a pontuação cai primeiro e os tipos depois.
    """
    s = str(e or "").lower()
    for a, b in (("ã", "a"), ("á", "a"), ("â", "a"), ("é", "e"), ("ê", "e"), ("í", "i"),
                 ("ó", "o"), ("ô", "o"), ("ú", "u"), ("ç", "c")):
        s = s.replace(a, b)
    s = re.sub(r"[.,;/#\-º°ª]+", " ", s)                   # pontuação e ordinal ("nº") primeiro
    s = re.sub(r"\b(rua|r|av|avenida|al|alameda|trav|travessa|pca|praca|rod|rodovia|"
               r"no|num|numero|n)\b", " ", s)              # tipos de logradouro e "nº"
    return re.sub(r"\s+", " ", s).strip()


def _contatos(cot: dict, campo: str, norm) -> set[str]:
    """Valores do contato no papel (`contato`) e na Receita (`cadastro`, opcional), normalizados e sem vazio."""
    return {norm((cot.get(f) or {}).get(campo)) for f in ("contato", "cadastro")} - {""}


def _socios(qsa) -> set[str]:
    """Conjunto normalizado de identificadores de sócios (CPF mascarado ou nome) de um QSA."""
    out: set[str] = set()
    for s in (qsa or []):
        if isinstance(s, dict):
            ident = s.get("cpf") or s.get("documento") or s.get("nome") or s.get("nome_socio") or ""
        else:
            ident = s
        ident = str(ident or "").strip().lower()
        if ident:
            out.add(ident)
    return out


def _socio_do_cadastro(a: dict, b: dict, ano: int) -> tuple[str, str]:
    """(teto do grau, ressalva) do sócio que as duas têm no cadastro (`socios` = {pessoa: entrada AAAAMMDD ou ''}); ('', '') sem ele.

    O cadastro é de HOJE: IGAETEC × IPACCE (SEI-300002/000431/2024) têm a mesma presidência desde 2026, depois de cotar.
    Entrada posterior ao ano do processo = fraco; entrada sem data = no máximo médio. O nome não vai à evidência."""
    sa, sb = a.get("socios") or {}, b.get("socios") or {}
    melhor = ("", "")
    for pessoa in sorted(sa.keys() & sb.keys()):
        datas = (sa[pessoa], sb[pessoa])
        if all(datas) and ano and int(max(datas)[:4]) <= ano:
            grau, nota = "forte", f" (entradas em {datas[0]} e {datas[1]})"
        elif all(datas) and ano:
            grau, nota = "fraco", f" (entrada em {max(datas)}, depois do ano do processo)"
        else:
            grau, nota = "medio", " (data de entrada não informada)"
        if not melhor[0] or ancora(grau) > ancora(melhor[0]):
            melhor = (grau, nota)
    return melhor


def _mesmo_item(a: dict, b: dict) -> tuple[str, str]:
    """(grau do vínculo, ressalva) conforme o que os autos mostram sobre as duas cotarem o MESMO item.

    Empresas do mesmo dono cotando itens diferentes não disputam: a LOTHAR Facilities e a LOTHAR Segurança
    (SEI-300001/002020/2026) estão em linhas vizinhas do mapa, uma com R$ 60.900,00 e a outra com R$ 432.016,00.
    Sem mapa e fora de caderno (documentos próprios), vale a regra antiga: forte."""
    la, lb = a.get("linhas_mapa") or [], b.get("linhas_mapa") or []
    if la and lb:
        if any(r1 == r2 and abs(n1 - n2) <= 2 and max(v1, v2) <= 2 * min(v1, v2)
               for r1, n1, v1 in la for r2, n2, v2 in lb):
            return "forte", " (linhas próximas do mapa, valores comparáveis)"
        return "fraco", " (no mapa aparecem em itens diferentes: sem disputa entre si)"
    if a.get("de_caderno") or b.get("de_caderno"):
        return "medio", " (mesmo processo; item em comum não demonstrado)"
    return "forte", ""


def _cv(valores: list[float]) -> float | None:
    """Coeficiente de variação (desvio padrão / média). None se < 2 valores ou média 0."""
    vs = [v for v in valores if isinstance(v, (int, float))]
    if len(vs) < 2:
        return None
    media = sum(vs) / len(vs)
    if media == 0:
        return None
    var = sum((v - media) ** 2 for v in vs) / len(vs)
    return (var ** 0.5) / media


def _total_cotacao(c: dict) -> float | None:
    """Valor total de uma cotação: soma dos itens, ou campo `valor`/`total` direto."""
    valores = c.get("valores")
    if isinstance(valores, (list, tuple)):
        nums = [float(v) for v in valores if isinstance(v, (int, float))]
        if nums:
            return sum(nums)
    for k in ("total", "valor_total", "valor"):
        v = c.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return None


class P2CotacoesCombinadas(Detector):
    """Detector P2 — cotações combinadas / orçamentos de fachada (IN SEGES 65/2021).

    `avaliar(contexto)` espera:
      contexto["processo"]: id do processo.
      contexto["cotacoes"]: list[dict], cada uma {cnpj, razao?, data?, valores?(list)|total?, itens?, contato?
          {telefone,email,endereco}, metadados_pdf?{Author,Producer,CreateDate,ModDate}}.
      contexto["qsa_por_cnpj"] (opcional): {cnpj: [socios]} p/ cruzar sócios (CPF mascarado/nome).
      contexto["vencedor_cnpj"] (opcional): CNPJ do vencedor do certame (p/ checar vencedor ∈ cotantes / vínculo).
      contexto["contratacao_direta"] (opcional bool): não houve licitação → vencedor ∈ cotantes não pontua.
      contexto["ref_pncp"] (opcional float): valor de referência de painel/PNCP p/ o item (cotações ≥25% acima).
      contexto["item_preco_regulado"] (opcional bool): commodity/preço tabelado → exculpatória de CV baixo.
      contexto["gerar"] (opcional): callable p/ as rubricas (LLM-opcional, degrada honesto).

    Honesto: menos de 2 cotações → nao_avaliavel (campo ausente ≠ 0); nunca inventa número."""

    id = "P2"
    nome = "Cotações combinadas (orçamentos de fachada)"
    familia = "preco"  # P2 contamina o preço de referência

    def avaliar(self, contexto: dict) -> ResultadoDetector:
        processo = str(contexto.get("processo") or contexto.get("id") or "?")
        res = self._novo(processo, status="nao_avaliavel")

        cotacoes = [c for c in (contexto.get("cotacoes") or []) if isinstance(c, dict)]
        if len(cotacoes) < 2:
            res.motivo_refutacao = ("nao_avaliavel: menos de 2 cotações no contexto (campo ausente ≠ 0) — "
                                    "sem base para cruzar vínculos/similaridade. FALTA: as cotações "
                                    "da pesquisa de preços (fornecedor, CNPJ, valor) · FONTE: "
                                    "pesquisa de preços/mapa comparativo nos autos (SEI) — o "
                                    "PNCP não publica; não há coleta automática")
            res.valores = {"n_cotacoes": len(cotacoes)}
            return res

        qsa_por_cnpj = contexto.get("qsa_por_cnpj") or {}
        vencedor = str(contexto.get("vencedor_cnpj") or "").strip()
        ref_pncp = contexto.get("ref_pncp")
        item_regulado = bool(contexto.get("item_preco_regulado"))

        valores: dict = {"n_cotacoes": len(cotacoes), "vencedor_cnpj": vencedor or None,
                         "item_preco_regulado": item_regulado}

        score = 0.0
        razoes: list[str] = []

        # ── REGRA OBJETIVA 1: vínculos entre cotantes (e com o vencedor) ──
        ano = re.search(r"/(20\d\d)$", processo.replace("_", "/"))
        vinc = self._cruzar_vinculos(cotacoes, qsa_por_cnpj, vencedor, int(ano[1]) if ano else 0)
        valores["vinculos"] = vinc["resumo"]
        for ev in vinc["evidencias"]:
            res.add_evidencia(fonte=ev["fonte"], trecho=ev["trecho"])
        # vínculo forte: sócio/endereço/telefone/email comum, OU qualquer vínculo com o vencedor
        if vinc["forte"]:
            score = max(score, ancora(vinc["grau"]))
            razoes.append(vinc["motivo_forte"])
        elif vinc["so_contador"]:
            # contador comum ISOLADO = exculpatória regional → fraco, não sobe sozinho
            score = max(score, ancora("fraco"))
            razoes.append("apenas contador comum entre cotantes (vínculo isolado) — fraco (exculpatória regional)")

        # ── REGRA OBJETIVA 1b: filiais do mesmo CNPJ como cotações distintas ──
        filiais = [c for c in cotacoes if c.get("filial_ao_lado_de")]
        valores["filiais_como_cotacoes"] = len(filiais)
        for c in filiais:
            res.add_evidencia(fonte=str(c.get("evidencia") or "mapa de cotações"),
                              trecho=f"{c['filial_ao_lado_de']} e {c['cnpj']} são filiais do mesmo CNPJ, em linhas "
                                     "vizinhas do mapa, como cotações distintas")
        if filiais:
            score = max(score, ancora("medio"))
            razoes.append("filiais do mesmo CNPJ contadas como cotações distintas (mesma empresa, sem disputa)")

        # ── REGRA OBJETIVA 1c: cotante baixada ou inapta na data da cotação ──
        paradas = [c for c in cotacoes if c.get("fora_de_atividade")]
        valores["cotantes_fora_de_atividade"] = len(paradas)
        for c in paradas:
            f = c["fora_de_atividade"]
            br = {k: f"{f[k][6:]}/{f[k][4:6]}/{f[k][:4]}" for k in ("desde", "cotou_em")}
            res.add_evidencia(fonte=str(c.get("evidencia") or "cotação") + " × Receita Federal",
                              trecho=f"{c.get('razao') or ''} ({c['cnpj']}) cotou em {br['cotou_em']}, {f['situacao']} desde {br['desde']}"
                                     + (f"; há empresa ativa do mesmo ramo no mesmo endereço ({f['sucessora']}), aberta na época"
                                        if f["sucessora"] else ""))
        if paradas:
            so_papel_velho = all(c["fora_de_atividade"]["sucessora"] for c in paradas)
            score = max(score, ancora("fraco" if so_papel_velho else "medio"))
            razoes.append("cotante com CNPJ baixado, mas com sucessora ativa no mesmo endereço (papel antigo?) — fraco"
                          if so_papel_velho else "cotante baixada ou inapta na Receita na data em que cotou")

        # ── REGRA OBJETIVA 2: metadados PDF idênticos ──
        meta = self._cruzar_metadados(cotacoes)
        valores["metadados"] = meta["resumo"]
        if meta["evidencia"]:
            res.add_evidencia(fonte="metadados PDF das cotações", trecho=meta["evidencia"])
        if meta["author_ou_createdate_identicos"]:
            score = max(score, ancora("forte"))
            razoes.append("metadados PDF idênticos (Author/CreateDate) entre cotações distintas — mesma origem")
        elif meta["so_producer_identico"]:
            score = max(score, ancora("fraco"))
            razoes.append("só Producer idêntico (template de ERP) — fraco (exculpatória: confirmar com CreateDate)")

        # ── REGRA OBJETIVA 3: vencedor ∈ cotantes ──
        cnpjs = {str(c.get("cnpj") or "").strip() for c in cotacoes if c.get("cnpj")}
        if vencedor and vencedor in cnpjs and not contexto.get("contratacao_direta"):
            score = max(score, ancora("forte"))
            razoes.append("VENCEDOR está entre os cotantes (cotou o próprio teto que ajudou a formar)")
            res.add_evidencia(fonte="resultado × pesquisa de preços",
                              trecho=f"vencedor {vencedor} consta entre os cotantes da pesquisa de preços")
        valores["vencedor_e_cotante"] = bool(vencedor and vencedor in cnpjs)

        # ── REGRA OBJETIVA 4: CV dos valores muito baixo (exige ≥3 totais — CV com n=2 não diz nada) ──
        totais = [t for t in (_total_cotacao(c) for c in cotacoes) if t is not None]
        cv = _cv(totais)
        valores["cv_valores"] = round(cv, 4) if cv is not None else None
        if cv is not None and cv < 0.05 and len(totais) < 3:
            valores["ressalva_cv_n"] = (f"CV baixo ({cv:.3f}) mas só {len(totais)} totais — "
                                        "n insuficiente p/ a regra de CV (mín. 3); não pontua")
            razoes.append(valores["ressalva_cv_n"])
        elif cv is not None and cv < 0.05 and not item_regulado:
            score = min(1.0, score + 0.10) if score > 0 else ancora("fraco")
            razoes.append(f"CV dos valores muito baixo ({cv:.3f} < 0,05) — cotações suspeitamente alinhadas")
            if len(totais) == 3:
                valores["ressalva_cv_n"] = "CV computado com n=3 (mínimo da regra) — indício frágil isolado"
            res.add_evidencia(fonte="valores das cotações",
                              trecho=f"coeficiente de variação = {cv:.4f} (< 0,05) entre {len(totais)} cotações")
        elif cv is not None and cv < 0.05 and item_regulado:
            razoes.append(f"CV baixo ({cv:.3f}) mas item de preço REGULADO — exculpatória (não pontua)")

        # ── REGRA OBJETIVA 5: cotações ≥ 25% acima da referência PNCP ──
        if isinstance(ref_pncp, (int, float)) and ref_pncp > 0 and totais:
            mediana = sorted(totais)[len(totais) // 2]
            sobre = mediana / ref_pncp - 1.0
            valores["sobre_ref_pncp_pct"] = round(sobre, 4)
            if sobre >= 0.25:
                score = min(1.0, score + 0.10) if score > 0 else ancora("medio")
                razoes.append(f"mediana das cotações {sobre:.0%} acima da referência PNCP (≥25% — somar com P3)")
                res.add_evidencia(fonte="cotações × referência PNCP",
                                  trecho=f"mediana cotações = {mediana:,.2f} vs ref PNCP {ref_pncp:,.2f} ({sobre:.0%} acima)")

        if score <= 0:
            res.status = "descartado"
            # Preserva as razões acumuladas (mesmo defeito já corrigido no J3): um CV baixo escusado
            # por preço tabelado saía do parecer como "valores dispersos", que é o CONTRÁRIO do que
            # se mediu. O leitor precisa ver a exculpatória para poder contestá-la.
            base = ("cotantes sem vínculo societário/cadastral, metadados distintos, vencedor fora "
                    "dos cotantes e valores dispersos — pesquisa de preços aparentemente independente")
            res.motivo_refutacao = "; ".join([*razoes, base]) if razoes else base
            res.valores = valores
            res.explicacao_inocente = "pesquisa de preços com fornecedores independentes"
            return res

        # ── PARTE SUBJETIVA (LLM-opcional): similaridade + plausibilidade comercial ──
        sim = self._avaliar_rubrica(contexto, "_rubrica_similaridade", _RUBRICA_SIMILARIDADE,
                                    self._prompt_similaridade(cotacoes))
        valores["similaridade"] = sim["status"]
        if sim["status"] == "praticamente_identicas":
            score = max(score, ancora("forte"))
            razoes.append("rubrica similaridade: cotações praticamente idênticas (layout/frases/erros)")
        elif sim["status"] == "independentes":
            # LLM confirma independência visual → não rebaixa o vínculo objetivo, mas registra
            razoes.append("rubrica similaridade: cotações visualmente independentes (registra; vínculo objetivo permanece)")

        plaus = self._avaliar_rubrica(contexto, "_rubrica_plausibilidade", _RUBRICA_PLAUSIBILIDADE,
                                      "Classifique a plausibilidade comercial (CNAE × item) do cotante.")
        valores["plausibilidade"] = plaus["status"]
        if plaus["status"] == "incompativel":
            score = max(score, ancora("medio"))
            razoes.append("rubrica plausibilidade: cotante com CNAE incompatível com o item")

        res.score = round(score, 4)
        res.status = "confirmado"
        res.valores = valores
        res.motivo_refutacao = "; ".join(razoes)
        res.explicacao_inocente = ("FALSO POSITIVO a descartar (spec P2): MERCADO regional pequeno (3 fornecedores "
                                   "do mesmo bairro podem compartilhar contador sem conluio — contador isolado = 0.3); "
                                   "TEMPLATE de ERP gera Producer idêntico (confirmar com CreateDate e conteúdo); "
                                   "CV baixo em COMMODITY de preço tabelado é natural (checar item regulado); "
                                   "HOTÉIS da mesma rede podem ser consultados às claras (ver se o mapa diz a rede).")
        return res

    def _cruzar_vinculos(self, cotacoes: list[dict], qsa_por_cnpj: dict, vencedor: str, ano: int = 0) -> dict:
        """Cruza sócios (QSA), endereço, telefone, e-mail e contador entre cotantes (e com o vencedor).
        Vínculo de SÓCIO/endereço/telefone/email = forte; vínculo com o VENCEDOR = forte; contador ISOLADO = fraco."""
        evidencias: list[dict] = []
        forte = False
        motivo_forte = ""
        contador_comum = False
        outros_vinculos = False
        graus: list[str] = []
        n = len(cotacoes)
        for i in range(n):
            ci = cotacoes[i]
            cnpj_i = str(ci.get("cnpj") or "").strip()
            contato_i = ci.get("contato") or {}
            socios_i = _socios(qsa_por_cnpj.get(cnpj_i))
            tels_i, emails_i, ends_i = (_contatos(ci, "telefone", _norm_tel), _contatos(ci, "email", _norm_email),
                                        _contatos(ci, "endereco", _norm_end))
            contador_i = str(ci.get("contador") or contato_i.get("contador") or "").strip().lower()
            for j in range(i + 1, n):
                cj = cotacoes[j]
                cnpj_j = str(cj.get("cnpj") or "").strip()
                if cnpj_i and cnpj_i[:8] == cnpj_j[:8]:
                    continue                        # filial não é outra empresa (regra 1b)
                contato_j = cj.get("contato") or {}
                socios_j = _socios(qsa_por_cnpj.get(cnpj_j))
                tel, email, end = (min(tels_i & _contatos(cj, "telefone", _norm_tel), default=""),
                                   min(emails_i & _contatos(cj, "email", _norm_email), default=""),
                                   min(ends_i & _contatos(cj, "endereco", _norm_end), default=""))
                contador_j = str(cj.get("contador") or contato_j.get("contador") or "").strip().lower()

                comum_socio = socios_i & socios_j
                grau, onde = _mesmo_item(ci, cj)
                if comum_socio or tel or email or end:
                    graus.append(grau)
                teto, nota = _socio_do_cadastro(ci, cj, ano)
                if teto:
                    forte = outros_vinculos = True
                    graus.append(min(grau, teto, key=ancora))
                    motivo_forte = motivo_forte or "sócio ou dirigente comum entre cotantes (cadastro da Receita)"
                    evidencias.append({"fonte": "quadro de sócios da Receita",
                                       "trecho": f"cotantes {cnpj_i} e {cnpj_j} têm sócio ou dirigente em comum{nota}{onde}"})
                if comum_socio:
                    forte = True
                    outros_vinculos = True
                    motivo_forte = motivo_forte or "sócio comum entre cotantes (QSA cruzado)"
                    evidencias.append({"fonte": "QSA cruzado",
                                       "trecho": f"cotantes {cnpj_i} e {cnpj_j} compartilham sócio(s){onde}"})
                if tel:
                    forte = True
                    outros_vinculos = True
                    motivo_forte = motivo_forte or "telefone comum entre cotantes"
                    evidencias.append({"fonte": "contato das cotações",
                                       "trecho": f"telefone idêntico entre {cnpj_i} e {cnpj_j}: {tel}{onde}"})
                if email:
                    forte = True
                    outros_vinculos = True
                    motivo_forte = motivo_forte or "e-mail comum entre cotantes"
                    evidencias.append({"fonte": "contato das cotações",
                                       "trecho": f"e-mail idêntico entre {cnpj_i} e {cnpj_j}: {email}{onde}"})
                if end:
                    forte = True
                    outros_vinculos = True
                    motivo_forte = motivo_forte or "endereço comum entre cotantes"
                    evidencias.append({"fonte": "contato das cotações",
                                       "trecho": f"endereço idêntico entre {cnpj_i} e {cnpj_j}{onde}"})
                if contador_i and contador_i == contador_j:
                    contador_comum = True
                    evidencias.append({"fonte": "contador das cotações",
                                       "trecho": f"mesmo contador entre {cnpj_i} e {cnpj_j}: {contador_i}"})

        # vínculo de qualquer cotante com o VENCEDOR
        if vencedor:
            socios_venc = _socios(qsa_por_cnpj.get(vencedor))
            for c in cotacoes:
                cnpj_c = str(c.get("cnpj") or "").strip()
                if cnpj_c == vencedor:
                    continue
                if socios_venc and (_socios(qsa_por_cnpj.get(cnpj_c)) & socios_venc):
                    forte = True
                    graus.append("forte")
                    motivo_forte = motivo_forte or "sócio comum entre cotante e o VENCEDOR"
                    evidencias.append({"fonte": "QSA cruzado (vencedor)",
                                       "trecho": f"cotante {cnpj_c} compartilha sócio com o vencedor {vencedor}"})

        so_contador = contador_comum and not outros_vinculos and not forte
        resumo = {"socio_endereco_tel_email": outros_vinculos, "contador_comum": contador_comum,
                  "forte": forte}
        return {"evidencias": evidencias, "resumo": resumo, "forte": forte,
                "grau": max(graus, key=ancora, default="fraco"),
                "motivo_forte": motivo_forte, "so_contador": so_contador}

    def _cruzar_metadados(self, cotacoes: list[dict]) -> dict:
        """Cruza metadados PDF entre cotações. Author/CreateDate idênticos = forte; só Producer idêntico = fraco."""
        authors: dict[str, int] = {}
        createdates: dict[str, int] = {}
        producers: dict[str, int] = {}
        for c in cotacoes:
            m = c.get("metadados_pdf") or {}
            a = str(m.get("Author") or m.get("author") or "").strip()
            cd = str(m.get("CreateDate") or m.get("createdate") or "").strip()
            p = str(m.get("Producer") or m.get("producer") or "").strip()
            if a:
                authors[a] = authors.get(a, 0) + 1
            if cd:
                createdates[cd] = createdates.get(cd, 0) + 1
            if p:
                producers[p] = producers.get(p, 0) + 1
        author_rep = any(v >= 2 for v in authors.values())
        createdate_rep = any(v >= 2 for v in createdates.values())
        producer_rep = any(v >= 2 for v in producers.values())
        evidencia = ""
        if author_rep or createdate_rep:
            evidencia = f"metadados repetidos: Author={author_rep} CreateDate={createdate_rep} entre cotações distintas"
        elif producer_rep:
            evidencia = "apenas Producer idêntico entre cotações (template de ERP — sinal fraco)"
        return {
            "author_ou_createdate_identicos": author_rep or createdate_rep,
            "so_producer_identico": producer_rep and not (author_rep or createdate_rep),
            "resumo": {"author_repetido": author_rep, "createdate_repetido": createdate_rep,
                       "producer_repetido": producer_rep},
            "evidencia": evidencia,
        }

    @staticmethod
    def _prompt_similaridade(cotacoes: list[dict]) -> str:
        return ("Compare visual e textualmente as cotações (layout, frases, erros). "
                f"São {len(cotacoes)} cotações de fornecedores supostamente independentes.")

    def _avaliar_rubrica(self, contexto: dict, chave_pre: str, escala: dict, prompt_user: str) -> dict:
        """Rubrica fechada (similaridade ou plausibilidade). Atalho de teste: `chave_pre` injetado no contexto.
        Sem rubrica e sem LLM → nao_avaliavel honesto."""
        pre = contexto.get(chave_pre)
        if pre is not None:
            status, motivo = nivel_rubrica(pre, escala)
            return {"status": status, "motivo": motivo}
        gerar = contexto.get("gerar")
        if gerar is None:
            return {"status": "nao_avaliavel", "motivo": "LLM ausente — rubrica não auditada (honesto)"}
        sistema = (
            "Você é auditor de controle externo. Classifique conforme a rubrica fechada. Responda SOMENTE com JSON: "
            '{"nivel":"<um nível da escala>","trecho":"<citação literal>"}. Sem trecho, não classifique.'
        )
        status, motivo, _ = perguntar_rubrica(gerar, prompt_user, sistema, escala)
        return {"status": status, "motivo": motivo}
