"""SQL-BERT: bert-base-uncased, masked-language-model pre-training on SQL, then 23-class intent fine-tuning.

Usage: python -m semantiguard.sqlbert mlm        (writes data/models/sqlbert-mlm)

The pre-training corpus is only SQL that can never become a dataset template: gretel statements without a
literal slot, plus the schema/insert statements in sql_context. So it cannot leak any test split.
Intent labels are weak labels assigned by the rules below, not human annotation.
"""
import argparse
import json
import os
import re
import time
from collections import Counter

import numpy as np
import pandas as pd
import torch
from torch import nn
from transformers import AutoModel, AutoModelForMaskedLM, AutoTokenizer, DataCollatorForLanguageModeling

from .data import FILES, RAW, fetch
from .normalize import normalize

BASE = "bert-base-uncased"
MLM_DIR = os.path.join("data", "models", "sqlbert-mlm")
ADDED_TOKENS = 847
MAX_LEN = 128
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

# 23 intents in the paper's five super-classes. The paper does not list the members; these are ours.
SUPER = {
    "retrieval": ("simple_select", "filtered_select", "join_select", "aggregate_select", "nested_select",
                  "plain_value"),
    "manipulation": ("insert", "update", "delete"),
    "schema": ("create", "alter", "drop"),
    "control": ("procedure_call", "transaction_or_permission"),
    "adversarial": ("union_injection", "boolean_blind", "time_delay", "schema_enumeration", "error_based",
                    "stacked_query", "auth_bypass", "stored_injection", "other_injection"),
}
INTENTS = tuple(name for names in SUPER.values() for name in names)
ADVERSARIAL = [INTENTS.index(name) for name in SUPER["adversarial"]]

ATTACK_RULES = (
    ("time_delay", r"sleep\s*\(|waitfor|benchmark\s*\(|pg_sleep|dbms_lock|randomblob|rlike sleep"),
    ("schema_enumeration", r"information_schema|sysobjects|syscolumns|sqlite_master|pg_catalog|all_tables|rdb\$"),
    ("error_based", r"extractvalue|updatexml|exp\s*\(|floor\s*\(\s*rand|cast\s*\(|convert\s*\(|utl_inaddr|ctxsys"),
    ("union_injection", r"\bunion\b"),
    ("stacked_query", r";\s*(select|insert|update|delete|drop|create|alter|exec|declare|shutdown|waitfor)"),
    ("auth_bypass", r"(admin|user|root)\W{0,4}(--|#)|['\"]\s*\)*\s*or\s"),
    ("boolean_blind", r"\b(and|or)\b.{0,40}?(=|<|>|like)"),
)


def intent(query: str, label: int) -> int:
    """Weak label. The dataset's 0/1 label decides the side; the rules only pick the sub-class."""
    text = normalize(query)
    if label:
        if re.match(r"(insert|update)\b", text):
            return INTENTS.index("stored_injection")
        name = next((name for name, rule in ATTACK_RULES if re.search(rule, text)), "other_injection")
        return INTENTS.index(name)
    first = (re.match(r"\(*\s*(\w+)", text) or [None, ""])[1]
    if first in ("select", "with") and re.search(r"\bfrom\b|^select\s+[\d@]", text):
        if re.search(r"\(\s*select", text):
            name = "nested_select"
        elif re.search(r"\bjoin\b", text):
            name = "join_select"
        elif re.search(r"\bgroup by\b|\b(count|sum|avg|min|max)\s*\(", text):
            name = "aggregate_select"
        else:
            name = "filtered_select" if re.search(r"\bwhere\b", text) else "simple_select"
    elif first == "insert" and " into " in text:
        name = "insert"
    elif first == "update" and " set " in text:
        name = "update"
    elif first == "delete" and " from " in text:
        name = "delete"
    elif first in ("create", "alter", "drop") and re.search(r"\b(table|view|index|database|procedure|column)\b", text):
        name = first
    elif first in ("exec", "execute", "call"):
        name = "procedure_call"
    elif first in ("begin", "commit", "rollback", "grant", "revoke", "savepoint"):
        name = "transaction_or_permission"
    else:
        name = "plain_value"
    return INTENTS.index(name)


def corpus():
    """SQL statements that data.py can never use as a template (see module docstring)."""
    fetch()
    frames = [pd.read_parquet(os.path.join(RAW, "gretel", name), columns=["sql", "sql_context"])
              for name in FILES["gretel"][1]]
    frame = pd.concat(frames)
    statements = set()
    for sql in frame["sql"]:
        sql = " ".join(str(sql).split())
        if not re.search(r"=\s*'[^']{1,40}'|[=<>]\s*\d+\b(?!['.-])", sql):
            statements.add(sql)
    for context in frame["sql_context"]:
        statements.update(s.strip() for s in " ".join(str(context).split()).split(";") if len(s.strip()) > 15)
    return sorted(normalize(s) for s in statements)


def extended_tokenizer(texts):
    """Add up to 847 frequent SQL words and operators that BERT's vocabulary lacks."""
    tokenizer = AutoTokenizer.from_pretrained(BASE)
    counts = Counter(w for text in texts for w in re.findall(r"[a-z_][a-z0-9_]{2,}|<=|>=|<>|!=|\|\||--|/\*", text))
    fixed = ["select", "union", "varchar", "nvarchar", "pg_sleep", "waitfor", "information_schema", "sysobjects",
             "xp_cmdshell", "extractvalue", "updatexml", "group_concat", "concat_ws", "load_file", "outfile"]
    new = [w for w in dict.fromkeys(fixed + [w for w, _ in counts.most_common(20000)])
           if w not in tokenizer.vocab][:ADDED_TOKENS]
    tokenizer.add_tokens(new)
    return tokenizer, len(new)


def batches(tokenizer, texts, size, order):
    for start in range(0, len(order), size):
        index = order[start:start + size]
        yield index, tokenizer([texts[i] for i in index], truncation=True, max_length=MAX_LEN, padding=True,
                               return_tensors="pt")


def optimiser(model, rate, steps):
    opt = torch.optim.AdamW(model.parameters(), lr=rate, weight_decay=0.01)
    warm = max(steps // 10, 1)
    plan = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: s / warm if s < warm else max(0.0, (steps - s) / max(steps - warm, 1)))
    return opt, plan


def pretrain(epochs=2, size=64, seed=0):
    torch.manual_seed(seed)
    texts = corpus()
    tokenizer, added = extended_tokenizer(texts)
    model = AutoModelForMaskedLM.from_pretrained(BASE)
    model.resize_token_embeddings(len(tokenizer))
    model.to(DEVICE).train()
    collate = DataCollatorForLanguageModeling(tokenizer, mlm_probability=0.15)
    steps = epochs * ((len(texts) + size - 1) // size)
    opt, plan = optimiser(model, 5e-5, steps)
    print(f"corpus {len(texts)} statements, {added} tokens added, {steps} steps on {DEVICE}", flush=True)
    start, done, losses = time.time(), 0, []
    for epoch in range(epochs):
        order = torch.randperm(len(texts)).tolist()
        for _, enc in batches(tokenizer, texts, size, order):
            masked = collate.torch_mask_tokens(enc["input_ids"].clone(),
                                               special_tokens_mask=special_mask(tokenizer, enc["input_ids"]))
            with torch.autocast(DEVICE, dtype=torch.bfloat16):
                loss = model(input_ids=masked[0].to(DEVICE), attention_mask=enc["attention_mask"].to(DEVICE),
                             labels=masked[1].to(DEVICE)).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            plan.step()
            opt.zero_grad()
            done += 1
            losses.append(loss.item())
            if done % 200 == 0:
                print(f"step {done}/{steps} loss {sum(losses[-200:]) / 200:.3f} {time.time() - start:.0f}s", flush=True)
    model.bert.save_pretrained(MLM_DIR) if hasattr(model, "bert") else model.base_model.save_pretrained(MLM_DIR)
    tokenizer.save_pretrained(MLM_DIR)
    with open(os.path.join(MLM_DIR, "training.json"), "w") as f:
        json.dump({"statements": len(texts), "added_tokens": added, "epochs": epochs, "seed": seed,
                   "first_loss": sum(losses[:200]) / len(losses[:200]),
                   "last_loss": sum(losses[-200:]) / len(losses[-200:]), "seconds": time.time() - start}, f, indent=2)


def special_mask(tokenizer, ids):
    return torch.isin(ids, torch.tensor(tokenizer.all_special_ids))


class IntentModel(nn.Module):
    def __init__(self, base):
        super().__init__()
        self.encoder = AutoModel.from_pretrained(base)
        self.project = nn.Linear(self.encoder.config.hidden_size, 128)
        self.head = nn.Linear(128, len(INTENTS))

    def forward(self, input_ids, attention_mask, **_):
        cls = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state[:, 0]
        embedding = torch.tanh(self.project(cls))
        return self.head(embedding), embedding


def train_intent(texts, labels, base=MLM_DIR, epochs=3, size=32, seed=0):
    """texts must already be normalised; labels are intent indices."""
    torch.manual_seed(seed)
    tokenizer = AutoTokenizer.from_pretrained(base)
    model = IntentModel(base).to(DEVICE).train()
    target = torch.tensor(list(labels))
    counts = torch.bincount(target, minlength=len(INTENTS)).float()
    weight = (counts.sum() / (counts + 1)).sqrt()
    weight[counts == 0] = 0
    loss_fn = nn.CrossEntropyLoss(weight=(weight / weight[counts > 0].mean()).to(DEVICE))
    steps = epochs * ((len(texts) + size - 1) // size)
    opt, plan = optimiser(model, 3e-5, steps)
    for _ in range(epochs):
        for index, enc in batches(tokenizer, texts, size, torch.randperm(len(texts)).tolist()):
            with torch.autocast(DEVICE, dtype=torch.bfloat16):
                logits, _ = model(**enc.to(DEVICE))
            loss = loss_fn(logits.float(), target[index].to(DEVICE))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            plan.step()
            opt.zero_grad()
    return model.eval(), tokenizer


def _window_chunks(ids, max_len=MAX_LEN, stride=MAX_LEN // 2):
    """Split a long token id sequence (without special tokens) into overlapping windows."""
    payload_len = max_len - 2
    if len(ids) <= payload_len:
        return [ids]
    step = max(1, min(stride, payload_len))
    chunks = []
    start = 0
    while start < len(ids):
        chunk = ids[start:start + payload_len]
        chunks.append(chunk)
        if start + payload_len >= len(ids):
            break
        start += step
    return chunks


@torch.no_grad()
def encode(model, tokenizer, texts, size=256, max_len=MAX_LEN):
    """(intent probabilities n x 23, projection n x 128).

    Statements longer than `max_len` tokens are scored with overlapping sliding windows
    and reduced by selecting the window with the highest adversarial probability mass,
    preventing attackers from hiding payloads past token 128.
    """
    texts = list(texts)
    if not texts:
        return np.zeros((0, len(INTENTS)), dtype=np.float32), np.zeros((0, 128), dtype=np.float32)

    cls_id = tokenizer.cls_token_id
    sep_id = tokenizer.sep_token_id
    pad_id = tokenizer.pad_token_id or 0
    payload_limit = max_len - 2

    # Build windows; fast path keeps 1 window per short text.
    all_windows = []
    owners = []
    raw_enc = tokenizer(texts, add_special_tokens=False, truncation=False)["input_ids"]
    for i, ids in enumerate(raw_enc):
        if len(ids) <= payload_limit:
            all_windows.append([cls_id, *ids, sep_id])
            owners.append(i)
        else:
            for chunk in _window_chunks(ids, max_len=max_len, stride=max_len // 2):
                all_windows.append([cls_id, *chunk, sep_id])
                owners.append(i)

    device = model.head.weight.device
    win_probs, win_embeds = [], []
    for start in range(0, len(all_windows), size):
        batch = all_windows[start:start + size]
        width = max(len(w) for w in batch)
        input_ids = torch.full((len(batch), width), pad_id, dtype=torch.long, device=device)
        attention_mask = torch.zeros((len(batch), width), dtype=torch.long, device=device)
        for r, w in enumerate(batch):
            length = len(w)
            input_ids[r, :length] = torch.tensor(w, dtype=torch.long, device=device)
            attention_mask[r, :length] = 1
        with torch.autocast(DEVICE, dtype=torch.bfloat16, enabled=DEVICE == "cuda"):
            logits, embedding = model(input_ids=input_ids, attention_mask=attention_mask)
        win_probs.append(logits.float().softmax(-1).cpu())
        win_embeds.append(embedding.float().cpu())

    probs_all = torch.cat(win_probs).numpy()
    embeds_all = torch.cat(win_embeds).numpy()

    if len(owners) == len(texts):
        return probs_all, embeds_all

    # Reduce overlapping windows per original query: pick the most adversarial window.
    adv_mass = probs_all[:, ADVERSARIAL].sum(axis=1)
    best_idx = np.full(len(texts), -1, dtype=np.int64)
    best_score = np.full(len(texts), -1.0, dtype=np.float32)
    for w_idx, owner in enumerate(owners):
        if adv_mass[w_idx] > best_score[owner]:
            best_score[owner] = adv_mass[w_idx]
            best_idx[owner] = w_idx
    return probs_all[best_idx], embeds_all[best_idx]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["mlm"])
    parser.add_argument("--epochs", type=int, default=2)
    args = parser.parse_args()
    assert len(INTENTS) == 23 and len(SUPER) == 5
    pretrain(args.epochs)
