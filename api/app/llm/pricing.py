"""USD per million tokens, used for cost-per-case reporting. Verify before final eval run."""

PRICES_PER_MTOK = {
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10},
}


def cost_usd(model_id: str, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0) -> float:
    p = PRICES_PER_MTOK.get(model_id)
    if p is None:  # FakeLLM / offline stand-in: no billable tokens
        return 0.0
    return (input_tokens * p["input"] + output_tokens * p["output"] + cache_read_tokens * p["cache_read"]) / 1_000_000
