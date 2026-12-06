# ==============================================================================
# TODO Checklist: Implement the Collect Agent (agent_collect/agent.py)
# ==============================================================================
#
# 1. Required Imports
#    - Import `TOOLS` from `.tool` (or `agent_collect.tool`)
#    - Import `SYSTEM_PROMPT` from `.prompt` (or `agent_collect.prompt`)
#    - Import your LangChain / LangGraph chat model (e.g. `ChatGoogleGenerativeAI`, `ChatOpenAI`, etc.)
#    - Import agent builder (e.g. `create_react_agent` from `langgraph.prebuilt` or `create_tool_calling_agent` + `AgentExecutor` from `langchain.agents`)
#    - Import checkpointer/memory for chat history (e.g. `MemorySaver` from `langgraph.checkpoint.memory`)
#    - Ensure Django is initialized before importing models/tools if running standalone:
#      `os.environ.setdefault("DJANGO_SETTINGS_MODULE", "<your_project>.settings")` and `django.setup()`
#
# 2. Configure the LLM / Model
#    - Instantiate the chat model with your API key and desired temperature (e.g. `temperature=0`).
#    - Example: `llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0)`
#
# 3. Wire TOOLS and SYSTEM_PROMPT into the Agent
#    - Pass `llm`, `tools=TOOLS`, and `prompt=SYSTEM_PROMPT` (or `state_modifier=SYSTEM_PROMPT` in LangGraph)
#      into `create_react_agent(llm, TOOLS, prompt=SYSTEM_PROMPT, checkpointer=memory)`.
#
# 4. State, Memory, and Checkpointer
#    - Initialize `memory = MemorySaver()` so the agent remembers previous turns.
#    - Use a `config = {"configurable": {"thread_id": "collect-session-1"}}` when invoking.
#
# 5. Build a Simple Chat Loop
#    - Print a welcome message.
#    - Loop:
#        - Read user input with `input("You: ")`.
#        - If `user_input.strip().lower() == "quit"`, break out of the loop.
#        - Skip empty inputs.
#        - Send `{"messages": [("user", user_input)]}` with `config` to `agent.invoke(...)`.
#        - Extract the last AI message content and print `f"Agent: {reply}"`.
#
# 6. Run / Invoke the Agent
#    - Guard with `if __name__ == "__main__":`
#    - Run from the project root so Django settings and `agent_collect` are on `PYTHONPATH`.
