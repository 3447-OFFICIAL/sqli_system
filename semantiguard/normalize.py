"""Query normalisation from the paper: decode encodings, strip cosmetic obfuscation, canonicalise."""
import re
import unicodedata
from urllib.parse import unquote


def normalize(query: str) -> str:
    text = str(query)
    for _ in range(3):  # double / triple URL encoding
        decoded = unquote(text)
        if decoded == text:
            break
        text = decoded
    text = unicodedata.normalize("NFKC", text).replace("\x00", "")
    text = re.sub(r"/\*!\d*(.*?)\*/", r" \1 ", text, flags=re.DOTALL)  # MySQL executable comments run
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    return re.sub(r"\s+", " ", text).strip().lower()
