"""Backfill da folha do Executivo do RJ (GESPERJ, API pública /remuneracao) desde 2020 — dono 27/11/2026: «faz isso
desde 2020». Roda no it-campo (disco folgado; não pesa o compliance.db da VM-1): um arquivo compacto por competência,
<dir>/gesperj_<AAAA-MM>.jsonl.gz, com nome, máscara do CPF no formato da casa (XX + posições 4–9 + XXX), órgão,
cargo, vínculo, bruta, líquido e matrícula.

CONFIABILIDADE (regra do dono: nenhuma margem de erro):
  • 9/12/2026: a paginação JSON da API é QUEBRADA (página 1 repete 49 das 50 da página 0) — por isso 0/83 em 13 dias.
    Agora é o mesmo método do coletor da casa (`folha_estado`): `/remuneracoes/csv` por partição (cargo; vínculo para
    quem não tem cargo), linha DISTINTA gravada (o CSV repete linhas por artefato do servidor), CPF por (ID funcional,
    nome) do mapa `cpf_por_id.json.gz` (semeado da cópia `fonte_coleta` do compliance.db e crescendo com as
    consultas `?matricula=`), conferência da SOMA DAS LINHAS BRUTAS contra o totalElements (que conta as repetições).
  • competência só conta como COMPLETA com TODAS as partições lidas e inteiras (distintas == linhas: a API só entrega
    inteira a consulta de até 1.000 linhas — 9/12/2026), todo CPF desconhecido consultado e a soma das
    brutas a ≤ 0,5 % do total; aí, e só aí, grava ok_<AAAA-MM>. Incompleta = refeita na próxima chamada (o arquivo
    parcial nunca é lido: o casador exige o marcador; o que já se consultou de CPF fica no mapa).
Uso: python -m tools.folha_estado_historico <dir> [--de 2020-01] [--ate AAAA-MM (padrão: mês passado)] [--max 6] [--paralelo 3]
No fluxo: rotina diária no it-campo; cada execução faz no máximo --max competências pendentes (retoma pelos marcadores)."""
from __future__ import annotations

import argparse
import gzip
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from compliance_agent.collectors import folha_estado as F

PAUSA = 0.2
TOLERANCIA = 0.005


def meses(de: str, ate: str) -> list[str]:
    a, m = int(de[:4]), int(de[5:7])
    out = []
    while f"{a:04d}-{m:02d}" <= ate:
        out.append(f"{a:04d}-{m:02d}")
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return out


def carregar_mapa(d: Path) -> dict:
    """(ID, nome) → (cpf, matrícula): o arquivo do próprio backfill + o que a cópia `fonte_coleta` do compliance.db
    já sabe (sem ela, só o arquivo — o que faltar é consultado na API)."""
    mapa: dict = {}
    arq = d / "cpf_por_id.json.gz"
    if arq.exists():
        for k, v in json.load(gzip.open(arq, "rt")).items():
            ident, _, nome = k.partition("|")
            mapa[(ident, nome)] = tuple(v)
    try:
        import sqlite3

        from compliance_agent.fluxo import fonte_coleta
        con = sqlite3.connect(f"file:{fonte_coleta.caminho()}?mode=ro", uri=True, timeout=60)
        for k, v in F._mapa_cpf(con).items():
            mapa.setdefault(k, v)
        con.close()
    except Exception as e:                    # sem a cópia: segue só com o arquivo, e diz
        print(f"folha_estado_historico: sem a cópia do compliance.db para o mapa de CPF ({e})")
    return mapa


_TRAVA_MAPA = threading.Lock()
SALVAR_A_CADA = 2000    # consultas: o job tem teto de 6 h e o mapa precisa sobreviver a um mês interrompido


def salvar_mapa(d: Path, mapa: dict) -> None:
    with _TRAVA_MAPA:
        tmp = d / "cpf_por_id.json.gz.tmp"
        with gzip.open(tmp, "wt") as f:
            json.dump({f"{i}|{n}": list(v) for (i, n), v in list(mapa.items())}, f)
        tmp.replace(d / "cpf_por_id.json.gz")


def competencia(d: Path, comp: str, mapa: dict) -> dict:
    marca = d / f"ok_{comp}"
    if marca.exists():
        return json.loads(marca.read_text())
    ano, mes = int(comp[:4]), int(comp[5:7])
    arq = d / f"gesperj_{comp}.jsonl.gz"
    tot = {"competencia": comp, "linhas": 0, "particoes": 0, "brutas": 0, "cpf_consultados": 0, "sem_cpf": 0}
    with httpx.Client(timeout=60) as c, gzip.open(arq, "wt", encoding="utf-8") as out:
        api = F._total_api(c, ano, mes)
        cargos, vinc = F._cargos(c), F._vinculos_sem_cargo(c)
        if not cargos or not api or not vinc:
            return {**tot, "erro": "API sem cargos, sem vínculos ou sem total para a competência"}
        for part in [{"codCargo": cg} for cg in cargos] + [{"codTipoVinculo": v} for v in vinc]:
            brutas = F._csv(c, ano, mes, part)
            if brutas is None:
                return {**tot, "erro": f"partição {part} sem resposta — será refeita"}
            if "codTipoVinculo" in part:          # na partição por vínculo só entra quem NÃO tem cargo
                brutas = [x for x in brutas if not x[6].strip()]
            tot["brutas"] += len(brutas)
            distintas = dict.fromkeys(tuple(x) for x in brutas)
            # consulta com mais de 1.000 linhas troca as que faltam por cópias (9/12/2026): o total bate, as distintas
            # não — o mês com uma partição assim NÃO é completo, por mais que a soma bata
            tot["particoes_incompletas"] = tot.get("particoes_incompletas", 0) + (len(distintas) != len(brutas))
            for x in distintas:
                ident, nome = F._id(x[3]), x[4]
                cm = mapa.get((ident, nome))
                if cm is None:
                    cm = F._cpf_api(c, ano, mes, ident, nome)
                    tot["cpf_consultados"] += 1
                    if cm is None:
                        return {**tot, "erro": "consulta de CPF sem resposta — será refeita"}
                    mapa[(ident, nome)] = cm
                    if tot["cpf_consultados"] % SALVAR_A_CADA == 0:
                        salvar_mapa(d, mapa)
                    time.sleep(PAUSA)
                tot["sem_cpf"] += not cm[0]
                out.write(json.dumps({"nome": nome, "cpf": cm[0], "orgao": x[2], "cargo": x[6], "vinculo": x[5][:50],
                                      "bruta": F._num(x[12]), "liquido": F._num(x[14]), "matricula": cm[1]},
                                     ensure_ascii=False) + "\n")
                tot["linhas"] += 1
            tot["particoes"] += 1
            time.sleep(PAUSA)
    tot["total_api"] = api
    tot["diferenca_api"] = api - tot["brutas"]
    if tot.get("particoes_incompletas"):
        tot["erro"] = (f"incompleta: {tot['particoes_incompletas']} partição(ões) acima de 1.000 linhas, que a API não "
                       "entrega inteiras — não marca")
        return tot
    if abs(tot["diferenca_api"]) > TOLERANCIA * api:    # linha fora das partições: não é completa
        tot["erro"] = f"incompleta: {tot['brutas']} linhas brutas contra {api} da API — será refeita"
        return tot
    marca.write_text(json.dumps(tot))
    return tot


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", type=Path, nargs="?", default=Path.home() / "folhas")   # 4/12: o fluxo não passa caminho de casa
    ap.add_argument("--de", default="2020-01")
    from datetime import date
    h = date.today()
    passado = f"{h.year - 1:04d}-12" if h.month == 1 else f"{h.year:04d}-{h.month - 1:02d}"
    ap.add_argument("--ate", default=passado)
    ap.add_argument("--max", type=int, default=6)
    ap.add_argument("--paralelo", type=int, default=3)
    a = ap.parse_args(argv)
    a.dir.mkdir(parents=True, exist_ok=True)
    # instância única (27/11: após o reboot da VM-1, a cópia remota sobreviveu à queda do ssh e o motor disparou outra —
    # duas gravando os mesmos arquivos de mês). Outra em curso ⇒ não toca em nada e o job volta depois.
    import fcntl
    trava = open(a.dir / ".lock", "w")  # noqa: SIM115 — vive até o fim do processo
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("folha_estado_historico: OUTRA EXECUÇÃO EM CURSO — nada feito")
        return 1
    todas = meses(a.de, a.ate)
    pendentes = [c for c in todas if not (a.dir / f"ok_{c}").exists()][:a.max]
    mapa = carregar_mapa(a.dir)
    try:
        with ThreadPoolExecutor(a.paralelo) as ex:
            res = list(ex.map(lambda c: competencia(a.dir, c, mapa), pendentes))
    finally:
        salvar_mapa(a.dir, mapa)              # o CPF consultado não se pede de novo, nem se o mês falhou
    ok = [r for r in res if "erro" not in r]
    feitas = sum(1 for c in todas if (a.dir / f"ok_{c}").exists())
    estado = "ok" if len(ok) == len(res) else "INCOMPLETO"
    print(f"folha_estado_historico: {estado} — nesta execução {len(ok)}/{len(res)} completas, {sum(r['linhas'] for r in ok)} linhas; "
          f"histórico {feitas}/{len(todas)} competências; incompletas={[r['competencia'] for r in res if 'erro' in r]}")
    with open(a.dir / "resumo.json", "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return 0 if len(ok) == len(res) else 1           # incompleta = efeito falha, o job volta e refaz


if __name__ == "__main__":
    raise SystemExit(main())
