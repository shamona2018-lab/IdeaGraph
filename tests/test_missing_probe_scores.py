"""Swarm ideas carry probe_scores=None; the dashboards must still render."""
import analytics


IDEAS = [{"title": "swarm idea", "probe_scores": None, "quality_score": 0.6},
         {"title": "pipeline idea", "probe_scores": {"code": 0.2, "novelty": 0.9}}]


def test_probe_failure_chart_accepts_none_scores():
    if not analytics.HAS_PLOTLY:
        return
    fig = analytics.build_probe_failure_chart(IDEAS)
    assert fig is not None

