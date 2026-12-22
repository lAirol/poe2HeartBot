from heartwell.decision import DecisionEngine
from heartwell.models import CraftContext, Modifier, OfferedModifier


def offer(score: float, value: float = 10, confidence: float = 1.0):
    mod = Modifier(1, "Prefix", "Gain (5-10)% Damage", 5, 10, market_score=score)
    return OfferedModifier(mod, value, confidence, "Gain 10% Damage")


def test_prefers_higher_market_prior_and_roll():
    winner = DecisionEngine().choose([offer(2), offer(8)], CraftContext())
    assert winner.offer.modifier.market_score == 8


def test_low_confidence_is_penalized():
    engine = DecisionEngine()
    assert (
        engine.score(offer(5, confidence=1), CraftContext()).score
        > engine.score(offer(5, confidence=0.2), CraftContext()).score
    )
