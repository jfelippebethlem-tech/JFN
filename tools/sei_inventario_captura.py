#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inventário HONESTO da captura do SEI: o que temos, o que falta e o que está SOB SIGILO.

Responde três perguntas que o projeto não sabia responder:

  1. **O sweep está capturando tudo o que é possível?** Reconcilia o que o pipeline de análise
     conhece (`sei_arvore`) com o que existe em texto no disco (`data/sei_arquivo/`) e com o
     cache de varredura (`data/sei_cache/`). O que é conhecido e não tem texto é fila de captura.

  2. **Quais processos estão sob sigilo?** O detector já existia em `sei/navegador.py` e
     `collectors/sei_cdp.py` (cadeado, `n_docs_restritos`) — mas o resultado nunca foi PERSISTIDO:
     `processos_sei.nivel_acesso` está vazio. Este módulo recupera o sinal dos 5.663 caches já
     gravados, sem recrawl, e materializa a tabela `sei_sigilo`.

  3. **A árvore de documentos carregou?** `arvore_carregou=False` significa que vimos a capa do
     processo mas não a lista de documentos — captura estruturalmente incompleta, e nada no
     sistema distinguia isso de "processo com poucos documentos".

Por que sigilo importa aqui: processo administrativo de contratação é PÚBLICO (art. 5º, XXXIII,
CF; Lei 12.527/2011, art. 7º, §3º; art. 13 da Lei 14.133/2021). Restrição de acesso em processo
com pagamento já efetuado é ela mesma um achado — e, para o gabinete, a lista serve para
requisição FORMAL (CF art. 50, §2º; requerimento de informação / CPI), que não depende de portal.

    .venv/bin/python tools/sei_inventario_captura.py [--gravar]
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sqlite3
from datetime import datetime

from compliance_agent.sei import acervo_texto
from compliance_agent.sei.cache_arquivo import glob_cache, ler_json, nome_logico

CACHE = pathlib.Path(os.environ.get("JFN_SEI_CACHE", "data/sei_cache"))
ACERVO = acervo_texto.RAIZ          # absoluta; honra JFN_SEI_ARQUIVO
DB = os.environ.get("JFN_DB", "data/compliance.db")


def so_digitos(s) -> str:
    return "".join(ch for ch in str(s or "") if ch.isdigit())


def init_schema(con: sqlite3.Connection) -> None:
    con.executescript("""
        CREATE TABLE IF NOT EXISTS sei_sigilo (
            numero_sei TEXT PRIMARY KEY,
            sei_norm TEXT,
            cadeado INTEGER,          -- processo marcado como restrito
            n_docs_restritos INTEGER, -- documentos individualmente restritos
            arvore_carregou INTEGER,  -- 1 carregou · 0 não carregou · NULL não aferível (via cracked)
            n_docs INTEGER,
            tem_texto_local INTEGER,  -- há pasta em data/sei_arquivo com texto
            fonte TEXT,
            visto_em TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_sigilo_cadeado ON sei_sigilo(cadeado);
        CREATE INDEX IF NOT EXISTS ix_sigilo_norm ON sei_sigilo(sei_norm);
        CREATE TABLE IF NOT EXISTS sei_fila_captura (
            numero_sei TEXT PRIMARY KEY, sei_norm TEXT, motivo TEXT,
            total_pago REAL, n_docs INTEGER, visto_em TEXT
        );
    """)
    con.commit()


def _arvore_carregou(d: dict) -> int | None:
    """1 = carregou · 0 = NÃO carregou (medido) · None = não aferível neste caminho de leitura.

    O leitor tem dois caminhos: o normal, que carrega a árvore lazy-load e SETA o campo, e o
    `cracked`, que lê direto e nunca o toca — deixando o `False` do dicionário inicial. Tratar
    esse default como medição gerou dois alarmes falsos em 2026-07-27: "2.579 capturas
    estruturalmente incompletas" e, na investigação seguinte, "falha de captcha em massa" (mesma
    causa — `captcha_resolvido` também nasce False). Dos caches com o campo False, 200 de 200
    amostrados eram `via='cracked'` e TINHAM documentos: leitura bem-sucedida.
    """
    via = (d.get("via") or "").strip().lower()
    valor = d.get("arvore_carregou")
    if via == "cracked":
        return None                       # este caminho não afere a árvore; o False é default
    if valor is False:
        # False com documentos na mão é contraditório: a leitura trouxe conteúdo.
        return None if (d.get("documentos") or []) else 0
    return 1


def ler_caches() -> dict[str, dict]:
    """Um registro por processo, a partir do cache de varredura já gravado (sem rede)."""
    out: dict[str, dict] = {}
    if not CACHE.is_dir():
        return out
    # `glob_cache` + `ler_json`: desde a compressão do cache, 8.496 de 9.260 blobs são `.json.zst` (medido em
    # 14/11/2026) e o glob antigo só via os 764 não comprimidos — a tabela ficou parada em 09/08 sem ninguém notar.
    for f in sorted(glob_cache(CACHE, "cdp_SEI_*.json")):
        d = ler_json(f)
        if not isinstance(d, dict):
            continue
        num = d.get("numero") or nome_logico(f)[: -len(".json")].replace("cdp_SEI_", "").replace("_", "/")
        docs = d.get("documentos") or []
        out[so_digitos(num)] = {
            "numero_sei": num,
            "cadeado": 1 if d.get("cadeado") else 0,
            "n_docs_restritos": int(d.get("n_docs_restritos") or 0),
            # `arvore_carregou` SÓ é confiável no caminho de leitura que a preenche. O leitor
            # tem dois caminhos: o normal (que carrega a árvore lazy-load e seta o campo) e o
            # `cracked` (que lê direto e NUNCA toca no campo, deixando-o no default False do
            # dicionário inicial). Medido em 2026-07-27: dos caches com o campo False, 200 de 200
            # amostrados eram `via='cracked'` E TINHAM documentos — leitura bem-sucedida.
            # Tratar esse default como "árvore não carregou" produziu um alarme falso de 2.579
            # capturas incompletas, e depois um segundo alarme falso de "falha de captcha em
            # massa" (mesma causa: `captcha_resolvido` também nasce False e o caminho cracked não
            # o atualiza). É o erro que a casa combate — INDISPONÍVEL ≠ 0 — do nosso lado.
            "arvore_carregou": _arvore_carregou(d),
            "via": (d.get("via") or "") or None,
            "n_docs": len(docs) if isinstance(docs, list) else 0,
            "fonte": f.name,
        }
    return out


MEMORIA_TEXTOS = pathlib.Path(os.environ.get("JFN_SEI_MEMORIA_TEXTOS", "data/_sei_inventario_textos.json"))


def _marca(p: pathlib.Path) -> int:
    """Última mudança da pasta: ela, `texto/` e os arquivos soltos (o manifesto é regravado a cada captura)."""
    with os.scandir(p) as it:
        return max([p.stat().st_mtime_ns, *(e.stat().st_mtime_ns for e in it)])


def textos_locais() -> set[str]:
    """Processos com pelo menos um documento que VEIO com texto (régua única `manifesto_norm.conferir_documentos`).

    Existir `.txt` não é ter texto: o arquivo pode ter só a etiqueta que nós escrevemos, ou ser sobra de captura
    anterior que o manifesto não declara. Pasta sem manifest legível segue pelo critério antigo (há `.txt`).
    26/12/2026: só confere de novo a pasta que mudou; a memória é gravada no caminho, para a nova tentativa não recomeçar do zero."""
    from compliance_agent.sei import manifesto_norm
    if not ACERVO.is_dir():
        return set()
    try:
        antes = json.loads(MEMORIA_TEXTOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        antes = {}
    memoria: dict[str, list] = {}

    def gravar(d: dict) -> None:
        tmp = MEMORIA_TEXTOS.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, MEMORIA_TEXTOS)

    out, relidas = set(), 0
    for p in ACERVO.iterdir():
        if not (p.is_dir() and (p / "texto").is_dir()):
            continue
        marca = _marca(p)
        lembrada = antes.get(p.name)
        if lembrada and lembrada[0] == marca:
            tem = lembrada[1]
        else:
            tem = any((p / "texto").glob("*.txt"))
            if tem:
                conf = manifesto_norm.conferir_documentos(p)
                tem = conf.get("motivo") == "sem manifest legível" or conf["com_texto"] > 0
            relidas += 1
        memoria[p.name] = [marca, bool(tem)]
        if tem:
            out.add(so_digitos(p.name))
        if relidas and relidas % 500 == 0 and memoria[p.name] != lembrada:
            gravar({**antes, **memoria})
    gravar(memoria)
    return out


REGISTRO_RESTRITOS = pathlib.Path(os.environ.get("JFN_SEI_RESTRITOS", "data/sei_restritos.json"))


def ler_registro_restritos() -> dict[str, dict]:
    """Restrição DECLARADA pelo SEI na leitura (íntegra/varredura em VM-1, VM-2 e it-campo) — `tools/sei_restritos`.

    O cache de varredura deixou de ser o único caminho de captura: as íntegras dos nós entram no acervo sem
    `cdp_SEI_*.json`, e o que o SEI declarou restrito nelas vive só no registro. Só `RESTRITO` entra (o
    `RESTRITO?` é suspeita sem confirmação e fica de fora)."""
    try:
        reg = json.loads(REGISTRO_RESTRITOS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, dict] = {}
    for chave, v in (reg.items() if isinstance(reg, dict) else ()):
        if not isinstance(v, dict) or v.get("status") != "RESTRITO":
            continue
        dig = so_digitos(v.get("numero") or chave)
        if len(dig) != 16:              # 6+6+4 dígitos; fora disso não dá para casar com o resto da casa
            continue
        out[dig] = {"numero_sei": f"SEI-{dig[:6]}/{dig[6:12]}/{dig[12:]}",
                    "n_leituras": int(v.get("n_leituras") or 0),
                    "fonte": f"sei_restritos:{v.get('fonte') or '?'}"}
    return out


def leitura_nativa(pg) -> dict[str, str]:
    """{16 dígitos: 'aberto' | 'restrito'} do que o SEI respondeu ao E2 (a leitura mais nova vence)."""
    ultimo: dict[str, tuple] = {}
    for proc, em, est in pg.execute(
            "SELECT processo, max(lida_em), 'aberto' FROM public.arvore_leitura WHERE n_docs > 0 GROUP BY 1 UNION ALL "
            "SELECT replace(chave, 'arvore:', ''), max(concluido_em), 'restrito' FROM fluxo.jobs WHERE tipo = 'arvore' "
            "AND estado = 'quarentena' AND erro_resumo LIKE '%%SEI respondeu RESTRITO%%' GROUP BY 1"):
        k = so_digitos(proc)
        if len(k) == 16 and em and em > ultimo.get(k, (em.min.replace(tzinfo=em.tzinfo),))[0]:
            ultimo[k] = (em, est)
    return {k: est for k, (_, est) in ultimo.items()}


def marca_de_sigilo(registro: dict[str, dict], nativa: dict[str, str]) -> dict[str, tuple[int | None, str]]:
    """{16 dígitos: (cadeado, fonte)}. Cadeado=1 (vai para ofício) só com a recusa do SEI ao E2. O registro antigo não
    prova: em 26/12/2026 abriram 11 de 24 marcas sem leitura e 21 de 40 com duas ou mais (13 a 189 peças); é «a reconferir»."""
    out: dict[str, tuple[int | None, str]] = {}
    for k in set(registro) | {k for k, e in nativa.items() if e == "restrito"}:
        if nativa.get(k) == "restrito":
            out[k] = (1, "E2: SEI respondeu RESTRITO")
        elif nativa.get(k) == "aberto":
            out[k] = (None, "E2: árvore abriu — cadeado não aferível")
        else:
            out[k] = (None, registro[k]["fonte"] + " sem recusa do SEI — a reconferir")
    return out


def so_a_recusa_vai_a_oficio(con: sqlite3.Connection) -> int:
    """Tira o cadeado de quem não tem a recusa do SEI ao E2: marca do cache antigo ou de rodada passada. Em 26/12/2026 eram 62 processos
    em ofício por um cadeado do leitor antigo, sem recusa nenhuma. Devolve quantos."""
    return con.execute("UPDATE sei_sigilo SET cadeado = NULL, fonte = fonte || ' sem recusa do SEI — a reconferir' "
                       "WHERE cadeado = 1 AND fonte NOT LIKE 'E2:%'").rowcount


def conhecidos(con: sqlite3.Connection) -> dict[str, dict]:
    """O que o pipeline de análise já sabe existir (com valor pago, quando houver)."""
    out: dict[str, dict] = {}
    try:
        rows = con.execute("SELECT numero_sei, total_pago, n_docs FROM sei_arvore").fetchall()
    except sqlite3.OperationalError:
        return out
    for num, pago, nd in rows:
        out[so_digitos(num)] = {"numero_sei": num, "total_pago": pago or 0.0,
                                "n_docs": nd or 0}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gravar", action="store_true", help="materializa sei_sigilo e sei_fila_captura")
    args = ap.parse_args()

    con = sqlite3.connect(DB, timeout=60)
    cache = ler_caches()
    locais = textos_locais()
    conh = conhecidos(con)
    agora = datetime.now().isoformat(timespec="seconds")

    print("=" * 74)
    print("COBERTURA DA CAPTURA")
    print("=" * 74)
    print(f"  conhecidos pelo pipeline (sei_arvore) : {len(conh):>6}")
    print(f"  com texto capturado no disco          : {len(locais):>6}")
    print(f"  com cache de varredura                : {len(cache):>6}")
    universo = set(conh) | set(locais) | set(cache)
    print(f"  UNIVERSO (união)                      : {len(universo):>6}")
    sem_texto = universo - locais
    print(f"  sem texto algum                       : {len(sem_texto):>6}"
          f"  ({len(sem_texto)*100//max(1,len(universo))}% do universo)")
    conh_sem_texto = set(conh) - locais
    print(f"  conhecidos E sem texto (fila real)    : {len(conh_sem_texto):>6}")
    valor_na_fila = sum(conh[k]["total_pago"] for k in conh_sem_texto)
    print(f"  valor pago represado nessa fila        : R$ {valor_na_fila:>18,.2f}")

    print()
    print("=" * 74)
    print("SIGILO / RESTRIÇÃO DE ACESSO")
    print("=" * 74)
    restritos = {k: v for k, v in cache.items() if v["cadeado"] or v["n_docs_restritos"]}
    # FORÇA DA EVIDÊNCIA — testada, não presumida.
    #
    # A suspeita inicial era de que o cadeado fosse artefato: o seletor em
    # `sei_cdp._JS_LE_ARVORE_E_TEXTO` inclui `[class*="restrit" i]`, que casa qualquer elemento
    # com "restrit" na classe, e `n_docs_restritos` vem 0 em 100% dos casos. Dois testes de
    # correlação REFUTARAM a suspeita (medido em 5.663 caches, 2026-07-27):
    #
    #   · taxa de cadeado entre caches SEM documentos : 76/339  = 22,42%
    #   · taxa de cadeado entre caches COM documentos :  1/5324 =  0,02%
    #     → mil vezes de diferença. Artefato de CSS apareceria em proporção parecida nos dois.
    #   · distribuição por órgão: 20 UGs distintas, taxas de 1,3% a 28,6%
    #     → não é template de um órgão (seria ~100% dentro dele).
    #
    # Conclusão: o cadeado é SINAL REAL de restrição de acesso. A assinatura canônica é
    # "árvore reportou carregamento, zero documentos visíveis, cadeado presente" — que é
    # exatamente o que um processo restrito produz. Os 263 caches com 0 documentos e SEM
    # cadeado são o grupo de falha técnica / processo vazio, e ficam fora desta lista.
    com_lista = {k: v for k, v in restritos.items()
                 if v["n_docs_restritos"] > 0 or v["n_docs"] > 0}
    sem_lista = {k: v for k, v in restritos.items() if k not in com_lista}
    print(f"  com marcador de restrição (cadeado)         : {len(restritos):>5}")
    print(f"    · restrição com lista parcialmente visível: {len(com_lista):>5}")
    print(f"    · restrição que ZERA a lista de documentos: {len(sem_lista):>5}"
          "   <- assinatura canônica de sigilo")
    com_pago = [(k, v) for k, v in restritos.items() if conh.get(k, {}).get("total_pago", 0) > 0]
    print(f"  destes, JÁ COM PAGAMENTO registrado         : {len(com_pago):>5}"
          "   <- se confirmado, achado autônomo: contratação paga é pública")
    nao_carregou = sum(1 for v in cache.values() if v["arvore_carregou"] == 0)
    nao_afericao = sum(1 for v in cache.values() if v["arvore_carregou"] is None)
    print(f"  árvore de documentos NÃO carregou           : {nao_carregou:>5}"
          "   <- captura de fato incompleta")
    print(f"  árvore NÃO AFERÍVEL (lido por outro caminho): {nao_afericao:>5}"
          "   <- leitura OK; o campo não se aplica")

    for rot, grupo in (("RESTRIÇÃO COM LISTA VISÍVEL", com_lista),
                       ("RESTRIÇÃO QUE ZERA A LISTA", sem_lista)):
        if not grupo:
            continue
        print(f"\n  --- {rot} ({len(grupo)}) — candidatos a requisição FORMAL ---")
        ordenado = sorted(grupo.items(),
                          key=lambda kv: -conh.get(kv[0], {}).get("total_pago", 0))
        for k, v in ordenado[:30]:
            pago = conh.get(k, {}).get("total_pago", 0)
            marca = "TEM TEXTO" if k in locais else "SEM TEXTO"
            print(f"    {v['numero_sei']:28} docs={v['n_docs']:>3} restr={v['n_docs_restritos']:>2}"
                  f"  pago=R$ {pago:>14,.2f}  {marca}")
        if len(ordenado) > 30:
            print(f"    ... e mais {len(ordenado)-30} (lista completa em sei_sigilo)")

    if args.gravar:
        init_schema(con)
        con.executemany(
            "INSERT OR REPLACE INTO sei_sigilo VALUES (?,?,?,?,?,?,?,?,?)",
            [(v["numero_sei"], k, v["cadeado"], v["n_docs_restritos"], v["arvore_carregou"],
              v["n_docs"], 1 if k in locais else 0, v["fonte"], agora)
             for k, v in cache.items()])
        # Fora do cache: (1) restrição DECLARADA pelo SEI no registro → cadeado=1; (2) processo com texto no
        # acervo (íntegra dos nós) → cadeado NULL = NÃO AFERÍVEL (o manifesto não registra cadeado; ter texto
        # não prova ausência de documento restrito). INDISPONÍVEL ≠ 0: nunca gravar 0 sem medição.
        from compliance_agent.fluxo import fila
        pg = fila.conectar()                       # sem o motor não se sabe o que o SEI recusou: o erro sobe, a tabela fica como está
        try:
            nativa = leitura_nativa(pg)
        finally:
            pg.close()
        registro = marca_de_sigilo(ler_registro_restritos(), nativa)
        # cache sem documento e com cadeado é leitura velha do processo inteiro: a resposta do E2 vale mais
        velhos = {k for k, v in cache.items() if v["cadeado"] and not v["n_docs"] and k in nativa}
        for k in velhos:
            registro.setdefault(k, (None, "E2: árvore abriu — cadeado não aferível"))
        extra = [(f"SEI-{k[:6]}/{k[6:12]}/{k[12:]}", k, cad, None, None, None, 1 if k in locais else 0, fonte, agora)
                 for k, (cad, fonte) in registro.items() if k not in cache or k in velhos]
        vistos = set(cache) | set(registro)
        nomes = {so_digitos(p.name): p.name for p in ACERVO.iterdir() if p.is_dir()} if ACERVO.is_dir() else {}
        extra += [("SEI-" + nomes[k].replace("_", "/"), k, None, None, None, None, 1,
                   "acervo (íntegra) — cadeado não aferível", agora)
                  for k in sorted(locais - vistos) if k in nomes]
        con.executemany("INSERT OR REPLACE INTO sei_sigilo VALUES (?,?,?,?,?,?,?,?,?)", extra)
        so_a_recusa_vai_a_oficio(con)
        # Upsert, não REPLACE: a fila tem outros seis escritores (todos OR IGNORE) e o `motivo` deles decide a
        # prioridade em `sei_integra_fila` (execução, parecer, caso…). Este só reescreve o motivo que é dele.
        con.executemany(
            "INSERT INTO sei_fila_captura VALUES (?,?,?,?,?,?) ON CONFLICT(numero_sei) DO UPDATE SET "
            "sei_norm=excluded.sei_norm, total_pago=excluded.total_pago, n_docs=excluded.n_docs, "
            "visto_em=excluded.visto_em, motivo=CASE WHEN COALESCE(motivo,'') IN "
            "('', 'restrito', 'arvore_nao_carregou', 'nunca_capturado') THEN excluded.motivo ELSE motivo END",
            [(conh[k]["numero_sei"], k,
              "restrito" if k in restritos else
              ("arvore_nao_carregou" if cache.get(k, {}).get("arvore_carregou") == 0
               else "nunca_capturado"),
              conh[k]["total_pago"], conh[k]["n_docs"], agora)
             for k in sorted(conh_sem_texto)])
        con.commit()
        print(f"\ngravado: sei_sigilo ({len(cache)} do cache + {len(extra)} do registro/acervo) · sei_fila_captura ({len(conh_sem_texto)})")
    else:
        print("\n(somente leitura — use --gravar para materializar as tabelas)")

    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
