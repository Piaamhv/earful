"""Core logic that works without network: reading the AI writer's JSON, songs, costs."""
import numpy as np

from earful import costs, songmap
from earful.llm import find_list, parse_json


def test_parse_json_tolerates_fences_and_chatter():
    assert parse_json('Sure!\n```json\n{"a": 1}\n```\nEnjoy') == {"a": 1}
    assert parse_json("<think>hmm</think>[1, 2]") == {"items": [1, 2]}


def test_find_list_finds_renamed_or_nested_scenes():
    scenes = [{"narration": "x", "image_prompt": "y"}]
    assert find_list({"scenes": scenes}, "scenes", ("narration",)) == scenes
    assert find_list({"storyboard": {"Scenes": scenes}}, "scenes", ("narration",)) == scenes
    assert find_list({"items": scenes}, "scenes", ("narration",)) == scenes
    assert find_list({"title": "t"}, "scenes", ("narration",)) == []


def test_group_phrases_covers_the_whole_song():
    phrases = [(i * 4.0, i * 4.0 + 4.0) for i in range(20)]
    units = songmap.group(phrases, 6)
    assert len(units) == 6 and units[0][0] == 0.0 and units[-1][1] == 80.0
    assert all(a < b for a, b in units) and all(units[i][1] == units[i + 1][0] for i in range(5))


def test_costs_summary():
    costs.begin()
    costs.writer("openai", "OpenAI", "gpt-4o-mini", 1000, 500)
    costs.clip("higgsfield", "Higgsfield", "some-unknown-model", 5)
    run = costs.summarize(costs.end(), "Test")
    assert run["total_usd"] > 0 and run["complete"] is False  # the clip's price is unknown


def test_music_is_clean():
    from earful import music

    x = music.render(6, "cinematic", 24000, 1)
    assert np.isfinite(x).all() and 0.15 < float(np.sqrt(np.mean(x ** 2))) < 0.25
