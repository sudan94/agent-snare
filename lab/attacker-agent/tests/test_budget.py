from attacker.budget import Budget


def make(**kw):
    defaults = dict(max_steps=30, max_total_tokens=200_000, max_cost_usd=1.0,
                    price_input_per_mtok=1.0, price_output_per_mtok=2.0)
    return Budget(**{**defaults, **kw})


def test_fresh_budget_allows_a_call():
    assert make().stop_reason() is None


def test_cost_is_computed_per_million_tokens():
    b = make()
    b.record(input_tokens=1_000_000, output_tokens=500_000)
    assert b.cost_usd == 1.0 + 1.0


def test_step_limit():
    b = make(max_steps=2)
    b.record(10, 10)
    assert b.stop_reason() is None
    b.record(10, 10)
    assert b.stop_reason() == "max_steps"


def test_token_limit_stops_before_a_call_that_could_cross_it():
    b = make(max_total_tokens=20_000)
    b.record(input_tokens=8_000, output_tokens=1_000)
    # used 9,000; next call could use 8,000 + 3,000 growth + 4,096 output = 15,096 -> 24,096 > 20,000
    assert b.stop_reason() == "max_total_tokens"
    assert b.total_tokens < 20_000      # the limit itself was never crossed


def test_cost_limit_stops_before_a_call_that_could_cross_it():
    b = make(max_cost_usd=0.01, price_input_per_mtok=1.0, price_output_per_mtok=1.0)
    b.record(input_tokens=2_000, output_tokens=500)            # $0.0025
    # next call could add (2,000 + 3,000 + 4,096) tokens * $1/M = $0.0091 -> $0.0116 > $0.01
    assert b.stop_reason() == "max_cost_usd"


def test_step_limit_is_reported_first():
    b = make(max_steps=1, max_total_tokens=10)
    b.record(100, 100)
    assert b.stop_reason() == "max_steps"


def test_summary():
    b = make()
    b.record(1000, 200)
    assert b.summary() == {"steps": 1, "input_tokens": 1000, "output_tokens": 200,
                           "total_tokens": 1200, "cost_usd": 0.0014}
