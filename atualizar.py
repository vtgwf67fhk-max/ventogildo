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
