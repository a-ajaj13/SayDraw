"""
/chat endpoints: the app's side of the LangGraph flow in graph.py.

  POST /chat           a new user message (or, while a drawing waits for approval, "change it like this")
  POST /chat/approve   draw the waiting drawing
  POST /chat/reject    drop the waiting drawing
  GET  /chat/{id}      the whole conversation

Every one of them answers with the same "chat view":
  {"thread_id": "...",
   "status": "chatting" | "generating" | "awaiting_approval" | "sent" | "rejected" | "failed" | "error",
   "reply": "latest assistant message (markdown)",
   "suggestions": ["tappable", "chips"],       # for the latest assistant message
   "brief": null | "one-line plan of the drawing",
   "proposal": null | {"id", "title", "svg", "strokes", "stroke_count", "point_count", "draw_length_m",
                       "travel_length_m", "est_minutes", "canvas_width", "canvas_height"},
   "messages": [{"role": "user" | "assistant", "text": "..."}, ...]}
"proposal" is only set while status == "awaiting_approval".
"generating" is only seen by GET /chat/{id} while a POST /chat is still drawing.
"""

import asyncio
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.graph import graph, user_turn, shown
from app.robot import robot

router = APIRouter(prefix="/chat", tags=["chat"])

# one request at a time per thread (e.g. a double tap on "approve")
locks: dict[str, asyncio.Lock] = {}


class ChatRequest(BaseModel):
    thread_id: str | None = Field(None, max_length=100)   # None = start a new conversation
    message: str = Field(min_length=1, max_length=4000)
    canvas_width: float = Field(gt=0, le=3.0)             # metres
    canvas_height: float = Field(gt=0, le=3.0)            # metres
    step_mm: float = Field(3.0, ge=1.0, le=10.0)          # same defaults as /svg/preview
    margin_mm: float = Field(10.0, ge=0.0, le=100.0)


class ApproveRequest(BaseModel):
    thread_id: str
    proposal_id: str | None = None    # if given, must still be the waiting drawing


class RejectRequest(BaseModel):
    thread_id: str


def config_for(thread_id):
    return {"configurable": {"thread_id": thread_id}}


def is_waiting(snapshot):
    """True if the graph is paused in `review` (interrupt) for this thread."""
    return any(task.interrupts for task in snapshot.tasks)


async def load(thread_id):
    snapshot = await graph.aget_state(config_for(thread_id))
    if not snapshot.values:
        raise HTTPException(status_code=404, detail="unknown thread_id")
    return snapshot


async def chat_view(thread_id):
    snapshot = await load(thread_id)
    state = snapshot.values
    waiting = is_waiting(snapshot)
    return {
        "thread_id": thread_id,
        "status": "awaiting_approval" if waiting else state["status"],
        "reply": state["reply"],
        "suggestions": state.get("suggestions", []),
        "brief": state.get("brief"),
        "proposal": state["proposal"] if waiting else None,
        "messages": state["messages"],
    }


@router.post("")
async def chat(req: ChatRequest):
    thread_id = req.thread_id or uuid4().hex
    drawing_settings = {
        "canvas_width": req.canvas_width,
        "canvas_height": req.canvas_height,
        "step_mm": req.step_mm,
        "margin_mm": req.margin_mm,
    }

    async with locks.setdefault(thread_id, asyncio.Lock()):
        snapshot = await graph.aget_state(config_for(thread_id))
        try:
            if snapshot.values and is_waiting(snapshot):
                # a drawing is waiting: this message is feedback on it, the LLM redraws
                decision = {"action": "revise", "text": req.message, "settings": drawing_settings}
                await graph.ainvoke(Command(resume=decision), config_for(thread_id))
            else:
                # a new turn: start the graph from the top
                new_turn = {
                    "thread_id": thread_id,
                    **drawing_settings,
                    "llm_messages": [user_turn(req.message, req.canvas_width, req.canvas_height)],
                    "messages": [shown("user", req.message)],
                    "reply": "",
                    "suggestions": [],
                    "brief": None,
                    "proposal": None,
                    "attempts": 0,
                    "status": "chatting",
                }
                await graph.ainvoke(new_turn, config_for(thread_id))
        finally:
            await robot.send_to_apps({"type": "agent_status", "thread_id": thread_id,
                                      "stage": "done", "text": "", "brief": None, "attempt": 0})
        return await chat_view(thread_id)


@router.post("/approve")
async def approve(req: ApproveRequest):
    async with locks.setdefault(req.thread_id, asyncio.Lock()):
        snapshot = await load(req.thread_id)
        if not is_waiting(snapshot):
            raise HTTPException(status_code=409, detail="no drawing is waiting for approval")
        if req.proposal_id and req.proposal_id != snapshot.values["proposal"]["id"]:
            raise HTTPException(status_code=409, detail="that drawing was replaced by a newer one")

        robot.check_free()     # 503 / 409 here -> the drawing simply keeps waiting
        await graph.ainvoke(Command(resume={"action": "approve"}), config_for(req.thread_id))
        return await chat_view(req.thread_id)


@router.post("/reject")
async def reject(req: RejectRequest):
    async with locks.setdefault(req.thread_id, asyncio.Lock()):
        snapshot = await load(req.thread_id)
        if not is_waiting(snapshot):
            raise HTTPException(status_code=409, detail="no drawing is waiting for approval")
        await graph.ainvoke(Command(resume={"action": "reject"}), config_for(req.thread_id))
        return await chat_view(req.thread_id)


@router.get("/{thread_id}")
async def get_chat(thread_id: str):
    return await chat_view(thread_id)
