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
from slack_sdk.errors import SlackApiError

from orchestrator.main import run
from orchestrator.tasks import project_root
from orchestrator.tasks import (
    add_task_reply,
    apply_task_proposal,
    approve_task_session,
    attach_thread,
    build_task_blocks,
    build_task_text,
    cancel_task_session,
    delete_session,
    find_session_by_thread,
    start_task_session,
)


bot_token = os.environ.get("SLACK_BOT_TOKEN")
app_token = os.environ.get("SLACK_APP_TOKEN")

if not bot_token:
    raise RuntimeError("SLACK_BOT_TOKEN is missing")
if not app_token:
    raise RuntimeError("SLACK_APP_TOKEN is missing")

app = App(token=bot_token)


def _post_message_with_join_retry(client, channel_id: str, text: str, blocks: list[dict]):
    try:
        return client.chat_postMessage(
            channel=channel_id,
            text=text,
            blocks=blocks,
        )
    except SlackApiError as e:
        if e.response.get("error") != "not_in_channel":
            raise

        client.conversations_join(channel=channel_id)
        return client.chat_postMessage(
            channel=channel_id,
            text=text,
            blocks=blocks,
        )


def _render_task_update(client, channel_id: str, message_ts: str, session: dict):
    client.chat_update(
        channel=channel_id,
        ts=message_ts,
        text=build_task_text(session),
        blocks=build_task_blocks(session),
    )


def _post_task_thread_reply(client, channel_id: str, thread_ts: str, session: dict):
    execution = session.get("execution") or {}
    summary = execution.get("summary", "실행 결과 없음")
    findings = "\n".join(f"- {item}" for item in execution.get("findings", [])) or "- 없음"
    recommended_changes = (
        "\n".join(f"- {item}" for item in execution.get("recommended_changes", [])) or "- 없음"
    )
    follow_up_question = execution.get("follow_up_question", "") or "- 없음"
    proposal = session.get("proposal") or {}
    proposal_summary = proposal.get("summary", "")
    proposal_reasons = "\n".join(f"- {item}" for item in proposal.get("reasons", [])) or "- 없음"
    proposal_target = proposal.get("target_path", "")

    client.chat_postMessage(
        channel=channel_id,
        thread_ts=thread_ts,
        text=f"Task session {session['session_id']} update",
        blocks=[
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Updated Summary*\n{summary}\n\n"
                        f"*Findings*\n{findings}\n\n"
                        f"*Recommended Changes*\n{recommended_changes}\n\n"
                        f"*Follow-up Question*\n{follow_up_question}"
                        + (
                            f"\n\n*File Proposal*\n{proposal_summary}\n\n*Proposal Target*\n`{proposal_target}`\n\n*Proposal Reasons*\n{proposal_reasons}"
                            if proposal_summary
                            else ""
                        )
                    ),
                },
            }
        ],
    )


@app.command("/factory")
def handle_command(ack, respond, command, logger, client):
    ack()

    text = command.get("text", "").strip()
    logger.info(f"/factory raw text: {text!r}")

    try:
        lowered = text.lower()
        if lowered == "task" or lowered.startswith("task "):
            remainder = text[4:].strip()
            if not remainder:
                respond("Usage: /factory task <project-name> <request>")
                return
            parts = remainder.split(maxsplit=1)
            if len(parts) < 2:
                respond("Usage: /factory task <project-name> <request>")
                return
            project_name, request = parts[0], parts[1].strip()
            target_root = project_root(project_name)
            if not target_root.exists():
                respond(f"Project not found: `{project_name}`. Expected path: `{target_root}`")
                return

            session = start_task_session(
                project_name=project_name,
                request=request,
                channel_id=command["channel_id"],
                user_id=command["user_id"],
            )
            try:
                posted = _post_message_with_join_retry(
                    client=client,
                    channel_id=command["channel_id"],
                    text=build_task_text(session),
                    blocks=build_task_blocks(session),
                )
            except SlackApiError as e:
                delete_session(session["session_id"])
                if e.response.get("error") == "not_in_channel":
                    respond(
                        "I can't post to this channel yet. "
                        "If this is a private channel, invite the bot first. "
                        "If it's a public channel, make sure the app has permission to join channels."
                    )
                    return
                raise
            session = attach_thread(session["session_id"], posted["ts"]) or session
            respond(f"Started task session `{session['session_id']}` in-channel. Continue in the new thread.")
            return

        result = run(text)
        respond(f"Result:\n{result}")
    except Exception as e:
        logger.exception("Command handling failed")
        respond(f"Error: {e}")


@app.action("factory_task_approve")
def handle_task_approve(ack, body, client, logger):
    ack()
    session_id = body["actions"][0]["value"]

    try:
        session = approve_task_session(session_id)
        if not session:
            return
        channel_id = body["channel"]["id"]
        message_ts = body["message"]["ts"]
        _render_task_update(client, channel_id, message_ts, session)
        _post_task_thread_reply(client, channel_id, message_ts, session)
    except Exception:
        logger.exception("Task approval failed")


@app.action("factory_task_cancel")
def handle_task_cancel(ack, body, client, logger):
    ack()
    session_id = body["actions"][0]["value"]

    try:
        session = cancel_task_session(session_id)
        if not session:
            return
        channel_id = body["channel"]["id"]
        message_ts = body["message"]["ts"]
        _render_task_update(client, channel_id, message_ts, session)
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=message_ts,
            text=f"Task session {session_id} cancelled.",
        )
    except Exception:
        logger.exception("Task cancellation failed")


@app.action("factory_task_apply_proposal")
def handle_task_apply_proposal(ack, body, client, logger):
    ack()
    session_id = body["actions"][0]["value"]

    try:
        session = apply_task_proposal(session_id)
        if not session:
            return
        channel_id = body["channel"]["id"]
        message_ts = body["message"]["ts"]
        _render_task_update(client, channel_id, message_ts, session)
        _post_task_thread_reply(client, channel_id, message_ts, session)
    except Exception:
        logger.exception("Task proposal apply failed")


@app.event("message")
def handle_thread_message_events(body, client, logger):
    event = body.get("event", {})
    if event.get("subtype"):
        return
    if event.get("bot_id"):
        return
    if not event.get("thread_ts"):
        return
    if event.get("thread_ts") == event.get("ts"):
        return

    session = find_session_by_thread(
        channel_id=event["channel"],
        thread_ts=event["thread_ts"],
    )
    if not session:
        return
    if session.get("status") == "cancelled":
        return

    try:
        updated = add_task_reply(session["session_id"], event.get("text", ""))
        if not updated:
            return
        _render_task_update(client, event["channel"], event["thread_ts"], updated)
        _post_task_thread_reply(client, event["channel"], event["thread_ts"], updated)
    except Exception:
        logger.exception("Task thread reply handling failed")


if __name__ == "__main__":
    print("Starting Slack app in Socket Mode...")
    handler = SocketModeHandler(app, app_token)
    handler.start()
