import os
import sys
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

load_dotenv(BASE_DIR / ".env")

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from orchestrator.main import run


bot_token = os.environ.get("SLACK_BOT_TOKEN")
app_token = os.environ.get("SLACK_APP_TOKEN")

if not bot_token:
    raise RuntimeError("SLACK_BOT_TOKEN is missing")
if not app_token:
    raise RuntimeError("SLACK_APP_TOKEN is missing")

app = App(token=bot_token)


@app.command("/factory")
def handle_command(ack, respond, command, logger):
    ack()

    text = command.get("text", "").strip()
    logger.info(f"/factory raw text: {text!r}")

    try:
        result = run(text)
        respond(f"Result:\n{result}")
    except Exception as e:
        logger.exception("Command handling failed")
        respond(f"Error: {e}")


if __name__ == "__main__":
    print("Starting Slack app in Socket Mode...")
    handler = SocketModeHandler(app, app_token)
    handler.start()
