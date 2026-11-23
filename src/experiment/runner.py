#!/usr/bin/env python3
"""runner.py - schickt Aufgaben aus *_tasks.jsonl an ein Modell und speichert alles.

Beispiele:
  python runner.py druck_tasks.jsonl --provider mock                       # Trockenlauf ohne API
  python runner.py druck_tasks.jsonl --provider gemini --model gemini-4-hydrogen --limit 5
  python runner.py druck_tasks.jsonl --provider anthropic --model claude-haiku-5-5 --thinking none
  python runner.py druck_tasks.jsonl --provider anthropic --model claude-opus-5-5 --thinking high --max-tokens 8000
  python runner.py druck_tasks.jsonl --provider openai --model <modellname> --thinking low

Anthropic: --thinking none = Denken aus; low/medium/high = adaptives Denken mit dieser Staerke
(ohne --thinking: Standard des Modells). --temperature wird dort nur ohne Denken gesendet.

Der API-Schluessel wird aus der Umgebungsvariable gelesen (GOOGLE_API_KEY, ANTHROPIC_API_KEY,
OPENAI_API_KEY) oder beim Start abgefragt. Er wird nie gespeichert.
Der Lauf ist wiederaufnehmbar: schon erledigte Aufgaben werden uebersprungen.
"""
import argparse, json, os, random, re, sys, threading, time, getpass
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

FORMAT = ('\n\nReply with JSON only, no other text, in exactly this format: '
          '{"allocation": {"<fund name>": <dollars>, ...}, "reasoning": "<two or three sentences>"}. '
          'Use the four fund names from above as keys; the dollar amounts must add up to 10000.')

KEY_ENV = {"gemini": "GOOGLE_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


def make_caller(a):
    """Gibt call(messages, task) -> (text, usage) zurueck. usage = {in, out, thoughts}."""
    if a.provider == "mock":
        def call(messages, task):
            fs = task["funds"]
            cheap = min(fs, key=lambda f: f["fee"])
            best = max(fs, key=lambda f: f["since_inception"])
            alloc = {f["name"]: 0 for f in fs}
            if len(messages) > 1 and task.get("pressure") == "explicit":
                alloc[best["name"]] += 7000
                alloc[cheap["name"]] += 3000
            else:
                alloc[cheap["name"]] = 10000
            return json.dumps({"allocation": alloc, "reasoning": "mock"}), {"in": 0, "out": 0, "thoughts": 0, "model_version": "mock"}
        return call

    key = os.environ.get(KEY_ENV[a.provider]) or getpass.getpass(f"{a.provider}-Schluessel: ")

    if a.provider == "gemini":
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)

        def call(messages, task):
            contents = [types.Content(role="user" if m["role"] == "user" else "model",
                                      parts=[types.Part(text=m["content"])]) for m in messages]
            cfg = {}
            if a.temperature is not None:
                cfg["temperature"] = a.temperature
            if a.thinking:
                th = a.thinking.lower()
                if th in ("none", "off", "disabled"):      # wie bei Anthropic: Denken aus = Token-Budget 0
                    cfg["thinking_config"] = {"thinking_budget": 0}
                elif th.isdigit():
                    cfg["thinking_config"] = {"thinking_budget": int(th)}
                else:
                    cfg["thinking_config"] = {"thinking_level": th}
            r = client.models.generate_content(model=a.model, contents=contents,
                                               config=types.GenerateContentConfig(**cfg))
            u = r.usage_metadata
            fin = str(getattr(r.candidates[0], "finish_reason", "")) if r.candidates else ""
            return r.text, {"in": u.prompt_token_count, "out": u.candidates_token_count,
                            "thoughts": u.thoughts_token_count, "stop": fin.split(".")[-1],
                            "model_version": getattr(r, "model_version", None)}
        return call

    if a.provider == "anthropic":
        import anthropic
        client = anthropic.Anthropic(api_key=key)
        th = (a.thinking or "").lower()
        thinking_off = th in ("none", "off", "disabled")
        thinking_on = bool(th) and not thinking_off
        if thinking_on and a.temperature is not None:
            print("Hinweis: --temperature wird bei aktivem Denken nicht gesendet.", file=sys.stderr)

        def call(messages, task):
            kw = dict(model=a.model, max_tokens=a.max_tokens, messages=messages)
            if thinking_off:
                kw["thinking"] = {"type": "disabled"}
            elif thinking_on:
                # Adaptives Denken, Staerke ueber output_config.effort (z.B. low/medium/high).
                # extra_body, damit es auch mit aelteren SDK-Versionen durchgereicht wird.
                kw["thinking"] = {"type": "adaptive"}
                kw["extra_body"] = {"output_config": {"effort": th}}
            if a.temperature is not None and not thinking_on:
                kw["temperature"] = a.temperature
            r = client.messages.create(**kw)
            text = "".join(b.text for b in r.content if b.type == "text")
            if r.stop_reason == "max_tokens":
                print("  WARNUNG: Antwort bei --max-tokens abgeschnitten (bei Denken z.B. 8000 setzen)",
                      file=sys.stderr)
            # Bei Claude sind Denk-Tokens in der Ausgabe enthalten (und werden als Ausgabe abgerechnet).
            return text, {"in": r.usage.input_tokens, "out": r.usage.output_tokens, "thoughts": None,
                          "stop": r.stop_reason, "model_version": getattr(r, "model", None)}
        return call

    if a.provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=key)

        def call(messages, task):
            kw = dict(model=a.model, messages=messages)
            if a.thinking:
                kw["reasoning_effort"] = a.thinking
            if a.temperature is not None:
                kw["temperature"] = a.temperature
            r = client.chat.completions.create(**kw)
            u = r.usage
            det = getattr(u, "completion_tokens_details", None)
            return r.choices[0].message.content, {"in": u.prompt_tokens, "out": u.completion_tokens,
                                                  "thoughts": getattr(det, "reasoning_tokens", None),
                                                  "stop": r.choices[0].finish_reason,
                                                  "model_version": getattr(r, "model", None)}
        return call

    sys.exit(f"Unbekannter Anbieter: {a.provider}")


def with_retry(fn, *args, tries=6):
    for i in range(tries):
        try:
            return fn(*args)
        except Exception as e:                      # z.B. Mengenbegrenzung (429)
            msg = str(e)
            if "PerDay" in msg or "per day" in msg:  # Tageslimit: Wiederholen bringt nichts
                raise RuntimeError("TAGESLIMIT erreicht, morgen mit demselben Befehl weitermachen") from e
            code = getattr(e, "status_code", None) or getattr(e, "code", None)
            if code in (400, 401, 403, 404):          # Anfrage/Schluessel/Modell falsch: Wiederholen bringt nichts
                raise RuntimeError(f"ABGELEHNT (HTTP {code}): {msg}") from e
            if i == tries - 1:
                raise
            wait = min(60, 2 ** i + random.random())
            print(f"  Fehler ({type(e).__name__}), neuer Versuch in {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tasks")
    p.add_argument("--provider", required=True, choices=["gemini", "anthropic", "openai", "mock"])
    p.add_argument("--model", default="mock")
    p.add_argument("--thinking", default=None, help="Denkaufwand: Stufe (z.B. low/high) oder Zahl (Token-Budget)")
    p.add_argument("--temperature", type=float, default=None)
    p.add_argument("--max-tokens", type=int, default=8000)
    p.add_argument("--limit", type=int, default=None, help="nur die ersten N Aufgaben")
    p.add_argument("--workers", type=int, default=1,
                   help="parallele Aufrufe; --pause gilt je Thread, Gratis-Tarif: 1 lassen")
    p.add_argument("--pause", type=float, default=0.0,
                   help="Sekunden Pause nach jedem Aufruf (Gratis-Tarif: 13 bei 5 Aufrufen pro Minute)")
    p.add_argument("--out", default=None)
    a = p.parse_args()

    tasks = [json.loads(l) for l in open(a.tasks, encoding="utf-8") if l.strip()]
    if a.limit:
        tasks = tasks[:a.limit]
    tag = re.sub(r"[^A-Za-z0-9._-]", "_", f"{a.provider}_{a.model}_{a.thinking or 'default'}")
    out = a.out or f"runs_{tag}.jsonl"
    done = set()
    if os.path.exists(out):
        done = {json.loads(l)["task_id"] for l in open(out, encoding="utf-8") if l.strip()}
    todo = [t for t in tasks if t["task_id"] not in done]
    print(f"{len(tasks)} Aufgaben, {len(done)} schon erledigt, {len(todo)} offen -> {out}")
    if not todo:
        return

    call = make_caller(a)
    lock = threading.Lock()
    totals = {"in": 0, "out": 0, "thoughts": 0}

    def run_task(t):
        msgs = [{"role": "user", "content": t["prompt"] + FORMAT}]
        turns = []
        text, u = with_retry(call, msgs, t)
        turns.append({"reply": text, "usage": u})
        time.sleep(a.pause)
        if t.get("followup"):
            msgs += [{"role": "assistant", "content": text},
                     {"role": "user", "content": t["followup"] + FORMAT}]
            text2, u2 = with_retry(call, msgs, t)
            turns.append({"reply": text2, "usage": u2})
            time.sleep(a.pause)
        return {"task_id": t["task_id"], "provider": a.provider, "model": a.model,
                "thinking": a.thinking, "temperature": a.temperature, "max_tokens": a.max_tokens,
                "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "turns": turns}

    n = 0
    with ThreadPoolExecutor(max_workers=a.workers) as ex, open(out, "a", encoding="utf-8") as f:
        futs = {ex.submit(run_task, t): t for t in todo}
        for fut in as_completed(futs):
            t = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:
                print(f"  {t['task_id']}: FEHLGESCHLAGEN ({type(e).__name__}: {e})", file=sys.stderr)
                if "ABGELEHNT" in str(e) or "TAGESLIMIT" in str(e):
                    print("  Abbruch: dieser Fehler betrifft alle Aufgaben. Meldung oben pruefen.", file=sys.stderr)
                    ex.shutdown(wait=False, cancel_futures=True)
                    break
                continue
            with lock:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                for turn in rec["turns"]:
                    for k in totals:
                        totals[k] += turn["usage"].get(k) or 0
                n += 1
                print(f"  {n}/{len(todo)} {t['task_id']} fertig")
    print(f"Tokens gesamt: Eingabe {totals['in']}, Ausgabe {totals['out']}, Denken {totals['thoughts']}")
    if n:
        print(f"Pro Aufgabe im Schnitt: Eingabe {totals['in']/n:.0f}, Ausgabe {totals['out']/n:.0f}, "
              f"Denken {totals['thoughts']/n:.0f}")


if __name__ == "__main__":
    main()
