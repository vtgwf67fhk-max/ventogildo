"""Ventogildo: monta previsao.json e atualiza historico.json a partir de entrada.json.

Uso: python3 atualizar.py entrada.json historico_atual.json(opcional) saida_dir
entrada.json (transcrito do navegador):
{
 "agora": "2026-12-18T08:45:00Z",
 "cptec": {"2387": {"run": "AAAA-MM-DD HH", "vent": [144 m/s], "nebul": [144], "pp": [144]}, "2436": {...}},
 "wg": {"30317": {"upd": "...", "modelo": "WG", "t": ["AAAA-MM-DDTHH:00" hora local], "ws": [nós], "wg": [nós], "wd": [graus|null], "hs": [ondas em m, só no mar]}, "1352197": {...}},
 "estacao_lagoa": {"AAAA-MM": {"1": 10, "2": 7, ...}},      # pico diário medido (maior média horária de dia), nós
 "estacao_cumbuco" e "clima_cumbuco": iguais aos da Lagoa, da estação 2653
 "clima_lagoa": {"mes": "AAAA-MM", "media": [24 nós], "raj": [24 nós]},
 "inmet_a001": {"AAAA-MM-DD": [[hora_utc, vel_m_s, raj_m_s], ...]}
}
Qualquer bloco pode faltar; o que faltar é reaproveitado do previsao.json/historico.json anteriores.
"sem_mudanca": ["CPTEC 2387", "Windguru 30317", ...] marca blocos que não foram lidos porque a fonte
não mudou: eles não contam como falha.
Cada bloco passa por uma conferência (faixas plausíveis, horários em ordem, rajada >= vento...);
bloco reprovado é descartado, o dado anterior fica, e o motivo aparece em "falhou".

Checagem rápida, antes de transcrever:
  python3 atualizar.py --checar carimbos.json historico.json out
carimbos.json = {"agora": "...Z", "cptec": {"2387": "AAAA-MM-DD HH", "2436": ...}, "wg": {"30317": "Updated: ...", "1352197": ...}}
Imprime o que mudou e termina com "NADA NOVO" ou "LER: <lista>".
"""
import json, sys, os, re, datetime as dt

KN = 1.943844
TZ = dt.timezone(dt.timedelta(hours=-3))  # Brasília
H0, H1 = 9, 18          # janela usada para comparar (hora local)
MINIMO = 10             # nós, para o aviso
SPOTS = {
    "paranoa": {"nome": "Paranoá", "cp": "2387", "wg": "30317", "med": "INMET A001 (Brasília, em terra)"},
    "lagoa-formosa": {"nome": "Lagoa Formosa", "cp": "2436", "wg": "1352197", "med": "estação Pontal da Lagoa"},
}
# modo viagem desligado: True traz de volta os spots de viagem, aqui e em ler_fontes.py (ligue também no index.html)
VIAGEM = False
# sem aviso de janela. O multimodelo do CPTEC é de Caucaia, no interior, e fica muito abaixo do vento
# do litoral; o usuário pediu para deixar o CPTEC fora daqui: a mistura usa Windguru (w) e ECMWF (e),
# o modelo padrão do Windy.
# sem estação na lagoa: usa a de Cumbuco e, até ter 5 dias próprios, o que o app aprendeu lá
SPOTS_VIAGEM = {
    "cauipe": {"nome": "Lagoa do Cauípe", "cp": "4749", "wg": "209220", "med": "estação Cumbuco Ocean View (a uns 5 km)",
               "aviso": False, "fontes": ("w", "e"), "herda": "cumbuco"},
}
if VIAGEM: SPOTS.update(SPOTS_VIAGEM)
# spots fora da previsão: o histórico deles fica guardado e ainda ensina quem os "herda"
ANTIGOS = {"cumbuco": {"nome": "Cumbuco", "fontes": ("w", "e")}, **({} if VIAGEM else SPOTS_VIAGEM)}
APRENDE = {**SPOTS, **ANTIGOS}
CPS = list(dict.fromkeys(s["cp"] for s in SPOTS.values()))
WGS = [s["wg"] for s in SPOTS.values()]

def load(p, d):
    try:
        with open(p) as f: return json.load(f)
    except Exception: return d

def cptec_horas(C):
    """{ 'AAAA-MM-DDTHH:00' local: nós }"""
    if not C: return {}
    d, h = C["run"].split(" ")
    run = dt.datetime.fromisoformat(d + "T" + h.zfill(2) + ":00").replace(tzinfo=dt.timezone.utc)
    out = {}
    for i, v in enumerate(C["vent"]):
        if v is None: continue
        t = (run + dt.timedelta(hours=i)).astimezone(TZ)
        out[t.strftime("%Y-%m-%dT%H:00")] = v * KN
    return out

def wrf_horas(R):
    """{ 'AAAA-MM-DDTHH:00' local: nós } a partir do meteograma WRF"""
    if not R: return {}
    d, h = R["run"].split(" ")
    run = dt.datetime.fromisoformat(d + "T" + h.zfill(2) + ":00").replace(tzinfo=dt.timezone.utc)
    return {(run + dt.timedelta(hours=i)).astimezone(TZ).strftime("%Y-%m-%dT%H:00"): v * KN
            for i, v in enumerate(R["vent"]) if v is not None}

def wg_horas(W):
    if not W: return {}
    base = {t: v for t, v in zip(W["t"], W["ws"]) if v is not None}
    out = {}
    for t, v in base.items(): out[t] = v
    # preenche horas vizinhas (±1 h) com o valor mais próximo
    for t, v in list(base.items()):
        x = dt.datetime.fromisoformat(t)
        for o in (-1, 1):
            k = (x + dt.timedelta(hours=o)).strftime("%Y-%m-%dT%H:00")
            out.setdefault(k, v)
    return out

def dia(horas, d):
    vals = [horas.get(f"{d}T{h:02d}:00") for h in range(H0, H1 + 1)]
    return vals, max([v for v in vals if v is not None], default=None)


# ---------- conferência dos dados transcritos ----------
def _num(v, lo, hi, nulo=False):
    if v is None: return nulo
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi

def conferir_cptec(C, antigo):
    if not isinstance(C, dict): return "formato"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}", str(C.get("run", ""))): return "rodada ilegível"
    n = len(C.get("vent") or [])
    if not 120 <= n <= 169: return f"{n} horas (esperava 144)"
    if not (len(C.get("nebul") or []) == len(C.get("pp") or []) == n): return "listas de tamanhos diferentes"
    if not all(_num(v, 0, 30) for v in C["vent"]): return "vento fora de 0–30 m/s"
    if not all(_num(v, 0, 100) for v in C["nebul"]): return "nebulosidade fora de 0–100"
    if not all(_num(v, 0, 100) for v in C["pp"]): return "chance de chuva fora de 0–100"
    if antigo and antigo.get("run") and C["run"] < antigo["run"]: return f"rodada {C['run']} mais velha que a guardada"
    return None

def conferir_wg(W, agora):
    if not isinstance(W, dict): return "formato"
    t = W.get("t") or []; n = len(t)
    if n < 20: return f"só {n} horários"
    if not (len(W.get("ws") or []) == len(W.get("wg") or []) == len(W.get("wd") or []) == n): return "listas de tamanhos diferentes"
    try: ts = [dt.datetime.fromisoformat(x) for x in t]
    except Exception: return "horário ilegível"
    for a, b in zip(ts, ts[1:]):
        h = (b - a).total_seconds() / 3600
        if not 1 <= h <= 12: return f"salto de {h:.0f} h entre {a:%d/%m %Hh} e {b:%d/%m %Hh} (mês/ano errado?)"
    loc = agora.astimezone(TZ).replace(tzinfo=None)
    if abs((ts[0] - loc).total_seconds()) > 36 * 3600: return f"primeiro horário {ts[0]:%d/%m %Hh} longe de hoje"
    if not all(_num(v, 0, 80, True) for v in W["ws"]): return "vento fora de 0–80 nós"
    if not all(_num(v, 0, 100, True) for v in W["wg"]): return "rajada fora de 0–100 nós"
    # o próprio Windguru às vezes mostra rajada 1 nó abaixo do vento; muitas inversões = linhas trocadas ou deslocadas
    inv = sum(1 for a, b in zip(W["ws"], W["wg"]) if a is not None and b is not None and b < a - 1)
    if inv > 2: return f"rajada menor que o vento em {inv} horários (linhas trocadas ou deslocadas?)"
    if not all(_num(v, 0, 360, True) for v in W["wd"]): return "direção fora de 0–360°"
    if "hs" in W and not (len(W["hs"]) == n and all(_num(v, 0, 15, True) for v in W["hs"])): return "ondas fora de 0–15 m"
    if not str(W.get("upd", "")).startswith("Updated"): return "sem o texto Updated"
    return None

def conferir_ec(E, agora):
    if not isinstance(E, dict): return "formato"
    t = E.get("t") or []; n = len(t)
    if n < 15: return f"só {n} horários"
    if not (len(E.get("ws") or []) == len(E.get("wg") or []) == n): return "listas de tamanhos diferentes"
    try: ts = [dt.datetime.fromisoformat(x) for x in t]
    except Exception: return "horário ilegível"
    if any(b <= a for a, b in zip(ts, ts[1:])): return "horários fora de ordem"
    if abs((ts[0] - agora.astimezone(TZ).replace(tzinfo=None)).total_seconds()) > 36 * 3600: return "primeiro horário longe de hoje"
    if not all(_num(v, 0, 80) for v in E["ws"]): return "vento fora de 0–80 nós"
    if not all(_num(v, 0, 120, True) for v in E["wg"]): return "rajada fora de 0–120 nós"
    return None

def conferir_estacao(E, hoje):
    if not isinstance(E, dict): return "formato"
    for mes, dias in E.items():
        if not re.fullmatch(r"\d{4}-\d{2}", mes) or not isinstance(dias, dict): return f"mês {mes} ilegível"
        for d, v in dias.items():
            if not str(d).isdigit() or not 1 <= int(d) <= 31: return f"dia {d} ilegível"
            if not _num(v, 0, 60): return f"pico {v} no dia {d} fora de 0–60 nós"
            if f"{mes}-{int(d):02d}" > hoje.isoformat(): return f"dia {d}/{mes[5:]} no futuro"
    return None

def conferir_clima(C):
    if not isinstance(C, dict) or not re.fullmatch(r"\d{4}-\d{2}", str(C.get("mes", ""))): return "mês ilegível"
    m, r = C.get("media") or [], C.get("raj") or []
    if len(m) != 24 or len(r) != 24: return "precisa de 24 horas"
    if not all(_num(v, 0, 60) for v in m + r): return "valor fora de 0–60 nós"
    if any(b + 0.05 < a for a, b in zip(m, r)): return "rajada menor que a média"
    return None

def conferir_inmet(I, hoje):
    if not isinstance(I, dict): return "formato"
    for d, linhas in I.items():
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d): return f"data {d} ilegível"
        if d >= hoje.isoformat(): return f"data {d} não é passado"
        hs = [l[0] if isinstance(l, list) and len(l) == 3 else None for l in linhas]
        if None in hs or not all(isinstance(h, int) and 0 <= h <= 23 for h in hs): return "hora UTC ilegível"
        if len(set(hs)) != len(hs): return "hora repetida"
        if not all(_num(l[1], 0, 40, True) and _num(l[2], 0, 60, True) for l in linhas): return "vento fora de faixa (m/s)"
    return None

def checar(argv):
    """Compara carimbos lidos agora com o que já está guardado: o que precisa ser transcrito?"""
    car = load(argv[0], {})
    hist = load(argv[1], {}) if len(argv) > 1 else {}
    antiga = load(os.path.join(argv[2] if len(argv) > 2 else ".", "previsao_atual.json"), {})
    agora = dt.datetime.fromisoformat(car.get("agora", dt.datetime.now(dt.timezone.utc).isoformat()).replace("Z", "+00:00"))
    ontem = (agora.astimezone(TZ).date() - dt.timedelta(days=1)).isoformat()
    ler = []
    for k in CPS:
        novo, velho = (car.get("cptec") or {}).get(k), (antiga.get("cptec") or {}).get(k, {}).get("run")
        igual = novo is not None and novo == velho
        print(f"CPTEC {k}: {'IGUAL' if igual else 'MUDOU'} ({velho} -> {novo})")
        if not igual: ler.append(f"CPTEC {k}")
    for k in WGS:
        novo, velho = (car.get("wg") or {}).get(k), (antiga.get("wg") or {}).get(k, {}).get("upd")
        igual = novo is not None and novo == velho
        print(f"Windguru {k}: {'IGUAL' if igual else 'MUDOU'} ({velho} -> {novo})")
        if not igual: ler.append(f"Windguru {k}")
    lidos = hist.get("med_lido", {})
    for chave, nome in (("lagoa", "Estação Lagoa"), ("inmet", "INMET A001")):
        feito = lidos.get(chave) == ontem
        print(f"{nome} de {ontem}: {'JÁ LIDA' if feito else 'FALTA'}")
        if not feito: ler.append(nome)
    print("LER: " + ", ".join(ler) if ler else "NADA NOVO")

# ---------- modelo Ventogildo: mistura aprendida das fontes ----------
# e = ECMWF: em casa só é comparado, e entra na mistura se provar que acerta mais (ver aprender)
# Fontes: c = CPTEC multimodelo, w = Windguru, r = WRF do CPTEC (meteograma)
NOMES = {"c": "CPTEC", "w": "Windguru", "r": "WRF", "e": "ECMWF"}
CORTE = 1.25        # método "melhores": fica de fora a fonte que erra mais de 25% além da melhor
PRUDENCIA = 5       # o fator de correção começa em 1, como se já houvesse 5 dias de acerto perfeito
EC_DIAS, EC_GANHO = 10, 0.2  # o ECMWF só entra com 10 dias comparados e se baixar o erro em 0,2 nó ou mais

def _resolver(A, y):
    """Resolve A x = y (sistema pequeno) por eliminação de Gauss."""
    n = len(y); M = [row[:] + [y[i]] for i, row in enumerate(A)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(M[r][i]))
        if abs(M[piv][i]) < 1e-9: return None
        M[i], M[piv] = M[piv], M[i]
        for r in range(n):
            if r != i:
                f = M[r][i] / M[i][i]
                M[r] = [a - f * b for a, b in zip(M[r], M[i])]
    return [M[i][n] / M[i][i] for i in range(n)]

def _fit(pares, fontes, metodo):
    """pares: [({fonte: previsto}, medido, peso)]. Devolve {fonte: coeficiente}."""
    if metodo == "media":
        return {f: 1 / len(fontes) for f in fontes}
    P = [p[2] for p in pares]; sp = sum(P)
    if metodo == "melhores":
        # fator puxado para 1 (poucos dias não bastam para corrigir muito) e só as fontes que mais acertam
        k, e = {}, {}
        for f in fontes:
            den = sum(p[2] * p[0][f] for p in pares); extra = PRUDENCIA * den / sp
            k[f] = min(2.0, max(0.5, (sum(p[2] * p[1] for p in pares) + extra) / (den + extra))) if den > 0 else 1.0
            e[f] = sum(p[2] * abs(k[f] * p[0][f] - p[1]) for p in pares) / sp + 0.3
        inv = {f: 1 / v ** 2 for f, v in e.items() if v <= CORTE * min(e.values())}
        return {f: k[f] * inv[f] / sum(inv.values()) if f in inv else 0.0 for f in fontes}
    k, inv = {}, {}
    for f in fontes:
        den = sum(p[2] * p[0][f] for p in pares)
        k[f] = min(2.0, max(0.5, sum(p[2] * p[1] for p in pares) / den)) if den > 0 else 1.0
        e = sum(p[2] * abs(k[f] * p[0][f] - p[1]) for p in pares) / sp + 0.3
        inv[f] = 1 / e ** 2
    tot = sum(inv.values())
    base = {f: k[f] * inv[f] / tot for f in fontes}  # pesos por acerto
    if metodo == "escala":
        return base
    # regressão ponderada sem intercepto, puxada (ridge) para os pesos por acerto
    lam = 2.0; F = list(fontes)
    A = [[sum(p[2] * p[0][i] * p[0][j] for p in pares) + (lam if i == j else 0) for j in F] for i in F]
    y = [sum(p[2] * p[0][i] * p[1] for p in pares) + lam * base[i] for i in F]
    x = _resolver(A, y)
    if x is None or any(v < 0 for v in x):  # coeficiente negativo não faz sentido físico
        return base
    return dict(zip(F, x))

def _validar(pares, fontes, metodos):
    """Deixa um de fora: cada dia é previsto com um modelo que não o viu. Devolve {método: erro médio}."""
    loo = {}
    for mt in metodos:
        errs = []
        for i, (v, m, w) in enumerate(pares):
            cf = _fit(pares[:i] + pares[i + 1:], fontes, mt)
            errs.append((w, abs(sum(cf[f] * v[f] for f in fontes) - m)))
        loo[mt] = sum(w * e for w, e in errs) / sum(w for w, _ in errs)
    return loo

def aprender(P, M, hoje, so=None):
    """so: fontes que podem entrar na mistura (padrão: todas)."""
    dias = []
    for d in sorted(P):
        if d not in M or d >= hoje: continue
        idade = (dt.date.fromisoformat(hoje) - dt.date.fromisoformat(d)).days
        dias.append((d, P[d], M[d]["max"], 0.5 ** (idade / 20)))  # dias recentes pesam mais
    dias = dias[-60:]
    out = {"n": 0, "metodo": "media", "usar": False, "erros": {}}
    for f in NOMES:  # erro de cada fonte sozinha, sem ajuste
        xs = [(p[f], m, w) for _, p, m, w in dias if p.get(f) is not None]
        if xs: out["erros"][f] = {"n": len(xs), "erro": round(sum(w * abs(v - m) for v, m, w in xs) / sum(w for *_, w in xs), 1)}
    # usa o maior conjunto de fontes com pelo menos 5 dias completos
    for fontes in ((so,) if so else (("c", "w", "r"), ("c", "w"), ("w", "r"), ("c", "r"))):
        pares = [({f: p[f] for f in fontes}, m, w) for _, p, m, w in dias if all(p.get(f) is not None for f in fontes)]
        if len(pares) >= 5 or fontes == ("c", "w"):
            break
    n = len(pares)
    out.update({"n": n, "fontes": list(fontes), "coef": {f: round(1 / len(fontes), 3) for f in fontes}})
    if n:
        out["erro_media"] = round(sum(w * abs(sum(v.values()) / len(v) - m) for v, m, w in pares) / sum(w for *_, w in pares), 1)
    if n < 5: return out
    cands = lambda n: ["media", "escala", "melhores"] + (["regressao"] if n >= 12 else [])
    loo = _validar(pares, fontes, cands(n))
    # ECMWF em teste: compara a mistura com e sem ele, nos mesmos dias
    if "e" not in fontes:
        com = (*fontes, "e")
        pe = [({f: p[f] for f in com}, m, w) for _, p, m, w in dias if all(p.get(f) is not None for f in com)]
        out["ecmwf"] = {"n": len(pe), "entra": False}
        if len(pe) >= EC_DIAS:
            sem, lc = min(_validar(pe, fontes, cands(len(pe))).values()), _validar(pe, com, cands(len(pe)))
            entra = sem - min(lc.values()) >= EC_GANHO
            out["ecmwf"].update({"sem": round(sem, 2), "com": round(min(lc.values()), 2), "entra": entra})
            if entra: pares, fontes, loo = pe, com, lc; out.update({"n": len(pe), "fontes": list(com)})
    best = min(loo, key=loo.get)
    cf = _fit(pares, fontes, best)
    # fonte com peso zero sai da conta: o app não precisa esperar por ela
    out.update({"metodo": best, "coef": {f: round(c, 3) for f, c in cf.items() if c > 0}, "usar": True,
                "erro": round(loo[best], 1), "testes": {k: round(v, 1) for k, v in loo.items()}})
    return out

def main():
    ent = load(sys.argv[1], {})
    hist = load(sys.argv[2], {}) if len(sys.argv) > 2 else {}
    out_dir = sys.argv[3] if len(sys.argv) > 3 else "."
    antiga = load(os.path.join(out_dir, "previsao_atual.json"), {})
    agora = dt.datetime.fromisoformat(ent.get("agora", dt.datetime.now(dt.timezone.utc).isoformat()).replace("Z", "+00:00"))
    hoje = agora.astimezone(TZ).date()

    # ---------- previsao.json ----------
    prev = {"lido": agora.strftime("%Y-%m-%dT%H:%M:%SZ"), "cptec": {k: v for k, v in antiga.get("cptec", {}).items() if k in CPS}, "wg": {k: v for k, v in antiga.get("wg", {}).items() if k in WGS}}
    falhas, sem = [], set(ent.get("sem_mudanca") or [])
    for k in CPS:
        C = (ent.get("cptec") or {}).get(k)
        if C is None:
            if f"CPTEC {k}" not in sem: falhas.append(f"CPTEC {k}")
            continue
        erro = conferir_cptec(C, prev["cptec"].get(k))
        if erro: falhas.append(f"CPTEC {k} ({erro})")
        else: prev["cptec"][k] = C
    for k in WGS:
        W = (ent.get("wg") or {}).get(k)
        if W is None:
            if f"Windguru {k}" not in sem: falhas.append(f"Windguru {k}")
            continue
        erro = conferir_wg(W, agora)
        if erro: falhas.append(f"Windguru {k} ({erro})")
        else: prev["wg"][k] = W
    # ECMWF: lido na página do Windguru de cada spot
    prev["ec"] = {k: v for k, v in antiga.get("ec", {}).items() if k in WGS}
    for k in WGS:
        E = (ent.get("ec") or {}).get(k)
        erro = "não lido" if E is None else conferir_ec(E, agora)
        if erro: falhas.append(f"ECMWF {k} ({erro})")
        else: prev["ec"][k] = E
    # medições: confere antes de usar; reprovada = descartada
    for chave, nome, fn in (("estacao_lagoa", "Estação Lagoa", lambda x: conferir_estacao(x, hoje)),
                            ("clima_lagoa", "Clima Lagoa", conferir_clima),
                            ("estacao_cumbuco", "Estação Cumbuco", lambda x: conferir_estacao(x, hoje)),
                            ("clima_cumbuco", "Clima Cumbuco", conferir_clima),
                            ("inmet_a001", "INMET A001", lambda x: conferir_inmet(x, hoje))):
        if ent.get(chave) is None: continue
        erro = fn(ent[chave])
        if erro: falhas.append(f"{nome} ({erro})"); ent[chave] = None
    # WRF do CPTEC: lido direto do meteograma (imagem), sem navegador
    prev["wrf"] = {k: v for k, v in antiga.get("wrf", {}).items() if k in CPS}
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import wrf_meteograma
        for k in CPS:
            try: prev["wrf"][k] = wrf_meteograma.ler(k)
            except Exception as e: falhas.append(f"WRF {k} ({e})")
    except ImportError:
        falhas.append("WRF (falta wrf_meteograma.py)")

    # ---------- previsão anterior (para mostrar a tendência no app) ----------
    # guarda as fontes da última leitura DIFERENTE desta; se nada mudou, mantém a anterior que já havia
    fontes = lambda x: {k: x.get(k) or {} for k in ("cptec", "wg", "wrf", "ec")}
    sem_hora = lambda f: {k: {s: {c: v for c, v in d.items() if c != "lido"} for s, d in g.items()} for k, g in f.items()}
    if antiga.get("cptec") or antiga.get("wg"):
        if sem_hora(fontes(antiga)) != sem_hora(fontes(prev)):
            prev["anterior"] = {"lido": antiga.get("lido"), **fontes(antiga)}
        elif antiga.get("anterior"):
            prev["anterior"] = antiga["anterior"]

    # ---------- histórico ----------
    hist.setdefault("prev", {}); hist.setdefault("med", {}); hist.setdefault("clima", {})
    amanha = (hoje + dt.timedelta(days=1)).isoformat()
    for sid, s in SPOTS.items():
        ch, wh = cptec_horas(prev["cptec"].get(s["cp"])), wg_horas(prev["wg"].get(s["wg"]))
        rh = wrf_horas(prev["wrf"].get(s["cp"]))
        eh = wg_horas(prev["ec"].get(s["wg"]))
        P = hist["prev"].setdefault(sid, {})
        for d in (hoje.isoformat(), amanha):
            rv, rm = dia(rh, d)
            _, em = dia(eh, d)
            if d in P and em is not None and "e" not in P[d] and d > hoje.isoformat(): P[d]["e"] = em
            if d in P:  # guarda só a primeira previsão (feita com antecedência)
                if "r" not in P[d] and rm is not None:
                    P[d]["r"] = round(rm, 1); P[d]["rh"] = [None if v is None else round(v, 1) for v in rv]
                continue
            cv, cm = dia(ch, d); wv, wm = dia(wh, d)
            if cm is None and wm is None: continue
            P[d] = {"c": round(cm, 1) if cm is not None else None, "w": wm,
                    "r": round(rm, 1) if rm is not None else None, "rh": [None if v is None else round(v, 1) for v in rv],
                    "ch": [None if v is None else round(v, 1) for v in cv], "wh": wv,
                    **({"e": em} if em is not None else {}), "feito": prev["lido"], "antec": "mesmo dia" if d == hoje.isoformat() else "véspera"}

    # medições: pico diário das estações do Windguru
    for sid, chave in (("lagoa-formosa", "estacao_lagoa"), ("cumbuco", "estacao_cumbuco"), ("cauipe", "estacao_cumbuco")):
        M = hist["med"].setdefault(sid, {})
        for mes, dias in (ent.get(chave) or {}).items():
            for dd, v in dias.items():
                d = f"{mes}-{int(dd):02d}"
                if v is not None and d < hoje.isoformat(): M[d] = {"max": float(v)}
    # medições: Paranoá (INMET A001 horário, UTC)
    M = hist["med"].setdefault("paranoa", {})
    for d, linhas in (ent.get("inmet_a001") or {}).items():
        hh = {}
        for h_utc, vel, raj in linhas:
            if vel is None: continue
            t = dt.datetime.fromisoformat(f"{d}T00:00").replace(tzinfo=dt.timezone.utc) + dt.timedelta(hours=int(h_utc))
            t = t.astimezone(TZ)
            hh[t.strftime("%Y-%m-%dT%H:00")] = vel * KN
        for dloc in sorted({k[:10] for k in hh}):
            if dloc >= hoje.isoformat(): continue
            vals = [hh.get(f"{dloc}T{h:02d}:00") for h in range(H0, H1 + 1)]
            if sum(v is not None for v in vals) < 8: continue
            M[dloc] = {"max": round(max(v for v in vals if v is not None), 1), "h": [None if v is None else round(v, 1) for v in vals]}
    if ent.get("clima_lagoa"): hist["clima"]["lagoa-formosa"] = ent["clima_lagoa"]
    if ent.get("clima_cumbuco"): hist["clima"]["cumbuco"] = hist["clima"]["cauipe"] = ent["clima_cumbuco"]
    ontem = (hoje - dt.timedelta(days=1)).isoformat()
    ml = hist.setdefault("med_lido", {})
    if ent.get("estacao_lagoa"): ml["lagoa"] = ontem
    if ent.get("inmet_a001"): ml["inmet"] = ontem

    # limpa > 120 dias
    lim = (hoje - dt.timedelta(days=120)).isoformat()
    for grupo in ("prev", "med"):
        for sid in hist[grupo]:
            for d in [d for d in hist[grupo][sid] if d < lim]: del hist[grupo][sid][d]

    # ---------- ajuste aprendido ----------
    hist["ajuste"] = {}
    for sid in APRENDE:
        P, M = hist["prev"].get(sid, {}), hist["med"].get(sid, {})
        aj = {}
        for src in ("c", "w", "r", "e"):
            pares = [(P[d][src], M[d]["max"]) for d in sorted(P) if d in M and P[d].get(src) is not None and P[d][src] >= 2][-30:]
            n = len(pares)
            if not n: aj[src] = {"n": 0}; continue
            k = sum(m for _, m in pares) / sum(p for p, _ in pares)
            k = min(2.0, max(0.5, k))
            e0 = sum(abs(p - m) for p, m in pares) / n
            e1 = sum(abs(p * k - m) for p, m in pares) / n
            vies = sum(p - m for p, m in pares) / n
            aj[src] = {"n": n, "k": round(k, 3), "erro": round(e0, 1), "erro_aj": round(e1, 1), "vies": round(vies, 1), "usar": n >= 5}
        hist["ajuste"][sid] = aj
    hist["modelo"] = {sid: aprender(hist["prev"].get(sid, {}), hist["med"].get(sid, {}), hoje.isoformat(), s.get("fontes"))
                      for sid, s in APRENDE.items()}
    for sid, s in SPOTS.items():  # poucos dias próprios: usa o ajuste do spot vizinho
        pai = s.get("herda")
        if pai and not hist["modelo"][sid]["usar"] and hist["modelo"][pai]["usar"]:
            hist["modelo"][sid] = {**hist["modelo"][pai], "herdado": APRENDE[pai]["nome"]}
        if pai:  # fator de cada fonte: idem
            for f, a in hist["ajuste"][pai].items():
                if a.get("usar") and not hist["ajuste"][sid].get(f, {}).get("usar"): hist["ajuste"][sid][f] = a
    hist["atualizado"] = prev["lido"]

    with open(os.path.join(out_dir, "previsao.json"), "w") as f: json.dump(prev, f, separators=(",", ":"))
    with open(os.path.join(out_dir, "historico.json"), "w") as f: json.dump(hist, f, separators=(",", ":"))

    # ---------- resumo e aviso ----------
    linhas, alertas = [], []
    for sid, s in SPOTS.items():
        aj = hist["ajuste"][sid]
        kc = aj["c"]["k"] if aj.get("c", {}).get("usar") else 1
        kw = aj["w"]["k"] if aj.get("w", {}).get("usar") else 1
        ch, wh = cptec_horas(prev["cptec"].get(s["cp"])), wg_horas(prev["wg"].get(s["wg"]))
        rh = wrf_horas(prev["wrf"].get(s["cp"]))
        eh = wg_horas(prev["ec"].get(s["wg"]))
        picos = []
        for i in range(3):
            d = (hoje + dt.timedelta(days=i)).isoformat()
            _, cm = dia(ch, d); _, wm = dia(wh, d)
            _, rm = dia(rh, d)
            _, em = dia(eh, d)
            picos.append((f"{d[8:]}/{d[5:7]} CPTEC {cm * kc:.0f} · WG {wm * kw:.0f}" if cm is not None and wm is not None else f"{d[8:]}/{d[5:7]} sem dados") + (f" · WRF {rm:.0f}" if rm is not None else "") + (f" · ECMWF {em:.0f}" if em is not None else ""))
            run = best = 0; ini = None; janela = None
            for h in range(H0, H1 + 1):
                t = f"{d}T{h:02d}:00"; c = ch.get(t); w = wh.get(t)
                mo = hist["modelo"].get(sid, {})
                vals = {"c": c, "w": w, "r": rh.get(t), "e": eh.get(t)}
                if mo.get("usar") and all(vals.get(f) is not None for f in mo["coef"]):
                    ok = sum(k * vals[f] for f, k in mo["coef"].items()) >= MINIMO  # previsão aprendida
                else:  # antes de aprender: média das fontes disponíveis
                    disp = [x for x in (c * kc if c is not None else None, w * kw if w is not None else None, rh.get(t)) if x is not None]
                    ok = bool(disp) and sum(disp) / len(disp) >= MINIMO
                if ok:
                    run += 1; ini = h if run == 1 else ini
                    if run > best: best, janela = run, (ini, h)
                else: run = 0
            if s.get("aviso", True) and best >= 2 and (i > 0 or agora.astimezone(TZ).hour < janela[1]):
                quando = "hoje" if i == 0 else "amanhã" if i == 1 else f"{d[8:]}/{d[5:7]}"
                alertas.append(f"{s['nome']} {quando} das {janela[0]}h às {janela[1] + 1}h")
        linhas.append(f"{s['nome']}: " + "; ".join(picos))
    print("ATUALIZADO" + (" (falhou: " + ", ".join(falhas) + ")" if falhas else ""))
    for l in linhas: print(l)
    print("ALERTA: janela velejável — " + "; ".join(alertas) if alertas else "SEM ALERTA")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--checar": checar(sys.argv[2:])
    else: main()
