"""Local API for one explicitly bound workspace."""

import os
import secrets
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from src.engine import diagnose, repair
from src.forecast import History

app = FastAPI(title="LLM Code Medic", version="7.12.0")
busy = threading.Lock()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error_message: str = Field(max_length=6000)
    focus: str = ""
    variant: Literal["lexical", "imports", "graph", "focused", "symptom"] = "focused"
    budget: int = Field(default=12000, ge=1, le=48000)


class Request(Query):
    provider: Literal["deepseek", "gemini"]
    trusted: Literal[True]
    send_code: Literal[True]
    fit_context: bool = False
    reserve_retry: bool = False
    token_budget: int = Field(default=0, ge=0, strict=True)
    attempts: Literal[1, 2] = 1
    repeat: bool = False
    combine: bool = False


def workspace(token):
    key = os.getenv("MEDIC_TOKEN")
    root = os.getenv("MEDIC_ROOT")
    if not key or not root or not secrets.compare_digest(token.encode(), key.encode()):
        raise HTTPException(403, "需要配置项目目录和会话令牌")
    return Path(root)


@app.get("/health")
def health():
    return {"status": "ok"}


def run(fn, *args, **kwargs):
    if not busy.acquire(False):
        raise HTTPException(409, "任务执行中")
    try:
        return fn(*args, **kwargs)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        busy.release()


@app.post("/diagnose")
def locate(query: Query, x_medic_token: str = Header("")):
    return run(
        diagnose,
        workspace(x_medic_token),
        query.error_message,
        query.variant,
        query.focus,
        query.budget,
    )


@app.post("/repair")
def fix(query: Request, x_medic_token: str = Header("")):
    return run(
        repair,
        workspace(x_medic_token),
        query.error_message,
        trusted=True,
        provider=query.provider,
        variant=query.variant,
        budget=query.budget,
        focus=query.focus,
        attempts=query.attempts,
        token_budget=query.token_budget,
        usage_history=History() if os.getenv("MEDIC_USAGE_HISTORY") == "1" else None,
        fit_context=query.fit_context,
        reserve_retry=query.reserve_retry,
        repeat=query.repeat,
        combine=query.combine,
    )
