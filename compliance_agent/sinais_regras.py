# -*- coding: utf-8 -*-
"""O que as regras de código já acharam, por processo, no banco que a perícia lê.

31/12/2026, dono: «vc precisa integrar todo o aprendizado util ao sistema» e «precisamos muito economizar cota nas perícias».
Medido no dia: 44 regras de `data/padroes` com achado em 3.250 processos, e a perícia só via os 16 detectores do E10. O que uma
regra provava era procurado de novo pelo modelo, ou não era visto.

`publicar` (VM-1, onde os resultados chegam) lê `data/padroes/*.json` e `data/achados.db` e troca o conteúdo da tabela numa
transação; `do_processo` (qualquer nó) devolve no formato dos sinais do E10. É contexto calculado: não é documento dos autos
e não pode ser citado. Regra que não se conseguiu ler mantém o que tinha publicado.

    python -m compliance_agent.sinais_regras publicar | processo <nº>
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
MAX_POR_REGRA = 3               # a mesma regra repetida no processo: os mais fortes bastam para orientar a leitura
MAX_SINAIS = 12                # o prompt leva até 30 no total, com os do E10
_FORCA = {"forte": 3, "medio": 2, "médio": 2, "fraco": 1}
_RX_PROC = re.compile(r"\d{6}/\d{6}/\d{4}")
_RX_INOCENTE = re.compile(r"\binocentes?\b[^:]{0,40}:\s*(.+)", re.I | re.S)
DDL = """CREATE TABLE IF NOT EXISTS {t}(
  processo_dig TEXT NOT NULL, regra TEXT NOT NULL, n INTEGER NOT NULL, forca SMALLINT NOT NULL,
  resumo TEXT NOT NULL, inocente TEXT, gerado_em TEXT, publicado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY(processo_dig, regra, n))"""


def _digitos(processo: str) -> str:
    return re.sub(r"\D", "", processo or "")


def _texto(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def ler_padroes(pasta: Path):
    """(regra, arquivo lido) de cada resultado de `data/padroes`: leitor único do Lex e da perícia. O ilegível é dito e pulado."""
    for arq in sorted(pasta.glob("*.json")):
        if arq.name.startswith("_"):
            continue
        try:
            d = json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"sinais_regras: {arq.name} ilegível, fica o publicado antes: {e}", file=sys.stderr)
            continue
        if isinstance(d, dict) and isinstance(d.get("achados"), list):
            yield str(d.get("id") or arq.stem), d


def dos_padroes(pasta: Path) -> tuple[list[tuple], set[str]]:
    """(linhas, regras lidas). Só o `processo` do próprio achado: número citado na prova pode ser de outro caso."""
    linhas, lidas = [], set()
    for regra, d in ler_padroes(pasta):
        lidas.add(regra)
        for a in d["achados"]:
            if not isinstance(a, dict):
                continue
            porque = _texto(a.get("porque"))
            m = _RX_INOCENTE.search(porque)
            resumo = _texto(a.get("prova") or a.get("evidencia") or porque)
            for p in _RX_PROC.findall(str(a.get("processo") or "")):
                linhas.append((_digitos(p), regra, _FORCA.get(str(a.get("grau") or "").lower(), 1), resumo[:600],
                               (m.group(1) if m else "")[:300], str(d.get("gerado_em") or "")[:19]))
    return linhas, lidas


def dos_detectores(banco: Path) -> tuple[list[tuple], set[str]]:
    """Os confirmados de `achado_detector` (cláusula × julgado, julgamento, preço). `nao_avaliavel` e `descartado` não são sinal."""
    if not banco.is_file():
        return [], set()
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True, timeout=60)
    try:
        lidas = {r[0] for r in con.execute("SELECT DISTINCT detector FROM achado_detector")}
        rows = con.execute("SELECT processo, detector, score, motivo, explicacao_inocente, gerado_em FROM achado_detector "
                           "WHERE status='confirmado' AND processo <> ''").fetchall()
    finally:
        con.close()
    return [(_digitos(n), det, 3 if (s or 0) >= 0.7 else 2 if (s or 0) >= 0.4 else 1, _texto(mot)[:600], _texto(ino)[:300],
             str(em or "")[:19]) for p, det, s, mot, ino, em in rows for n in _RX_PROC.findall(p or "")], lidas


def numerar(linhas: list[tuple]) -> list[tuple]:
    """Sem repetir texto, os mais fortes primeiro, até `MAX_POR_REGRA` por regra e processo."""
    vistos, conta, out = set(), {}, []
    for dig, regra, forca, resumo, ino, em in sorted(linhas, key=lambda x: (x[0], x[1], -x[2], x[3])):
        if not resumo or (dig, regra, resumo) in vistos:
            continue
        vistos.add((dig, regra, resumo))
        n = conta[(dig, regra)] = conta.get((dig, regra), 0) + 1
        if n <= MAX_POR_REGRA:
            out.append((dig, regra, n, forca, resumo, ino, em))
    return out


def _tabela() -> str:
    from compliance_agent.aplicacao.estagios import detectar as D
    return f'"{D.esquema_vigente()}".sinal_regra'


def publicar(con=None, raiz: Path = RAIZ) -> dict:
    from compliance_agent.aplicacao.estagios import detectar as D
    a, ra = dos_padroes(raiz / "data" / "padroes")
    b, rb = dos_detectores(raiz / "data" / "achados.db")
    linhas, regras = numerar(a + b), sorted(ra | rb)
    if not regras:
        raise RuntimeError("nenhuma regra lida: a tabela fica como está")
    proprio, con, t = con is None, con or D.conectar({}), _tabela()
    try:
        with con.transaction():
            con.execute(DDL.format(t=t))
            con.execute(f"DELETE FROM {t} WHERE regra = ANY(%s)", (regras,))
            with con.cursor() as cur:
                cur.executemany(f"INSERT INTO {t}(processo_dig, regra, n, forca, resumo, inocente, gerado_em) "
                                "VALUES(%s,%s,%s,%s,%s,%s,%s)", linhas)
    finally:
        if proprio:
            con.close()
    return {"regras": len(regras), "processos": len({x[0] for x in linhas}), "sinais": len(linhas)}


def do_processo(processo: str, con=None) -> list[dict]:
    """Os sinais do processo, os mais fortes primeiro, no formato de `pericia_ficha.sinais_e10`."""
    from compliance_agent.aplicacao.estagios import detectar as D
    dig = _digitos(processo)
    if not dig:
        return []
    proprio, con, t = con is None, con or D.conectar({}), _tabela()
    try:
        if con.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0] is None:
            print("sinais_regras: tabela ainda não publicada", file=sys.stderr)
            return []
        rows = con.execute(f"SELECT regra, forca, resumo, inocente FROM {t} WHERE processo_dig=%s ORDER BY forca DESC, regra, n "
                           "LIMIT %s", (dig, MAX_SINAIS)).fetchall()
    finally:
        if proprio:
            con.close()
    return [{"detector": f"regra.{r}", "estado": "INDICIO" if f >= 2 else "INCERTO", "resumo": s,
             "hipoteses_inocentes": [i] if i else []} for r, f, s, i in rows]


def acesos() -> dict[str, set[str]]:
    """Dígitos do processo → regras que acendem nele."""
    from compliance_agent.aplicacao.estagios import detectar as D
    con, out = D.conectar({}), {}
    try:
        for dig, regra in con.execute(f"SELECT DISTINCT processo_dig, regra FROM {_tabela()}").fetchall():
            out.setdefault(dig, set()).add(regra)
    finally:
        con.close()
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["publicar"]:
        print("sinais_regras: publicado " + json.dumps(publicar(), ensure_ascii=False))
        return 0
    if len(args) == 2 and args[0] == "processo":
        print(json.dumps(do_processo(args[1]), ensure_ascii=False, indent=1))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
