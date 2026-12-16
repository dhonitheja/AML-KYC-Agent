import pytest

import llm
import investigator as inv
from private_model import check_private_model


class FakeBedrock:
    def __init__(self, response=None, error=None):
        self.response = response or {"stopReason": "end_turn", "output": {"message": {
            "role": "assistant", "content": [{"text": '{"summary":"ok"}'}]}}}
        self.error = error
        self.calls = []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def test_bedrock_uses_converse_shape_and_returns_configured_model():
    client = FakeBedrock()
    model = llm.BedrockLLM("us-east-1", "amazon.nova-lite-v1:0", 5, client=client)
    assert model.complete("SYS", "USR") == ('{"summary":"ok"}', "amazon.nova-lite-v1:0")
    assert client.calls == [{
        "modelId": "amazon.nova-lite-v1:0",
        "system": [{"text": "SYS"}],
        "messages": [{"role": "user", "content": [{"text": "USR"}]}],
        "inferenceConfig": {"maxTokens": 4096, "temperature": 0},
    }]


def test_bedrock_guardrail_is_optional_and_explicit():
    client = FakeBedrock()
    llm.BedrockLLM("us-east-1", "model", 5, "gr-1", "1", client=client).complete("S", "U")
    assert client.calls[0]["guardrailConfig"] == {"guardrailIdentifier": "gr-1", "guardrailVersion": "1"}


@pytest.mark.parametrize("reason", ["max_tokens", "content_filtered", "guardrail_intervened"])
def test_bedrock_stops_are_non_retryable(reason):
    model = llm.BedrockLLM("us-east-1", "model", 5,
                           client=FakeBedrock({"stopReason": reason, "output": {}}))
    with pytest.raises(llm.ModelError) as exc:
        model.complete("S", "U")
    assert exc.value.tag == f"stop_reason:{reason}" and not exc.value.retryable


def test_bedrock_config_requires_region_and_model():
    with pytest.raises(SystemExit, match="AWS_REGION"):
        inv.load_model_config({"LLM_MODE": "bedrock", "BEDROCK_MODEL_ID": "model"})
    with pytest.raises(SystemExit, match="BEDROCK_MODEL_ID"):
        inv.load_model_config({"LLM_MODE": "bedrock", "AWS_REGION": "us-east-1"})


def test_bedrock_config_uses_iam_not_api_key():
    cfg = inv.load_model_config({"LLM_MODE": "bedrock", "AWS_REGION": "us-east-1",
                                 "BEDROCK_MODEL_ID": "model", "DATA_CLASSIFICATION": "synthetic"})
    assert cfg.llm_mode == "bedrock" and cfg.model == "model" and cfg.api_key is None


def test_bedrock_customer_data_fails_closed():
    base = {"LLM_MODE": "bedrock", "AWS_REGION": "us-east-1", "BEDROCK_MODEL_ID": "model"}   # classification unset = customer
    for extra in ({}, {"PRIVATE_INFERENCE": "1", "BEDROCK_PRIVATE_ENDPOINT": "1"},
                  {"BEDROCK_PRIVATE_ENDPOINT": "1", "BEDROCK_GUARDRAIL_ID": "g", "BEDROCK_GUARDRAIL_VERSION": "1"}):
        with pytest.raises(SystemExit, match="customer data"):
            inv.load_model_config({**base, **extra})
    cfg = inv.load_model_config({**base, "PRIVATE_INFERENCE": "1", "BEDROCK_PRIVATE_ENDPOINT": "1",
                                 "BEDROCK_GUARDRAIL_ID": "g", "BEDROCK_GUARDRAIL_VERSION": "1"})
    assert cfg.llm_mode == "bedrock"


def test_private_bedrock_requires_private_endpoint():
    with pytest.raises(SystemExit):
        check_private_model({"PRIVATE_INFERENCE": "1"}, "bedrock")
    check_private_model({"PRIVATE_INFERENCE": "1", "BEDROCK_PRIVATE_ENDPOINT": "1"}, "bedrock")
