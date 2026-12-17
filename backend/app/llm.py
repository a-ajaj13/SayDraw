"""
The one LLM call of the chat graph: conversation in -> LLMAnswer(reply, svg) out.

Goes through OpenRouter (an OpenAI-compatible API), so any model on openrouter.ai works.
Set OPENROUTER_API_KEY and LLM_MODEL in backend/.env.
  - if LLM_STRUCTURED_OUTPUT is on, the answer is forced to match ANSWER_SCHEMA
    (only works with models that support it, OpenRouter errors otherwise)
  - either way the answer is parsed defensively (```json fences, or plain text with an <svg>),
    so switching models doesn't break the graph
"""

import re

import openai
from pydantic import BaseModel, ValidationError

from app.config import settings
from app.svg_to_strokes import MAX_POINTS

OPENROUTER_URL = "https://openrouter.ai/api/v1"


class LLMAnswer(BaseModel):
    reply: str
    svg: str


class LLMError(Exception):
    """The LLM call failed. The text is shown to the user."""


ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string", "description": "Short chat message for the user (markdown allowed)."},
        "svg": {"type": "string", "description": "The complete <svg> document to draw, or \"\" when not drawing."},
    },
    "required": ["reply", "svg"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = f"""You are SayDraw, the assistant of a small drawing robot. The robot holds one pen \
and drives over a sheet of paper. The user talks to you (typed or voice transcripts) and you turn \
their requests into line drawings that the robot draws.

Answer with ONLY a JSON object, no other text: {{"reply": "...", "svg": "..."}}
- reply: a short friendly message, 1-3 sentences, markdown allowed. If you drew something, say in a \
few words what it is. The app shows the user a preview and they approve it before the robot starts, \
so never claim it is already drawn.
- svg: the complete SVG document when the user wants something drawn or changed. An empty string when \
you are only talking (greetings, questions, unclear requests: then ask one short question).
- When the user asks for a change ("bigger sun", "add a tree"), send the WHOLE new drawing.

SVG rules (an SVG that breaks them is rejected):
1. Only <path> elements with a "d" attribute. No circle, ellipse, rect, line, polyline, polygon, \
text, image or use. Write circles with arcs (A) or curves, boxes with M/L/Z, letters as hand-made strokes.
2. No "transform" attribute anywhere, not even on <g>. Write the final coordinates.
3. Use a viewBox with the same shape as the user's canvas (the canvas size is given with each \
message). The drawing is scaled to fit the paper keeping its proportions.
4. One pen, one colour: fill, stroke colour and stroke-width are ignored, every path is drawn as an \
outline. Don't try to shade or fill areas.
5. Each continuous part of a path is one pen-down stroke. Between strokes the robot lifts the pen and \
drives, which is slow, so prefer fewer, longer strokes and never trace the same line twice.
6. Keep it simple, like a colouring-book outline: at most about 40 strokes. Curves are sampled into \
points and the whole drawing must stay under {MAX_POINTS} points.
7. Skip tiny details: anything smaller than about 2% of the drawing gets lost on paper.

If a message starts with "SVG_ERROR:", your last SVG was rejected for the reason given. Fix exactly \
that and send the whole corrected SVG again, with a short reply."""


_client = None


def get_client():
    """Created on first use, so the backend still starts without a key."""
    global _client
    if not settings.openrouter_api_key:
        raise LLMError("no OpenRouter key: put OPENROUTER_API_KEY=... in backend/.env")
    if not settings.llm_model:
        raise LLMError("no model chosen: put LLM_MODEL=<model id from openrouter.ai/models> in backend/.env")
    if _client is None:
        _client = openai.AsyncOpenAI(base_url=OPENROUTER_URL, api_key=settings.openrouter_api_key)
    return _client


def parse_answer(text):
    """Model text -> LLMAnswer. Tries JSON first, then falls back to 'text + <svg>'."""
    text = text.strip()

    # 1) the JSON object, even if it's wrapped in ```json fences or has text around it
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return LLMAnswer.model_validate_json(text[start:end + 1])
        except ValidationError:
            pass

    # 2) no usable JSON: take the <svg> out of the text if there is one, the rest is the reply
    match = re.search(r"<svg\b.*?</svg>", text, re.S | re.I)
    if match:
        reply = (text[:match.start()] + text[match.end():]).strip(" \n`") or "Here's my drawing."
        return LLMAnswer(reply=reply, svg=match.group(0))

    # 3) just talking
    return LLMAnswer(reply=text, svg="")


async def ask_llm(messages):
    """messages = [{"role": "user" | "assistant", "content": str}, ...] -> LLMAnswer."""
    client = get_client()
    request = {
        "model": settings.llm_model,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + messages,
        "max_tokens": settings.llm_max_tokens,
    }
    if settings.llm_structured_output:
        request["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "saydraw_answer", "strict": True, "schema": ANSWER_SCHEMA},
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
        return LLMAnswer(reply="Sorry, I can't help with that one. Ask me for another drawing!", svg="")
    if choice.finish_reason == "length":
        raise LLMError("the answer got cut off, try asking for a simpler drawing")
    return parse_answer(choice.message.content or "")
