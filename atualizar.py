"""Ventania: monta previsao.json e atualiza historico.json a partir de entrada.json.

Uso: python3 atualizar.py entrada.json historico_atual.json(opcional) saida_dir
entrada.json (transcrito do navegador):
{
 "agora": "2026-12-18T08:45:00Z",
 "cptec": {"2387": {"run": "AAAA-MM-DD HH", "vent": [144 m/s], "nebul": [144], "pp": [144]}, "2436": {...}},
 "wg": {"30317": {"upd": "...", "modelo": "WG", "t": ["AAAA-MM-DDTHH:00" hora local], "ws": [nós], "wg": [nós], "wd": [graus|null]}, "1352197": {...}},
 "estacao_lagoa": {"AAAA-MM": {"1": 10, "2": 7, ...}},      # pico diário medido (maior média horária de dia), nós
 "clima_lagoa": {"mes": "AAAA-MM", "media": [24 nós], "raj": [24 nós]},
 "inmet_a001": {"AAAA-MM-DD": [[hora_utc, vel_m_s, raj_m_s], ...]}
}
Qualquer bloco pode faltar; o que faltar é reaproveitado do previsao.json/historico.json anteriores.
"""
import json, sys, os, datetime as dt

KN = 1.943844
TZ = dt.timezone(dt.timedelta(hours=-3))  # Brasília
H0, H1 = 9, 18          # janela usada para comparar (hora local)
MINIMO = 10             # nós, para o aviso
SPOTS = {
    "paranoa": {"nome": "Paranoá", "cp": "2387", "wg": "30317", "med": "INMET A001 (Brasília, em terra)"},
    "lagoa-formosa": {"nome": "Lagoa Formosa", "cp": "2436", "wg": "1352197", "med": "estação Pontal da Lagoa"},
}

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


# ---------- modelo Ventogildo: mistura aprendida das duas fontes ----------
def _wfit_scale(xs, ms, ws):
    den = sum(w * x for x, w in zip(xs, ws))
    return min(2.0, max(0.5, sum(w * m for m, w in zip(ms, ws)) / den)) if den > 0 else 1.0

def _fit(pares, metodo):
    """pares: [(c, w, m, peso)]. Devolve (a, b): vento = a*CPTEC + b*Windguru."""
    if metodo == "media":
        return 0.5, 0.5
    C = [p[0] for p in pares]; W = [p[1] for p in pares]; M = [p[2] for p in pares]; P = [p[3] for p in pares]
    kc, kw = _wfit_scale(C, M, P), _wfit_scale(W, M, P)
    ec = sum(pp * abs(kc * c - m) for c, m, pp in zip(C, M, P)) / sum(P) + 0.3
    ew = sum(pp * abs(kw * w - m) for w, m, pp in zip(W, M, P)) / sum(P) + 0.3
    ic, iw = 1 / ec ** 2, 1 / ew ** 2
    a0, b0 = kc * ic / (ic + iw), kw * iw / (ic + iw)
    if metodo == "escala":
        return a0, b0
    # regressão ponderada sem intercepto, puxada (ridge) para a solução "escala"
    lam = 2.0
    scc = sum(pp * c * c for c, pp in zip(C, P)) + lam
    sww = sum(pp * w * w for w, pp in zip(W, P)) + lam
    scw = sum(pp * c * w for c, w, pp in zip(C, W, P))
    scm = sum(pp * c * m for c, m, pp in zip(C, M, P)) + lam * a0
    swm = sum(pp * w * m for w, m, pp in zip(W, M, P)) + lam * b0
    det = scc * sww - scw * scw
    if det <= 0: return a0, b0
    a = (scm * sww - swm * scw) / det; b = (swm * scc - scm * scw) / det
    if a < 0: a, b = 0.0, max(0.0, swm / sww)
    if b < 0: a, b = max(0.0, scm / scc), 0.0
    return a, b

def aprender(P, M, hoje):
    pares = []
    for d in sorted(P):
        if d not in M or d >= hoje: continue
        c, w = P[d].get("c"), P[d].get("w")
        if c is None or w is None: continue
        idade = (dt.date.fromisoformat(hoje) - dt.date.fromisoformat(d)).days
        pares.append((c, w, M[d]["max"], 0.5 ** (idade / 20)))  # dias recentes pesam mais
    pares = pares[-60:]
    n = len(pares)
    out = {"n": n, "metodo": "media", "a": 0.5, "b": 0.5, "usar": False}
    if n == 0: return out
    mae = lambda f: sum(p[3] * abs(f(p) - p[2]) for p in pares) / sum(p[3] for p in pares)
    out["erro_c"] = round(mae(lambda p: p[0]), 1)
    out["erro_w"] = round(mae(lambda p: p[1]), 1)
    out["erro_media"] = round(mae(lambda p: (p[0] + p[1]) / 2), 1)
    if n < 5: return out
    # validação "deixa um de fora": cada dia é previsto com um modelo que não o viu
    cands = ["media", "escala"] + (["regressao"] if n >= 12 else [])
    loo = {}
    for mt in cands:
        errs = []
        for i, p in enumerate(pares):
            a, b = _fit(pares[:i] + pares[i + 1:], mt)
            errs.append((p[3], abs(a * p[0] + b * p[1] - p[2])))
        loo[mt] = sum(w * e for w, e in errs) / sum(w for w, _ in errs)
    best = min(loo, key=loo.get)
    a, b = _fit(pares, best)
    out.update({"metodo": best, "a": round(a, 3), "b": round(b, 3), "usar": True,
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
    prev = {"lido": agora.strftime("%Y-%m-%dT%H:%M:%SZ"), "cptec": dict(antiga.get("cptec", {})), "wg": dict(antiga.get("wg", {}))}
    falhas = []
    for k in ("2387", "2436"):
        C = ent.get("cptec", {}).get(k)
        if C and len(C.get("vent", [])) >= 120 and len(C["vent"]) == len(C["nebul"]) == len(C["pp"]): prev["cptec"][k] = C
        else: falhas.append(f"CPTEC {k}")
    for k in ("30317", "1352197"):
        W = ent.get("wg", {}).get(k)
        if W and len(W.get("t", [])) >= 20 and len(W["t"]) == len(W["ws"]) == len(W["wg"]) == len(W["wd"]): prev["wg"][k] = W
        else: falhas.append(f"Windguru {k}")

    # ---------- histórico ----------
    hist.setdefault("prev", {}); hist.setdefault("med", {}); hist.setdefault("clima", {})
    amanha = (hoje + dt.timedelta(days=1)).isoformat()
    for sid, s in SPOTS.items():
        ch, wh = cptec_horas(prev["cptec"].get(s["cp"])), wg_horas(prev["wg"].get(s["wg"]))
        P = hist["prev"].setdefault(sid, {})
        for d in (hoje.isoformat(), amanha):
            if d in P: continue  # guarda só a primeira previsão (feita com antecedência)
            cv, cm = dia(ch, d); wv, wm = dia(wh, d)
            if cm is None and wm is None: continue
            P[d] = {"c": round(cm, 1) if cm is not None else None, "w": wm,
                    "ch": [None if v is None else round(v, 1) for v in cv], "wh": wv,
                    "feito": prev["lido"], "antec": "mesmo dia" if d == hoje.isoformat() else "véspera"}

    # medições: lagoa (pico diário da estação)
    M = hist["med"].setdefault("lagoa-formosa", {})
    for mes, dias in (ent.get("estacao_lagoa") or {}).items():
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

    # limpa > 120 dias
    lim = (hoje - dt.timedelta(days=120)).isoformat()
    for grupo in ("prev", "med"):
        for sid in hist[grupo]:
            for d in [d for d in hist[grupo][sid] if d < lim]: del hist[grupo][sid][d]

    # ---------- ajuste aprendido ----------
    hist["ajuste"] = {}
    for sid in SPOTS:
        P, M = hist["prev"].get(sid, {}), hist["med"].get(sid, {})
        aj = {}
        for src in ("c", "w"):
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
    hist["modelo"] = {sid: aprender(hist["prev"].get(sid, {}), hist["med"].get(sid, {}), hoje.isoformat()) for sid in SPOTS}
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
        picos = []
        for i in range(3):
            d = (hoje + dt.timedelta(days=i)).isoformat()
            _, cm = dia(ch, d); _, wm = dia(wh, d)
            picos.append(f"{d[8:]}/{d[5:7]} CPTEC {cm * kc:.0f} · WG {wm * kw:.0f}" if cm is not None and wm is not None else f"{d[8:]}/{d[5:7]} sem dados")
            run = best = 0; ini = None; janela = None
            for h in range(H0, H1 + 1):
                t = f"{d}T{h:02d}:00"; c = ch.get(t); w = wh.get(t)
                mo = hist["modelo"].get(sid, {})
                if mo.get("usar") and c is not None and w is not None:
                    ok = mo["a"] * c + mo["b"] * w >= MINIMO  # previsão aprendida
                else:
                    ok = c is not None and c * kc >= MINIMO and (w is None or w * kw >= MINIMO)
                if ok:
                    run += 1; ini = h if run == 1 else ini
                    if run > best: best, janela = run, (ini, h)
                else: run = 0
            if best >= 2 and (i > 0 or agora.astimezone(TZ).hour < janela[1]):
                quando = "hoje" if i == 0 else "amanhã" if i == 1 else f"{d[8:]}/{d[5:7]}"
                alertas.append(f"{s['nome']} {quando} das {janela[0]}h às {janela[1] + 1}h")
        linhas.append(f"{s['nome']}: " + "; ".join(picos))
    print("ATUALIZADO" + (" (falhou: " + ", ".join(falhas) + ")" if falhas else ""))
    for l in linhas: print(l)
    print("ALERTA: janela velejável — " + "; ".join(alertas) if alertas else "SEM ALERTA")

if __name__ == "__main__":
    main()
