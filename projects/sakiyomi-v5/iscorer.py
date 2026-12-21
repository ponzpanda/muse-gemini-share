"""IScorer unified score contract (v5, Gemini proposal adapted).

Deviation from Gemini draft: confidence=max(p,1-p) is NOT used.
Ties (delta==0) are losses; label is strict y_win(d)=I(d*delta>0).
Scorers emit p_up and p_down separately so tie mass is explicit:
p_up + p_down <= 1, remainder = p_tie.
"""
from dataclasses import dataclass, field, asdict
from typing import Protocol

@dataclass
class ScoreOutput:
    ts_utc: str
    model_id: str
    model_version: str
    horizon_sec: int  # 60 | 300
    p_up: float       # P(delta>0), calibrated
    p_down: float     # P(delta<0), calibrated; p_up+p_down<=1
    tier: str = "SHADOW"
    quantile_rank_session: float | None = None
    reason_codes: list = field(default_factory=list)

    @property
    def p_tie(self): return max(0.0, 1.0 - self.p_up - self.p_down)
    @property
    def direction(self):
        if self.p_up == self.p_down: return "NONE"
        return "UP" if self.p_up > self.p_down else "DOWN"
    @property
    def p_win(self):
        """Win prob of chosen direction under strict label (tie=loss)."""
        return max(self.p_up, self.p_down)
    def validate(self):
        assert self.horizon_sec in (60, 300)
        assert 0.0 <= self.p_up <= 1.0 and 0.0 <= self.p_down <= 1.0
        assert self.p_up + self.p_down <= 1.0 + 1e-9, "tie mass negative"
        return self
    def decide(self, min_p_win=0.56):
        self.validate()
        d = self.direction
        if d == "NONE" or self.p_win < min_p_win:
            return "HOLD"
        return "FIRE"
    def to_dict(self):
        d = asdict(self); d.update(p_tie=self.p_tie, direction=self.direction,
                                    p_win=self.p_win, decision=self.decide())
        return d

class IScorer(Protocol):
    model_id: str
    def score(self, ts_utc: str, features: dict) -> ScoreOutput: ...

class BaselineAdapter:
    """Existing production baseline (1m>=56% + 5m>=53% same dir + non-exhausted)
    expressed under IScorer. Recording/comparison only; firing unchanged."""
    model_id = "baseline_v417_adapter"
    def __init__(self, version="v4.17.5"): self.version = version
    def score(self, ts_utc, features):
        p1 = features["p1m_up"]; p5 = features["p5m_up"]
        # direction from 1m model; p_down excludes tie mass if supplied
        tie = features.get("p_tie_1m", 0.0)
        out = ScoreOutput(ts_utc, self.model_id, self.version, 60,
                          p_up=p1, p_down=max(0.0, 1.0 - p1 - tie),
                          tier="PROD_MAIN")
        agree = (p1 >= 0.5) == (p5 >= 0.5)
        strength = min(abs(p1-0.5), abs(p5-0.5))
        out.reason_codes = (["dir_agree"] if agree else ["dir_disagree"]) + \
                           (["non_exhausted"] if not features.get("exhausted") else ["exhausted"])
        # baseline firing rule preserved exactly as decision override check
        fire = agree and not features.get("exhausted") and \
               max(p1, 1-p1) >= 0.56 and max(p5, 1-p5) >= 0.53
        out.reason_codes.append("baseline_fire" if fire else "baseline_hold")
        out.quantile_rank_session = strength
        return out.validate()
