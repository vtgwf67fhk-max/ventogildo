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
VENTO_TOPO, VENTO_BASE, VMAX, VMIN = 424, 514, 8.0, 1.0   # painel de vento (m/s)
NUV_TOPO, NUV_BASE = 676, 766        # painel de nuvens (100% a 0%)
AZUL, VERDE, LARANJA = (30, 60, 255), (0, 220, 0), (240, 130, 40)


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

    # rodada: o WRF 00Z sai por volta das 11 UTC; usa a data da última modificação
    quando = parsedate_to_datetime(mod) if mod else dt.datetime.now(dt.timezone.utc)
    dia = quando.date() if quando.hour >= 6 else quando.date() - dt.timedelta(days=1)

    passo = (X1 - X0) / HORAS
    vent, cl, cm, ch = [], [], [], []
    for h in range(HORAS + 1):
        xc = X0 + h * passo
        xs = [x for x in range(int(xc - passo / 2), int(xc + passo / 2) + 1) if X0 <= x < X1]
        ys = [y for x in xs for y in range(VENTO_TOPO + 1, VENTO_BASE) if _perto(px[x, y], AZUL)]
        vent.append(round(VMAX - (sum(ys) / len(ys) - VENTO_TOPO) * (VMAX - VMIN) / (VENTO_BASE - VENTO_TOPO), 1) if ys else None)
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
