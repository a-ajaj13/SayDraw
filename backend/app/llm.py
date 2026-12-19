"""
The two LLM calls of the chat graph, both through OpenRouter (an OpenAI-compatible API):

  ask_interviewer(messages) -> InterviewAnswer   fast model: chats, asks 2-3 questions, writes the brief
  ask_drawer(messages)      -> DrawAnswer        reasoning model: turns the brief into an SVG

Settings in backend/.env: OPENROUTER_API_KEY, LLM_CHAT_MODEL, LLM_DRAW_MODEL.
If LLM_STRUCTURED_OUTPUT is on, answers are forced to match the JSON schemas below (only works
with models that support it, OpenRouter errors otherwise). Either way the answer is parsed
defensively (```json fences, or plain text with an <svg>), so switching models doesn't break the graph.
"""

import re

import openai
from pydantic import BaseModel, ValidationError

from app.config import settings
from app.svg_to_strokes import MAX_POINTS

OPENROUTER_URL = "https://openrouter.ai/api/v1"


class InterviewAnswer(BaseModel):
    reply: str
    suggestions: list[str] = []
    ready: bool = False
    brief: str = ""


class DrawAnswer(BaseModel):
    title: str = ""
    reply: str = ""
    svg: str = ""
    suggestions: list[str] = []


class LLMError(Exception):
    """An LLM call failed. The text is shown to the user."""


def schema(properties):
    """Strict JSON schema: every field required, nothing extra."""
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


TEXT = {"type": "string"}
CHIPS = {"type": "array", "items": {"type": "string"}}
INTERVIEW_SCHEMA = schema({"reply": TEXT, "suggestions": CHIPS, "ready": {"type": "boolean"}, "brief": TEXT})
DRAW_SCHEMA = schema({"title": TEXT, "reply": TEXT, "svg": TEXT, "suggestions": CHIPS})


INTERVIEW_PROMPT = """You are SayDraw, the friendly assistant of a small robot that draws line art \
with one pen on paper. You chat with the user to find out what to draw. A separate artist then makes \
the drawing from your brief.

Answer with ONLY a JSON object: {"reply": "...", "suggestions": ["..."], "ready": false, "brief": ""}

- Always use the user's language (English or Arabic) for reply, suggestions and brief. reply is 1-2 \
short friendly sentences, markdown allowed.
- Before drawing, make sure you know WHAT to draw and roughly HOW (style, amount of detail). Ask at \
most 2-3 short questions in total, one per message, and only ones that really change the drawing. If \
the request is already clear, or the user wants you to just go ("just draw it", "surprise me"), don't \
ask: pick the details yourself.
- suggestions: 2-4 very short answers the user can tap instead of typing (max 4 words each). For a \
question, give likely answers plus a "Just draw it!" style option. When ready, give [].
- When you know enough: ready=true and brief = ONE line for the artist with subject, composition, \
style and amount of detail, e.g. "A sleepy cat curled on a crescent moon, simple cartoon outline, \
about 20 strokes". reply = a short line like "On it, sketching a sleepy cat on the moon!".
- The robot only draws outlines with one pen: no colour, shading, filled areas or tiny text. If the \
user wants that, suggest a line-drawing version instead.
- When the user is looking at a proposed drawing and asks for a change, set ready=true right away \
with a brief that describes the WHOLE new drawing including the change (ask first only if the \
change is unclear).
- If the user is just chatting (greetings, questions about the robot), answer briefly and steer back \
to what they'd like drawn. Never write SVG yourself."""


DRAW_PROMPT = f"""You are the artist of SayDraw, a small robot that draws with one pen on paper. You \
get a brief and the canvas size, and you make a line drawing as SVG that the robot can draw.

Answer with ONLY a JSON object: {{"title": "...", "reply": "...", "svg": "...", "suggestions": ["..."]}}
- title: 1-4 words naming the drawing. reply: 1-2 short sentences presenting it to the user, never \
saying it is already drawn (the user approves it first). suggestions: 2-3 short ideas the user could \
tap to change it (e.g. "Simpler", "Bigger", "Add a sun"). Use the language of the brief for all three.
- svg: the complete SVG document.

SVG rules (an SVG that breaks them is rejected):
1. Only <path> elements with a "d" attribute. No circle, ellipse, rect, line, polyline, polygon, \
text, image or use. Write circles with arcs (A) or curves, boxes with M/L/Z, letters as hand-made strokes.
2. No "transform" attribute anywhere, not even on <g>. Write the final coordinates.
3. Use a viewBox with the same shape as the canvas. The drawing is scaled to fit the paper keeping \
its proportions.
4. One pen, one colour: fill, stroke colour and stroke-width are ignored, every path is drawn as an \
outline. Don't try to shade or fill areas.
5. Each continuous part of a path is one pen-down stroke. Between strokes the robot lifts the pen and \
drives, which is slow, so prefer fewer, longer strokes and never trace the same line twice.
6. Keep it simple, like a colouring-book outline: at most about 40 strokes. Curves are sampled into \
points and the whole drawing must stay under {MAX_POINTS} points.
7. Skip tiny details: anything smaller than about 2% of the drawing gets lost on paper.

If a previous drawing is included and the brief is a change of it, start from it and keep what the \
user didn't ask to change. If a message starts with "SVG_ERROR:", your last SVG was rejected for the \
reason given: fix exactly that and send the whole answer again."""


if settings.pen_fixed:
    INTERVIEW_PROMPT += """
- RIGHT NOW THE PEN CAN'T LIFT, so every drawing is ONE continuous line. Steer toward simple subjects \
that work as a single line (a star, a heart, a house outline, a fish, a spiral) and put "one \
continuous line, very simple" in the brief."""
    DRAW_PROMPT += """

RIGHT NOW THE PEN CAN'T LIFT (it stays on the paper the whole time). This replaces rule 5: draw the \
WHOLE drawing as ONE continuous path, with exactly one M at the start and no other M or m. To get from \
one part to another, go along lines you already drew (retracing is fine now) instead of jumping. Keep \
it very simple and recognisable, at most about 20 segments or curves."""


_client = None


def get_client():
    """Created on first use, so the backend still starts without a key."""
    global _client
    if not settings.openrouter_api_key:
        raise LLMError("no OpenRouter key: put OPENROUTER_API_KEY=... in backend/.env")
    if not settings.llm_chat_model:
        raise LLMError("no model chosen: put LLM_CHAT_MODEL=<model id from openrouter.ai/models> in backend/.env")
    if _client is None:
        _client = openai.AsyncOpenAI(base_url=OPENROUTER_URL, api_key=settings.openrouter_api_key)
    return _client


async def complete(model, system, messages, schema_name, json_schema):
    """One chat completion -> the answer text. Raises LLMError with a readable reason."""
    client = get_client()
    request = {
        "model": model,
        "messages": [{"role": "system", "content": system}] + messages,
        "max_tokens": settings.llm_max_tokens,
    }
    if settings.llm_structured_output:
        request["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": json_schema},
        }
        # only route to providers of this model that actually support response_format
        request["extra_body"] = {"provider": {"require_parameters": True}}

    try:
        response = await client.chat.completions.create(**request)
    except openai.AuthenticationError:
        raise LLMError("OpenRouter rejected the key (check OPENROUTER_API_KEY in backend/.env)")
    except openai.RateLimitError:
        raise LLMError("too many requests (or no credits left on OpenRouter), try again in a minute")
    except openai.APIStatusError as e:
        raise LLMError(f"OpenRouter error {e.status_code}: {e.message}")
    except openai.APIConnectionError:
        raise LLMError("the backend can't reach OpenRouter (internet down?)")

    if not response.choices:
        raise LLMError("OpenRouter sent back no answer, try again")
    choice = response.choices[0]
    if getattr(choice.message, "refusal", None):
        return None
    if choice.finish_reason == "length":
        raise LLMError("the answer got cut off, try asking for something simpler")
    return choice.message.content or ""


# ---------- parsing (defensive: not every model follows the JSON format) ----------
def find_json(text, model_class):
    """The JSON object in the text (even inside ```json fences), or None."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return model_class.model_validate_json(text[start:end + 1])
    except ValidationError:
        return None


def clean_chips(chips):
    chips = [c.strip() for c in chips if c and c.strip()]
    return [c[:40] for c in chips][:4]


def parse_interview(text):
    answer = find_json(text, InterviewAnswer)
    if answer is None:
        answer = InterviewAnswer(reply=text.strip())     # plain text = just talking
    answer.suggestions = clean_chips(answer.suggestions)
    return answer


def parse_drawing(text):
    answer = find_json(text, DrawAnswer)
    if answer is None:
        # no JSON: take the <svg> out of the text if there is one, the rest is the reply
        match = re.search(r"<svg\b.*?</svg>", text, re.S | re.I)
        if match:
            rest = (text[:match.start()] + text[match.end():]).strip(" \n`")
            answer = DrawAnswer(reply=rest, svg=match.group(0))
        else:
            answer = DrawAnswer(reply=text.strip())
    answer.suggestions = clean_chips(answer.suggestions)
    return answer


# ---------- the two calls ----------
async def ask_interviewer(messages):
    """messages = [{"role": "user" | "assistant", "content": str}, ...] -> InterviewAnswer."""
    text = await complete(settings.llm_chat_model, INTERVIEW_PROMPT, messages,
                          "saydraw_interview", INTERVIEW_SCHEMA)
    if text is None:   # the model refused
        return InterviewAnswer(reply="Sorry, I can't help with that one. What else should I draw?")
    return parse_interview(text)


async def ask_drawer(messages):
    """messages = the brief (+ SVG_ERROR retries) -> DrawAnswer."""
    model = settings.llm_draw_model or settings.llm_chat_model
    text = await complete(model, DRAW_PROMPT, messages, "saydraw_drawing", DRAW_SCHEMA)
    if text is None:
        raise LLMError("the drawing model refused this one, try asking for something else")
    return parse_drawing(text)
