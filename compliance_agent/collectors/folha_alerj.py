# -*- coding: utf-8 -*-
"""Folha da Assembleia Legislativa (servidores), por mês desde 2023, com cada verba: portal novo da transparência da ALERJ.

Página Livewire: escolher ano e mês, pedir a exportação em CSV, esperar ficar pronta e baixar, como faz quem usa o botão «Baixar dados».
O «Rendimento líquido» publicado NÃO conta a verba indenizatória (11/2026: 3.359 de 5.761 pessoas); aqui ela entra. Não traz CPF nem os subsídios dos deputados."""
from __future__ import annotations

import csv
import html
import io
import json
import re
import time

import httpx

from compliance_agent.acumulo_cargos import espelhar_alerj
from compliance_agent.collectors.folha_mes import coletar_meses
from compliance_agent.collectors.formato import valor_br

_PAGINA = "https://transparencia.alerj.rj.gov.br/servidores"
_FONTE = "alerj_portal"
_ORGAO = ("ALERJ", "Assembleia Legislativa do Estado do RJ")
_GANHOS = {"Rendimento funcionário": "Rendimento do cargo", "Comissão": "Cargo em comissão", "Representação e gratificações": "Representação e gratificações",
           "Incorporado": "Incorporado", "Triênio": "Triênio", "Abono de permanência": "Abonos e complementos", "Férias": "Férias (1/3)",
           "Indenizatória": "Auxílios e indenizações"}
_DESCONTOS = {"Redutor": "Desconto Excedente", "IPALERJ mensal": "IPALERJ", "Pensão alimentícia": "Pensão alimentícia",
              "Previdência": "Previdência", "Imposto de renda": "Imposto de renda"}


class _Portal:
    def __init__(self, cli: httpx.Client):
        self.cli, s = cli, cli.get(_PAGINA).text
        self.foto = next((f for f in map(html.unescape, re.findall(r'wire:snapshot="([^"]*)"', s)) if "exportFormat" in f), None)
        uri, tok = re.search(r'data-update-uri="([^"]+)"', s), re.search(r'data-csrf="([^"]+)"', s)
        if not (self.foto and uri and tok):
            raise ValueError("a página da ALERJ mudou")
        self.uri, self.tok = httpx.URL(_PAGINA).join(html.unescape(uri.group(1))), tok.group(1)

    @property
    def dados(self) -> dict:
        return json.loads(self.foto)["data"]

    def pedir(self, mudar: dict | None = None, chamar: str | None = None) -> dict:
        r = self.cli.post(self.uri, headers={"X-Livewire": "", "Referer": _PAGINA}, json={"_token": self.tok, "components": [
            {"snapshot": self.foto, "updates": mudar or {}, "calls": [{"path": "", "method": chamar, "params": []}] if chamar else []}]})
        r.raise_for_status()
        c = r.json()["components"][0]
        self.foto = c["snapshot"]
        return c["effects"]

    def meses(self) -> list[str]:
        """Os meses que o portal oferece, ano a ano."""
        out, efeito = [], self.pedir({"referenceYear": self.dados["referenceYear"]})
        anos = re.findall(r'<option value="(\d{4})"', efeito.get("html", "")) or [self.dados["referenceYear"]]
        for ano in anos:
            h = self.pedir({"referenceYear": ano}).get("html", "")
            out += [f"{ano}-{int(m):02d}" for m in re.findall(r'<option value="(\d{1,2})"', h)]
        return out

    def csv(self, comp: str) -> str:
        if self.dados["referenceYear"] != comp[:4]:
            self.pedir({"referenceYear": comp[:4]})
        self.pedir({"referenceMonthNumber": comp[5:7]})
        if self.dados["referenceMonth"] != comp:
            raise ValueError(f"pedi {comp} e o portal ficou em {self.dados['referenceMonth']}")
        self.pedir(chamar="exportPayroll")
        for _ in range(60):
            time.sleep(2)
            self.pedir(chamar="checkExport")
            if self.dados["exportStatus"] == "finished":
                r = self.cli.get(self.pedir(chamar="downloadExport")["redirect"])
                r.raise_for_status()
                return r.content.decode("utf-8-sig")
        raise ValueError(f"{comp}: a exportação não ficou pronta em 2 min")


def ler_csv(texto: str, competencia: str) -> list[dict]:
    out, erradas = [], 0
    for x in csv.DictReader(io.StringIO(texto), delimiter=";"):
        if x["Competência"] != f"{competencia[5:7]}/{competencia[:4]}":
            raise ValueError(f"pedi {competencia} e veio {x['Competência']}")
        verbas, desc = ({rot: abs(valor_br(x[k]) or 0.0) for k, rot in m.items() if valor_br(x[k])} for m in (_GANHOS, _DESCONTOS))
        liquido = valor_br(x["Rendimento líquido"]) or 0.0
        corte = desc.get("Desconto Excedente", 0.0)
        sobra = liquido + verbas.get("Auxílios e indenizações", 0.0) - sum(verbas.values()) + sum(desc.values())
        if corte and abs(sobra - 2 * corte) <= 0.05:          # 05/2025: devolução do redutor, publicada sem o sinal
            verbas["Outras vantagens"] = desc.pop("Desconto Excedente")
        bruto, descontos = round(sum(verbas.values()), 2), round(sum(desc.values()), 2)
        liquido = round(liquido + verbas.get("Auxílios e indenizações", 0.0), 2)
        erradas += abs(bruto - descontos - liquido) > 0.05
        out.append({"nome": x["Nome"].strip(), "matricula": "", "cargo": (x["Cargo"] or x["Função"]).strip(), "vinculo": x["Lotação"].strip(),
                    "bruto": bruto, "liquido": liquido, "abonos": verbas.get("Abonos e complementos", 0.0), "descontos": descontos,
                    "verbas": verbas, "verbas_descontos": desc})
    if erradas > len(out) * 0.02:
        raise ValueError(f"{competencia}: em {erradas} de {len(out)} linhas ganhos menos descontos não dá o líquido")
    return out


def coletar(max_meses: int = 6) -> dict:
    with httpx.Client(timeout=90, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True) as cli:
        p = _Portal(cli)
        r = coletar_meses(_FONTE, _ORGAO, p.meses(), lambda comp: ler_csv(p.csv(comp), comp), max_meses)
    return {**r, "espelho_cruzamentos": espelhar_alerj()}


if __name__ == "__main__":
    print(json.dumps(coletar(), ensure_ascii=False, indent=1))
