# agent_collect/agent.py
import os
import json

from typing import Optional

import django
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from langchain.agents import create_agent
from langchain.messages import HumanMessage, SystemMessage, ToolMessage
from langchain.tools import tool, ToolRuntime
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore

from .tool import TOOLS, Context
from .prompt import SYSTEM_PROMPT
from .client import llm



# ==============================================================================
# Checkpointer (short-term memory per thread) + Store (long-term memory)
# ==============================================================================
checkpointer = MemorySaver()
store = InMemoryStore()


# ==============================================================================
# Long-term memory schema
# ==============================================================================



def _merge_memory(old: dict, new: dict) -> dict:
    """Merge new extracted data into existing memory without wiping old facts."""
    merged = dict(old)
    for key, value in new.items():
        if isinstance(value, list):
            merged[key] = list(dict.fromkeys([*old.get(key, []), *value]))  # union, keep order
        elif value is not None:
            merged[key] = value
    return merged


# ==============================================================================
# MEMORY TOOLS
# ==============================================================================


# ==============================================================================
# AGENT
# ==============================================================================
agent = create_agent(
    model=llm,
    tools=TOOLS,
    system_prompt=SYSTEM_PROMPT,
    checkpointer=checkpointer,
    store=store,
    context_schema=Context,
)


def _text(content) -> str:
    """AI message content can be a str or a list of blocks."""
    if isinstance(content, str):
        return content
    return "".join(
        b.get("text", "") if isinstance(b, dict) else str(b) for b in content
    )


# ==============================================================================
# CHAT LOOP
# ==============================================================================
def main():
    config = {"configurable": {"thread_id": "collect-session-1"}}
    context = Context(user_id="user-1")

    print("Collect Agent ready. Type 'quit' to exit.")
    while True:
        user_input = input("You: ")
        if user_input.strip().lower() == "quit":
            break
        if not user_input.strip():
            continue

        result = agent.invoke(
            {"messages": [HumanMessage(content=user_input)]},
            config=config,
            context=context,
        )
        print(f"Agent: {_text(result['messages'][-1].content)}")


if __name__ == "__main__":
    main()