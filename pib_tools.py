"""Tools para coletar e analisar o PIB trimestral (Contas Nacionais Trimestrais, IBGE).

Os códigos de tabelas, variáveis e categorias seguem o Anexo A (anexo-sidra-pib.md) e as
fórmulas seguem o Anexo B (anexo-analises.md). Todas as funções devolvem lista de registros
(lista de dicionários), sem DataFrame.
"""

import gzip
import json
import urllib.request

URL_SIDRA = "https://servicodados.ibge.gov.br/api/v3/agregados/{tabela}/periodos/{inicio}-{fim}/variaveis/{variavel}"

# Variável de cada tabela (Anexo A)
VARIAVEIS = {
    1620: 583,   # volume encadeado, sem ajuste sazonal
    1621: 584,   # volume encadeado, com ajuste sazonal
    1846: 585,   # valores correntes, R$ milhões
    6612: 9318,  # encadeado a preços de 1995, sem ajuste
    6613: 9319,  # encadeado a preços de 1995, com ajuste
    6727: 2517,  # taxa de investimento do trimestre
    6726: 9774,  # taxa de poupança do trimestre
}

# Tabelas sem a classificação 11255
SEM_CLASSIFICACAO = {6727, 6726, 2072}

# Classificação 11255: nome curto -> código
CATEGORIAS = {
    "agropecuaria": 90687, "industria": 90691, "extrativa": 90692,
    "transformacao": 90693, "eletricidade": 90695, "construcao": 90694,
    "servicos": 90696, "comercio": 90697, "transporte": 90698,
    "informacao": 90699, "financeiro": 90700, "imobiliario": 90702,
    "outros_servicos": 90701, "adm_publica": 90703, "va": 90705,
    "impostos": 90706, "pib": 90707, "familias": 93404, "governo": 93405,
    "fbcf": 93406, "estoques": 102880, "exportacao": 93407, "importacao": 93408,
}
NOMES = {str(codigo): nome for nome, codigo in CATEGORIAS.items()}

# Componentes de cada ótica (os impostos fecham a oferta; estoques ficam no resíduo da demanda)
OTICAS = {
    "oferta": ["agropecuaria", "industria", "servicos", "impostos"],
    "demanda": ["familias", "governo", "fbcf", "exportacao", "importacao"],
}

FIM_ABERTO = "209904"  # traz até o último trimestre divulgado
FONTE_CONTRIB = "IBGE, SIDRA, tabelas 1620 e 1846"


# ---------------------------------------------------------------- auxiliares

def _deslocar(trimestre: str, k: int) -> str:
    """Devolve o trimestre AAAATT deslocado k trimestres para trás (k negativo avança)."""
    indice = int(trimestre[:4]) * 4 + int(trimestre[4:]) - 1 - k
    return f"{indice // 4}{indice % 4 + 1:02d}"


def _validar_otica(otica: str) -> list[str]:
    """Confere a ótica e devolve os componentes dela."""
    if otica not in OTICAS:
        raise ValueError(f"otica deve ser 'oferta' ou 'demanda', recebido: {otica!r}")
    return OTICAS[otica]


def _series(registros: list[dict]) -> dict[str, dict[str, float]]:
    """Reorganiza os registros de coletar_pib em {setor: {trimestre: valor}}."""
    saida: dict[str, dict[str, float]] = {}
    for r in registros:
        saida.setdefault(r["setor"], {})[r["trimestre"]] = r["valor"]
    return saida


def _taxa(atual: float | None, base: float | None) -> float | None:
    """Variação percentual atual/base − 1, ou None se faltar algum termo."""
    if atual is None or base is None or base == 0:
        return None
    return round((atual / base - 1) * 100, 2)


def _soma(serie: dict[str, float], fim: str, n: int) -> float | None:
    """Soma dos n trimestres que terminam em fim; None se faltar algum."""
    valores = [serie.get(_deslocar(fim, k)) for k in range(n)]
    return None if None in valores else sum(valores)


def _margem(serie: dict[str, float], t: str) -> float | None:
    return _taxa(serie.get(t), serie.get(_deslocar(t, 1)))


def _interanual(serie: dict[str, float], t: str) -> float | None:
    return _taxa(serie.get(t), serie.get(_deslocar(t, 4)))


def _acumulada_4t(serie: dict[str, float], t: str) -> float | None:
    return _taxa(_soma(serie, t, 4), _soma(serie, _deslocar(t, 4), 4))


def _acumulada_ano(serie: dict[str, float], t: str) -> float | None:
    n = int(t[4:])  # número de trimestres do ano até t
    return _taxa(_soma(serie, t, n), _soma(serie, _deslocar(t, 4), n))


# ---------------------------------------------------------------- tools

def coletar_pib(tabela: int, setores: list[str], inicio: str = "199601") -> list[dict]:
    """Busca uma série das Contas Nacionais Trimestrais na API do SIDRA.

    É a base das outras tools: todas coletam os dados por aqui.

    Parâmetros:
        tabela: código da tabela do SIDRA (1620, 1621, 1846, 6612, 6613, 6727 ou 6726).
        setores: nomes curtos da classificação 11255 (ex.: ["pib", "fbcf"]) ou ["all"]
            para todos. Ignorado nas tabelas sem classificação (6727, 6726).
        inicio: primeiro trimestre no formato AAAATT (ex.: "201401"). A série vai até o
            último trimestre divulgado.

    Retorna:
        Lista de registros {"trimestre": "AAAATT", "setor": nome curto, "valor": float,
        "fonte": "IBGE, SIDRA, tabela N"},
        ordenada por setor e trimestre. Valores ausentes ("...", "-", "X") são descartados.
        Nas tabelas sem classificação, o setor vem como "total".
    """
    if tabela not in VARIAVEIS:
        raise ValueError(f"tabela {tabela} não suportada; use uma de {sorted(VARIAVEIS)}")
    url = URL_SIDRA.format(tabela=tabela, inicio=inicio, fim=FIM_ABERTO,
                           variavel=VARIAVEIS[tabela]) + "?localidades=N1[all]"
    if tabela not in SEM_CLASSIFICACAO:
        if setores == ["all"]:
            categorias = "all"
        else:
            desconhecidos = [s for s in setores if s not in CATEGORIAS]
            if desconhecidos:
                raise ValueError(f"setores desconhecidos: {desconhecidos}")
            categorias = ",".join(str(CATEGORIAS[s]) for s in setores)
        url += f"&classificacao=11255[{categorias}]"

    with urllib.request.urlopen(url, timeout=60) as resposta:
        conteudo = resposta.read()
    if conteudo[:2] == b"\x1f\x8b":  # a API às vezes responde em gzip sem avisar
        conteudo = gzip.decompress(conteudo)
    dados = json.loads(conteudo)

    registros = []
    for resultado in dados[0]["resultados"]:
        if resultado["classificacoes"]:
            codigo = next(iter(resultado["classificacoes"][0]["categoria"]))
            setor = NOMES.get(codigo, codigo)
        else:
            setor = "total"
        for trimestre, valor in resultado["series"][0]["serie"].items():
            try:
                registros.append({"trimestre": trimestre, "setor": setor, "valor": float(valor),
                                  "fonte": f"IBGE, SIDRA, tabela {tabela}"})
            except (TypeError, ValueError):
                continue  # "...", "-", "X"
    registros.sort(key=lambda r: (r["setor"], r["trimestre"]))
    return registros


def taxas_pib() -> list[dict]:
    """Calcula as quatro taxas de crescimento do PIB em cada trimestre.

    - margem: X[t] / X[t-1] − 1, na série com ajuste sazonal (1621);
    - interanual: X[t] / X[t-4] − 1, na série sem ajuste (1620);
    - acumulada_4t: soma dos últimos 4 trimestres / soma dos 4 anteriores − 1 (1620);
    - acumulada_ano: soma do ano até t / mesmos trimestres do ano anterior − 1 (1620).

    Sem parâmetros: usa a série inteira, desde 1996, até o último trimestre divulgado.

    Retorna:
        Lista de registros {"trimestre", "margem", "interanual", "acumulada_4t",
        "acumulada_ano"}, em %, com None onde a taxa ainda não pode ser calculada.
    """
    com_ajuste = _series(coletar_pib(1621, ["pib"]))["pib"]
    sem_ajuste = _series(coletar_pib(1620, ["pib"]))["pib"]
    return [
        {
            "trimestre": t,
            "margem": _margem(com_ajuste, t),
            "interanual": _interanual(sem_ajuste, t),
            "acumulada_4t": _acumulada_4t(sem_ajuste, t),
            "acumulada_ano": _acumulada_ano(sem_ajuste, t),
            "fonte": "IBGE, SIDRA, tabelas 1620 e 1621",
        }
        for t in sorted(sem_ajuste)
    ]


def taxas_componentes(otica: str) -> list[dict]:
    """Calcula margem, interanual e acumulada em 4 trimestres de cada componente.

    A margem vem da série com ajuste (1621) e as outras duas da série sem ajuste (1620).
    Os impostos ficam sem margem, porque a 1621 não traz essa categoria.

    Parâmetros:
        otica: "oferta" (agropecuária, indústria, serviços, impostos) ou "demanda"
            (famílias, governo, FBCF, exportação, importação). O PIB entra nas duas.

    Retorna:
        Lista de registros {"trimestre", "setor", "margem", "interanual", "acumulada_4t"},
        em %, ordenada por setor e trimestre.
    """
    setores = _validar_otica(otica) + ["pib"]
    com_ajuste = _series(coletar_pib(1621, [s for s in setores if s != "impostos"]))
    sem_ajuste = _series(coletar_pib(1620, setores))
    registros = []
    for setor in setores:
        serie = sem_ajuste.get(setor, {})
        serie_ajustada = com_ajuste.get(setor, {})
        for t in sorted(serie):
            registros.append({
                "trimestre": t,
                "setor": setor,
                "margem": _margem(serie_ajustada, t) if serie_ajustada else None,
                "interanual": _interanual(serie, t),
                "acumulada_4t": _acumulada_4t(serie, t),
                "fonte": "IBGE, SIDRA, tabelas 1620 e 1621",
            })
    return registros


def contribuicoes_pib(otica: str, inicio: str = "201401") -> list[dict]:
    """Decompõe a variação interanual do PIB nas contribuições de cada componente.

    - peso = valor corrente do componente em t-4 / valor corrente do PIB em t-4 (1846);
    - contribuição = peso × variação interanual do volume do componente (1620), em p.p.;
    - a importação entra com sinal negativo;
    - resíduo = variação do PIB − soma das contribuições (na demanda, inclui os estoques).

    Parâmetros:
        otica: "oferta" ou "demanda".
        inicio: primeiro trimestre do resultado, no formato AAAATT.

    Retorna:
        Lista de registros {"trimestre", "componente", "peso", "variacao", "contribuicao"},
        com uma linha "residuo" e uma linha "pib" (variação total) por trimestre.
        Peso em %, variação em %, contribuição em p.p.
    """
    componentes = _validar_otica(otica)
    coleta = _deslocar(inicio, 4)  # o peso usa t-4
    corrente = _series(coletar_pib(1846, componentes + ["pib"], coleta))
    volume = _series(coletar_pib(1620, componentes + ["pib"], coleta))
    registros = []
    for t in sorted(volume["pib"]):
        if t < inicio:
            continue
        base = _deslocar(t, 4)
        variacao_pib = _interanual(volume["pib"], t)
        pib_base = corrente["pib"].get(base)
        if variacao_pib is None or not pib_base:
            continue
        soma = 0.0
        for c in componentes:
            variacao = _interanual(volume.get(c, {}), t)
            valor_base = corrente.get(c, {}).get(base)
            if variacao is None or valor_base is None:
                continue
            peso = valor_base / pib_base
            sinal = -1 if c == "importacao" else 1
            contribuicao = sinal * peso * variacao  # variacao já está em %
            soma += contribuicao
            registros.append({"trimestre": t, "componente": c, "peso": round(peso * 100, 2),
                              "variacao": variacao, "contribuicao": round(contribuicao, 2), "fonte": FONTE_CONTRIB})
        registros.append({"trimestre": t, "componente": "residuo", "peso": None,
                          "variacao": None, "contribuicao": round(variacao_pib - soma, 2), "fonte": FONTE_CONTRIB})
        registros.append({"trimestre": t, "componente": "pib", "peso": 100.0,
                          "variacao": variacao_pib, "contribuicao": variacao_pib, "fonte": FONTE_CONTRIB})
    return registros


def taxa_investimento(inicio: str = "199601") -> list[dict]:
    """Calcula a taxa de investimento: FBCF / PIB × 100, a preços correntes (1846).

    As duas séries são somadas em 4 trimestres, o que tira a sazonalidade sem ajuste.
    Difere da taxa publicada na 6727, que é a do trimestre isolado.

    Parâmetros:
        inicio: primeiro trimestre do resultado, no formato AAAATT.

    Retorna:
        Lista de registros {"trimestre", "taxa_investimento"}, em % do PIB.
    """
    series = _series(coletar_pib(1846, ["fbcf", "pib"], _deslocar(inicio, 3)))
    registros = []
    for t in sorted(series["pib"]):
        if t < inicio:
            continue
        fbcf, pib = _soma(series["fbcf"], t, 4), _soma(series["pib"], t, 4)
        if fbcf is not None and pib:
            registros.append({"trimestre": t, "taxa_investimento": round(fbcf / pib * 100, 2),
                              "fonte": "IBGE, SIDRA, tabela 1846"})
    return registros


def carrego_pib(ano: int | None = None) -> list[dict]:
    """Calcula o carrego estatístico do PIB para um ano, na série com ajuste (1621).

    - carrego = 4º trimestre do ano anterior / média do ano anterior − 1: o crescimento
      anual que o PIB teria se ficasse parado no nível do fim do ano anterior;
    - com o ano completo, também o crescimento anual (média do ano / média do ano
      anterior − 1) e o crescimento dentro do ano (crescimento − carrego).

    Parâmetros:
        ano: ano de referência (ex.: 2026). None usa o ano do último trimestre divulgado.

    Retorna:
        Lista com um registro {"ano", "carrego", "crescimento_anual",
        "crescimento_no_ano", "trimestres_divulgados"}, em %; os dois últimos ficam None
        se o ano ainda não tiver os quatro trimestres.
    """
    serie = _series(coletar_pib(1621, ["pib"]))["pib"]
    if ano is None:
        ano = int(max(serie)[:4])
    anterior = [serie.get(f"{ano - 1}{q:02d}") for q in range(1, 5)]
    if None in anterior:
        raise ValueError(f"o ano {ano - 1} não está completo na série")
    media_anterior = sum(anterior) / 4
    carrego = _taxa(anterior[3], media_anterior)
    atual = [serie[f"{ano}{q:02d}"] for q in range(1, 5) if f"{ano}{q:02d}" in serie]
    crescimento = crescimento_no_ano = None
    if len(atual) == 4:
        crescimento = _taxa(sum(atual) / 4, media_anterior)
        crescimento_no_ano = round(crescimento - carrego, 2)
    return [{"ano": ano, "carrego": carrego, "crescimento_anual": crescimento,
             "crescimento_no_ano": crescimento_no_ano,
             "trimestres_divulgados": len(atual), "fonte": "IBGE, SIDRA, tabela 1621"}]
