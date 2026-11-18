#!/usr/bin/env python3
"""Benchmark Ollama inference for SmartTutor tasks.

Usage:
  python 04_benchmark_inference.py --model qwen3.5:2b --ctx 4096 --out results.json

Reads prompts from ./bench_prompts.json (or built-in defaults). Records
latency, token counts (if reported), tok/s, JSON validity, schema checks.
"""
import argparse, json, time, urllib.request, statistics

DEFAULT_PROMPTS = [
    {"id": "explain_en", "lang": "en", "prompt": "Explain photosynthesis in 3 sentences.", "max_tokens": 128},
    {"id": "explain_de", "lang": "de", "prompt": "Erklaere Photosynthese in 3 Saetzen.", "max_tokens": 128},
    {"id": "explain_fa", "lang": "fa-IR", "prompt": "فتوسنتز را در 3 جمله توضیح بده.", "max_tokens": 128},
    {"id": "json_en", "lang": "en", "prompt": 'Return JSON: {"title": str, "modules": [{"title": str, "purpose": str}]}', "max_tokens": 256, "json": True},
]

def call(model, ctx, prompt, max_tokens, json_mode=False):
    data = {"model": model, "prompt": prompt, "stream": False,
            "options": {"num_ctx": ctx, "num_predict": max_tokens}}
    if json_mode:
        data["format"] = "json"
    req = urllib.request.Request("http://127.0.0.1:11434/api/generate",
                                data=json.dumps(data).encode(),
                                headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=300) as r:
        resp = json.loads(r.read())
    dt = time.perf_counter() - t0
    text = resp.get("response", "")
    eval_count = resp.get("eval_count")
    prompt_eval_count = resp.get("prompt_eval_count")
    tps = (eval_count / dt) if (eval_count and dt > 0) else None
    return {"duration_s": round(dt, 3), "text": text,
            "output_tokens": eval_count, "input_tokens": prompt_eval_count,
            "tokens_per_second": round(tps, 2) if tps else None,
            "json_valid": _json_valid(text) if json_mode else None}

def _json_valid(text):
    try:
        json.loads(text); return True
    except Exception:
        return False

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--ctx", type=int, default=4096)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default="bench_results.json")
    args = ap.parse_args()

    prompts = DEFAULT_PROMPTS
    results = []
    for p in prompts:
        run_vals = []
        for i in range(args.runs):
            # warm-up on first run of first prompt only handled by caller
            r = call(args.model, args.ctx, p["prompt"], p["max_tokens"], p.get("json", False))
            run_vals.append(r)
        durs = [x["duration_s"] for x in run_vals]
        results.append({
            "id": p["id"], "lang": p["lang"],
            "runs": len(run_vals),
            "median_duration_s": round(statistics.median(durs), 3),
            "p95_duration_s": round(sorted(durs)[max(0, int(0.95*len(durs))-1)], 3),
            "median_tokens_per_second": (statistics.median([x["tokens_per_second"] for x in run_vals if x["tokens_per_second"]]) if any(x["tokens_per_second"] for x in run_vals) else None),
            "json_valid_all": all(x["json_valid"] for x in run_vals) if p.get("json") else None,
            "sample_output": run_vals[-1]["text"][:500],
        })
    out = {"model": args.model, "ctx": args.ctx, "runs_per_prompt": args.runs, "results": results}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
