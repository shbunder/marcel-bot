"""Whether the daily limits can price what a model answers."""

from pydantic_ai.messages import ModelResponse
from pydantic_ai.models import parse_model_id


def priced(model: str) -> bool:
    """Whether the model library's price list knows this model, asked the way the daily limits ask. One it does not
    know is counted as nothing, so it is used only where nothing is counted: on an account that is free."""
    try:
        provider, name = parse_model_id(model)
        ModelResponse(parts=[], model_name=name, provider_name=provider).cost()
    except (LookupError, ValueError):
        return False
    return True
