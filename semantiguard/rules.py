"""Signature rules: the proxy's opt-in fallback and an evaluation baseline. Kept apart so serving does not
import the training stack."""
import re
from urllib.parse import unquote

import numpy as np

SIGNATURES = re.compile(
    r"union\s+(all\s+)?select|\b(or|and)\b\s+['\"]?(\w+)['\"]?\s*=\s*['\"]?\3\b|\bsleep\s*\(|pg_sleep|waitfor\s+delay|"
    r"benchmark\s*\(|information_schema|;\s*(drop|delete|insert|update|exec|shutdown)\b|extractvalue\s*\(|"
    r"updatexml\s*\(|xp_cmdshell|load_file\s*\(|into\s+(out|dump)file|['\"]\s*(or|and)\s|['\"]\s*(--|#)", re.I)


def signature_scores(queries):
    return np.array([float(bool(SIGNATURES.search(unquote(q)))) for q in queries])
