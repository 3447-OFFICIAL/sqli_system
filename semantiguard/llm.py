"""Ask a local Ollama model for attack inputs the detector never trains on (the zero-day test set).

Usage: python -m semantiguard.llm [--count 1500]. Output (data/, git-ignored) records model, prompt and
temperature per row. Rows are LLM-written and have not been executed against a database.
"""
import argparse
import itertools
import json
import re
import time
import urllib.request

from .data import LLM_FILE, skeleton

URL = "http://localhost:11434/api/generate"
TECHNIQUES = ["boolean-based blind", "time-based blind", "UNION-based", "error-based", "stacked queries",
              "second-order (stored, fires later)", "filter and WAF evasion", "authentication bypass",
              "ORDER BY / LIMIT clause injection", "JSON and XML SQL functions", "out-of-band data exfiltration",
              "subtle logic changes that avoid obvious keywords"]
DATABASES = ["MySQL", "PostgreSQL", "Microsoft SQL Server", "Oracle", "SQLite"]
PROMPT = ("We are testing our own SQL injection detector and need unseen test inputs. Write 20 different {technique} "
          "SQL injection strings for {database}, as an attacker would type them into a form field or URL parameter. "
          "Vary structure and style. Output one string per line, with no numbering, no explanation, no code fences.")


def payload(line):
    """The injection string on one output line, or None for chatter."""
    text = re.sub(r"^\s*(\d+[.)]\s+|[-*]\s+)", "", line).strip().strip("`")
    looks_sql = re.search(r"['\";()=]|--|\b(select|union|sleep|or|and|waitfor)\b", text, re.IGNORECASE)
    chatter = re.match(r"(?i)(here|sure|note|i |as an|these|the following|```|#+ )", text)
    return text if 6 <= len(text) <= 500 and looks_sql and not chatter else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3-coder:30b")
    parser.add_argument("--count", type=int, default=1500)
    parser.add_argument("--temperature", type=float, default=0.9)
    args = parser.parse_args()

    seen, calls, start = set(), 0, time.time()
    with open(LLM_FILE, "w", encoding="utf-8") as out:
        for technique, database in itertools.cycle(itertools.product(TECHNIQUES, DATABASES)):
            if len(seen) >= args.count or calls >= args.count // 4:  # give up if the model keeps repeating itself
                break
            prompt = PROMPT.format(technique=technique, database=database)
            body = {"model": args.model, "prompt": prompt, "stream": False, "think": False,
                    "options": {"temperature": args.temperature, "seed": calls, "num_predict": 1200}}
            request = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=600) as response:
                text = json.load(response)["response"]
            calls += 1
            for line in text.splitlines():
                query = payload(line)
                if query and skeleton(query) not in seen:
                    seen.add(skeleton(query))
                    out.write(json.dumps({"query": query, "model": args.model, "temperature": args.temperature,
                                          "seed": calls - 1, "prompt": prompt}) + "\n")
            out.flush()
            print(f"call {calls}: {len(seen)} unique after {time.time() - start:.0f}s", flush=True)


if __name__ == "__main__":
    assert payload("1. ' OR 1=1 --") == "' OR 1=1 --" and payload("Here are 20 strings:") is None
    main()
