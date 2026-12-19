"""
SayDraw backend (FastAPI).

Who connects here:
  /ws/robot  -> the saydraw_bridge ROS node (only one robot)
  /ws/app    -> the mobile app (or any test client), gets everything the robot says, live

HTTP endpoints:
  POST /chat          chat with the LLM; it can propose a drawing (app/chat.py, app/graph.py)
  POST /chat/approve  draw the proposed drawing
  POST /chat/reject   drop it
  GET  /chat/{id}     the whole conversation (to restore the app screen)
  POST /svg/preview   SVG -> strokes, nothing is sent (for the app's preview)
  POST /svg/draw      SVG -> strokes -> robot
  POST /draw          send ready-made strokes to the robot
  POST /cancel        stop the current drawing
  GET  /status        robot connected? drawing? last feedback / result / current job

Messages backend <-> bridge (JSON text frames):
  backend -> bridge   {"type": "goal", "strokes": [[[x, y], [x, y], ...], ...],
                       "canvas_width": 0.3, "canvas_height": 0.2}
                      {"type": "cancel"}
  bridge -> backend   {"type": "accepted"}
                      {"type": "feedback", "stroke_index": 2, "point_index": 6, "progress": 0.4,
                       "pen_down": true, "actual_position": [x, y, theta]}
                      {"type": "result", "success": true, "status": "succeeded",
                       "message": "done", "strokes_completed": 7, "elapsed_s": 169.5}
                      {"type": "error", "text": "..."}

Extra messages backend -> app (/ws/app), on top of everything the robot says:
  {"type": "status", ...GET /status...}             first message after connecting
  {"type": "robot_connected"} / {"type": "robot_disconnected"}
  {"type": "goal_sent", "strokes": [...], "canvas_width": .., "canvas_height": ..}
  {"type": "agent_status", "thread_id": "..", "text": "..", "brief": null | "..", "attempt": 1,
   "stage": "interviewing" | "planning" | "sketching" | "checking" | "fixing" | "done"}

Units: metres, radians, seconds. Canvas origin = where the robot starts.

Run (inside backend/):
  uv run fastapi dev app/main.py
"""

import logging

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app import chat
from app.config import settings
from app.robot import robot
from app.svg_to_strokes import join_strokes, stroke_stats, svg_to_strokes

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("saydraw")

app = FastAPI(title=settings.app_name, version=settings.app_version)
app.include_router(chat.router)


# ---------- request bodies ----------
class DrawRequest(BaseModel):
    # strokes -> points -> [x, y] in metres
    strokes: list[list[list[float]]]
    canvas_width: float = Field(gt=0, le=3.0)    # metres
    canvas_height: float = Field(gt=0, le=3.0)   # metres


def check_strokes(req):
    """Return an error text, or None if the strokes are ok."""
    if len(req.strokes) == 0:
        return "no strokes"
    for i, stroke in enumerate(req.strokes):
        if len(stroke) < 2:
            return f"stroke {i} has less than 2 points"
        for j, p in enumerate(stroke):
            if len(p) not in (2, 3):
                return f"stroke {i} point {j} must be [x, y]"
            x, y = p[0], p[1]
            if not (0 <= x <= req.canvas_width and 0 <= y <= req.canvas_height):
                return f"stroke {i} point {j} ({x}, {y}) is outside the canvas"
    return None


class SvgRequest(BaseModel):
    svg: str = Field(min_length=1, max_length=200_000)   # the SVG text
    canvas_width: float = Field(gt=0, le=3.0)            # metres
    canvas_height: float = Field(gt=0, le=3.0)           # metres
    step_mm: float = Field(3.0, ge=1.0, le=10.0)         # distance between points on curves
    margin_mm: float = Field(10.0, ge=0.0, le=100.0)     # empty border on every side


def convert(req):
    """SvgRequest -> strokes, or a 422 with the reason."""
    try:
        strokes = svg_to_strokes(req.svg, req.canvas_width, req.canvas_height,
                                 step=req.step_mm / 1000, margin=req.margin_mm / 1000)
        return join_strokes(strokes) if settings.pen_fixed else strokes
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ---------- HTTP endpoints ----------
@app.get("/status")
async def status():
    return robot.status()


@app.post("/draw")
async def draw(req: DrawRequest):
    robot.check_free()
    error = check_strokes(req)
    if error:
        raise HTTPException(status_code=422, detail=error)

    await robot.send_goal(req.strokes, req.canvas_width, req.canvas_height)
    n_points = sum(len(s) for s in req.strokes)
    return {"sent": True, "strokes": len(req.strokes), "points": n_points}


@app.post("/svg/preview")
async def svg_preview(req: SvgRequest):
    """Only converts. The app draws these strokes as the dashed 'planned path'."""
    strokes = convert(req)
    return {"strokes": strokes, **stroke_stats(strokes)}


@app.post("/svg/draw")
async def svg_draw(req: SvgRequest):
    """Converts with the same settings as the preview, then sends it to the robot."""
    robot.check_free()
    strokes = convert(req)
    await robot.send_goal(strokes, req.canvas_width, req.canvas_height)
    return {"sent": True, **stroke_stats(strokes)}


@app.post("/cancel")
async def cancel():
    await robot.cancel()
    return {"cancel_sent": True}


# ---------- WebSocket: the ROS bridge ----------
@app.websocket("/ws/robot")
async def robot_endpoint(websocket: WebSocket):
    await websocket.accept()
    robot.ws = websocket   # newest connection wins (e.g. the bridge restarted)
    log.info("robot bridge connected")
    await robot.send_to_apps({"type": "robot_connected"})

    try:
        while True:
            msg = await websocket.receive_json()
            kind = msg.get("type")

            if kind == "accepted":
                log.info("robot accepted the goal")
            elif kind == "feedback":
                robot.last_feedback = msg
            elif kind == "result":
                robot.drawing = False
                robot.last_result = msg
                log.info("drawing over: %s", msg)
            elif kind == "error":
                log.warning("robot says: %s", msg.get("text"))

            await robot.send_to_apps(msg)   # the app sees everything the robot says

    except WebSocketDisconnect:
        log.info("robot bridge disconnected")
    finally:
        # only clean up if a newer bridge connection didn't replace this one
        if robot.ws is websocket:
            robot.ws = None
            robot.drawing = False
            await robot.send_to_apps({"type": "robot_disconnected"})


# ---------- WebSocket: the app ----------
@app.websocket("/ws/app")
async def app_endpoint(websocket: WebSocket):
    await websocket.accept()
    robot.app_sockets.append(websocket)
    await websocket.send_json({"type": "status", **robot.status()})
    try:
        while True:
            # the app doesn't send anything yet, this just keeps the connection open
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        if websocket in robot.app_sockets:
            robot.app_sockets.remove(websocket)
