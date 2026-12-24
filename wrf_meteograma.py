"""Lê o meteograma do modelo WRF do CPTEC (imagem PNG) e devolve os números.

O CPTEC não publica os dados do WRF em formato aberto, só a imagem. Como o desenho
segue sempre o mesmo modelo (612 x 792 px, painéis nas mesmas posições), dá para
medir os pixels: a linha azul do painel "Vento em 10m (m/s)" e as barras coloridas
do painel "Cobertura de Nuvens (%)" (azul = baixas, verde = médias, laranja = altas).

Uso: python3 wrf_meteograma.py 2436  -> imprime o JSON
"""
import io, json, sys, datetime as dt, urllib.request
from email.utils import parsedate_to_datetime

URL = "https://s1.cptec.inpe.br/grafico/Modelos/WRF/GHT/meteogramas/PPN/{}.png"
X0, X1, HORAS = 50, 591, 168          # eixo do tempo: da rodada (00Z) a +168 h
VENTO_TOPO, VENTO_BASE = 424, 514    # painel de vento (a escala em m/s muda: ver _eixo)
NUV_TOPO, NUV_BASE = 676, 766        # painel de nuvens (100% a 0%)
AZUL, VERDE, LARANJA = (30, 60, 255), (0, 220, 0), (240, 130, 40)


# algarismos do eixo do vento: 9 linhas x 7 colunas, tons de 0 (preto) a 9 (branco)
ALGARISMOS = (
    "998559998011199419906924992491599339159933933991595097079910039",
    "999219999101999985199999519999951999995199999519999951999998799",
    "999779999100399519707965990699995099998059998039999129999302336",
    "980000799882199997079999301999999159999933936991594042089953389",
    "999904999950599980159993115997071599200002976613799991599999379",
    "982112996055699616799950002997598069999933958992493275079820059",
    "998437999113089709948950337994023089419924951993497066069950049",
    "964443694222039999708999932999990699995199999149999708999942999",
    "997458997021089429906960430899000199318805915993392399149700018",
    "998569998010399329708915990693297069800006999660895294099800069",
)


def _eixo(im):
    """Escala do painel de vento, em m/s: (valor no topo, valor na base).

    O CPTEC ajusta o eixo a cada cidade e a cada rodada (0 a 6, 1 a 9, 4 a 9...), então ele
    precisa ser lido da imagem. Compara os rótulos com os algarismos conhecidos e fica com a
    sequência (início e passo) que melhor explica todos os rótulos juntos.
    """
    px = im.convert("L").load()
    blocos, ini = [], None
    for y in range(VENTO_TOPO - 7, VENTO_BASE + 7):
        tinta = y < VENTO_BASE + 6 and any(px[x, y] < 200 for x in range(37, 44))
        if tinta and ini is None: ini = y
        elif not tinta and ini is not None:
            blocos.append((ini, y - 1)); ini = None
    if len(blocos) < 3 or any(not 7 <= b - a <= 10 for a, b in blocos):
        raise ValueError("eixo do vento ilegível")

    def dif(b, n):  # diferença média de tom, tolerando 1 px de deslocamento vertical
        return min(sum(abs(min(9, px[37 + i % 7, b[0] + d + i // 7] * 10 // 256) - int(c))
                       for i, c in enumerate(ALGARISMOS[n])) for d in (-1, 0, 1)) / 63
    notas = []
    for passo in (1, 2, 3, 4, 5):
        for base in range(0, 31):
            vs = [base + passo * i for i in range(len(blocos))][::-1]
            notas.append((sum(dif(b, v % 10) for b, v in zip(blocos, vs)) / len(blocos),
                          abs(sum(10 <= v for v in vs) - _dezenas(px, blocos)), passo, base))
    notas = sorted(n for n in notas if n[1] == 0)
    if not notas or notas[0][0] > 1.2 or (len(notas) > 1 and notas[1][0] - notas[0][0] < 0.2):
        raise ValueError("eixo do vento ilegível")
    _, _, passo, base = notas[0]
    meio = [(a + b) / 2 for a, b in blocos]
    por_px = passo * (len(blocos) - 1) / (meio[-1] - meio[0])
    # o centro do rótulo fica na altura do traço; a moldura costuma cair em valor redondo
    topo = base + por_px * (meio[-1] - VENTO_TOPO)
    fundo = base + por_px * (meio[-1] - VENTO_BASE)
    return tuple(round(v) if abs(v - round(v)) < 0.2 else v for v in (topo, fundo))


def _dezenas(px, blocos):
    """Quantos rótulos têm dois algarismos (tinta também à esquerda do último)."""
    return sum(any(px[x, y] < 150 for x in range(30, 36) for y in range(a, b + 1)) for a, b in blocos)


def _perto(p, c, tol=40):
    return abs(p[0] - c[0]) + abs(p[1] - c[1]) + abs(p[2] - c[2]) < tol


# as barras se sobrepõem e a imagem é suavizada: classifica pelo tom da cor
def _azul(p): return p[2] >= 170 and p[2] > p[0] + 90 and p[2] > p[1] + 60
def _verde(p): return p[1] >= 150 and p[1] >= p[0] - 10 and p[1] > p[2] + 60
def _laranja(p): return p[0] >= 150 and p[0] > p[2] + 50 and not (p[1] > 200 and p[0] < 100)


def ler(id_cidade, timeout=30):
    from PIL import Image
    req = urllib.request.Request(URL.format(id_cidade), headers={"User-Agent": "Ventogildo/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        dados = r.read()
        mod = r.headers.get("Last-Modified")
    im = Image.open(io.BytesIO(dados)).convert("RGB")
    if im.size != (612, 792):
        raise ValueError(f"meteograma com tamanho inesperado {im.size}")
    px = im.load()
    # confere a moldura dos painéis de vento e nuvens (linhas escuras no topo)
    for y in (VENTO_TOPO, NUV_TOPO):
        escuros = sum(1 for x in range(X0, X1) if sum(px[x, y]) < 200)
        if escuros < 250:
            raise ValueError("moldura do meteograma não encontrada; o desenho mudou")

    vmax, vmin = _eixo(im)

    # rodada: o WRF 00Z sai por volta das 11 UTC; usa a data da última modificação
    quando = parsedate_to_datetime(mod) if mod else dt.datetime.now(dt.timezone.utc)
    dia = quando.date() if quando.hour >= 6 else quando.date() - dt.timedelta(days=1)

    passo = (X1 - X0) / HORAS
    vent, cl, cm, ch = [], [], [], []
    for h in range(HORAS + 1):
        xc = X0 + h * passo
        xs = [x for x in range(int(xc - passo / 2), int(xc + passo / 2) + 1) if X0 <= x < X1]
        ys = [y for x in xs for y in range(VENTO_TOPO + 1, VENTO_BASE) if _perto(px[x, y], AZUL)]
        vent.append(round(vmax - (sum(ys) / len(ys) - VENTO_TOPO) * (vmax - vmin) / (VENTO_BASE - VENTO_TOPO), 1) if ys else None)
        for lista, teste in ((cl, _azul), (cm, _verde), (ch, _laranja)):
            yy = [y for x in xs for y in range(NUV_TOPO + 1, NUV_BASE) if teste(px[x, y])]
            lista.append(max(0, min(100, round((NUV_BASE - min(yy)) * 100 / (NUV_BASE - NUV_TOPO)))) if yy else 0)
    # a linha do vento some embaixo das setas pretas em algumas horas: interpola
    for i, v in enumerate(vent):
        if v is None:
            a = next((j for j in range(i - 1, -1, -1) if vent[j] is not None), None)
            b = next((j for j in range(i + 1, len(vent)) if vent[j] is not None), None)
            if a is not None and b is not None and b - a <= 6:
                vent[i] = round(vent[a] + (vent[b] - vent[a]) * (i - a) / (b - a), 1)
    if sum(v is not None for v in vent) < 120:
        raise ValueError("não consegui ler a linha do vento")
    return {"run": dia.isoformat() + " 00", "vent": vent, "cl": cl, "cm": cm, "ch": ch,
            "lido": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


if __name__ == "__main__":
    print(json.dumps(ler(sys.argv[1] if len(sys.argv) > 1 else "2436")))
