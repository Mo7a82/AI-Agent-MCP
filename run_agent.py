"""Ask the Google Trends agent a question from the command line.

    python run_agent.py "What is trending in Saudi Arabia right now?"
    python run_agent.py            # interactive mode
"""

from __future__ import annotations

import asyncio
import sys

from dotenv import load_dotenv
from google.adk.runners import InMemoryRunner
from google.genai import types

load_dotenv()

from trends_agent.agent import root_agent  # noqa: E402  (load .env first)

APP_NAME = "google_trends_app"
USER_ID = "local_user"


async def ask(runner: InMemoryRunner, session_id: str, question: str) -> str:
    message = types.Content(role="user", parts=[types.Part(text=question)])
    answer = ""
    async for event in runner.run_async(user_id=USER_ID, session_id=session_id, new_message=message):
        for call in event.get_function_calls() or []:
            print(f"  [tool] {call.name}({dict(call.args or {})})", file=sys.stderr)
        if event.is_final_response() and event.content and event.content.parts:
            answer = "".join(p.text or "" for p in event.content.parts)
    return answer


async def main() -> None:
    runner = InMemoryRunner(agent=root_agent, app_name=APP_NAME)
    session = await runner.session_service.create_session(app_name=APP_NAME, user_id=USER_ID)
    try:
        if len(sys.argv) > 1:
            print(await ask(runner, session.id, " ".join(sys.argv[1:])))
            return
        print("Google Trends agent. Type a question, or 'exit' to quit.")
        while True:
            question = input("\nYou: ").strip()
            if question.lower() in {"exit", "quit", ""}:
                break
            print(f"\nAgent: {await ask(runner, session.id, question)}")
    finally:
        await runner.close()


if __name__ == "__main__":
    asyncio.run(main())
