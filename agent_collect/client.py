
import os

from dotenv import load_dotenv
from langchain_azure_ai.chat_models import AzureAIOpenAIApiChatModel
load_dotenv()

# ==============================================================================
# LLM
# ==============================================================================
llm = AzureAIOpenAIApiChatModel(
    endpoint=os.environ["AZURE_AI_PROJECT_ENDPOINT"],
    credential=os.environ["AZURE_AI_INFERENCE_CREDENTIAL"],
    model="gpt-6-luna",
)