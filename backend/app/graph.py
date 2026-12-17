"""
The chat flow, as a LangGraph graph.

    START
      |
      v
    chat ---------- no svg (just talking) / LLM error ------------------> END
      |  svg                                                               ^
      v                                                                    |
    check_svg --- broken svg, tries left: SVG_ERROR -> back to chat        |
      |       --- broken svg, no tries left -------------------------------+
      |  ok                                                                |
      v                                                                    |
    review   (interrupt: waits for /chat/approve, /chat/reject or a new    |
      |       /chat message, which means "change it like this")            |
      |--- reject ---------------------------------------------------------+
      |--- revise --> chat  (with the user's feedback)                     |
      |  approve                                                           |
      v                                                                    |
    send ---- robot gone in the meantime --> review (asks again)           |
      |                                                                    |
      +--------------------------------------------------------------------+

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
from app.svg_to_strokes import stroke_stats, svg_to_strokes


class ChatState(TypedDict):
    thread_id: str
    # two histories, both only ever appended to (operator.add):
    llm_messages: Annotated[list[dict], operator.add]   # what the LLM sees (incl. SVG_ERROR notes)
    messages: Annotated[list[dict], operator.add]       # what the app shows: {"role", "text"}
    # drawing settings, sent by the app with every message
    canvas_width: float
    canvas_height: float
    step_mm: float
    margin_mm: float
    # this turn
    reply: str              # the latest assistant message
    svg: str                # the latest SVG from the LLM ("" = none)
    proposal: dict | None   # checked drawing waiting for approval (svg, strokes, stats, id)
    attempts: int           # broken SVGs in a row this turn
    status: str             # chatting / sent / rejected / failed / error ("awaiting_approval" = paused in review)


# ---------- small helpers ----------
def user_turn(text, canvas_width, canvas_height):
    """The LLM gets the canvas size with every user message (it changes the viewBox shape)."""
    size = f"[canvas: {canvas_width * 1000:.0f} mm wide x {canvas_height * 1000:.0f} mm tall]"
    return {"role": "user", "content": f"{size}\n{text}"}


def shown(role, text):
    return {"role": role, "text": text}


async def progress(state, stage, text):
    """Live status for the app's chat screen (over /ws/app)."""
    await robot.send_to_apps({"type": "agent_status", "thread_id": state["thread_id"],
                              "stage": stage, "text": text})


# ---------- nodes ----------
async def chat_node(state: ChatState) -> Command[Literal["check_svg", "__end__"]]:
    if state["attempts"] == 0:
        await progress(state, "thinking", "Thinking...")
    else:
        await progress(state, "retrying", f"Fixing the drawing (try {state['attempts'] + 1})...")

    try:
        answer = await llm.ask_llm(state["llm_messages"])
    except llm.LLMError as e:
        text = f"Something went wrong: {e}"
        return Command(goto=END, update={"status": "error", "reply": text,
                                         "messages": [shown("assistant", text)]})

    update = {
        "llm_messages": [{"role": "assistant", "content": answer.model_dump_json()}],
        "reply": answer.reply,
        "svg": answer.svg.strip(),
    }
    if not update["svg"]:
        # just talking, no drawing this time
        update["status"] = "chatting"
        update["messages"] = [shown("assistant", answer.reply)]
        return Command(goto=END, update=update)
    return Command(goto="check_svg", update=update)


async def check_svg_node(state: ChatState) -> Command[Literal["chat", "review", "__end__"]]:
    await progress(state, "validating", "Checking the drawing...")
    try:
        # the SAME conversion /svg/draw uses, so the preview is exactly what gets drawn
        strokes = svg_to_strokes(state["svg"], state["canvas_width"], state["canvas_height"],
                                 step=state["step_mm"] / 1000, margin=state["margin_mm"] / 1000)
    except Exception as e:
        attempts = state["attempts"] + 1
        if attempts >= settings.max_svg_attempts:
            text = ("I couldn't make a drawing the robot can draw this time. "
                    "Try describing it in a simpler way?")
            return Command(goto=END, update={"attempts": attempts, "status": "failed", "reply": text,
                                             "messages": [shown("assistant", text)]})
        # tell the LLM what was wrong, it tries again
        note = {"role": "user", "content": f"SVG_ERROR: {e}"}
        return Command(goto="chat", update={"attempts": attempts, "llm_messages": [note]})

    proposal = {
        "id": uuid4().hex[:8],
        "svg": state["svg"],
        "strokes": strokes,
        **stroke_stats(strokes),
        "canvas_width": state["canvas_width"],
        "canvas_height": state["canvas_height"],
    }
    return Command(goto="review", update={"proposal": proposal,
                                          "messages": [shown("assistant", state["reply"])]})


def review_node(state: ChatState) -> Command[Literal["send", "chat", "__end__"]]:
    # The graph stops HERE and is saved. The /chat endpoints resume it with
    # Command(resume=decision), and then interrupt() returns that decision.
    # (On resume this node runs again from the top, so nothing above interrupt() may have side effects.)
    decision = interrupt({"proposal_id": state["proposal"]["id"]})

    if decision["action"] == "approve":
        return Command(goto="send")

    if decision["action"] == "revise":
        s = decision["settings"]    # the app may have changed the canvas with the new message
        return Command(goto="chat", update={
            **s,
            "attempts": 0,
            "proposal": None,
            "llm_messages": [user_turn(decision["text"], s["canvas_width"], s["canvas_height"])],
            "messages": [shown("user", decision["text"])],
        })

    text = "Okay, I dropped that drawing. Tell me what to change, or ask for something new."
    return Command(goto=END, update={"status": "rejected", "proposal": None, "reply": text,
                                     "messages": [shown("assistant", text)]})


async def send_node(state: ChatState) -> Command[Literal["review", "__end__"]]:
    p = state["proposal"]
    try:
        await robot.send_goal(p["strokes"], p["canvas_width"], p["canvas_height"])
    except HTTPException as e:
        # e.g. the bridge disconnected right after the approve check: keep the drawing, ask again
        text = f"I couldn't start the robot ({e.detail}). Approve again when it's ready."
        return Command(goto="review", update={"reply": text, "messages": [shown("assistant", text)]})

    text = "Sent to the robot! You can watch it draw live."
    return Command(goto=END, update={"status": "sent", "reply": text,
                                     "messages": [shown("assistant", text)]})


# ---------- the graph ----------
builder = StateGraph(ChatState)
builder.add_node("chat", chat_node)
builder.add_node("check_svg", check_svg_node)
builder.add_node("review", review_node)
builder.add_node("send", send_node)
builder.add_edge(START, "chat")      # every other edge comes from the Command(goto=...) returns

# InMemorySaver: threads are lost when the backend restarts (fine for now)
graph = builder.compile(checkpointer=InMemorySaver())
