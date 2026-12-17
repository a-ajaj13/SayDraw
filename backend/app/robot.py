"""
The link to the robot: the saydraw_bridge WebSocket, and the apps that watch it.

One robot, one backend process -> one global `robot` object.
main.py (HTTP endpoints, WebSockets) and graph.py (the chat flow) both use it.
"""

import logging

from fastapi import HTTPException, WebSocket

log = logging.getLogger("saydraw")


class RobotLink:
    def __init__(self):
        self.ws: WebSocket | None = None          # the bridge's WebSocket, None = robot not connected
        self.app_sockets: list[WebSocket] = []    # every app / test client that watches the drawing
        self.drawing = False                      # True from sending a goal until the robot sends a result
        self.last_feedback = None
        self.last_result = None
        self.current_job = None                   # the last goal sent: {strokes, canvas_width, canvas_height}

    def status(self):
        return {
            "robot_connected": self.ws is not None,
            "drawing": self.drawing,
            "last_feedback": self.last_feedback,
            "last_result": self.last_result,
            "current_job": self.current_job,      # so a reconnecting app can redraw the planned path
        }

    async def send_to_apps(self, data):
        """Forward a message to every connected app, forget the dead ones."""
        for ws in self.app_sockets.copy():
            try:
                await ws.send_json(data)
            except Exception:
                if ws in self.app_sockets:
                    self.app_sockets.remove(ws)

    def check_free(self):
        """Raise the right HTTP error if we can't start a drawing right now."""
        if self.ws is None:
            raise HTTPException(status_code=503, detail="robot is not connected")
        if self.drawing:
            raise HTTPException(status_code=409, detail="robot is already drawing")

    async def send_goal(self, strokes, canvas_width, canvas_height):
        """Send a goal to the bridge. Call check_free() and validate the strokes first."""
        self.check_free()     # again: things can change between the check and here
        goal = {
            "type": "goal",
            "strokes": strokes,
            "canvas_width": canvas_width,
            "canvas_height": canvas_height,
        }
        # set these BEFORE sending, the robot can answer before send_json() returns
        self.drawing = True
        self.last_feedback = None
        self.last_result = None
        try:
            await self.ws.send_json(goal)
        except Exception:
            self.drawing = False
            raise HTTPException(status_code=503, detail="could not reach the robot")

        n_points = sum(len(s) for s in strokes)
        log.info("goal sent: %d strokes, %d points", len(strokes), n_points)

        self.current_job = {"strokes": strokes, "canvas_width": canvas_width, "canvas_height": canvas_height}
        await self.send_to_apps({"type": "goal_sent", **self.current_job})

    async def cancel(self):
        if self.ws is None:
            raise HTTPException(status_code=503, detail="robot is not connected")
        if not self.drawing:
            raise HTTPException(status_code=409, detail="nothing to cancel")
        await self.ws.send_json({"type": "cancel"})
        log.info("cancel sent")


robot = RobotLink()
