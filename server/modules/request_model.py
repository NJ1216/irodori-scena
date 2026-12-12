from pydantic import BaseModel, ConfigDict

LLM_PROVIDER_PATTERN = "^(ollama|lmstudio|openai|scena-local)$"


class StrictRequestModel(BaseModel):
    """HTTP input model that rejects fields unsupported by the running API."""

    model_config = ConfigDict(extra="forbid")
