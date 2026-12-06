"""Built-in podcast styles. You can add your own in the app; they're saved in settings.

"recommend" is what picking the style sets in the app: length (minutes), number of hosts, music mood,
how the music is used and speaking speed. Custom styles remember the settings they were saved with."""

BUILTIN_STYLES = [
    {
        "id": "educational",
        "recommend": {"minutes": 12, "hosts": 2, "music": "lofi", "music_use": "both", "speed": 1.0},
        "name": "Educational: curious friends",
        "hosts": 2,
        "instructions": (
            "An educational show. Host A is a warm expert who explains; Host B is a smart, curious "
            "beginner who asks the questions the listener is thinking. Start simple, then add layers. "
            "Introduce every technical term with a plain-words explanation right away. Use one concrete "
            "everyday analogy for each big idea, then the real explanation, then a short practical example. "
            "Recap the key points at the end of each section and finish with 3 takeaways."
        ),
    },
    {
        "id": "eli5",
        "recommend": {"minutes": 8, "hosts": 2, "music": "playful", "music_use": "both", "speed": 0.95},
        "name": "Explain like I'm 12",
        "hosts": 2,
        "instructions": (
            "Very simple language, short sentences, lots of vivid analogies from everyday life (kitchens, "
            "sports, games, school). No jargon unless it's explained instantly. Playful and encouraging. "
            "Host B occasionally gets something wrong and Host A gently corrects it."
        ),
    },
    {
        "id": "deepdive",
        "recommend": {"minutes": 25, "hosts": 2, "music": "ambient", "music_use": "background", "speed": 1.0},
        "name": "Deep dive",
        "hosts": 2,
        "instructions": (
            "Two knowledgeable hosts dig into the details, history, open questions and disagreements. "
            "Precise, nuanced, still conversational. Cite where ideas come from (people, papers, events) "
            "when the material supports it. Don't oversimplify; do explain clearly."
        ),
    },
    {
        "id": "story",
        "recommend": {"minutes": 15, "hosts": 2, "music": "cinematic", "music_use": "both", "speed": 0.95},
        "name": "Storytelling",
        "hosts": 2,
        "instructions": (
            "Tell it as a story: open with a vivid scene or a puzzle, follow people and moments, build "
            "tension, and reveal the ideas as the story unfolds. Narrative podcast feel, like a radio documentary."
        ),
    },
    {
        "id": "interview",
        "recommend": {"minutes": 20, "hosts": 2, "music": "jazz", "music_use": "breaks", "speed": 1.0},
        "name": "Interview with an expert",
        "hosts": 2,
        "instructions": (
            "Host A is an interviewer; Host B is a guest expert on the topic. The interviewer asks sharp, "
            "well-ordered questions and follow-ups; the expert answers with stories, examples and clear explanations."
        ),
    },
    {
        "id": "briefing",
        "recommend": {"minutes": 5, "hosts": 1, "music": "news", "music_use": "breaks", "speed": 1.1},
        "name": "Quick briefing",
        "hosts": 1,
        "instructions": (
            "A crisp, upbeat solo briefing. Lead with the single most important point, then the essentials "
            "in order of importance. No filler. End with 'the one thing to remember'."
        ),
    },
    {
        "id": "lecture",
        "recommend": {"minutes": 15, "hosts": 1, "music": "calm", "music_use": "background", "speed": 1.0},
        "name": "Solo lecture",
        "hosts": 1,
        "instructions": (
            "One friendly teacher giving a clear, well-structured spoken lesson. Signpost the structure "
            "('first...', 'now the key idea...'), use analogies and examples, and recap at the end."
        ),
    },
]
