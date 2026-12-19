# SayDraw backend

FastAPI + LangGraph. The user chats in the app, an LLM (any model on OpenRouter) turns the request into an SVG,
the backend checks it and turns it into strokes, and after the user approves, it sends them to
the robot through the `saydraw_bridge` ROS node (WebSocket `/ws/robot`). No ROS code lives here.

## Run

```bash
cd backend
uv sync                                          # first time only
uv run fastapi dev app/main.py --host 0.0.0.0    # 0.0.0.0 so the phone can reach it over the LAN
```

Then open http://localhost:8000/docs to try every endpoint.
Start the bridge in another terminal: `saydrawenv && ros2 run saydraw_control saydraw_bridge`.

Note: `fastapi dev` reloads on every file save, and that drops the bridge connection, which cancels
the current drawing and forgets all chats. Use `uv run fastapi run app/main.py` while the robot draws.

**LLM settings** (only needed for `/chat`): `cp .env.example .env`, then fill in `backend/.env` (gitignored):

```bash
OPENROUTER_API_KEY=sk-or-...
LLM_CHAT_MODEL=<fast, cheap model id from openrouter.ai/models>   # the interview
LLM_DRAW_MODEL=<stronger reasoning model id>                      # writes the SVG (empty = chat model)
# LLM_STRUCTURED_OUTPUT=false   # if your models don't support response_format json_schema
```

## The chat flow (LangGraph, `app/graph.py`)

```mermaid
graph TD;
    __start__ --> interview;
    interview -.->|question / small talk / LLM error| __end__;
    interview -.->|ready: brief| generate;
    generate -.->|svg| check_svg;
    generate -.->|LLM error| __end__;
    check_svg -.->|broken svg, tries left: SVG_ERROR| generate;
    check_svg -.->|broken 3 times| __end__;
    check_svg -.->|ok| review;
    review -.->|approve| send;
    review -.->|revise: new chat message| interview;
    review -.->|reject| __end__;
    send -.->|robot gone meanwhile| review;
    send -.->|sent| __end__;
```

`interview` runs on the fast chat model: it asks up to 2-3 questions (with tappable `suggestions`)
and then writes a one-line `brief`. `generate` runs on the reasoning model and is the slow 30–60 s part.
`review` is a LangGraph `interrupt`: the graph is saved there per `thread_id` until the app calls
`/chat/approve` or `/chat/reject`, or sends a new message (= "change it like this").

## Chat API

Every `/chat*` call returns the same chat view:

```json
{
  "thread_id": "…",
  "status": "chatting | generating | awaiting_approval | sent | rejected | failed | error",
  "reply": "latest assistant message (markdown)",
  "suggestions": ["tappable", "chips"],
  "brief": null,
  "proposal": null,
  "messages": [{"role": "user", "text": "…"}, {"role": "assistant", "text": "…"}]
}
```

`proposal` is only set while `status == "awaiting_approval"`:
`{"id", "title", "svg", "strokes", "stroke_count", "point_count", "draw_length_m", "travel_length_m", "est_minutes", "canvas_width", "canvas_height"}`.
Its strokes are exactly what will be drawn (same conversion as `/svg/preview`).
`suggestions` are chips for the latest assistant message: tapping one just sends its text as a `/chat` message.
`generating` only shows up in `GET /chat/{id}` while a `POST /chat` is still drawing.

| Call | Body | Errors |
|---|---|---|
| `POST /chat` | `thread_id` (null = new), `message`, `canvas_width`, `canvas_height` (m), optional `step_mm` (3), `margin_mm` (10) | 422 bad body |
| `POST /chat/approve` | `thread_id`, optional `proposal_id` | 404 unknown thread, 409 nothing waiting / stale id / robot busy, 503 robot offline (proposal keeps waiting) |
| `POST /chat/reject` | `thread_id` | 404, 409 nothing waiting |
| `GET /chat/{thread_id}` | | 404 (chats live in memory and are gone after a restart) |

LLM problems come back as `200` with `status: "error"` and the reason in `reply`.
Not streamed: a `POST /chat` that ends up drawing takes 30–90 s. Progress arrives on `/ws/app` as
`{"type": "agent_status", "thread_id", "stage", "text", "brief", "attempt"}` with stage
`interviewing → planning → sketching → checking (→ fixing → checking) → done`.

## Files

| File | What it does |
|---|---|
| `app/main.py` | endpoints, the robot and app WebSockets, the message protocol (see its top comment) |
| `app/robot.py` | the link to the robot: bridge socket, status, send goal / cancel, app sockets |
| `app/chat.py` | the `/chat` endpoints |
| `app/graph.py` | the LangGraph chat flow: state, nodes, interrupt for approval, draw-time estimate |
| `app/llm.py` | the two OpenRouter calls (interviewer + artist), their prompts and defensive parsing |
| `app/svg_to_strokes.py` | SVG → strokes in metres, strict validation |
| `app/config.py` | settings, overridable from `backend/.env` (gitignored) |

Units everywhere: metres, radians, seconds. Canvas origin = the robot's start position.
