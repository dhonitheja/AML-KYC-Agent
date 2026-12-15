from io import BytesIO
import json
import subprocess

from PIL import Image
import pytest

from local_ocr import extract_page, MAX_BYTES
from private_model import minimize, check_private_model


@pytest.mark.parametrize("mode,extra", [
    ("anthropic", {}), ("stub", {"INVESTIGATOR_EGRESS": "enabled"}),
    ("local", {"LOCAL_LLM_URL": "https://example.invalid"}), ("unknown", {})])
def test_private_provider_denied(mode, extra):
    with pytest.raises(SystemExit):
        check_private_model({"PRIVATE_INFERENCE": "1", **extra}, mode)


def test_local_provider_and_stub():
    for mode in ["local", "stub"]:
        check_private_model({"PRIVATE_INFERENCE": "1", "LOCAL_LLM_URL": "http://llm:11434"}, mode)


def test_private_aliases_preserve_links_without_modifying_source():
    row = dict(counterparty="Synthetic Pty", channel="untrusted field", id="demo1")
    packet = dict(transaction=row, history=[dict(row, id="demo2")],
                  screenings=[dict(name="Synthetic Pty", hits=[dict(listed_name="Synthetic Limited",
                                  matched_name="Synthetic Pty")])])
    clean = minimize(packet)
    assert clean["transaction"]["counterparty"] == clean["screenings"][0]["hits"][0]["matched_name"]
    assert "Synthetic" not in json.dumps(clean) and "untrusted" not in json.dumps(clean)
    assert packet["transaction"]["counterparty"] == "Synthetic Pty"


def test_local_ocr_strips_metadata(monkeypatch):
    def run(cmd, **opts):
        assert cmd[0] == "tesseract" and opts["input"].startswith(b"P5")
        assert opts["timeout"] == 12 and b"metadata" not in opts["input"]
        return subprocess.CompletedProcess(cmd, 0, stdout=b"Name: Example")
    monkeypatch.setattr(subprocess, "run", run)
    image = BytesIO()
    Image.new("RGB", (300, 100)).save(image, format="PNG")
    assert extract_page(image.getvalue() + b"metadata") == "Name: Example"


@pytest.mark.parametrize("size", [0, 20, MAX_BYTES + 1])
def test_invalid_images_rejected(size):
    with pytest.raises(ValueError):
        extract_page(b"x" * size)
