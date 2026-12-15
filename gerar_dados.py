"""Roda as tools do PIB e grava o resultado em dados_pib.json, com a data da atualização."""

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pib_tools

# Cada chave do JSON é o resultado de uma tool
dados = {
    "taxas_pib": pib_tools.taxas_pib(),
    "taxas_componentes_oferta": pib_tools.taxas_componentes("oferta"),
    "taxas_componentes_demanda": pib_tools.taxas_componentes("demanda"),
    "contribuicoes_oferta": pib_tools.contribuicoes_pib("oferta"),
    "contribuicoes_demanda": pib_tools.contribuicoes_pib("demanda"),
    "taxa_investimento": pib_tools.taxa_investimento(),
    "carrego_pib": pib_tools.carrego_pib(),
}

saida = {
    "atualizado_em": datetime.now(ZoneInfo("America/Sao_Paulo")).isoformat(timespec="seconds"),
    "ultimo_trimestre": dados["taxas_pib"][-1]["trimestre"],
    "fonte": "IBGE, SIDRA, Contas Nacionais Trimestrais",
    "dados": dados,
}

with open("dados_pib.json", "w", encoding="utf-8") as f:
    json.dump(saida, f, ensure_ascii=False, indent=1)

print(f"dados_pib.json gravado: {saida['atualizado_em']}, último trimestre {saida['ultimo_trimestre']}")
