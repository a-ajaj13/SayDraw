"""
The chat flow, as a LangGraph graph.

    START
      |
      v
    interview  (fast model: chats, asks 2-3 questions) --- not ready yet / LLM error ---> END
      |  ready: writes a one-line brief
      v
    generate   (reasoning model: brief -> SVG, the slow 30-60 s part) --- LLM error ----> END
      |
      v
    check_svg --- broken svg, tries left: SVG_ERROR -> back to generate
      |       --- broken svg, no tries left ----------------------------------------> END
      |  ok
      v
    review   (interrupt: waits for /chat/approve, /chat/reject or a new /chat message)
      |--- reject ------------------------------------------------------------------> END
      |--- revise --> interview  (the user's change request, with the drawing as context)
      |  approve
      v
    send ---- robot gone in the meantime --> review (asks again)
      |
      +-----------------------------------------------------------------------------> END

The checkpointer saves the state per thread_id after every step. That is what lets a
conversation go on over many HTTP calls, and lets `review` pause until the user decides.
"""

import operator
from typing import Annotated, Literal, TypedDict
from uuid import uuid4

from fastapi import HTTPException
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app import llm
from app.config import settings
from app.robot import robot
from app.svg_to_strokes import join_strokes, stroke_stats, svg_to_strokes

# rough robot speeds, only for the "~N min" estimate on the preview (tune on the real robot)
EST_DRAW_SPEED = 0.02      # m/s with the pen down
EST_TRAVEL_SPEED = 0.04    # m/s with the pen up
EST_PEN_SECONDS = 2.0      # pen down + up, per stroke
EST_POINT_SECONDS = 0.2    # slowing down / turning at each point


class ChatState(TypedDict):
    thread_id: str
    # histories that are only ever appended to (operator.add):
    llm_messages: Annotated[list[dict], operator.add]   # the interview conversation the chat model sees
    messages: Annotated[list[dict], operator.add]       # what the app shows: {"role", "text"}
    # the current drawing attempt (replaced every time, not appended)
    draw_messages: list[dict]   # what the draw model sees: the brief + SVG_ERROR retries
    # drawing settings, sent by the app with every message
    canvas_width: float
    canvas_height: float
    step_mm: float
    margin_mm: float
    # this turn
    reply: str               # the latest assistant message
    suggestions: list[str]   # tappable chips for that message
    brief: str | None        # one-line plan for the drawing
    draft: dict              # the draw model's latest answer (title, reply, svg, suggestions)
    proposal: dict | None    # checked drawing waiting for approval
    last_svg: str            # the last good drawing, so "make it bigger" can start from it
    attempts: int            # broken SVGs in a row
    status: str              # chatting / generating / sent / rejected / failed / error
                             # ("awaiting_approval" = paused in review)


# ---------- small helpers ----------
def canvas_line(state):
    return f"[canvas: {state['canvas_width'] * 1000:.0f} mm wide x {state['canvas_height'] * 1000:.0f} mm tall]"


def user_turn(text, canvas_width, canvas_height, context=""):
    """A user message for the chat model: canvas size (+ optional context) + what they said."""
    size = f"[canvas: {canvas_width * 1000:.0f} mm wide x {canvas_height * 1000:.0f} mm tall]"
    head = f"{size}\n{context}" if context else size
    return {"role": "user", "content": f"{head}\n{text}"}


def shown(role, text):
    return {"role": role, "text": text}


def estimate_minutes(strokes, stats):
    seconds = (stats["draw_length_m"] / EST_DRAW_SPEED
               + stats["travel_length_m"] / EST_TRAVEL_SPEED
               + len(strokes) * EST_PEN_SECONDS
               + stats["point_count"] * EST_POINT_SECONDS)
    return max(0.5, round(seconds / 60 * 2) / 2)      # nearest half minute


async def progress(state, stage, text, brief=None):
    """Live status for the app's chat screen (over /ws/app)."""
    await robot.send_to_apps({
        "type": "agent_status",
        "thread_id": state["thread_id"],
        "stage": stage,
        "text": text,
        "brief": brief if brief is not None else state.get("brief"),
        "attempt": state.get("attempts", 0) + 1,
    })


def error_end(text):
    text = f"Something went wrong: {text}"
    return Command(goto=END, update={"status": "error", "reply": text, "suggestions": [],
                                     "messages": [shown("assistant", text)]})


# ---------- nodes ----------
async def interview_node(state: ChatState) -> Command[Literal["generate", "__end__"]]:
    await progress(state, "interviewing", "Thinking...")
    try:
        answer = await llm.ask_interviewer(state["llm_messages"])
    except llm.LLMError as e:
        return error_end(e)

    update = {
        "llm_messages": [{"role": "assistant", "content": answer.model_dump_json()}],
        "messages": [shown("assistant", answer.reply)],
        "reply": answer.reply,
        "suggestions": answer.suggestions,
    }
    if not answer.ready:
        update["status"] = "chatting"          # a question or small talk: back to the user
        return Command(goto=END, update=update)

    # ready: start the drawing from a fresh, short conversation for the draw model
    brief = answer.brief.strip() or state["messages"][-1]["text"]
    first = f"{canvas_line(state)}\nBrief: {brief}"
    if state.get("last_svg"):
        first += f"\n\nPrevious drawing (start from it only if the brief is a change of it):\n{state['last_svg']}"
    update.update({
        "status": "generating",
        "suggestions": [],
        "brief": brief,
        "attempts": 0,
        "draw_messages": [{"role": "user", "content": first}],
    })
    await progress(state, "planning", "Planning the drawing...", brief=brief)
    return Command(goto="generate", update=update)


async def generate_node(state: ChatState) -> Command[Literal["check_svg", "__end__"]]:
    if state["attempts"] == 0:
        await progress(state, "sketching", "Sketching...")
    else:
        await progress(state, "fixing", "Fixing a detail...")
    try:
        answer = await llm.ask_drawer(state["draw_messages"])
    except llm.LLMError as e:
        return error_end(e)

    return Command(goto="check_svg", update={
        "draw_messages": state["draw_messages"] + [{"role": "assistant", "content": answer.model_dump_json()}],
        "draft": answer.model_dump(),
    })


async def check_svg_node(state: ChatState) -> Command[Literal["generate", "review", "__end__"]]:
    await progress(state, "checking", "Checking it fits your paper...")
    draft = state["draft"]
    try:
        # the SAME conversion /svg/draw uses, so the preview is exactly what gets drawn
        strokes = svg_to_strokes(draft["svg"], state["canvas_width"], state["canvas_height"],
                                 step=state["step_mm"] / 1000, margin=state["margin_mm"] / 1000)
    except Exception as e:
        attempts = state["attempts"] + 1
        if attempts >= settings.max_svg_attempts:
            text = ("I couldn't make a drawing the robot can draw this time. "
                    "Try describing it in a simpler way?")
            return Command(goto=END, update={"attempts": attempts, "status": "failed", "reply": text,
                                             "suggestions": [], "messages": [shown("assistant", text)]})
        # tell the draw model what was wrong, it tries again
        note = {"role": "user", "content": f"SVG_ERROR: {e}"}
        return Command(goto="generate", update={"attempts": attempts,
                                                "draw_messages": state["draw_messages"] + [note]})

    if settings.pen_fixed and len(strokes) > 1:
        attempts = state["attempts"] + 1
        if attempts < settings.max_svg_attempts:     # ask once more for one line, else chain the parts
            note = {"role": "user", "content": (
                f"SVG_ERROR: the pen can't lift, but your SVG has {len(strokes)} separate parts (every M "
                "starts a new one). Make it ONE continuous path: a single M, then go along lines you "
                "already drew to reach the next part.")}
            return Command(goto="generate", update={"attempts": attempts,
                                                    "draw_messages": state["draw_messages"] + [note]})
        strokes = join_strokes(strokes)

    stats = stroke_stats(strokes)
    reply = draft["reply"] or "Here's my drawing! Want me to draw it?"
    proposal = {
        "id": uuid4().hex[:8],
        "title": draft["title"] or "Drawing",
        "svg": draft["svg"],
        "strokes": strokes,
        **stats,
        "est_minutes": estimate_minutes(strokes, stats),
        "canvas_width": state["canvas_width"],
        "canvas_height": state["canvas_height"],
    }
    return Command(goto="review", update={
        "proposal": proposal,
        "last_svg": draft["svg"],
        "reply": reply,
        "suggestions": draft["suggestions"],
        "messages": [shown("assistant", reply)],
    })


def review_node(state: ChatState) -> Command[Literal["send", "interview", "__end__"]]:
    # The graph stops HERE and is saved. The /chat endpoints resume it with
    # Command(resume=decision), and then interrupt() returns that decision.
    # (On resume this node runs again from the top, so nothing above interrupt() may have side effects.)
    decision = interrupt({"proposal_id": state["proposal"]["id"]})

    if decision["action"] == "approve":
        return Command(goto="send")

    if decision["action"] == "revise":
        s = decision["settings"]    # the app may have changed the canvas with the new message
        p = state["proposal"]
        context = f'[The user is looking at your proposed drawing "{p["title"]}" ({state["brief"]}) and says:]'
        return Command(goto="interview", update={
            **s,
            "proposal": None,
            "suggestions": [],
            "attempts": 0,
            "llm_messages": [user_turn(decision["text"], s["canvas_width"], s["canvas_height"], context)],
            "messages": [shown("user", decision["text"])],
        })

    text = "Okay, I dropped that drawing. Tell me what to change, or ask for something new."
    return Command(goto=END, update={"status": "rejected", "proposal": None, "reply": text,
                                     "suggestions": [], "messages": [shown("assistant", text)]})


async def send_node(state: ChatState) -> Command[Literal["review", "__end__"]]:
    p = state["proposal"]
    try:
        await robot.send_goal(p["strokes"], p["canvas_width"], p["canvas_height"])
    except HTTPException as e:
        # e.g. the bridge disconnected right after the approve check: keep the drawing, ask again
        text = f"I couldn't start the robot ({e.detail}). Approve again when it's ready."
        return Command(goto="review", update={"reply": text, "messages": [shown("assistant", text)]})

    text = "Sent to the robot! You can watch it draw live."
    return Command(goto=END, update={"status": "sent", "reply": text, "suggestions": [],
                                     "messages": [shown("assistant", text)]})


# ---------- the graph ----------
builder = StateGraph(ChatState)
builder.add_node("interview", interview_node)
builder.add_node("generate", generate_node)
builder.add_node("check_svg", check_svg_node)
builder.add_node("review", review_node)
builder.add_node("send", send_node)
builder.add_edge(START, "interview")    # every other edge comes from the Command(goto=...) returns

# InMemorySaver: threads are lost when the backend restarts (fine for now)
graph = builder.compile(checkpointer=InMemorySaver())
