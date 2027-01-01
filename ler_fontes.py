"""Ventogildo: lê as fontes sozinho e grava entrada.json para o atualizar.py.

Uso: python3 ler_fontes.py entrada.json

- CPTEC multimodelo: baixa o JSON da API pública do CPTEC.
- Windguru (previsão WG e estações 16542 e 2653): abre as páginas num Chrome sem tela (Playwright) e lê
  o que a página mostra: células da tabela WG (cada uma traz o horário em unixtime) e os rótulos
  do calendário "Rideable days" e do gráfico "Wind by hour of the day".
- ECMWF para os spots de viagem: outra tabela da mesma página do Windguru.
- INMET A001: a tabela do INMET pede reCAPTCHA; tenta, e se não sair em 40 s fica de fora.
Bloco que falhar fica fora do entrada.json: o atualizar.py reaproveita o dado anterior.

Precisa de: pip install playwright pillow, e um Chrome/Chromium (usa /usr/bin/google-chrome se
existir; senão `python3 -m playwright install chromium`).
"""
import json, sys, os, re, html, urllib.request, datetime as dt
from atualizar import VIAGEM as LIGADO  # modo viagem ligado ou não

TZ = dt.timezone(dt.timedelta(hours=-3))
VIAGEM = ("209220",) if LIGADO else ()  # nestes lê também o ECMWF, na mesma página
CPTEC = ("2387", "2436") + (("4749",) if LIGADO else ())
WG = ("30317", "1352197") + VIAGEM
ESTACAO = "16542"          # Lagoa Formosa
ESTACAO_CUMBUCO = "2653"   # praia do Cumbuco: medição usada para o Cauípe, a uns 5 km
UA = {"User-Agent": "Mozilla/5.0 (Ventogildo)"}


def ler_cptec(k):
    req = urllib.request.Request(f"https://www.cptec.inpe.br/api/meteogram/Multimodel/{k}", headers=UA)
    d = json.load(urllib.request.urlopen(req, timeout=60))
    itens = sorted((x for x in d["datasets"][0]["data"] if 0 <= x["fcst"] <= 143), key=lambda x: x["fcst"])
    run = itens[0]["date"][:13]  # "AAAA-MM-DD HH"
    return {"run": run, "vent": [x.get("vent") for x in itens],
            "nebul": [x.get("nebul") for x in itens], "pp": [x.get("prob_prec") for x in itens]}


def abrir(p):
    exe = "/usr/bin/google-chrome" if os.path.exists("/usr/bin/google-chrome") else None
    b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    return b, b.new_page(locale="en-US", timezone_id="America/Sao_Paulo")


def num(s):
    s = re.sub(r"<[^>]+>", "", s or "").strip()
    try: return float(s) if "." in s else int(s)
    except ValueError: return None


def ler_wg(pg, k):
    pg.goto(f"https://www.windguru.cz/{k}", timeout=60000)
    pg.wait_for_selector("#div_wgfcst0 tr[id$='_WINDSPD'] td", timeout=60000)
    s = pg.inner_html("#div_wgfcst0")
    def linha(nome):
        m = re.search(r'<tr id="tabid_\d+_0_%s".*?</tr>' % nome, s, re.S)
        return re.findall(r"<td([^>]*)>(.*?)</td>", m.group(0), re.S) if m else []
    datas = linha("dates")
    t = []
    for attrs, _ in datas:
        u = re.search(r"unixtime&quot;:(\d+)", attrs) or re.search(r'unixtime":(\d+)', html.unescape(attrs))
        t.append(dt.datetime.fromtimestamp(int(u.group(1)), TZ).strftime("%Y-%m-%dT%H:00"))
    ws = [num(c) for _, c in linha("WINDSPD")]
    wg = [num(c) for _, c in linha("GUST")]
    wd = []
    for _, c in linha("SMER"):
        g = re.search(r"\((\d+)°\)", c)
        wd.append(int(g.group(1)) if g else None)
    upd = re.search(r"Updated:\s*(?:<br>)?\s*([^<]+)", s)
    out = {"upd": "Updated: " + upd.group(1).strip() if upd else "", "modelo": "WG",
           "t": t, "ws": ws, "wg": wg, "wd": wd}
    hs = [num(c) for _, c in linha("HTSGW")]  # altura das ondas (m): só existe nos spots de mar
    if hs: out["hs"] = hs
    return out


def ler_ecmwf(pg):
    """ECMWF (IFS-HRES 9 km, o modelo padrão do Windy): outra tabela da página já aberta por ler_wg."""
    sel = "[data-id_model='117']"
    pg.wait_for_selector(f"{sel} tr[id$='_WINDSPD'] td", timeout=30000)
    s = html.unescape(pg.inner_html(sel))
    def linha(nome):
        m = re.search(r'<tr id="tabid_\d+_0_%s".*?</tr>' % nome, s, re.S)
        return {int(u): num(v) for u, v in re.findall(r'<td[^>]*?"unixtime":(\d+)[^>]*>(.*?)</td>', m.group(0), re.S)} if m else {}
    ws, wg = linha("WINDSPD"), linha("GUST")
    us = sorted(u for u, v in ws.items() if v is not None)
    run = re.search(r"init: ([^<]+)", s)
    return {"run": run.group(1).strip() if run else "",
            "t": [dt.datetime.fromtimestamp(u, TZ).strftime("%Y-%m-%dT%H:00") for u in us],
            "ws": [ws[u] for u in us], "wg": [wg.get(u) for u in us]}


MESES = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July",
                                     "August", "September", "October", "November", "December"], 1)}


def mes_mostrado(pg):
    txt = pg.inner_text("body")
    m = re.search(r"\b(" + "|".join(MESES) + r") (\d{4})\b", txt)
    return f"{m.group(2)}-{MESES[m.group(1)]:02d}" if m else None


def picos_do_mes(s):
    return {str(int(d)): int(v) for d, v in re.findall(r'title="(\d+)\. · max (\d+) knots', s)}


def ler_estacao(pg, hoje, estacao=ESTACAO):
    pg.goto(f"https://www.windguru.cz/station/{estacao}/stats", timeout=60000)
    pg.wait_for_selector("text=Rideable days", timeout=60000)
    pg.wait_for_timeout(2000)
    s = pg.content()
    mes = mes_mostrado(pg)
    est = {mes: picos_do_mes(s)} if mes else {}
    hora = re.findall(r'title="(\d+)h · mean ([\d.]+), gust ([\d.]+) knots"', s)
    clima = None
    if len(hora) == 24 and mes:
        hora.sort(key=lambda x: int(x[0]))
        clima = {"mes": mes, "media": [float(x[1]) for x in hora], "raj": [float(x[2]) for x in hora]}
    if hoje.day <= 3:
        try:
            pg.click("text=‹")
            pg.wait_for_timeout(3000)
            m2 = mes_mostrado(pg)
            if m2 and m2 != mes: est[m2] = picos_do_mes(pg.content())
        except Exception as e:
            print("Estação: mês anterior não lido:", e)
    est = {k: v for k, v in est.items() if v}
    return est, clima


def ler_inmet(pg, ontem):
    dados = {}
    def resp(r):
        if "apitempo.inmet.gov.br" in r.url and ontem in r.url:
            try: dados["j"] = r.json()
            except Exception: pass
    pg.on("response", resp)
    pg.goto("https://tempo.inmet.gov.br/TabelaEstacoes/A001", timeout=60000)
    pg.wait_for_selector("text=Gerar Tabela", timeout=40000); pg.wait_for_timeout(3000)
    pg.click("i.bars.icon"); pg.wait_for_timeout(1500)
    for x in pg.query_selector_all("input[type=date]"): x.fill(ontem)
    pg.click("text=Gerar Tabela")
    for _ in range(40):
        if "j" in dados: break
        pg.wait_for_timeout(1000)
    if "j" not in dados: raise RuntimeError("tabela não saiu (reCAPTCHA?)")
    f = lambda v: float(str(v).replace(",", ".")) if v not in (None, "") else None
    linhas = [[int(str(x["HR_MEDICAO"])[:2]), f(x.get("VEN_VEL")), f(x.get("VEN_RAJ"))]
              for x in dados["j"] if str(x.get("DT_MEDICAO")) == ontem]
    return {ontem: linhas}


def main():
    saida = sys.argv[1] if len(sys.argv) > 1 else "entrada.json"
    agora = dt.datetime.now(dt.timezone.utc)
    hoje = agora.astimezone(TZ).date()
    ent = {"agora": agora.strftime("%Y-%m-%dT%H:%M:%SZ"), "cptec": {}, "wg": {}, "ec": {}}
    erros = []
    for k in CPTEC:
        try: ent["cptec"][k] = ler_cptec(k)
        except Exception as e: erros.append(f"CPTEC {k}: {e}")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b, pg = abrir(p)
        for k in WG:
            for tentativa in (1, 2):
                try: ent["wg"][k] = ler_wg(pg, k); break
                except Exception as e:
                    if tentativa == 2: erros.append(f"Windguru {k}: {e}")
            if k in VIAGEM and k in ent["wg"]:
                try: ent["ec"][k] = ler_ecmwf(pg)
                except Exception as e: erros.append(f"ECMWF {k}: {str(e).splitlines()[0]}")
        try:
            est, clima = ler_estacao(pg, hoje)
            if est: ent["estacao_lagoa"] = est
            if clima: ent["clima_lagoa"] = clima
        except Exception as e: erros.append(f"Estação Lagoa: {e}")
        if LIGADO:
            try:
                est, clima = ler_estacao(pg, hoje, ESTACAO_CUMBUCO)
                if est: ent["estacao_cumbuco"] = est
                if clima: ent["clima_cumbuco"] = clima
            except Exception as e: erros.append(f"Estação Cumbuco: {e}")
        try: ent["inmet_a001"] = ler_inmet(pg, (hoje - dt.timedelta(days=1)).isoformat())
        except Exception as e: erros.append(f"INMET A001: {str(e).splitlines()[0]}")
        b.close()
    with open(saida, "w") as f: json.dump(ent, f)
    for k, v in ent["cptec"].items(): print(f"CPTEC {k}: rodada {v['run']}, {len(v['vent'])} h")
    for k, v in ent["wg"].items(): print(f"Windguru {k}: {v['upd']}, {len(v['t'])} horários")
    for k, v in ent["ec"].items(): print(f"ECMWF {k}: {v['run']}, {len(v['t'])} horários")
    if "estacao_lagoa" in ent: print("Estação Lagoa:", {m: len(d) for m, d in ent["estacao_lagoa"].items()}, "dias")
    if "estacao_cumbuco" in ent: print("Estação Cumbuco:", {m: len(d) for m, d in ent["estacao_cumbuco"].items()}, "dias")
    for e in erros: print("NÃO LIDO:", e)


if __name__ == "__main__":
    main()
