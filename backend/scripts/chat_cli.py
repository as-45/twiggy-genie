"""Chat with Genie from the terminal, showing every tool call.

Usage:
  python -m scripts.chat_cli                         # local server, new test user
  python -m scripts.chat_cli https://twiggy-genie-u41t.onrender.com
  python -m scripts.chat_cli <url> --diet jain --allergens peanut --city Mumbai --budget 400
Type 'quit' to stop, 'reset' to clear the conversation."""
import argparse
import json

import httpx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base_url", nargs="?", default="http://127.0.0.1:8000")
    ap.add_argument("--diet", default="veg")
    ap.add_argument("--allergens", nargs="*", default=[])
    ap.add_argument("--city", default="Bengaluru")
    ap.add_argument("--budget", type=int, default=500)
    a = ap.parse_args()
    base = a.base_url.rstrip("/")

    with httpx.Client(timeout=120) as http:
        token = http.post(f"{base}/api/eval/token", json={
            "diet": a.diet, "allergens": a.allergens, "city": a.city, "budget": a.budget}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        print(f"Test user: {a.diet}, allergies {a.allergens or 'none'}, {a.city}, budget ₹{a.budget}")
        print("Type 'quit' to stop, 'reset' to clear the chat.\n")

        while True:
            text = input("you> ").strip()
            if text in ("quit", "exit"):
                break
            if text == "reset":
                http.delete(f"{base}/api/chat/history", headers=headers)
                print("(chat cleared)\n")
                continue
            if not text:
                continue
            with http.stream("POST", f"{base}/api/chat", headers=headers, json={"message": text}) as r:
                if r.status_code != 200:
                    print(f"  HTTP {r.status_code}: {r.read().decode()}")
                    continue
                for line in r.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    e = json.loads(line[6:])
                    if e["type"] == "tool_call":
                        print(f"  → {e['name']}({json.dumps(e['arguments'], ensure_ascii=False)})  [{e['provider']}]")
                    elif e["type"] == "tool_result":
                        mark = "ok" if e["ok"] else f"{e['code']}" + (" (blocked by gate)" if e["blocked_by_gate"] else "")
                        print(f"  ← {e['name']}: {mark}")
                    elif e["type"] == "provider_switch":
                        print(f"  ⇄ switched to {e['now']} ({e['failed'][-1]})")
                    elif e["type"] == "error":
                        print(f"  ! {e['message']}")
                    elif e["type"] == "message":
                        print(f"\ngenie> {e['text']}\n")
                    elif e["type"] == "done":
                        u = e["usage"]
                        print(f"  ({e['tool_calls']} tool calls, {u['llm_calls']} LLM calls, "
                              f"{u['input_tokens']}+{u['output_tokens']} tokens, {u['llm_ms']} ms, "
                              f"{'/'.join(e['providers'])})\n")


if __name__ == "__main__":
    main()