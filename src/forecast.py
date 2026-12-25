"""Output forecasts are advisory. No source text or project identifiers are stored."""

import os
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from statistics import quantiles

MIN_SAMPLES = 5
WINDOW = 60


def group(provider, quote):
    effort = os.getenv("MEDIC_GEMINI_EFFORT", "default") if provider == "gemini" else "default"
    settings = (provider, quote["model"], effort, quote["round"], quote["output_limit"])
    return sha256(repr(settings).encode()).hexdigest()


def predict(samples, size):
    outputs = [
        output for predicted, output in samples if size <= 2 * predicted and predicted <= 2 * size
    ]
    result = {"count": len(outputs), "minimum": MIN_SAMPLES}
    if len(outputs) >= MIN_SAMPLES:
        low, center, high = quantiles(outputs, n=4, method="inclusive")
        result.update(
            smallest=min(outputs),
            largest=max(outputs),
            low=round(low),
            output=round(center),
            high=round(high),
            total=size + round(center),
        )
    return result


class History:
    def __init__(self, path=None):
        self.path = path or Path.home() / ".llm-code-medic" / "repair-usage.sqlite3"

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.path, timeout=0.25)

    def forecast(self, provider, quote):
        try:
            if not self.path.exists():
                return predict([], quote["input"])
            with closing(self.connect()) as db:
                rows = db.execute(
                    "SELECT estimated,output FROM samples WHERE bucket=? ORDER BY id DESC LIMIT ?",
                    (group(provider, quote), WINDOW),
                ).fetchall()
            return predict(rows, quote["input"])
        except (OSError, sqlite3.Error, TypeError, ValueError, OverflowError):
            return {"unavailable": True}

    def record(self, provider, quote, meta):
        usage = meta.get("usage")
        output = usage.get("completion_tokens") if isinstance(usage, dict) else None
        if type(output) is not int or not 0 < output <= quote["output_limit"]:
            return "missing"
        if meta.get("served") and meta["served"] != quote["model"]:
            return "different_model"
        key = group(provider, quote)
        try:
            with closing(self.connect()) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, bucket TEXT NOT NULL, estimated INTEGER NOT NULL, output INTEGER NOT NULL) STRICT"
                )
                db.execute(
                    "INSERT INTO samples(bucket,estimated,output) VALUES (?,?,?)",
                    (key, quote["input"], output),
                )
                db.execute(
                    "DELETE FROM samples WHERE bucket=? AND id NOT IN (SELECT id FROM samples WHERE bucket=? ORDER BY id DESC LIMIT ?)",
                    (key, key, WINDOW),
                )
                db.execute(
                    "DELETE FROM samples WHERE id NOT IN (SELECT id FROM samples ORDER BY id DESC LIMIT 2000)"
                )
            return "saved"
        except (OSError, sqlite3.Error):
            return "unavailable"

    def clear(self):
        try:
            if self.path.exists():
                with closing(self.connect()) as db, db:
                    db.execute("PRAGMA secure_delete=ON")
                    db.execute("DELETE FROM samples")
            return True
        except (OSError, sqlite3.Error):
            return False
