import json
import os
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import anthropic
from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask, jsonify, render_template, request
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
scheduler = BackgroundScheduler()
scheduler.start()

TODOS_FILE = "todos.json"


# ── Storage helpers ─────────────────────────────────────────────────────────

def load_todos() -> list[dict]:
    if os.path.exists(TODOS_FILE):
        with open(TODOS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_todos(todos: list[dict]) -> None:
    with open(TODOS_FILE, "w", encoding="utf-8") as f:
        json.dump(todos, f, ensure_ascii=False, indent=2)


# ── Claude analysis ──────────────────────────────────────────────────────────

SYSTEM_PROMPT = """你是一个智能任务分析助手。用户会给你一段语音识别的文字，你需要从中提取待办事项（todos）。

对于每个待办事项，请提取：
1. title: 任务标题（简洁）
2. description: 任务详细描述
3. reminder_time: 提醒时间（ISO 8601格式，如果用户提到了时间的话）
4. priority: 优先级（high/medium/low）

当前时间会在用户消息中提供。请根据用户说的相对时间（如"明天下午三点"、"两小时后"、"下周一"）计算绝对时间。

请以JSON格式返回，格式如下：
{
  "todos": [
    {
      "title": "任务标题",
      "description": "详细描述",
      "reminder_time": "2024-01-15T15:00:00+08:00",
      "priority": "high"
    }
  ],
  "summary": "简短总结"
}

如果没有指定时间，reminder_time 设为 null。
只返回JSON，不要其他内容。"""


def analyze_speech(text: str, timezone: str = "Asia/Shanghai") -> dict:
    tz = ZoneInfo(timezone)
    now = datetime.now(tz).isoformat()

    with client.messages.stream(
        model="claude-opus-4-6",
        max_tokens=2048,
        thinking={"type": "adaptive"},
        system=SYSTEM_PROMPT,
        messages=[
            {
                "role": "user",
                "content": f"当前时间: {now}\n\n用户语音内容:\n{text}",
            }
        ],
    ) as stream:
        response = stream.get_final_message()

    raw = next(b.text for b in response.content if b.type == "text")
    # Strip markdown code fences if present
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        raw = raw.rsplit("```", 1)[0]
    return json.loads(raw.strip())


# ── Reminder scheduler ───────────────────────────────────────────────────────

# Map of todo_id → SSE clients waiting for notifications
_sse_clients: list = []


def _trigger_reminder(todo_id: str) -> None:
    todos = load_todos()
    for t in todos:
        if t["id"] == todo_id:
            t["reminder_triggered"] = True
            save_todos(todos)
            # Push to all connected SSE clients
            for q in list(_sse_clients):
                try:
                    q.put(t)
                except Exception:
                    _sse_clients.remove(q)
            break


def schedule_reminder(todo: dict) -> None:
    if not todo.get("reminder_time"):
        return
    try:
        run_time = datetime.fromisoformat(todo["reminder_time"])
        if run_time <= datetime.now(run_time.tzinfo):
            return
        scheduler.add_job(
            _trigger_reminder,
            "date",
            run_date=run_time,
            args=[todo["id"]],
            id=f"reminder_{todo['id']}",
            replace_existing=True,
        )
    except Exception as e:
        app.logger.warning("Could not schedule reminder for %s: %s", todo["id"], e)


# ── API routes ───────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/analyze", methods=["POST"])
def analyze():
    data = request.get_json(force=True)
    text = (data.get("text") or "").strip()
    timezone = data.get("timezone", "Asia/Shanghai")
    if not text:
        return jsonify({"error": "text is required"}), 400

    try:
        result = analyze_speech(text, timezone)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    todos = load_todos()
    created = []
    for item in result.get("todos", []):
        todo = {
            "id": str(uuid.uuid4()),
            "title": item.get("title", ""),
            "description": item.get("description", ""),
            "reminder_time": item.get("reminder_time"),
            "priority": item.get("priority", "medium"),
            "completed": False,
            "reminder_triggered": False,
            "created_at": datetime.now().isoformat(),
        }
        todos.append(todo)
        schedule_reminder(todo)
        created.append(todo)

    save_todos(todos)
    return jsonify({"todos": created, "summary": result.get("summary", "")})


@app.route("/api/todos", methods=["GET"])
def get_todos():
    return jsonify(load_todos())


@app.route("/api/todos/<todo_id>", methods=["PATCH"])
def update_todo(todo_id: str):
    data = request.get_json(force=True)
    todos = load_todos()
    for t in todos:
        if t["id"] == todo_id:
            for key in ("completed", "title", "description", "reminder_time", "priority"):
                if key in data:
                    t[key] = data[key]
            save_todos(todos)
            return jsonify(t)
    return jsonify({"error": "not found"}), 404


@app.route("/api/todos/<todo_id>", methods=["DELETE"])
def delete_todo(todo_id: str):
    todos = load_todos()
    todos = [t for t in todos if t["id"] != todo_id]
    save_todos(todos)
    # Remove scheduled job if exists
    try:
        scheduler.remove_job(f"reminder_{todo_id}")
    except Exception:
        pass
    return jsonify({"ok": True})


@app.route("/api/events")
def sse_events():
    """Server-Sent Events endpoint for reminder notifications."""
    import queue
    from flask import Response

    q: queue.Queue = queue.Queue()
    _sse_clients.append(q)

    def generate():
        try:
            yield "data: connected\n\n"
            while True:
                try:
                    todo = q.get(timeout=30)
                    yield f"data: {json.dumps(todo, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    yield ": heartbeat\n\n"
        finally:
            if q in _sse_clients:
                _sse_clients.remove(q)

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    # Re-schedule any existing reminders on startup
    for todo in load_todos():
        if not todo.get("completed") and not todo.get("reminder_triggered"):
            schedule_reminder(todo)
    app.run(debug=True, port=5000, threaded=True)
