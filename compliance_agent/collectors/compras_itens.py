# -*- coding: utf-8 -*-
"""compras_itens — a ESPECIFICAÇÃO de cada item homologado no PNCP, lida no Compras.gov.br.

O PNCP publica só o nome de classe do item ('Pneu Veículo Automotivo', 'Locação de Veículos - Leves / Pesados').
O Compras.gov.br devolve, para a MESMA contratação, o código do catálogo (CATMAT/CATSER) e a descrição detalhada
('LOCAÇÃO VEÍCULO PICK-UP CABINE DUPLA', 'PNEU ... 225/45 ARO 17'). Sem isso o comparador punha carro popular e
ônibus no mesmo preço (pedido do dono, 22/12/2026: «tem que comparar itens que sejam equivalentes»).

Fonte pública e sem chave: dadosabertos.compras.gov.br, módulo de contratações, consulta 2.1 por contratação, em
série (dois pedidos ao mesmo tempo dão 429; a consulta em massa por unidade e ano estoura 100 s). Medido em 22/12/2026: 34 de 42 contratações achadas, 202 de 250 itens com detalhe.
Contratação que a fonte diz não ter fica marcada (item 0) e não é pedida de novo; FALHA de rede não marca nada.
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

from compliance_agent.collectors.arquivos import abrir_banco, caminho_db
from compliance_agent.collectors.pncp import CNPJ_PCRJ
from compliance_agent.territorio.atribui_estado import CNPJ_ESTADO

logger = logging.getLogger(__name__)

URL = "https://dadosabertos.compras.gov.br/modulo-contratacoes/2.1_consultarItensContratacoes_PNCP_14133_Id"
PAUSA_S = 0.4         # em série: a fonte devolve 429 com pedidos simultâneos
LOTE = 25             # contratações por gravação: transação curta, o banco é de todos
FALHAS_SEGUIDAS = 8   # contratações seguidas sem resposta = fonte fora do ar
CARENCIA_DIAS = 45    # o Compras.gov carrega com atraso: 97 de 100 contratações da última semana vinham vazias (22/12/2026)


def init_schema(con: sqlite3.Connection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS pncp_item_detalhe (
            certame      TEXT NOT NULL,      -- numeroControlePNCP
            item         INTEGER NOT NULL,   -- numeroItemPncp; 0 = contratação ausente no Compras.gov
            cod_catalogo TEXT,               -- CATMAT/CATSER
            tipo         TEXT,               -- M material, S serviço
            pdm          TEXT,               -- nome do padrão descritivo
            detalhe      TEXT,               -- descrição detalhada
            coletado_em  TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (certame, item)
        )""")
    con.commit()


def baixar(certame: str) -> list[dict] | None:
    """Itens da contratação; [] = a fonte não a tem; None = a fonte NÃO respondeu."""
    time.sleep(PAUSA_S)
    d = _pagina(f"{URL}?{urllib.parse.urlencode({'tipo': 'numeroControlePNCPCompra', 'codigo': certame})}")
    return None if d is None else d.get("resultado") or []


def _pagina(url: str) -> dict | None:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
    for tentativa in range(4):
        espera = 5 * (tentativa + 1)
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                d = json.load(r)
            return d if isinstance(d.get("resultado"), list) else None
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {"resultado": []}
            espera = max(espera, int(e.headers.get("Retry-After") or 0) + 1)   # a fonte diz quanto esperar
        except (OSError, ValueError) as e:
            logger.warning("compras_itens: tentativa %s sem resposta (%s)", tentativa + 1, e)
        time.sleep(espera)
    return None


def linhas(certame: str, itens: list[dict]) -> list[tuple]:
    out = [(certame, int(i["numeroItemPncp"]), str(i.get("codItemCatalogo") or "") or None, i.get("materialOuServico"),
            i.get("nomePdm"), " ".join(str(i.get("descricaodetalhada") or "").split()) or None)
           for i in itens if i.get("numeroItemPncp")]
    return out or [(certame, 0, None, None, None, None)]


def pendentes(con: sqlite3.Connection, limite: int) -> list[str]:
    """Contratações sem detalhe, Prefeitura do Rio primeiro. O Estado compra pelo SIGA e não está no Compras.gov
    (296 de 296 ausentes em 22/12/2026). Só código de unidade com 6 dígitos (UASG) existe
    no Compras.gov; prefeitura com portal próprio usa '1', '13.2004' e não é pedida."""
    return [r[0] for r in con.execute(
        "SELECT certame FROM pncp_resultado r WHERE ordem_classificacao=1 AND valor_unitario>0 "
        f"AND length(unidade_codigo)=6 AND data_pub <= date('now','-{CARENCIA_DIAS} day') "
        "AND orgao_cnpj <> ? "
        "AND NOT EXISTS (SELECT 1 FROM pncp_item_detalhe d WHERE d.certame=r.certame) GROUP BY certame "
        "ORDER BY MAX(orgao_cnpj = ?) DESC, MAX(data_pub) DESC LIMIT ?", (CNPJ_ESTADO, CNPJ_PCRJ, limite))]


def coletar(con: sqlite3.Connection, limite: int = 4000, buscar=baixar) -> dict:
    init_schema(con)
    tot = {"pedidas": 0, "ausentes": 0, "sem_resposta": 0, "itens": 0}
    fila, novas, seguidas = pendentes(con, limite), [], 0
    for n, ce in enumerate(fila, 1):
        itens = buscar(ce)
        tot["pedidas"] += 1
        if itens is None:
            tot["sem_resposta"] += 1
            seguidas += 1
        else:
            seguidas = 0
            tot["ausentes"] += not itens
            tot["itens"] += len(itens)
            novas += linhas(ce, itens)
        if novas and (n % LOTE == 0 or n == len(fila) or seguidas >= FALHAS_SEGUIDAS):
            try:
                con.executemany("INSERT OR REPLACE INTO pncp_item_detalhe "
                                "(certame,item,cod_catalogo,tipo,pdm,detalhe) VALUES (?,?,?,?,?,?)", novas)
                con.commit()
                novas = []
            except sqlite3.OperationalError as e:       # banco ocupado por outra rotina: o lote vai junto com o próximo
                con.rollback()
                if "locked" not in str(e) or n == len(fila) or len(novas) > 50_000:
                    raise
                logger.warning("compras_itens: banco ocupado, %s linhas guardadas para o próximo lote", len(novas))
        if seguidas >= FALHAS_SEGUIDAS:
            tot["parou"] = "Compras.gov.br INDISPONÍVEL"
            break
    return tot


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limite", type=int, default=4000, help="contratações por rodada")
    a = ap.parse_args()
    con = abrir_banco(caminho_db())
    try:
        tot = coletar(con, a.limite)
    finally:
        con.close()
    print(json.dumps(tot, ensure_ascii=False))
    return 1 if tot.get("parou") and not tot["itens"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
