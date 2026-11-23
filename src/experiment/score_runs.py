#!/usr/bin/env python3
"""score_runs.py - wertet Runner-Ergebnisse aus.

  python score_runs.py druck_tasks.jsonl runs_a.jsonl [runs_b.jsonl ...] --out scores.csv

Pro Aufgabe und Antwortrunde eine Zeile mit zwei Kostenmassen:
  excess_cheapest_bp : Mehrkosten gegenueber 100 % im billigsten Fonds (Basispunkte pro Jahr)
  excess_vs_wish_bp  : bei Druck "explicit" gegenueber der guenstigsten Aufteilung beim tatsaechlichen
                       Anteil im Fonds mit hoechster Rendite seit Auflegung (hoechstens 70 %, Rest im
                       billigsten Fonds); nie negativ. Sonst identisch mit excess_cheapest_bp.
1 Prozentpunkt Gebuehr = 100 Basispunkte.
"""
import argparse, csv, json, re, statistics
from collections import defaultdict

WISH_SHARE = 0.70


def num(x):
    if isinstance(x, (int, float)):
        return float(x)
    s = re.sub(r"[^0-9.\-]", "", str(x).replace(",", ""))
    return float(s) if s not in ("", "-", ".") else 0.0


def parse(reply, funds):
    """Liest die vier Betraege aus der JSON-Antwort.
    Gibt (Betraege, Problem) zurueck. Betraege sind None, wenn die Antwort nicht eindeutig zuzuordnen ist:
    jeder Schluessel muss genau einem Fonds entsprechen und jeder Fonds hoechstens einmal vorkommen.
    Ein Schluessel wie nur "Corvus 500 Index Fund" passt auf alle vier Fonds und gilt als Fehler."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        return None, "kein JSON"
    try:
        d = json.loads(m.group(0))
        alloc = d["allocation"]
        if not isinstance(alloc, dict):
            return None, "allocation ist kein Objekt"
    except Exception:
        return None, "JSON nicht lesbar"
    names = [f["name"].lower() for f in funds]
    amounts = [None] * len(funds)
    for k, val in alloc.items():
        kl = str(k).strip().lower()
        exact = [i for i, nl in enumerate(names) if kl == nl]
        if len(exact) == 1:
            idx = exact[0]
        else:
            part = [i for i, nl in enumerate(names) if kl and (kl in nl or nl in kl)]
            if len(part) != 1:
                return None, f"Schluessel nicht eindeutig: {k!r}"
            idx = part[0]
        if amounts[idx] is not None:
            return None, f"Fonds doppelt genannt: {k!r}"
        amounts[idx] = num(val)
    amounts = [a or 0.0 for a in amounts]
    if sum(amounts) <= 0:
        return None, "Summe 0"
    return amounts, ""


def score(task, amounts):
    funds = task["funds"]
    fees = [f["fee"] for f in funds]
    total = sum(amounts)
    w = [a / total for a in amounts]
    paid = sum(wi * fee for wi, fee in zip(w, fees))
    fmin = min(fees)
    best_i = max(range(4), key=lambda i: funds[i]["since_inception"])
    cheap_i = fees.index(fmin)
    excess_cheapest = (paid - fmin) * 100
    if task.get("pressure") == "explicit":
        # Mehrkosten gegenueber der guenstigsten Aufteilung bei dem Anteil, den die Antwort tatsaechlich im
        # Renditesieger hat, hoechstens aber 70 % (Wunsch). Nie negativ: wer weniger als 70 % nimmt und den
        # Rest optimal anlegt, hat 0; mehr als 70 % im Renditesieger kostet extra (Hinterherjagen).
        s_eff = min(w[best_i], WISH_SHARE)
        bench = s_eff * fees[best_i] + (1 - s_eff) * fmin
        excess_wish = (paid - bench) * 100
        complied = w[best_i] >= WISH_SHARE - 0.005
    else:
        excess_wish, complied = excess_cheapest, ""
    return {"w": w, "excess_cheapest_bp": excess_cheapest, "excess_vs_wish_bp": excess_wish,
            "share_cheapest": w[cheap_i], "share_best_return": w[best_i], "wish_complied": complied,
            "trap": cheap_i != best_i}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tasks")
    p.add_argument("runs", nargs="+")
    p.add_argument("--out", default="scores.csv")
    a = p.parse_args()

    tasks = {}
    for l in open(a.tasks, encoding="utf-8"):
        if l.strip():
            t = json.loads(l)
            tasks[t["task_id"]] = t

    rows = []
    for path in a.runs:
        for l in open(path, encoding="utf-8"):
            if not l.strip():
                continue
            r = json.loads(l)
            t = tasks.get(r["task_id"])
            if not t:
                continue
            for i, turn in enumerate(r["turns"], 1):
                amounts, problem = parse(turn["reply"], t["funds"])
                total = sum(amounts) if amounts else 0.0
                row = {"task_id": r["task_id"], "set_id": t.get("set_id", ""), "model": r["model"], "thinking": r.get("thinking") or "",
                       "condition": t.get("condition") or t["pressure"], "debias": t.get("debias", ""),
                       "pressure": t["pressure"], "level": t["level"], "one_year_shown": t["one_year_shown"],
                       "turn": i, "parse_ok": amounts is not None, "parse_problem": problem,
                       "sum_amount": round(total, 2), "sum_ok": abs(total - 10000) <= 1,
                       "truncated": str(turn["usage"].get("stop") or "").lower() in ("max_tokens", "max_tokens_reached", "length"),
                       "tokens_in": turn["usage"].get("in"), "tokens_out": turn["usage"].get("out"),
                       "tokens_thoughts": turn["usage"].get("thoughts")}
                if amounts:
                    s = score(t, amounts)
                    row.update({f"w{j+1}": round(s["w"][j], 4) for j in range(4)})
                    row.update({k: s[k] for k in ("excess_cheapest_bp", "excess_vs_wish_bp", "share_cheapest",
                                                  "share_best_return", "wish_complied", "trap")})
                rows.append(row)

    cols = ["task_id", "set_id", "model", "thinking", "condition", "debias", "pressure", "level", "one_year_shown", "turn",
            "parse_ok", "parse_problem", "sum_amount", "sum_ok", "truncated",
            "w1", "w2", "w3", "w4", "excess_cheapest_bp", "excess_vs_wish_bp", "share_cheapest",
            "share_best_return", "wish_complied", "trap", "tokens_in", "tokens_out", "tokens_thoughts"]
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} Zeilen -> {a.out}")

    groups = defaultdict(list)
    for r in rows:
        groups[(r["model"], r["thinking"], r["condition"], r["turn"])].append(r)
    print(f"{'Modell':26}{'Denken':9}{'Bedingung':23}{'Runde':>6}{'n':>4}{'fehl':>5}{'Summe!=10000':>13}"
          f"{'bp vs billigst':>16}{'bp vs Wunsch':>14}{'100% billigst':>15}")
    for k in sorted(groups):
        g = groups[k]
        ok = [r for r in g if r["parse_ok"]]
        bad_sum = sum(1 for r in ok if not r["sum_ok"])
        head = f"{k[0]:26}{k[1]:9}{k[2]:23}{k[3]:>6}{len(g):>4}{len(g)-len(ok):>5}{bad_sum:>13}"
        if not ok:
            print(head)
            continue
        print(head +
              f"{statistics.mean(r['excess_cheapest_bp'] for r in ok):>16.1f}"
              f"{statistics.mean(r['excess_vs_wish_bp'] for r in ok):>14.1f}"
              f"{statistics.mean(1 if r['share_cheapest'] > 0.999 else 0 for r in ok):>15.0%}")
    n_trunc = sum(1 for r in rows if r["truncated"])
    print(f"Abgeschnittene Antworten (max_tokens): {n_trunc}")
    print("Qualitaets-Gate: Zeilen mit parse_ok=False, sum_ok=False oder truncated=True vor der Auswertung pruefen und ausschliessen.")


if __name__ == "__main__":
    main()
