# -*- coding: utf-8 -*-
"""
Investigação de Due Diligence — detecção de EMPRESA DE FACHADA / LARANJA (interposição de pessoas).

Motor único e HONESTO que, dado um fornecedor (CNPJ) + seu cadastro + sua pegada de pagamentos,
roda uma bateria de HIPÓTESES investigativas e devolve um quadro estruturado. Cada hipótese carrega:
  {codigo, titulo, status, nivel, evidencia, fonte, base_legal, peso}

`status` (regra-mãe de honestidade — INDISPONÍVEL ≠ 0, indício ≠ acusação):
  • CONFIRMADO  — fato verificável na fonte (ex.: situação cadastral BAIXADA na Receita).
  • INDICIO     — sinal que MERECE APURAÇÃO; nunca conclusivo isolado (exige corroboração ≥2).
  • AFASTADO    — verificado e NÃO se confirma (registra a leitura correta; evita falso achado).
  • INDISPONIVEL— não foi possível verificar (sem dado/sem acesso) — NÃO é "limpo".

Quem consome: o **Lex (parecer jurídico)** chama `investigar()` e apresenta a investigação na sua
seção dedicada; os achados CONFIRMADO/INDICIO entram no grau e alimentam a análise raciocinada (gemini).

Base legal (controle externo, fiscalização legítima — Dep. Estadual no dever de fiscalizar):
  CF art. 58 §3º / 70-71; LGPD art. 7º,II e art. 23 (cumprimento de obrigação legal / atribuição do
  Poder Público — NÃO legítimo interesse). CPF de pessoa física mascarado (LGPD).

Indícios de fachada/laranja (literatura: TCU; OECD Bid Rigging 2025; ACFE; osint.industries shells):
  endereço residencial/terreno baldio · co-endereço · capital ínfimo vs. recebido · empresa recém-aberta
  · situação cadastral irregular · sócio único + sinais · porte incompatível com o recebido · sócio
  recebendo benefício social de subsistência (H-BENEFICIO, laranja) · sócio politicamente exposto
  (H-PEP, relação política) — ambos via Portal da Transparência/CGU (collectors/beneficios_sociais).
"""
from __future__ import annotations

from compliance_agent.cruzamentos_intel import _ob_paga
from compliance_agent.limites_porte import TETO_EPP, TETO_ME, TETO_MEI

import datetime as dt
import logging

from compliance_agent.collectors.arquivos import caminho_db as _caminho_db, dir_dados as _dir_dados  # noqa: E402
logger = logging.getLogger(__name__)

# ───────────────────────── helpers ─────────────────────────

from compliance_agent.cpf_cnpj import digitos as _digitos  # noqa: E402


def _norm(s: str) -> str:
    import unicodedata
    s = (s or "").upper()
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _parse_data(s) -> dt.date | None:
    s = str(s or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(s[:len(fmt) + 2] if "T" in fmt else s[:10], fmt).date()
        except ValueError:
            continue
    return None


from compliance_agent.reporting.intel_base import reais as _moeda  # noqa: E402


# ───────────────────────── marcadores de endereço residencial ─────────────────────────
# Conservador e ponderado: marcador FORTE = indício direto; marcador FRACO sozinho não basta.
# (Contabilidades/condomínios comerciais hospedam centenas de CNPJs — ver ressalva de honestidade.)
_MARC_FORTE = [
    "CASA", "APARTAMENTO", "APTO", "APTO.", "AP ", "APT ", "KITNET", "KITINETE", "QUITINETE",
    "FUNDOS", "SOBRADO", "EDICULA", "RESIDENCIAL", "RESID ", "RESID.", "CHACARA", "SITIO",
]
_MARC_FRACO = ["BLOCO", "CONDOMINIO", "COND ", "COND.", "VILA", "QUADRA", "LOTE", "CASA "]


def _marcadores_residenciais(*partes: str) -> list[str]:
    """Marcadores residenciais encontrados no endereço/complemento (texto livre)."""
    txt = " " + _norm(" ".join(p for p in partes if p)) + " "
    achados = []
    for m in _MARC_FORTE:
        if m.strip() and (m if m.endswith(" ") else m + " ") in txt or m.strip() in txt.split():
            achados.append(m.strip())
    # dedup preservando ordem
    vis = []
    for a in achados:
        if a not in vis:
            vis.append(a)
    return vis


# ───────────────────────── tetos de faturamento (porte) ─────────────────────────
# Limites legais de receita bruta anual (LC 123/2006 + Res. CGSN): sinal de incompatibilidade quando o
# PAGO pelo Estado já supera o teto do porte declarado. Indício (o teto é anual e plurianual aqui) — apura.
_TETO_PORTE = {
    "MEI": TETO_MEI,
    "MICROEMPRESA": TETO_ME,
    "MICRO EMPRESA": TETO_ME,
    "ME": TETO_ME,
    "EMPRESA DE PEQUENO PORTE": TETO_EPP,
    "EPP": TETO_EPP,
}

# portes conhecidos que NÃO têm teto de receita (empresa grande/normal) — 'porte verificado', sem H-PORTE
_PORTE_SEM_TETO = {"DEMAIS", "NAO INFORMADO"}


def _teto_do_porte(porte: str) -> tuple[str, float] | None:
    p = _norm(porte).strip()
    for chave, teto in _TETO_PORTE.items():
        if chave in p:
            return chave, teto
    return None


# ───────────────────────── motor ─────────────────────────

def _situacao_com_data(cnpj: str, db_path=None) -> tuple[str, dt.date | None]:
    """Situação cadastral E A DATA em que ela passou a valer, da base PRIMÁRIA da Receita.

    `receita_estab.db` (dump oficial, indexado por CNPJ — 0 ms por consulta) tem `data_situacao`;
    a tabela `empresas` da compliance.db guarda só o retrato de hoje. Sem a data não há como
    aplicar o teste que a própria casa exige — a vigência **na data do ato**. Base ausente →
    ("", None), e aí a hipótese declara o limite em vez de afirmar.
    """
    import sqlite3
    from pathlib import Path as _Path
    base = _Path(db_path or (_dir_dados() / "receita_estab.db"))
    if not base.exists():
        return "", None
    try:
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
        try:
            r = con.execute("SELECT situacao_cadastral, data_situacao FROM estabelecimentos "
                            "WHERE cnpj=?", (_digitos(cnpj),)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return "", None
    if not r:
        return "", None
    bruta = str(r[1] or "")
    if len(bruta) != 8 or not bruta.isdigit() or bruta == "00000000":
        return str(r[0] or ""), None
    try:
        return str(r[0] or ""), dt.date(int(bruta[:4]), int(bruta[4:6]), int(bruta[6:]))
    except ValueError:
        return str(r[0] or ""), None


# nome público para quem precisa da mesma régua fora daqui (funil da perícia, R_SITUACAO_NA_DATA) — uma leitura só
situacao_com_data = _situacao_com_data


def pico_anual_empresa(cnpj: str, db_path=None) -> tuple[int, float] | None:
    """(ano, valor) do ano-calendário em que a EMPRESA (CNPJ básico: matriz + filiais) mais recebeu do Estado em OB
    paga, todas as UGs — receita bruta é da pessoa jurídica (régua do Couto D04). Sem OB/base → None."""
    import sqlite3
    from pathlib import Path as _Path
    b = _digitos(cnpj)[:8]
    base = _Path(db_path or _caminho_db())
    if len(b) != 8 or not base.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
        try:
            r = con.execute("SELECT substr(data_emissao,7,4) ano, SUM(valor) v FROM ob_orcamentaria_siafe "
                            f"WHERE credor >= ? AND credor < ? AND length(credor) = 14 AND {_ob_paga(con)} "
                            "GROUP BY ano ORDER BY v DESC LIMIT 1", (b, b + "~")).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return (int(r[0]), float(r[1])) if r and r[1] and str(r[0]).isdigit() else None


def porte_declarado(cnpj: str, db_path=None) -> str | None:
    """Porte atual no dump da Receita (`empresas_cadastro.porte_txt`, por CNPJ básico). Retrato de HOJE: o porte
    declarado no certame pode ter sido outro — quem usa diz isso."""
    c = _cadastro_dump(_digitos(cnpj)[:8], db_path)
    return (c or {}).get("porte_txt") or None


def data_abertura(cnpj: str, db_path=None) -> dt.date | None:
    """Data de início de atividade da EMPRESA na base PRIMÁRIA da Receita (`receita_estab.db`): o estabelecimento mais
    antigo do CNPJ básico. 29/11/2026: a data do próprio estabelecimento fazia filial aberta em 2024 de empresa de 1967
    parecer "aberta às vésperas" (32.410.037/0020-47). Base ausente, CNPJ fora dela ou data inválida → None."""
    import sqlite3
    from pathlib import Path as _Path
    base = _Path(db_path or (_dir_dados() / "receita_estab.db"))
    if not base.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
        try:
            r = con.execute("SELECT MIN(data_inicio_atividade) FROM estabelecimentos WHERE cnpj_basico=? "
                            "AND data_inicio_atividade GLOB '[12][0-9][0-9][0-9]*' AND data_inicio_atividade <> '00000000'",
                            (_digitos(cnpj)[:8],)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    bruta = str((r or [""])[0] or "").replace("-", "")
    if len(bruta) != 8 or not bruta.isdigit() or bruta == "00000000":
        return None
    try:
        return dt.date(int(bruta[:4]), int(bruta[4:6]), int(bruta[6:]))
    except ValueError:
        return None


def _motivo_situacao(cnpj: str) -> str:
    """Código do MOTIVO da situação cadastral no dump da Receita ('02' incorporação, '15' inexistente de
    fato…). Base ausente → '' (o chamador trata como motivo não apurado)."""
    import sqlite3
    base = (_dir_dados() / "receita_estab.db")
    if not base.exists():
        return ""
    try:
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
        try:
            r = con.execute("SELECT motivo_situacao FROM estabelecimentos WHERE cnpj=?",
                            (_digitos(cnpj),)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return ""
    return str((r or [""])[0] or "").strip()


# Motivo 15 da tabela de motivos da Receita: a própria RFB declarou a empresa INEXISTENTE DE FATO.
_MOTIVO_INEXISTENTE_DE_FATO = "15"


def _pico_anual_ob(cnpj: str) -> tuple[int, float] | None:
    """(ano, valor) do ANO-CALENDÁRIO em que o CNPJ mais recebeu do Estado — OB SIAFE contabilizada,
    todas as UGs (receita bruta não se mede por unidade pagadora). Sem OB/base → None."""
    import sqlite3
    base = _caminho_db()
    if not base.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
        try:
            r = con.execute("SELECT exercicio, SUM(valor) v FROM ob_orcamentaria_siafe WHERE credor=? "
                            f"AND {_ob_paga(con)} GROUP BY exercicio ORDER BY v DESC LIMIT 1",
                            (_digitos(cnpj),)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return (int(r[0]), float(r[1])) if r and r[1] else None


def _recebe_em_conta_alheia(cnpj: str) -> bool:
    """Agência de viagens, de publicidade e afins: o pago é repasse, e o teto do porte se mede na comissão."""
    import sqlite3

    from compliance_agent.receita_credor import conta_alheia
    base = _caminho_db()
    if not base.exists():
        return False
    con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
    try:
        return _digitos(cnpj)[:8] in conta_alheia(con)
    finally:
        con.close()


def _veredito_foto(cnpj: str) -> dict | None:
    """Veredito da foto da sede (`fachada_foto`): só julga foto que prova ser do endereço."""
    import sqlite3
    base = _caminho_db()
    if len(_digitos(cnpj)) != 14 or not base.exists():
        return None
    try:
        from compliance_agent.fachada_foto import veredito_foto_do_cnpj
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
        try:
            return veredito_foto_do_cnpj(cnpj, con)
        finally:
            con.close()
    except (sqlite3.Error, ImportError) as exc:
        logger.debug("veredito de foto indisponível p/ %s: %s", cnpj, exc)
        return None


def _ultimo_pagamento_ob(cnpj: str, db_path=None) -> dt.date | None:
    """Data da ÚLTIMA OB paga (SIAFE, Contabilizado) ao CNPJ — OB é pagamento, empenho não.

    O chamador só entrega `primeira_data`, e a primeira data não decide nada: para saber se a
    empresa recebeu DEPOIS de ficar irregular é preciso a última. Consulta direta para o teste
    não depender de quem chama. `data_emissao` do SIAFE é TEXTO DD/MM/AAAA — ordenar cru
    ordenaria por DIA, então a comparação é feita sobre AAAAMMDD remontado.
    """
    import sqlite3
    from pathlib import Path as _Path
    base = _Path(db_path or _caminho_db())
    if not base.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=10)
        try:
            r = con.execute(
                "SELECT MAX(substr(data_emissao,7,4)||substr(data_emissao,4,2)||"
                "       substr(data_emissao,1,2)) FROM ob_orcamentaria_siafe "
                f"WHERE credor=? AND {_ob_paga(con)}", (_digitos(cnpj),)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    s = str((r or [None])[0] or "")
    if len(s) != 8 or not s.isdigit():
        return None
    try:
        return dt.date(int(s[:4]), int(s[4:6]), int(s[6:]))
    except ValueError:
        return None


def _hip(codigo, titulo, status, nivel, evidencia, fonte, base_legal, peso) -> dict:
    return {"codigo": codigo, "titulo": titulo, "status": status, "nivel": nivel,
            "evidencia": evidencia, "fonte": fonte, "base_legal": base_legal, "peso": peso}


def _sem_rede() -> bool:
    """Modo sem rede — para snapshot e teste determinístico.

    Este caminho era o único do módulo que alcançava a internet, e não havia como desligá-lo. O
    `tools/lex_snapshot_check` dizia gerar o parecer "em ambiente OFFLINE" e desligava SEI, LLM e o
    banco de produção, mas não isto: quando o provider de cadastro respondia, o parecer ganhava
    endereço e porte, e o golden divergia. Um golden que depende de a rede estar fora não é
    determinístico — é uma moeda.
    """
    import os
    return os.environ.get("JFN_SEM_REDE", "").strip() not in ("", "0", "false", "False")


def _cadastro_dump(cnpj_basico: str, db_path=None) -> dict | None:
    """Capital social / porte / razão do dump da Receita (empresas_cadastro, populado por
    tools/empresas_dump_sweep). Read-only; tabela ausente → None (degrada honesto)."""
    import sqlite3
    from pathlib import Path
    p = Path(db_path or _caminho_db())
    if not p.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            r = con.execute(
                "SELECT razao_social, capital_social, porte_txt FROM empresas_cadastro "
                "WHERE cnpj_basico=?", (cnpj_basico,)).fetchone()
        finally:
            con.close()
    except sqlite3.OperationalError:
        return None
    return dict(r) if r else None


def _verificacao_sede(cnpj: str, db_path=None) -> dict | None:
    """Lê o veredito Google da sede (`verificacao_sede`, populado por tools/sweep_sede_google) p/ o CNPJ,
    ou None. Sinais autoritativos (Geocoding+Address Validation+Places) — leitura barata, read-only."""
    import sqlite3
    from pathlib import Path
    p = Path(db_path or _caminho_db())
    if not p.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            r = con.execute(
                "SELECT status, nivel, geo_tipo, addr_completo, addr_residencial, places_achou, "
                "places_bate_nome, evidencia FROM verificacao_sede WHERE cnpj=?", (_digitos(cnpj),)).fetchone()
        finally:
            con.close()
    except Exception:  # noqa: BLE001 — tabela ausente → None (degrada honesto)
        return None
    return dict(r) if r else None


def investigar(cnpj: str, *, cadastral: dict | None = None, pagamentos: dict | None = None,
               usar_rede: bool = True, geocode: bool = False, usar_beneficios: bool = True) -> dict:
    """Roda a bateria de hipóteses de fachada/laranja para um CNPJ.

    Args:
      cnpj: o fornecedor investigado (14 dígitos; PF de 11 também é aceita, com menos hipóteses).
      cadastral: dict do cadastro (situacao, abertura, capital, porte, cnae, complemento, logradouro,
                 numero, bairro, socios[…]). Se None, busca via providers registry (best-effort).
      pagamentos: {total_pago, n_obs, primeira_data?} — a pegada nas OBs (verdade de pagamento).
      usar_rede: cruza co-endereço/empresas-irmãs na base ingerida (cruzamento.py).
      geocode: se True, consulta o Nominatim p/ checar existência/tipo do endereço (rate-limit 1 req/s).
      usar_beneficios: consulta Portal da Transparência/CGU (PEP por nome do sócio = relação política;
                 benefício social por CPF completo = laranja). Bounded+cacheado; sem chave → INDISPONÍVEL.

    Retorna {cnpj, hipoteses:[…], score, grau, n_indicios, n_confirmados, resumo, cobertura}.
    """
    cnpj = _digitos(cnpj)
    cad = dict(cadastral or {})
    pag = dict(pagamentos or {})
    total_pago = float(pag.get("total_pago") or 0.0)

    # cadastro best-effort se NÃO foi fornecido (cadastral is None). Um dict vazio explícito
    # significa "não tenho cadastro" e NÃO dispara rede — preserva a honestidade do INDISPONÍVEL.
    if cadastral is None and len(cnpj) == 14 and not _sem_rede():
        try:
            from compliance_agent.providers import lookup
            r = lookup("registry", cnpj=cnpj)
            if r.ok and isinstance(r.dados, dict):
                cad = r.dados
        except Exception:
            cad = {}

    # ENRIQUECIMENTO do capital/porte pelo dump da Receita (empresas_cadastro): torna o tópico
    # H-CAPITAL DISPONÍVEL p/ ~todos os fornecedores (a tabela `empresas` só cobria ~200). Só
    # completa o que falta — não sobrescreve o que a BrasilAPI já trouxe (mais rico/atual).
    if len(cnpj) == 14 and (cad.get("capital") in (None, "") or cad.get("porte") in (None, "")):
        try:
            _c = _cadastro_dump(cnpj[:8])
            if _c:
                cad.setdefault("razao_social", _c.get("razao_social"))
                if cad.get("capital") in (None, ""):
                    cad["capital"] = _c.get("capital_social")
                if cad.get("porte") in (None, "") and _c.get("porte_txt"):
                    cad["porte"] = _c.get("porte_txt")
        except Exception as _exc:  # noqa: BLE001
            logger.debug("cadastro-dump indisponível p/ %s: %s", cnpj, _exc)

    hipoteses: list[dict] = []
    cobertura: dict[str, str] = {}

    endereco_txt = " ".join(str(cad.get(k) or "") for k in ("logradouro", "numero", "complemento", "bairro"))
    complemento = str(cad.get("complemento") or "")

    # H-END-HUMANO — veredito HUMANO do dono sobre a foto de rua (doubt-sender) PRECEDE o automático:
    # quando a verificação ficou em dúvida, o dono olhou o Street View e decidiu. Verdade > inferência.
    try:
        from compliance_agent.fachada_doubt import veredito_humano
        vh = veredito_humano(cnpj) if len(cnpj) == 14 else None
    except Exception:
        vh = None
    if vh and vh.get("status") == "fachada":
        nivel = "ALTO" if total_pago > 500_000 else "MEDIO"
        hipoteses.append(_hip(
            "H-END-HUMANO", "Sede confirmada como FACHADA por inspeção visual (veredito do auditor)",
            "CONFIRMADO", nivel,
            f"Inspeção visual da sede (Street View) julgada FACHADA/inexistente pelo auditor em "
            f"{vh.get('em', '—')}. Empresa recebeu {_moeda(total_pago)} do Estado em endereço sem operação "
            "real — confirmação direta, não inferência.",
            "Inspeção visual (Street View) + veredito humano", "art. 337-F CP; art. 11 Lei 8.429/92", 24))
        cobertura["veredito_humano"] = "CONFIRMADO fachada"
    elif vh and vh.get("status") == "indicio":
        hipoteses.append(_hip(
            "H-END-HUMANO", "Sede em endereço residencial confirmada por inspeção visual (veredito do auditor)",
            "INDICIO", "MEDIO",
            f"Inspeção visual da sede (Street View) pelo auditor em {vh.get('em', '—')}: endereço de natureza "
            f"residencial — indício de fachada/laranja a apurar (não conclui sede inexistente). Empresa recebeu "
            f"{_moeda(total_pago)} do Estado.",
            "Inspeção visual (Street View) + veredito humano", "art. 337-F CP; art. 11 Lei 8.429/92", 10))
        cobertura["veredito_humano"] = "INDÍCIO residencial (auditor)"
    elif vh and vh.get("status") == "real":
        cobertura["veredito_humano"] = "sede AFASTADA pelo auditor (foto = sede real)"

    # H-END-RESID — endereço com marcador residencial
    marcs = _marcadores_residenciais(complemento, str(cad.get("logradouro") or ""))
    if marcs:
        nivel = "ALTO" if (total_pago > 1_000_000 or len(marcs) >= 2) else "MEDIO"
        hipoteses.append(_hip(
            "H-END-RESID", "Sede em endereço de natureza residencial", "INDICIO", nivel,
            f"Endereço/complemento sugere imóvel residencial (marcadores: {', '.join(marcs)}; "
            f"endereço: {endereco_txt.strip() or '—'}). Empresa que movimenta recursos públicos "
            f"({_moeda(total_pago)} recebidos) sediada em residência é indício clássico de fachada — "
            "verificar operação física real (estoque, funcionários, instalações).",
            "Receita Federal (cadastro CNPJ)", "art. 337-F CP; art. 11 Lei 8.429/92", 18 if nivel == "ALTO" else 10))
        cobertura["endereco_residencial"] = "verificado"
    elif endereco_txt.strip():
        cobertura["endereco_residencial"] = "verificado (sem marcador)"
    else:
        cobertura["endereco_residencial"] = "INDISPONIVEL (endereço não ingerido)"

    # H-END-EXISTE — existência/tipo do endereço via Nominatim (proxy honesto p/ 'terreno baldio')
    if geocode and endereco_txt.strip():
        g = _checar_endereco_geocode(endereco_txt, cad.get("municipio"), cad.get("uf"), cad.get("cep"))
        cobertura["geocode"] = g.get("estado", "INDISPONIVEL")
        if g.get("status") in ("INDICIO", "CONFIRMADO"):
            hipoteses.append(_hip(
                "H-END-EXISTE", "Sede não confirmada fisicamente (terreno/baldio/inexistência)",
                g["status"], g["nivel"], g["evidencia"],
                "Nominatim + Overpass/OpenStreetMap", "art. 337-F CP", g["peso"]))
    else:
        cobertura["geocode"] = "não solicitado" if endereco_txt.strip() else "INDISPONIVEL"

    # H-* via Google (verificacao_sede): Geocoding+Address Validation+Places — fonte AUTORITATIVA que
    # substitui o proxy OSM (que dava falso-positivo: Min.Fazenda/Três Poderes). Só se NÃO há veredito humano
    # (o olho do auditor vence). Honesto: ausência de perfil ≠ prova (B2B pode não ter); rodovia/'S/N' não é fachada.
    vs = _verificacao_sede(cnpj) if (len(cnpj) == 14 and not vh) else None
    if vs:
        cobertura["sede_google"] = f"{vs.get('status', '')} ({vs.get('geo_tipo', '')})"
        resid, achou = vs.get("addr_residencial"), vs.get("places_achou")
        completo, geot = vs.get("addr_completo"), (vs.get("geo_tipo") or "")
        alto = total_pago > 1_000_000
        if resid == 1:
            hipoteses.append(_hip(
                "H-END-RESID-GOOGLE", "Sede em endereço residencial (Google Address Validation)",
                "INDICIO", "ALTO" if alto else "MEDIO",
                f"A Address Validation do Google classifica o endereço da sede como RESIDENCIAL. Empresa que "
                f"movimenta {_moeda(total_pago)} sediada em residência é indício clássico de fachada — fonte "
                "autoritativa que corrobora o marcador de endereço (verificar operação física real).",
                "Google Address Validation", "art. 337-F CP; art. 11 Lei 8.429/92", 12 if alto else 8))
        if achou == 0 and alto:
            hipoteses.append(_hip(
                "H-SEM-PERFIL", "Sem negócio operante registrado na sede declarada",
                "INDICIO", "ALTO" if total_pago > 5_000_000 else "MEDIO",
                f"Não há negócio operante registrado no Google na sede declarada, apesar de {_moeda(total_pago)} "
                "recebidos do Estado. Ausência de operação comercial visível onde se movimenta recurso público é "
                "indício de fachada — apurar operação física (a ausência NÃO é prova: B2B pode não ter perfil).",
                "Google Places (perfil de empresa)", "art. 337-F CP; art. 11 Lei 8.429/92",
                12 if total_pago > 5_000_000 else 8))
        if completo == 0 and geot in ("APPROXIMATE", "", None):
            hipoteses.append(_hip(
                "H-ENDERECO-INVALIDO", "Endereço da sede não confirmado (Geocoding + Address Validation)",
                "INDICIO", "MEDIO",
                "O endereço declarado não foi confirmado: a Address Validation o classifica como incompleto e o "
                "Geocoding não fixou o número. Endereço não-confirmável merece apuração de existência física "
                "(CUIDADO: rodovia/'S/N'/prédio público também dão isso e podem ser reais — não é prova).",
                "Google Geocoding + Address Validation", "art. 337-F CP", 8))

    # H-FOTO-TERRENO — a FOTO do lote (classe do VLM) só entra se provar ser do endereço (fachada_foto).
    # Antes a classe visual não chegava aqui: 155 sedes com foto de terreno/mato/barraco ficavam AFASTADO
    # e a investigação nunca as via; e 1.163 fotos eram de coordenada aproximada (foto da rua, não do lote).
    # O olho do auditor (vh) vence a foto automática.
    if not vh:
        vf = _veredito_foto(cnpj)
        if vf:
            st = vf.get("status")
            if st == "INDICIO":
                hipoteses.append(_hip(
                    "H-FOTO-TERRENO", "Foto do lote declarado sem edificação (terreno/mato)", "INDICIO",
                    vf.get("nivel") or "MEDIO",
                    f"{vf.get('evidencia')} Explicação inocente a descartar: {vf.get('explicacao_inocente')}",
                    "Foto de rua (Street View) + classificador visual + prova de endereço (fachada_foto)",
                    "art. 337-F CP; art. 11 Lei 8.429/92", 10))
                cobertura["foto_sede"] = "INDICIO (foto do lote sem edificação)"
            elif st == "AFASTADO":
                cobertura["foto_sede"] = "AFASTADO (foto do lote edificada)"
            elif vf.get("prova_endereco") is False or vf.get("revisar_humano"):
                motivo = ("revisão humana: classificador confunde casa simples com barraco"
                          if vf.get("revisar_humano") else "; ".join(vf.get("motivos_sem_prova") or []))
                cobertura["foto_sede"] = f"INDISPONIVEL (foto não serve: {motivo[:160]})"
            else:
                cobertura["foto_sede"] = "INDISPONIVEL (sem foto classificada)"

    # H-COEND — outros fornecedores recebendo do Estado na MESMA sede
    if usar_rede:
        try:
            from compliance_agent import cruzamento as cz
            from compliance_agent import rede_societaria as rs
            e = rs.endereco_de(cnpj)
            coend = cz.fornecedores_no_mesmo_endereco(e.get("endereco_norm", ""), cnpj_excluir=cnpj) if e else []
            coend_pagos = [c for c in coend if c.get("total_pago", 0) > 0]
            if coend:
                nivel = "ALTO" if coend_pagos else "MEDIO"
                exemplos = "; ".join(f"{(c.get('razao') or c['cnpj'])[:34]} ({_moeda(c.get('total_pago', 0))})"
                                     for c in coend[:3])
                hipoteses.append(_hip(
                    "H-COEND", "Outros fornecedores do Estado na mesma sede", "INDICIO", nivel,
                    f"{len(coend)} outro(s) fornecedor(es) com sede no MESMO endereço, "
                    f"{len(coend_pagos)} também recebendo do Estado (ex.: {exemplos}). Co-localização de "
                    "fornecedores sem sócio declarado em comum é red flag de fachada/laranja/direcionamento.",
                    "Base JFN (endereço × OBs)", "art. 337-F CP; art. 11 Lei 8.429/92",
                    16 if coend_pagos else 8))
                cobertura["coendereco"] = f"verificado ({len(coend)} co-localizados)"
            else:
                cobertura["coendereco"] = "verificado (nenhum)"
        except Exception:
            cobertura["coendereco"] = "INDISPONIVEL"

    # H-CAPITAL — capital social ínfimo frente ao volume recebido
    capital = _num(cad.get("capital"))
    if capital is not None and total_pago > 0:
        if capital <= 0:
            pass
        elif total_pago >= 50 * capital and total_pago > 500_000:
            razao = total_pago / capital if capital else 0
            # padrão brasileiro: 1005 vezes saía "1,005×" (separador inglês), lido como 1 vírgula 005
            razao_txt = f"{razao:,.0f}".replace(",", ".")
            hipoteses.append(_hip(
                "H-CAPITAL", "Capital social ínfimo frente ao recebido", "INDICIO",
                "ALTO" if razao >= 200 else "MEDIO",
                f"Capital social declarado de {_moeda(capital)} contra {_moeda(total_pago)} recebidos do "
                f"Estado ({razao_txt}× o capital). Capital irrisório frente a contratos vultosos é indício "
                "de subcapitalização típica de empresa de fachada — verificar capacidade econômico-financeira.",
                "Receita Federal (cadastro CNPJ)", "art. 11 Lei 8.429/92; Lei 14.133/21 art. 69",
                14 if razao >= 200 else 8))
        cobertura["capital"] = "verificado"
    else:
        cobertura["capital"] = "INDISPONIVEL"

    # H-RECENTE — empresa aberta pouco antes de receber do Estado
    abertura = _parse_data(cad.get("abertura"))
    primeira = _parse_data(pag.get("primeira_data"))
    if abertura:
        ref = primeira or dt.date.today()
        dias = (ref - abertura).days
        if primeira and 0 <= dias < 180:
            hipoteses.append(_hip(
                "H-RECENTE", "Empresa recém-aberta antes do 1º recebimento", "INDICIO",
                "ALTO" if dias < 90 else "MEDIO",
                f"Empresa aberta em {abertura:%d/%m/%Y} e já recebendo do Estado {dias} dias depois "
                f"({primeira:%d/%m/%Y}). Constituição imediatamente anterior à receita pública é indício de "
                "empresa criada sob medida para o contrato — verificar histórico operacional prévio.",
                "Receita Federal (cadastro CNPJ)", "art. 337-F CP", 12 if dias < 90 else 7))
        cobertura["recencia"] = "verificado"
    else:
        cobertura["recencia"] = "INDISPONIVEL"

    # H-SITUACAO — situação cadastral irregular (CONFIRMADO, sinal forte)
    sit = _norm(cad.get("situacao") or "")
    _TERMOS_IRREGULARES = ("BAIXAD", "INAPT", "SUSPENS", "NULA")
    if sit:
        irregular = any(t in sit for t in _TERMOS_IRREGULARES)
        if irregular:
            # O TESTE É A VIGÊNCIA NA DATA DO ATO, e ele não era feito. A hipótese saía CONFIRMADO
            # com peso 20 dizendo "pagamento a empresa não-ativa é vedado" a partir do retrato de
            # HOJE. Medido em 2026-08-04 sobre a base inteira: dos 75 CNPJs hoje irregulares que
            # receberam do Estado, **59 (78,7%) tiveram TODO o pagamento ANTES** da data da
            # irregularidade — a empresa estava regular quando foi paga. É a família do caso
            # Fênix ("R$ 4 bi a empresa morta" que era ~218× demais): confundir o estado de hoje
            # com o estado à época.
            sit_rfb, quando = _situacao_com_data(cnpj)
            ultima = _ultimo_pagamento_ob(cnpj)
            # O MOTIVO muda o que a situação significa (medido 14/11/2026 nos 99 CONFIRMADO/ALTO da base):
            # 34 eram BAIXA POR INCORPORAÇÃO (motivo 02, R$ 469,22 mi — Telemar, Oi Móvel, Energisa,
            # Medtronic): a sucessora existe e responde; pagar ao CNPJ extinto é falha de cadastro do
            # credor no contratante, não fachada. E 3 eram INEXISTENTE DE FATO (motivo 15, R$ 587,35 mi —
            # IDESI): a própria Receita declarou que a empresa não existe — o sinal mais forte que há.
            # Fonte única dos motivos de sucessão: cruzamentos_intel._MOTIVOS_SUCESSAO (caso Fênix).
            from compliance_agent.cruzamentos_intel import _MOTIVOS_SUCESSAO
            motivo = _motivo_situacao(cnpj) if quando else ""
            # AS DUAS FONTES DISCORDAM — e a acusação não pode ignorar isso. `cad["situacao"]` vem
            # do cadastro enriquecido; `_situacao_com_data` vem do dump oficial da RFB. Medido em
            # 2026-08-05: dos 374 CNPJs que o cadastro chama de irregulares, **118 (31,5%) estão
            # ATIVOS no dump**. Pior, a data era usada assim mesmo: a Cruz Vermelha Brasileira
            # (07.345.851/0001-15) saía CONFIRMADO/ALTO peso 20 dizendo "Situação cadastral
            # 'Inapta' na Receita Federal DESDE 31/03/2005" — e 31/03/2005 é a data em que o dump
            # registra a situação **ATIVA**. O achado citava como fonte o próprio dump que o
            # desmente, e afirmava um fato falso com a data de outro estado cadastral.
            if sit_rfb and not any(x in _norm(sit_rfb) for x in _TERMOS_IRREGULARES):
                hipoteses.append(_hip(
                    "H-SITUACAO", "Situação cadastral: fontes DIVERGEM", "INDICIO", "BAIXO",
                    f"O cadastro enriquecido registra '{cad.get('situacao')}', mas o dump oficial "
                    f"da Receita Federal registra '{sit_rfb}'"
                    + (f" desde {quando:%d/%m/%Y}" if quando else "")
                    + ". Sem concordância entre as fontes não se afirma irregularidade: a "
                      "divergência pode ser defasagem de qualquer um dos lados. **Conferir na "
                      "fonte (consulta CNPJ na RFB) antes de qualquer juízo.**",
                    "Receita Federal (dump) × cadastro enriquecido — em conflito",
                    "Lei 14.133/21 art. 14 (aferido na data do ato)", 4))
            elif quando and motivo in _MOTIVOS_SUCESSAO:
                rotulo = {"02": "incorporação", "03": "fusão", "04": "cisão total"}.get(motivo, "sucessão")
                hipoteses.append(_hip(
                    "H-SITUACAO", f"CNPJ baixado por {rotulo} (sucessão empresarial)", "INDICIO", "BAIXO",
                    f"Situação cadastral '{cad.get('situacao')}' desde {quando:%d/%m/%Y} por **{rotulo}** "
                    f"(motivo {motivo} da Receita)"
                    + (f"; último pagamento conhecido em {ultima:%d/%m/%Y}" if ultima else "")
                    + ". A empresa foi absorvida por uma sucessora, que responde pelas obrigações — não é "
                      "indício de fachada. Pagamento ao CNPJ extinto é questão de cadastro do credor no "
                      "contratante (conferir se o contrato foi transferido à sucessora).",
                    "Receita Federal (dump de estabelecimentos: situação, data e motivo)",
                    "Lei 14.133/21 art. 14 (aferido na data do ato); CC arts. 1.116 e 1.119; Lei 6.404/76 art. 229", 3))
            elif quando and ultima and ultima < quando:
                hipoteses.append(_hip(
                    "H-SITUACAO", "Situação cadastral irregular na Receita (HOJE)", "INDICIO", "BAIXO",
                    f"Situação cadastral '{cad.get('situacao')}' na Receita Federal desde "
                    f"{quando:%d/%m/%Y} — POSTERIOR ao último pagamento conhecido "
                    f"({ultima:%d/%m/%Y}). Na data dos atos a empresa não estava irregular: isto "
                    "diz respeito à situação ATUAL do contratado, não à legalidade do que foi "
                    "pago. Serve para contratação futura e para a cobrança de eventual passivo.",
                    "Receita Federal (dump de estabelecimentos, com data da situação)",
                    "Lei 14.133/21 art. 14 (aferido na data do ato)", 3))
            elif quando and motivo == _MOTIVO_INEXISTENTE_DE_FATO:
                hipoteses.append(_hip(
                    "H-SITUACAO", "Receita declarou a empresa INEXISTENTE DE FATO", "CONFIRMADO", "ALTO",
                    f"Situação cadastral '{cad.get('situacao')}' desde {quando:%d/%m/%Y} pelo motivo "
                    f"**inexistente de fato** (motivo {motivo} da Receita)"
                    + (f", e há pagamento posterior a essa data (último em {ultima:%d/%m/%Y})" if ultima else "")
                    + ". É a própria administração tributária afirmando que a empresa não existe no endereço "
                      "nem opera — o sinal mais direto de fachada. Indício forte a apurar, não condenação.",
                    "Receita Federal (dump de estabelecimentos: situação, data e motivo)",
                    "Lei 14.133/21 art. 14; IN RFB 2.119/2022 (inaptidão por inexistência de fato)", 24))
            elif quando:
                hipoteses.append(_hip(
                    "H-SITUACAO", "Situação cadastral irregular na Receita", "CONFIRMADO", "ALTO",
                    f"Situação cadastral '{cad.get('situacao')}' na Receita Federal desde "
                    f"{quando:%d/%m/%Y}"
                    + (f", e há pagamento posterior a essa data (último em {ultima:%d/%m/%Y})"
                       if ultima else "")
                    + ". Pagamento/contratação de empresa não-ativa é vedado e pode indicar "
                      "fachada ou descontrole do contratante.",
                    "Receita Federal (dump de estabelecimentos, com data da situação)",
                    "Lei 14.133/21 art. 14; Lei 8.666/93 art. 87", 20))
            else:
                hipoteses.append(_hip(
                    "H-SITUACAO", "Situação cadastral irregular na Receita (data não apurada)",
                    "INDICIO", "MEDIO",
                    f"Situação cadastral '{cad.get('situacao')}' na Receita Federal. **A data em "
                    "que essa situação passou a valer não foi apurada**, e sem ela não se afere a "
                    "vigência na data do ato — a irregularidade pode ser posterior aos pagamentos. "
                    "Obter a data na fonte antes de qualquer juízo sobre a legalidade do pago.",
                    "Receita Federal (cadastro CNPJ, sem data da situação)",
                    "Lei 14.133/21 art. 14 (aferido na data do ato)", 6))
        cobertura["situacao_cadastral"] = "verificado"
    else:
        cobertura["situacao_cadastral"] = "INDISPONIVEL"

    # H-PORTE — porte declarado incompatível com o volume recebido
    tp = _teto_do_porte(cad.get("porte") or "")
    if tp and total_pago > tp[1] and _recebe_em_conta_alheia(cnpj):
        cobertura["porte"] = "não se mede pelo pago (recebe em conta alheia: a receita é a comissão)"
    elif tp and total_pago > 0:
        chave, teto = tp
        # O teto da LC 123 (art. 3º) é de receita bruta ANUAL. Comparar a soma de todos os anos com ele
        # acusava quem nunca passou do teto em ano nenhum (medido 14/11/2026: 08.746.676/0001-30, EPP,
        # R$ 5,57 mi somados, maior ano R$ 4,51 mi). O critério é o ano-calendário de pico, em OB SIAFE
        # de todas as UGs — mesma régua de tools/porte_incompativel. Limite inclusivo ("igual ou inferior").
        pico = _pico_anual_ob(cnpj) if total_pago > teto else None
        if pico and pico[1] > teto:
            ano, valor = pico
            hipoteses.append(_hip(
                "H-PORTE", "Recebido num ano acima do teto do porte declarado", "INDICIO", "MEDIO",
                f"Porte declarado '{cad.get('porte')}' (teto de receita bruta {_moeda(teto)}/ano, LC 123 "
                f"art. 3º) e só do Estado do RJ recebeu {_moeda(valor)} em {ano} (OB contabilizada). Volume "
                "acima do teto do enquadramento merece apuração de enquadramento indevido (benefício de "
                "ME/EPP) ou de pulverização entre CNPJs.",
                "Receita Federal (porte) × OB SIAFE por ano-calendário", "LC 123/2006 art. 3º; Lei 14.133/21 art. 4º", 8))
        elif total_pago > teto and pico is None:
            hipoteses.append(_hip(
                "H-PORTE", "Recebido acima do teto do porte (pico anual não apurado)", "INDICIO", "BAIXO",
                f"Porte declarado '{cad.get('porte')}' (teto {_moeda(teto)}/ano) e {_moeda(total_pago)} "
                "recebidos SOMANDO todos os anos. O pico por ano-calendário não foi apurado (sem OB SIAFE "
                "para este CNPJ) — a soma plurianual não prova que algum ano passou do teto.",
                "Receita Federal (porte) × OBs (soma plurianual)", "LC 123/2006 art. 3º", 3))
        cobertura["porte"] = "verificado"
    elif _norm(cad.get("porte") or "").strip() in _PORTE_SEM_TETO:
        cobertura["porte"] = "verificado"       # porte conhecido, mas sem teto (empresa não-ME/EPP)
    else:
        cobertura["porte"] = "INDISPONIVEL"

    # H-SOCIO-UNICO — composição mínima + sinais (composite; só dispara com corroboração)
    socios = cad.get("socios") or []
    if len(socios) == 1 and (marcs or (capital is not None and 0 < capital <= 10_000)):
        corrobora = []
        if marcs:
            corrobora.append("endereço residencial")
        if capital is not None and 0 < capital <= 10_000:
            corrobora.append(f"capital {_moeda(capital)}")
        hipoteses.append(_hip(
            "H-SOCIO-UNICO", "Sócio único com sinais de fachada", "INDICIO", "MEDIO",
            f"Quadro societário com 1 único sócio, somado a {' e '.join(corrobora)}. A combinação de sócio "
            "único, baixo capital e endereço residencial é o perfil típico de empresa de fachada/laranja — "
            "verificar a pessoa do sócio (capacidade econômica, vínculos, interposição).",
            "Receita Federal (QSA)", "art. 337-F CP; art. 11 Lei 8.429/92", 8))

    # H-SOCIO-SERVIDOR — fusão de máscaras folha×QSA: sócio que também é servidor público do RJ (nome na
    # folha + dígitos do CPF consistentes). Vínculo servidor↔fornecedora do Estado é indício de conflito de
    # interesse/laranja (apurar impedimento/período). Precomputado em socios_fornecedor (leve).
    if len(cnpj) == 14:
        try:
            from compliance_agent.resolucao_cpf import socios_servidores
            servs = socios_servidores(cnpj)
        except Exception as e:  # noqa: BLE001 — a DD segue sem esta hipótese, mas diz que não a mediu
            servs = []
            cobertura["socio_servidor"] = f"INDISPONIVEL ({type(e).__name__})"
        if servs:
            nomes = ", ".join(s["nome"] for s in servs if s.get("nome"))[:200]
            nivel = "ALTO" if total_pago > 1_000_000 else "MEDIO"
            hipoteses.append(_hip(
                "H-SOCIO-SERVIDOR", "Sócio é servidor público do Estado (fusão de máscaras folha×QSA)",
                "INDICIO", nivel,
                f"Sócio(s) com nome na folha de pagamento do RJ e dígitos de CPF consistentes com a máscara "
                f"do QSA ({nomes}). Servidor público sócio de fornecedora que recebe do Estado "
                f"({_moeda(total_pago)}) é indício de conflito de interesse/interposição (laranja) — apurar "
                "vínculo formal, lotação, período e eventual impedimento. Indício, não acusação.",
                "Folha de pagamento (transparência RJ) + QSA público (fusão de máscaras)",
                "art. 9º/11 Lei 8.429/92; art. 9º, §1º, Lei 14.133/21; Decreto-Lei RJ 220/75, art. 40, V (servidor civil)", 16 if nivel == "ALTO" else 10))
            cobertura["socio_servidor"] = f"{len(servs)} sócio(s) servidor(es) (fusão folha×QSA)"

    # H-PEP / H-BENEFICIO — Portal da Transparência/CGU. PEP por NOME do sócio (QSA desmascarado) =
    # relação política; benefício social de subsistência por CPF COMPLETO = indício de laranja. Bounded,
    # cacheado (7d) e honesto: sem chave/CPF mascarado → INDISPONÍVEL (≠ "limpo"). Degrada em try/except.
    if usar_beneficios:
        _wire_beneficios_pep(cnpj, total_pago, socios, hipoteses, cobertura)

    # VALIDADORES INDEPENDENTES da sede (14/11/2026) — foto provada, CEP×logradouro, sala e telefone
    # compartilhados com OUTROS grupos, site próprio (só o cache: produto interativo não visita sites).
    # Informativo: a combinação vai no retorno com grau e explicação inocente; nenhum entra sozinho no score.
    validadores = None
    if len(cnpj) == 14:
        inexist = any(h["codigo"] == "H-SITUACAO" and "INEXISTENTE" in h["titulo"].upper() for h in hipoteses)
        validadores = _validadores_sede(cnpj, vf if not vh else None, inexist)
        if validadores:
            cobertura["site"] = validadores.pop("_site_cobertura")

    # ───── consolidação honesta ─────
    confirmados = [h for h in hipoteses if h["status"] == "CONFIRMADO"]
    indicios = [h for h in hipoteses if h["status"] == "INDICIO"]
    score = min(100, sum(h["peso"] for h in hipoteses if h["status"] in ("CONFIRMADO", "INDICIO")))
    # corroboração: grau exige ≥2 sinais OU ≥1 confirmado forte (ACFE/OSINT: 1 sinal fraco não conclui)
    if confirmados and score >= 30:
        grau = "🔴"
    elif score >= 30 or len(indicios) >= 2:
        grau = "🟡"
    else:
        grau = "🟢"

    return {
        "cnpj": cnpj, "hipoteses": hipoteses, "score": score, "grau": grau,
        "n_indicios": len(indicios), "n_confirmados": len(confirmados),
        "resumo": _resumo(grau, confirmados, indicios), "cobertura": cobertura,
        "validadores_sede": validadores,
    }


def _validadores_sede(cnpj: str, vf: dict | None, inexistente_de_fato: bool) -> dict | None:
    """Junta os validadores independentes de sede em `fachada_validadores.veredito_combinado`."""
    import sqlite3
    try:
        from compliance_agent.fachada_validadores import dominio_corporativo, site_em_cache, veredito_combinado
        from compliance_agent.geo.sede_real import telefone_valido
    except ImportError as exc:
        logger.debug("validadores de sede indisponíveis: %s", exc)
        return None
    cep = sala = None
    tel_outros = 0
    site_estado, site_cob = None, "INDISPONIVEL (sem e-mail de domínio próprio na Receita)"
    try:
        if _caminho_db().exists():
            con = sqlite3.connect(f"file:{_caminho_db()}?mode=ro", uri=True, timeout=10)
            try:
                r = con.execute("SELECT cep_coerente, na_sala_terceiros FROM verificacao_sede_real WHERE cnpj=?",
                                (cnpj,)).fetchone()
            finally:
                con.close()
            if r:
                cep = None if r[0] is None else bool(r[0])
                sala = r[1] or 0
        if (_dir_dados() / "receita_estab.db").exists():
            con = sqlite3.connect(f"file:{(_dir_dados() / 'receita_estab.db')}?mode=ro", uri=True, timeout=10)
            try:
                e = con.execute("SELECT correio_eletronico, telefone1 FROM estabelecimentos WHERE cnpj=?",
                                (cnpj,)).fetchone()
                if e and telefone_valido(e[1]):
                    # outros GRUPOS (cnpj_basico ≠), não filiais: com filiais o telefone "repetido" marcava 31%
                    tel_outros = con.execute("SELECT COUNT(DISTINCT cnpj_basico) FROM estabelecimentos "
                                             "WHERE telefone1=? AND cnpj_basico<>?", (e[1], cnpj[:8])).fetchone()[0]
            finally:
                con.close()
            dom = dominio_corporativo(e[0]) if e else None
            if dom:
                s = site_em_cache(dom, cnpj)
                site_estado = s.get("estado") if s else None
                site_cob = (f"verificado ({site_estado}; {dom}"
                            + (f"; redes: {', '.join(s.get('redes') or [])}" if s and s.get("redes") else "") + ")"
                            if s else f"INDISPONIVEL (domínio {dom} ainda não visitado — tools/fachada_validar_site)")
    except sqlite3.Error as exc:
        logger.debug("validadores de sede: base indisponível p/ %s: %s", cnpj, exc)
    foto = vf.get("status") if vf and vf.get("status") in ("INDICIO", "AFASTADO") else None
    out = veredito_combinado(foto=foto, cep=cep, telefone_compartilhado=tel_outros,
                             sala_compartilhada=sala or 0, site=site_estado, inexistente_de_fato=inexistente_de_fato)
    out["_site_cobertura"] = site_cob
    return out


def _num(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(".", "").replace(",", ".")) if isinstance(v, str) and "," in str(v) else float(v)
    except (TypeError, ValueError):
        return None


def _resumo(grau: str, confirmados: list, indicios: list) -> str:
    if not confirmados and not indicios:
        return ("Nenhum indício de fachada/laranja identificado nas hipóteses verificáveis (não exclui "
                "achados em fontes não disponíveis nesta varredura).")
    partes = []
    if confirmados:
        partes.append(f"{len(confirmados)} fato(s) confirmado(s)")
    if indicios:
        partes.append(f"{len(indicios)} indício(s) a apurar")
    return ("Investigação de fachada/laranja: " + " e ".join(partes) +
            ". Indício merece apuração — não constitui acusação (presunção de regularidade).")


# ─────────── PEP (relação política) + benefício social (laranja) — Portal da Transparência/CGU ───────────

def _run_coro(factory):
    """Roda uma corrotina com segurança, mesmo dentro de um event loop (FastAPI/Lex)."""
    import asyncio
    import concurrent.futures
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            return ex.submit(lambda: asyncio.run(factory())).result()
    return asyncio.run(factory())


def _cpf_completo(doc) -> str:
    """CPF completo (11 dígitos, NÃO mascarado) ou '' — o QSA público traz o CPF mascarado (LGPD)."""
    s = str(doc or "")
    if "*" in s or "x" in s.lower():
        return ""
    d = _digitos(s)
    return d if len(d) == 11 else ""


def _socio_eh_pf(s: dict) -> bool:
    """Sócio é pessoa física? doc com 14 dígitos limpos = sócio PJ (não buscar PEP/benefício nele)."""
    return len(_digitos((s or {}).get("doc"))) != 14


def _resolver_cpf(nome: str, doc: str) -> dict:
    """Ponte CPF mascarado → completo (nome+middle6, técnica br-acc). Degrada honesto."""
    try:
        from compliance_agent.resolucao_cpf import resolver
        return resolver(nome, doc)
    except Exception:  # noqa: BLE001
        return {"resolvido": False, "cpf": "", "confianca": 0.0}


def _wire_beneficios_pep(cnpj: str, total_pago: float, socios: list, hipoteses: list, cobertura: dict) -> None:
    """Conecta o coletor de benefícios/PEP ao motor de DD (degrada honesto: sem chave → INDISPONÍVEL)."""
    # As três saídas abaixo eram MUDAS. Um teste passava isolado e falhava na suíte cheia em DUAS
    # máquinas justamente aqui: `verificar_beneficios` nunca era chamado e não havia como saber por
    # qual das três a execução tinha ido embora. Motivo registrado é o que transforma
    # "não deu certo" em "não deu certo POR ISTO".
    try:
        from compliance_agent.collectors.beneficios_sociais import _chave
    except Exception as exc:
        logger.warning("beneficios/PEP: coletor ausente (%s) — cobertura fica INDISPONIVEL", exc)
        cobertura["pep"] = cobertura["beneficio_social"] = "INDISPONIVEL (coletor ausente)"
        return
    if not _chave():
        logger.debug("beneficios/PEP: sem PORTAL_TRANSPARENCIA_KEY — cobertura fica INDISPONIVEL")
        cobertura["pep"] = "INDISPONIVEL (sem chave PORTAL_TRANSPARENCIA_KEY)"
        cobertura["beneficio_social"] = "INDISPONIVEL (sem chave PORTAL_TRANSPARENCIA_KEY)"
        return
    try:
        res = _run_coro(lambda: _coletar_beneficios_pep(cnpj, total_pago, socios or []))
    except Exception as e:  # noqa: BLE001
        logger.warning("beneficios/PEP: coleta falhou (%s: %s) — cobertura fica INDISPONIVEL",
                       type(e).__name__, e, exc_info=True)
        cobertura["pep"] = cobertura["beneficio_social"] = f"INDISPONIVEL ({str(e)[:40]})"
        return
    hipoteses.extend(res["hipoteses"])
    cobertura.update(res["cobertura"])


async def _coletar_beneficios_pep(cnpj: str, total_pago: float, socios: list, max_socios: int = 6,
                                  budget_s: float = 30.0) -> dict:
    """Consulta PEP (por nome) + benefício (por CPF completo) p/ a entidade e seus sócios. Bounded por tempo."""
    import time
    from compliance_agent.collectors.beneficios_sociais import verificar_beneficios, verificar_pep
    inicio = time.monotonic()
    hip: list[dict] = []
    cob: dict[str, str] = {}
    pep_matches: list[tuple[str, str]] = []
    benef_matches: list[tuple[str, list]] = []
    n_pep = n_benef = n_resolvidos = 0
    pep_homonimos, pep_indeterminados = [0], [0]
    socio_mascarado = False

    def _tipos(b: dict) -> list:
        return sorted({x.get("tipo") for x in (b.get("beneficios") or []) if x.get("tipo")})

    # (1) a própria entidade investigada é PF (CPF favorecido)? → benefício de subsistência direto
    if len(_digitos(cnpj)) == 11:
        n_benef += 1
        b = await verificar_beneficios(cnpj)
        if b.get("verificado") and b.get("recebe_beneficio"):
            benef_matches.append(("o próprio favorecido (CPF)", _tipos(b)))

    # (2) sócios pessoa física: PEP por NOME (desmascarado) + benefício se houver CPF completo
    pf_socios = [s for s in (socios or []) if _socio_eh_pf(s)][:max_socios]
    for s in pf_socios:
        if time.monotonic() - inicio > budget_s:
            cob["pep_truncado"] = f"orçamento de tempo ({budget_s:.0f}s) atingido — consulta parcial"
            break
        nome = (s.get("nome") or "").strip()
        cpf_full = _cpf_completo(s.get("doc"))
        nota_resolv = ""
        # CPF mascarado? tenta a ponte nome+middle6 (br-acc) p/ destravar a consulta de benefício
        if not cpf_full and len(nome) >= 6:
            rr = _resolver_cpf(nome, s.get("doc"))
            if rr.get("resolvido") and rr.get("cpf"):
                cpf_full = rr["cpf"]
                n_resolvidos += 1
                nota_resolv = " (identidade resolvida por nome + 6 díg do meio — confirmar)"
        if len(nome) >= 6:
            n_pep += 1
            p = await verificar_pep(nome=nome)
            if p.get("verificado") and p.get("eh_pep"):
                # Identidade pela régua única (19/11/2026): a busca da CGU é por NOME e traz homônimos. O PEP
                # vem com o CPF mascarado (dígitos 4–9, a mesma janela do QSA); só conta o PEP cujo CPF confere
                # com o do sócio (QSA ou CPF completo resolvido). CPF diferente = homônimo; sem CPF de um dos
                # lados = indeterminado (vai na cobertura, não vira hipótese H-PEP).
                from compliance_agent import identidade_pessoa as _ip
                pos_socio = _ip.posicoes_qsa(cpf_full or s.get("doc"))
                conferem, indet = [], 0
                for x in (p.get("peps") or []):
                    res = _ip.comparar_cpf(_ip.posicoes_qsa(x.get("cpf")), pos_socio)[0]
                    if res == _ip.COMPATIVEL:
                        conferem.append(x)
                    elif res == _ip.SEM_DADO:
                        indet += 1
                    else:
                        pep_homonimos[0] += 1
                if not conferem and indet:
                    pep_indeterminados[0] += 1
                detalhes = []
                for x in conferem[:2]:
                    parte = " — ".join(z for z in (x.get("funcao"), x.get("orgao")) if z)
                    if parte:
                        detalhes.append(parte)
                descr = "; ".join(detalhes) if detalhes else "função/órgão não detalhados na base PEP"
                if conferem:
                    pep_matches.append((nome, descr))
        if cpf_full:
            n_benef += 1
            b = await verificar_beneficios(cpf_full)
            if b.get("verificado") and b.get("recebe_beneficio"):
                benef_matches.append((f"sócio {nome or cpf_full}{nota_resolv}", _tipos(b)))
        else:
            socio_mascarado = True

    # ── H-PEP (relação política) ──
    if pep_matches:
        lista = "; ".join(f"{nm} ({d})" for nm, d in pep_matches[:4])
        hip.append(_hip(
            "H-PEP", "Sócio politicamente exposto (PEP) — relação política", "INDICIO", "MEDIO",
            f"{len(pep_matches)} sócio(s) com correspondência na base de Pessoas Expostas Politicamente "
            f"(PEP/CGU): {lista}. Vínculo político de sócio de empresa que contrata com o Estado é indício de "
            "risco de conflito de interesses/favorecimento. Identidade conferida: o CPF mascarado do PEP (CGU) "
            "confere com o do sócio (QSA) nos dígitos 4–9 — homônimo da busca por nome descartado.",
            "Portal da Transparência/CGU (PEP)",
            "art. 9º Lei 14.133/21 (impedimento); Lei 12.813/13 (conflito de interesses); art. 11 Lei 8.429/92", 8))
    if n_pep:
        cob["pep"] = (f"verificado ({n_pep} sócio(s) consultado(s); {len(pep_matches)} com CPF conferido; "
                      f"{pep_homonimos[0]} homônimo(s) de CPF diferente descartado(s); "
                      f"{pep_indeterminados[0]} só por nome, sem CPF comparável — não é achado)")
    else:
        cob["pep"] = "INDISPONIVEL (sem sócio pessoa física com nome no QSA)"

    # ── H-BENEFICIO (laranja) ──
    if benef_matches:
        det = "; ".join(f"{quem}: {', '.join(t) or 'benefício social'}" for quem, t in benef_matches[:4])
        hip.append(_hip(
            "H-BENEFICIO", "Beneficiário de programa social de subsistência (indício de laranja)",
            "INDICIO", "ALTO",
            f"Vínculo com programa(s) social(is) de subsistência (CGU): {det}. Titular/sócio de empresa que "
            f"recebe recursos públicos ({_moeda(total_pago)}) e que figura como beneficiário de transferência "
            "de subsistência é indício clássico de interposição de pessoa (laranja) — apurar a capacidade "
            "econômica real e a efetiva titularidade do negócio.",
            "Portal da Transparência/CGU (PETI/Garantia-Safra/Seguro-Defeso)",
            "art. 337-F CP; art. 11 Lei 8.429/92", 14))
    if n_benef:
        resolv = f"; {n_resolvidos} via ponte nome+6díg" if n_resolvidos else ""
        cob["beneficio_social"] = (f"verificado ({n_benef} CPF(s) consultado(s){resolv}; "
                                   f"{len(benef_matches)} positivo(s))")
    elif socio_mascarado:
        cob["beneficio_social"] = ("INDISPONIVEL (CPF dos sócios mascarado — LGPD; sem par único "
                                   "nome+6díg no corpus de favorecidos p/ resolver)")
    else:
        cob["beneficio_social"] = "INDISPONIVEL (sem CPF completo p/ consultar)"
    return {"hipoteses": hip, "cobertura": cob}


# ───────────────────────── geocode (Nominatim) — proxy honesto de 'terreno baldio' ─────────────────────────

def _checar_endereco_geocode(endereco: str, municipio: str | None, uf: str | None,
                             cep: str | None) -> dict:
    """Verifica a REALIDADE da sede: geocode-match + edificação/baldio (Nominatim + Overpass).

    Delega ao módulo `verificacao_endereco` (geocode resolve? bate o município? há edificação no ponto ou
    é terreno não edificado/baldio?). Honesto: cobertura do OSM é incompleta → ausência ≠ prova; nunca
    CONFIRMADO só por OSM. Retorna {status,nivel,evidencia,peso,estado,sinais}.
    """
    try:
        from compliance_agent.verificacao_endereco import analisar_endereco
        return analisar_endereco(endereco, municipio, uf, cep, usar_overpass=True)
    except Exception as e:  # noqa: BLE001 — degrada honesto
        return {"status": "INDISPONIVEL", "estado": f"INDISPONIVEL ({str(e)[:40]})"}


# ───────────────────────── CLI ─────────────────────────

if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Investigação de fachada/laranja para um CNPJ")
    ap.add_argument("cnpj")
    ap.add_argument("--geocode", action="store_true", help="consulta Nominatim (rate-limit 1 req/s)")
    ap.add_argument("--total", type=float, default=0.0, help="total pago pelo Estado (p/ as hipóteses de volume)")
    a = ap.parse_args()
    out = investigar(a.cnpj, pagamentos={"total_pago": a.total}, geocode=a.geocode)
    print(json.dumps(out, ensure_ascii=False, indent=2))
