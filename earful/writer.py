"""Writes the podcast script: first an outline, then each section as dialogue."""
from __future__ import annotations

from typing import Callable

from .llm import LLM

WORDS_PER_MINUTE = 150  # natural speaking pace
TONES = {"neutral", "excited", "curious", "amused", "surprised", "warm", "thoughtful", "serious"}


def _show_brief(req: dict) -> str:
    hosts = req["hosts"]
    if len(hosts) == 1:
        cast = f"One host, named {hosts[0]['name']} (speaker id \"A\"). It is a solo show."
    else:
        cast = (
            f"Two hosts: {hosts[0]['name']} (speaker id \"A\") and {hosts[1]['name']} (speaker id \"B\"). "
            "They talk naturally, by name now and then, building on each other."
        )
    language = req.get("language") or "English"
    if language == "Persian":
        language = ("Persian (Farsi), in natural, warm, modern spoken Persian, the way people really talk on "
                    "a good Persian podcast (conversational but clear, not stiff written Persian). Use Persian "
                    "script only; write numbers as Persian words")
    project = ""
    if req.get("project_instructions"):
        project = f"PROJECT INSTRUCTIONS (apply to every episode in this project):\n{req['project_instructions']}\n\n"
    return (
        f"{project}"
        f"SHOW STYLE:\n{req['style_instructions']}\n\n"
        f"EXTRA WISHES FROM THE LISTENER:\n{req.get('extra') or '(none)'}\n\n"
        f"CAST: {cast}\n"
        f"LANGUAGE: Write everything in {language}.\n"
        f"LENGTH: about {req['minutes']} minutes in total (~{req['minutes'] * WORDS_PER_MINUTE} spoken words)."
    )


SPOKEN_RULES = """Write for the EAR, not the page:
- Plain spoken sentences. No markdown, no bullet points, no emojis, no stage directions, no sound effects.
- Spell out symbols and numbers the way a person says them (e.g. "two to the power of ten", "about 40 percent").
- Avoid hard-to-pronounce strings (URLs, code, long formulas); describe them instead.
- Sound like real people having a good time: genuine reactions ("Oh wow!", "Hmm...", "Wait, really?", "Ha! Exactly."),
  quick back-and-forth, the occasional short interruption or "Right, right." Keep them natural, not every line.
- The voices act on punctuation, so use it to direct the delivery: "!" for energy and surprise, "?" for real questions,
  "..." for a thoughtful pause or trailing off, commas for breathing room, an em dash for a sudden turn.
- Vary the rhythm: mix very short turns (one to five words) with longer explanations of up to five sentences.
- Be accurate. If the source material is given, stay faithful to it; don't invent facts, numbers or quotes."""


def _breaks_on(req: dict) -> bool:
    return (req.get("music") or "off") != "off" and (req.get("music_use") or "both") in ("breaks", "both")


def write_outline(llm: LLM, req: dict, source_text: str) -> dict:
    system = (
        "You are the head writer of a top-quality podcast. You plan episodes that are clear, "
        "engaging and accurate. You always reply with JSON only."
    )
    material = f"SOURCE MATERIAL:\n{source_text}\n\n" if source_text else ""
    sections = max(2, min(8, round(req["minutes"] / 3)))
    user = (
        f"{_show_brief(req)}\n\nTOPIC / REQUEST:\n{req['topic'] or 'Explain the source material.'}\n\n{material}"
        f"Plan this episode as {sections} sections (the first opens the show, the last closes it). "
        "Reply with JSON in exactly this shape:\n"
        '{"title": "catchy episode title", "summary": "one-sentence description", '
        '"sections": [{"heading": "...", "goal": "what the listener should understand after it", '
        '"points": ["key point", "..."], "minutes": 3}]}\n'
        f"The section minutes must add up to about {req['minutes']}."
    )
    from .llm import find_list

    outline = llm.chat_json(system, user, max_tokens=4000)
    outline["sections"] = find_list(outline, "sections", ("title", "points", "minutes"))
    if not outline["sections"]:
        raise ValueError("The LLM returned an outline without sections. Try again or try another model.")
    return outline


def write_section(llm: LLM, req: dict, source_text: str, outline: dict, index: int, previous_lines: list[dict]) -> list[dict]:
    sections = outline["sections"]
    section = sections[index]
    is_first, is_last = index == 0, index == len(sections) - 1
    plan = "\n".join(f"{i + 1}. {s.get('heading', '')}" for i, s in enumerate(sections))
    position = []
    if is_first:
        position.append(f"This is the OPENING: welcome the listener to the show, introduce the episode \"{outline.get('title', '')}\" and why it matters, then begin.")
    if is_last:
        position.append("This is the CLOSING section: wrap up with a short recap and takeaways, then say goodbye warmly.")
    if not is_first and not is_last:
        position.append("This is a MIDDLE section: continue straight on from where the conversation left off. No new welcome, no goodbye.")
    recent = "\n".join(f"{l['speaker']}: {l['text']}" for l in previous_lines[-6:]) or "(the show is just starting)"
    material = f"SOURCE MATERIAL:\n{source_text}\n\n" if source_text else ""
    speakers = '"A"' if len(req["hosts"]) == 1 else '"A" or "B"'
    minutes = float(section.get("minutes") or req["minutes"] / len(sections))
    system = (
        "You are a brilliant podcast scriptwriter. You write lively, natural, accurate spoken dialogue. "
        "You always reply with JSON only."
    )
    user = (
        f"{_show_brief(req)}\n\n{SPOKEN_RULES}\n\n{material}"
        f"EPISODE: {outline.get('title', '')}\nFULL PLAN:\n{plan}\n\n"
        f"WRITE SECTION {index + 1}: {section.get('heading', '')}\n"
        f"Goal: {section.get('goal', '')}\nPoints to cover: {'; '.join(section.get('points', []))}\n"
        f"{' '.join(position)}\n"
        f"Length: about {round(minutes * WORDS_PER_MINUTE)} words.\n\n"
        f"THE LAST LINES SO FAR (continue naturally from here, don't repeat them):\n{recent}\n\n"
        'Give every line a "tone" that says how it should be delivered, one of: '
        'neutral, excited, curious, amused, surprised, warm, thoughtful, serious.\n'
        'Reply with JSON: {"lines": [{"speaker": ' + speakers + ', "tone": "curious", "text": "..."}]}'
    )
    if _breaks_on(req):
        user += (
            '\nMUSIC BREAKS: this show cuts to short music breaks, like a stylish radio show. Mark a line with '
            '"break_before": true when a few seconds of music should play just before it: typically after the opening, '
            'between big topics and before the wrap-up. Follow any wishes from the listener about music breaks '
            '(how many, where). The line before a break can lead into it and the line after can come back from it, '
            'briefly and naturally ("After a quick break, let\'s get into...", "Okay, we\'re back."), but not every time.'
        )
    from .llm import find_list

    data = llm.chat_json(system, user, max_tokens=8000)
    lines = []
    valid = {"A"} if len(req["hosts"]) == 1 else {"A", "B"}
    for line in find_list(data, "lines", ("speaker", "text")):
        if not isinstance(line, dict):
            continue
        speaker = str(line.get("speaker", "A")).strip().upper()[:1]
        text = str(line.get("text", "")).strip()
        tone = str(line.get("tone", "neutral")).strip().lower()
        if text:
            item = {"speaker": speaker if speaker in valid else "A", "text": text,
                    "tone": tone if tone in TONES else "neutral", "section": index}
            if _breaks_on(req) and line.get("break_before") is True:
                item["break_before"] = True
            lines.append(item)
    if not lines:
        raise ValueError(f"The LLM wrote an empty section {index + 1}. Try again or try another model.")
    return lines


def write_script(llm: LLM, req: dict, source_text: str, progress: Callable[[float, str], None]) -> dict:
    progress(0.02, "Planning the episode…")
    outline = write_outline(llm, req, source_text)
    lines: list[dict] = []
    n = len(outline["sections"])
    for i in range(n):
        progress(0.05 + 0.4 * i / n, f"Writing section {i + 1} of {n}: {outline['sections'][i].get('heading', '')}")
        lines.extend(write_section(llm, req, source_text, outline, i, lines))
    return {"title": outline.get("title") or "Untitled episode", "summary": outline.get("summary", ""), "outline": outline, "lines": lines}
