from openai import OpenAI
import os


client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))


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

    return response.choices[0].message.content
