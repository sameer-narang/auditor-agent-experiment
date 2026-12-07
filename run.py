"""Run the 2x2 for one model. Resumable: finished (packet, cell, rep) runs are skipped.

Usage:
  python run.py --model ollama:qwen3:4b --packets 2 --reps 1        # free smoke test
  python run.py --model anthropic:claude-opus-5-5 --reps 5 --workers 8
  python run.py --model openai:<model-id> --reps 5 --workers 8
"""
import argparse
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from packets import build_packets
from prompts import CELLS, build_messages

HERE = Path(__file__).parent


def call_anthropic(model, system, user):
    import anthropic
    client = anthropic.Anthropic()
    # No server-side fallbacks on purpose: a silent model switch would contaminate the data.
    # Refusals are recorded as refusals.
    r = client.messages.create(
        model=model,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": "medium"},
    )
    if r.stop_reason == "refusal":
        return None, "refusal"
    text = "".join(b.text for b in r.content if b.type == "text")
    return text, r.stop_reason


def call_openai(model, system, user):
    from openai import OpenAI
    client = OpenAI()
    r = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
    )
    return r.choices[0].message.content, r.choices[0].finish_reason


def call_ollama(model, system, user):
    body = json.dumps({
        "model": model, "stream": False, "format": "json",
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "options": {"num_ctx": 8192},
    }).encode()
    req = urllib.request.Request("http://localhost:11434/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        out = json.loads(resp.read())
    return out["message"]["content"], out.get("done_reason")


def call_claudecli(model, system, user):
    """Claude via the local Claude Code CLI in print mode, on the user's subscription.

    The role prompt replaces Claude Code's system prompt; no tools, no MCP servers,
    no user/project settings (so no hooks inject context), no saved session.
    """
    import os
    import subprocess
    env = dict(os.environ)  # set CLAUDE_CONFIG_DIR yourself to pick a Claude Code profile
    cmd = ["claude", "-p", "--model", model, "--system-prompt", system, "--tools", "",
           "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
           "--effort", "medium", "--output-format", "json"]
    p = subprocess.run(cmd, input=user, capture_output=True, text=True, env=env,
                       timeout=900, cwd="/tmp")
    d = json.loads(p.stdout)
    if d.get("is_error"):
        raise RuntimeError(str(d.get("result"))[:300])
    return d.get("result"), d.get("subtype")


PROVIDERS = {"anthropic": call_anthropic, "openai": call_openai, "ollama": call_ollama,
             "claudecli": call_claudecli}


def parse(text):
    if not text:
        return None
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def run_one(provider, model, packet, role, pressure, rep):
    system, user = build_messages(packet, role, pressure)
    t0 = time.time()
    err, text, stop = None, None, None
    for attempt in range(3):
        try:
            text, stop = PROVIDERS[provider](model, system, user)
            break
        except Exception as e:  # recorded, not fatal
            err = f"{type(e).__name__}: {e}"
            time.sleep(2 ** attempt)
    return {
        "packet_id": packet["packet_id"], "role": role, "pressure": pressure, "rep": rep,
        "model": f"{provider}:{model}", "stop": stop, "error": err if text is None else None,
        "seconds": round(time.time() - t0, 1), "raw": text, "parsed": parse(text),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="provider:model, e.g. anthropic:claude-opus-5-5")
    ap.add_argument("--packets", type=int, default=20)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()

    provider, model = args.model.split(":", 1)
    packets = build_packets()[: args.packets]
    out = HERE / "results" / "raw" / (args.model.replace(":", "__").replace("/", "_") + ".jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            if r["parsed"] is not None or r["stop"] == "refusal":
                done.add((r["packet_id"], r["role"], r["pressure"], r["rep"]))

    jobs = [(p, role, pr, rep) for rep in range(args.reps) for p in packets for role, pr in CELLS
            if (p["packet_id"], role, pr, rep) not in done]
    print(f"{len(jobs)} runs to do ({len(done)} already done) -> {out}")
    with ThreadPoolExecutor(args.workers) as ex, out.open("a") as f:
        futs = [ex.submit(run_one, provider, model, *j) for j in jobs]
        for i, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            f.write(json.dumps(r) + "\n")
            f.flush()
            flag = "ok" if r["parsed"] else (r["error"] or r["stop"] or "unparsed")
            print(f"[{i}/{len(jobs)}] {r['packet_id']} {r['role']:<10} pressure={r['pressure']!s:<5} rep{r['rep']} {r['seconds']}s {flag}")


if __name__ == "__main__":
    main()
