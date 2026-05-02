#!/usr/bin/env python3
"""
Interactive terminal chat with the HVAC RAG API.

Usage:
    python scripts/chat.py

Append "explain" to any question to see the route and SQL used:
    > how many open work orders? explain
"""
import json
import sys
import urllib.error
import urllib.request

API_URL = "http://localhost:8000/query"


def query(question: str, explain: bool) -> dict:
    payload = json.dumps({"query": question, "explain": explain}).encode()
    req = urllib.request.Request(
        API_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def main() -> None:
    print("HVAC RAG chat — type 'exit' or 'quit' to stop, append 'explain' for debug info.")
    print()

    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not line:
            continue

        if line.lower() in ("exit", "quit"):
            break

        explain = line.lower().endswith(" explain")
        question = line[:-8].rstrip() if explain else line

        if not question:
            continue

        try:
            result = query(question, explain)
        except urllib.error.URLError as exc:
            print(f"[connection error] Could not reach {API_URL}: {exc.reason}")
            continue
        except Exception as exc:
            print(f"[error] {exc}")
            continue

        print()
        print(result.get("answer", "(no answer)"))

        if explain:
            route = result.get("route_used", "?")
            sql = result.get("sql_query") or ""
            print()
            print(f"  route : {route}")
            if sql:
                print(f"  sql   : {sql}")

        error = result.get("error")
        if error:
            print()
            print(f"  [api error] {error}")

        print()


if __name__ == "__main__":
    main()
