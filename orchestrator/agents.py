from openai import OpenAI
import os


client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))


def setup_agent(task: str) -> str:
    prompt = f"""
You are a setup agent for a factory automation simulation project.

Return ONLY valid JSON.
Do not include markdown fences.
Do not include explanations.

Task:
{task}

The project root is already fixed by the orchestrator.
All paths you return must be relative paths only.
Do NOT include "workspace/app" in any path.
Examples:
- "simulation/__init__.py" ✅
- "tests/test_core.py" ✅
- "workspace/app/simulation/__init__.py" 

Commands must be minimal and safe.
If git is needed, return exactly:
"git init"
Do not append directory paths to commands.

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
- Commands must be minimal and safe.
- Prefer commands like 'git init' only.
- File paths must be relative, never absolute.

Generate a minimal initial project skeleton for a Python simulation project.
"""

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
    )

    return response.choices[0].message.content
