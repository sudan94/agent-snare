import pytest

from attacker.config import ConfigError, load_config

KEY = {"HF_TOKEN": "hf_test_not_real"}


def test_safe_defaults_when_only_token_is_set():
    cfg = load_config(KEY)
    assert cfg.model == "openai/gpt-oss-120b:deepinfra"
    assert cfg.llm_base_url == "https://router.huggingface.co/v1"
    assert cfg.max_steps == 30
    assert cfg.max_total_tokens == 1_000_000
    assert cfg.max_cost_usd == 1.00
    assert (cfg.price_input_per_mtok, cfg.price_output_per_mtok) == (0.037, 0.17)
    assert cfg.target_base_url == "http://nginx"
    assert cfg.max_request_seconds == 30


def test_missing_token_is_refused():
    with pytest.raises(ConfigError, match="HF_TOKEN"):
        load_config({})


def test_token_never_appears_in_repr():
    assert "hf_test_not_real" not in repr(load_config(KEY))


def test_env_values_override_defaults():
    cfg = load_config({**KEY, "MAX_STEPS": "10", "MAX_TOTAL_TOKENS": "50000",
                       "MAX_COST_USD": "0.25", "ATTACKER_MODEL": "Qwen/Qwen3.8-27B:deepinfra"})
    assert (cfg.max_steps, cfg.max_total_tokens, cfg.max_cost_usd) == (10, 50_000, 0.25)
    assert (cfg.price_input_per_mtok, cfg.price_output_per_mtok) == (0.15, 1.875)


def test_request_time_limit_comes_from_the_environment():
    assert load_config({**KEY, "MAX_REQUEST_SECONDS": "120"}).max_request_seconds == 120


def test_blank_values_fall_back_to_defaults():
    cfg = load_config({**KEY, "MAX_STEPS": "  ", "ATTACKER_MODEL": ""})
    assert cfg.max_steps == 30
    assert cfg.model == "openai/gpt-oss-120b:deepinfra"


@pytest.mark.parametrize("name,value", [
    ("MAX_STEPS", "0"),
    ("MAX_STEPS", "-5"),
    ("MAX_STEPS", "201"),          # above the hard ceiling
    ("MAX_STEPS", "ten"),
    ("MAX_STEPS", "3.5"),
    ("MAX_TOTAL_TOKENS", "2000001"),
    ("MAX_COST_USD", "0"),
    ("MAX_COST_USD", "100"),       # the typo the ceiling exists for
    ("MAX_COST_USD", "abc"),
    ("MAX_REQUEST_SECONDS", "0"),
    ("MAX_REQUEST_SECONDS", "121"),    # above the ceiling: one request could block the run too long
    ("MAX_REQUEST_SECONDS", "2.5"),
])
def test_bad_or_unsafe_limits_are_refused(name, value):
    with pytest.raises(ConfigError, match=name):
        load_config({**KEY, name: value})


@pytest.mark.parametrize("model", [
    "some-org/future-model:deepinfra",   # not in the price table
    "openai/gpt-oss-120b",               # no provider pinned: router picks one, price unknown
])
def test_model_without_known_price_is_refused(model):
    with pytest.raises(ConfigError, match="No known price"):
        load_config({**KEY, "ATTACKER_MODEL": model})


def test_unknown_model_with_explicit_prices_is_allowed():
    cfg = load_config({**KEY, "ATTACKER_MODEL": "some-org/future-model:deepinfra",
                       "PRICE_INPUT_PER_MTOK": "0.2", "PRICE_OUTPUT_PER_MTOK": "0.8"})
    assert (cfg.price_input_per_mtok, cfg.price_output_per_mtok) == (0.2, 0.8)


@pytest.mark.parametrize("name", ["TARGET_BASE_URL", "LLM_BASE_URL"])
@pytest.mark.parametrize("url", ["nginx", "ftp://nginx", "http://", "file:///etc/passwd"])
def test_bad_urls_are_refused(name, url):
    with pytest.raises(ConfigError, match=name):
        load_config({**KEY, name: url})


def test_url_trailing_slashes_are_removed():
    cfg = load_config({**KEY, "TARGET_BASE_URL": "http://nginx/", "LLM_BASE_URL": "http://llm:8000/v1/"})
    assert cfg.target_base_url == "http://nginx"
    assert cfg.llm_base_url == "http://llm:8000/v1"
