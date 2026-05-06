from openai import OpenAI
import logging
import os
import json


client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
logger = logging.getLogger(__name__)


def setup_agent(project_name: str, task: str) -> str:
    prompt = f"""
You are a setup agent for a factory automation simulation project.

Return ONLY valid JSON.
Do not include markdown fences.
Do not include explanations.

Task:
{task}

The project root is already fixed by the orchestrator.
Target project name:
{project_name}

All paths you return must be relative paths only.
Do NOT include "workspace/projects/{project_name}" in any path.
Examples:
- "simulation/__init__.py" ✅
- "tests/test_core.py" ✅
- "workspace/projects/{project_name}/simulation/__init__.py"

Commands must be minimal and safe.
The orchestrator will run every command from inside the project root.
If Git setup is needed, you may return any of these exact forms:
- "git init"
- "git add ."
- "git commit -m \\"Initial commit\\""
Do not append directory paths to commands.
Do not use any other shell commands.

Return this exact schema:
{{
  "directories": ["relative/path", "..."],
  "files": [
    {{
      "path": "relative/path/to/file",
      "content": "file content here"
    }}
  ],
  "commands": ["allowed shell command", "..."]
}}

Rules:
- Keep the project minimal.
- Use Python package structure.
- Create only basic starter files.
- If you initialize Git, include both staging and an initial commit when appropriate.
- Only use the allowed Git commands listed above.
- File paths must be relative, never absolute.

Generate a minimal initial project skeleton for a Python simulation project.
"""

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
    )

    usage = response.usage
    if usage:
        logger.info(
            "openai usage project=%s model=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s",
            project_name,
            response.model,
            getattr(usage, "prompt_tokens", None),
            getattr(usage, "completion_tokens", None),
            getattr(usage, "total_tokens", None),
        )
    else:
        logger.info(
            "openai usage project=%s model=%s usage_unavailable=true",
            project_name,
            response.model,
        )

    return response.choices[0].message.content


def plan_task_session(request: str, history: list[dict]) -> dict:
    history_lines = []
    for item in history[-8:]:
        role = item.get("role", "unknown")
        text = item.get("text", "")
        history_lines.append(f"{role}: {text}")

    prompt = f"""
You are coordinating a coding task over Slack.

Return ONLY valid JSON.
Do not include markdown fences.
Do not include explanations outside JSON.

Primary user request:
{request}

Recent conversation history:
{chr(10).join(history_lines) if history_lines else "(none)"}

Return this exact schema:
{{
  "summary": "short Korean summary for the current task state",
  "next_action": "analyze_repository | ask_clarification | wait_for_approval",
  "worker": "repo_analyst | none",
  "targets": ["README.md", "orchestrator/main.py"],
  "needs_approval": true,
  "needs_clarification": false,
  "question": "optional Korean question or empty string",
  "success_criteria": ["criterion 1", "criterion 2"]
}}

Rules:
- Write all fields in Korean.
- Keep the summary concise and action-oriented.
- Choose the next_action instead of relying on keyword rules.
- Use `analyze_repository` when the user wants code analysis, repository explanation, review, or documentation comparison.
- Use `ask_clarification` when the request is ambiguous enough that execution would be low quality without a follow-up question.
- Use `wait_for_approval` when you think the next concrete execution step should happen only after approval.
- Set worker to `repo_analyst` only when the next action is repository analysis.
- targets should list the most relevant repository paths when possible.
- question should be empty unless needs_clarification is true.
- success_criteria should be concrete and task-specific.
- Prefer practical engineering language, not motivational language.
"""

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
    )

    usage = response.usage
    if usage:
        logger.info(
            "openai task_planning prompt_tokens=%s completion_tokens=%s total_tokens=%s",
            getattr(usage, "prompt_tokens", None),
            getattr(usage, "completion_tokens", None),
            getattr(usage, "total_tokens", None),
        )

    return json.loads(response.choices[0].message.content)


def analyze_repository_task(request: str, history: list[dict], context_files: list[dict]) -> dict:
    history_lines = []
    for item in history[-8:]:
        role = item.get("role", "unknown")
        text = item.get("text", "")
        history_lines.append(f"{role}: {text}")

    context_lines = []
    for item in context_files:
        path = item.get("path", "")
        content = item.get("content", "")
        context_lines.append(f"FILE: {path}\n{content}")

    prompt = f"""
You are a coding agent reviewing a local repository for a Slack task.

Return ONLY valid JSON.
Do not include markdown fences.
Do not include explanations outside JSON.

Primary request:
{request}

Recent conversation history:
{chr(10).join(history_lines) if history_lines else "(none)"}

Repository context:
{chr(10).join(context_lines)}

Return this exact schema:
{{
  "summary": "short Korean summary of what you found",
  "findings": ["finding 1", "finding 2"],
  "recommended_changes": ["change 1", "change 2"],
  "follow_up_question": "optional Korean question or empty string"
}}

Rules:
- Write all fields in Korean.
- Be concrete and repository-specific.
- If the request is about README, compare documentation against the provided code context.
- findings should describe real gaps, mismatches, or notable confirmations.
- recommended_changes should be actionable and concise.
- If no change is needed, say so clearly in findings and recommended_changes.
"""

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
    )

    usage = response.usage
    if usage:
        logger.info(
            "openai repo_analysis prompt_tokens=%s completion_tokens=%s total_tokens=%s",
            getattr(usage, "prompt_tokens", None),
            getattr(usage, "completion_tokens", None),
            getattr(usage, "total_tokens", None),
        )

    return json.loads(response.choices[0].message.content)
