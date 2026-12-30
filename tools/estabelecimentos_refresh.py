#!/usr/bin/env python3
"""Renova TODO MÊS a base de endereços, telefones e situação das empresas (`data/receita_estab.db`), no it-campo.

29/12/2026: a base era do retrato de maio (a dos sócios, na mesma pasta, já era de novembro) e nenhuma rotina a renovava; 604
fornecedores pagos ficavam «fora da base» para sempre. Dono: «todos os dados das fontes precisam ser verificados pra nao ficarem
vencidos ou ultrapassados. alem disso precisa ser tudo automatizado.»

O it-campo baixa os 10 arquivos da Receita, monta a base nova ao lado da antiga, confere e só então a entrega à VM-1 pelo
sqlite3_rsync (transação única: quem está lendo não vê metade). A tabela `empresas` (nome e natureza) vem da base atual; quem a
renova é o `socios_dump_refresh`.

    python -m tools.estabelecimentos_refresh [--mes AAAA-MM] [--forcar]

Sai 0 = renovou ou já estava no mês mais novo; 75 = a Receita não respondeu; 1 = conferência reprovou (a base antiga fica)."""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from compliance_agent.dominio.pagamento import ob_paga_sql
from compliance_agent.receita import ingest_estabelecimentos as I
from tools import receita_mes as M

RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / "data" / "receita_dump" / "estabelecimentos"
REPLICA = Path.home() / "jfn-replica" / "data"
VM1, NA_VM1 = "vm1-ts", "/home/ubuntu/JFN"
MARCA = "data/receita_dump/.mes_estabelecimentos"
COMPARTILHADO = "YggdBLfdninEJX9"            # pasta pública da Receita (a mesma do baixar_receita_dump.sh)
URL = "https://arquivos.receitafederal.gov.br/public.php/webdav"
ARQUIVOS = [f"Estabelecimentos{i}.zip" for i in range(10)]
MIN_FRACAO = 0.97                            # a base só cresce; encolher mais que isto é carga incompleta


def _vm1(comando: str, entrada: str | None = None, prazo: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", VM1, comando], input=entrada, stdin=None if entrada else subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=prazo)


def raizes(saida: Path) -> int:
    """A lista da carga dos sócios mais todo credor pago que a réplica do SIAFE conhece hoje."""
    lista = {ln.strip() for ln in _vm1(f"cat {NA_VM1}/data/receita_dump/_nossas_raizes.txt").stdout.splitlines() if ln.strip()}
    if not lista:
        raise RuntimeError("a lista de empresas da VM-1 não veio")
    con = sqlite3.connect(f"file:{REPLICA}/compliance.db?mode=ro", uri=True)
    try:
        lista |= {r[0] for r in con.execute("SELECT DISTINCT substr(credor,1,8) FROM ob_orcamentaria_siafe WHERE length(credor)=14 "
                                          f"AND {ob_paga_sql(con)}")}
    finally:
        con.close()
    saida.write_text("\n".join(sorted(lista)) + "\n", encoding="utf-8")
    return len(lista)


def baixar(nome: str, mes: str, pasta: Path) -> str | None:
    """None = arquivo íntegro; senão o motivo. Retoma de onde parou."""
    destino = pasta / nome
    r = subprocess.run(["wget", "-c", "-q", f"--user={COMPARTILHADO}", "--password=", "--tries=20", "--timeout=60", "--waitretry=10",
                        "-O", str(destino), f"{URL}/{mes}/{nome}"], capture_output=True, text=True, timeout=3 * 3600)
    if r.returncode:
        return f"{nome}: wget rc={r.returncode}"
    r = subprocess.run(["unzip", "-tqq", str(destino)], capture_output=True, text=True, timeout=1800)
    if r.returncode:
        destino.unlink()                     # inteiro e corrompido: retomar não conserta
        return f"{nome}: arquivo corrompido"
    return None


def montar(pasta: Path, atual: Path, novo: Path, lista: Path, mes: str = "") -> dict:
    """Base nova completa: estabelecimentos do retrato e a tabela `empresas` da base atual."""
    r = I.ingerir(str(pasta / "Estabelecimentos*.zip"), str(novo), str(lista))
    con = sqlite3.connect(novo)
    try:
        con.execute("ATTACH ? AS velha", (str(atual),))
        for (sql,) in con.execute("SELECT sql FROM velha.sqlite_master WHERE type='table' AND name='empresas'").fetchall():
            con.execute(sql)
            con.execute("INSERT INTO empresas SELECT * FROM velha.empresas")
        for (sql,) in con.execute("SELECT sql FROM velha.sqlite_master WHERE type='index' AND tbl_name='empresas' AND sql IS NOT NULL").fetchall():
            con.execute(sql)
        con.execute("CREATE TABLE carga (mes TEXT, em TEXT)")          # a idade da base se lê dela mesma (config/pipelines.yaml)
        con.execute("INSERT INTO carga VALUES (?, datetime('now','localtime'))", (mes,))
        con.commit()
        r["antes"] = con.execute("SELECT count(*) FROM velha.estabelecimentos").fetchone()[0]
        r["agora"] = con.execute("SELECT count(*) FROM estabelecimentos").fetchone()[0]
        r["empresas"] = con.execute("SELECT count(*) FROM empresas").fetchone()[0]
        r["integra"] = con.execute("PRAGMA quick_check").fetchone()[0]
        con.execute("DETACH velha")
        con.execute("PRAGMA journal_mode=WAL")       # o sqlite3_rsync exige o mesmo modo dos dois lados
    finally:
        con.close()
    return r


def reprovar(r: dict) -> str | None:
    if r["arquivos"] != len(ARQUIVOS):
        return f"{r['arquivos']} de {len(ARQUIVOS)} arquivos"
    if r["integra"] != "ok":
        return f"base nova com defeito: {r['integra'][:100]}"
    if r["agora"] < MIN_FRACAO * r["antes"]:
        return f"encolheu de {r['antes']} para {r['agora']}"
    if not r["empresas"]:
        return "tabela de nomes vazia"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mes")
    ap.add_argument("--forcar", action="store_true", help="refaz mesmo que o mês já esteja carregado")
    a = ap.parse_args()
    t0 = time.time()

    def sair(rc: int, status: str, **k) -> int:
        print("estabelecimentos_refresh: " + json.dumps({"status": status, "s": round(time.time() - t0), **k}, ensure_ascii=False))
        return rc
    mes = a.mes or M.listar_receita()
    if not mes:
        return sair(75, "INDISPONIVEL", motivo="a lista de meses da Receita não veio")
    carregado = _vm1(f"cat {NA_VM1}/{MARCA} 2>/dev/null").stdout.strip()
    if carregado == mes and not a.forcar:
        return sair(0, "em_dia", mes=mes)
    pasta = PASTA / mes
    pasta.mkdir(parents=True, exist_ok=True)
    n = raizes(pasta / "raizes.txt")
    print(f"mês {mes} (carregado: {carregado or 'sem registro'}); {n} empresas acompanhadas fora do RJ ou nele", flush=True)
    with ThreadPoolExecutor(3) as ex:
        if falhas := [f for f in ex.map(lambda x: baixar(x, mes, pasta), ARQUIVOS) if f]:
            return sair(75, "download_incompleto", mes=mes, falhas=falhas)
    print(f"baixado em {time.time() - t0:.0f} s", flush=True)
    novo = pasta / "novo.db"
    for f in pasta.glob("novo.db*"):
        f.unlink()
    r = montar(pasta, REPLICA / "receita_estab.db", novo, pasta / "raizes.txt", mes)
    if motivo := reprovar(r):
        return sair(1, "reprovado", mes=mes, motivo=motivo, **r)
    print(f"montada: {r}", flush=True)
    p = subprocess.run([str(Path.home() / "bin" / "sqlite3_rsync"), str(novo), f"{VM1}:{NA_VM1}/data/receita_estab.db", "--exe",
                        f"{NA_VM1}/tools/replica/sqlite3_rsync_origem.sh"], capture_output=True, text=True, timeout=2 * 3600)
    # a entrega deixa um -wal do tamanho da base (3,6 GB em 30/12/2026): recolher antes de contar
    la = _vm1(f"cd {NA_VM1} && .venv/bin/python -c \"import sqlite3; c = sqlite3.connect('data/receita_estab.db', timeout=300); "
              "c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone(); "
              "print(c.execute('SELECT count(*) FROM estabelecimentos').fetchone()[0])\"").stdout.strip()
    if p.returncode or la != str(r["agora"]):
        return sair(1, "entrega_falhou", mes=mes, rc=p.returncode, erro=(p.stderr or "")[-300:], na_vm1=la, **r)
    _vm1(f"cat > {NA_VM1}/{MARCA}", entrada=mes + "\n")
    for f in [*pasta.glob("*.zip"), *pasta.glob("novo.db*")]:       # re-obtível: a Receita tem
        f.unlink()
    return sair(0, "renovada", mes=mes, **r)


if __name__ == "__main__":
    raise SystemExit(main())
