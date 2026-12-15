from __future__ import annotations

import json
from pathlib import Path

from musectl.adapters.noise.conversation_json import parse_history

_FIXTURE = Path(__file__).parents[1] / "noise" / "fixtures" / "chat_history_media.json"


def _page():
    return parse_history(json.loads(_FIXTURE.read_text(encoding="utf-8")), None)


def test_history_extracts_every_generated_media_form() -> None:
    page = _page()
    links = [link for message in page.transcript.messages for link in message.media]
    assert [(link.kind, link.source) for link in links] == [
        ("image", "workspace/imagine_media/fake-image.webp"),
        ("image", "workspace/imagine_media/fake-image.webp"),
        ("video", "workspace/imagine_media/fake-generated.mp4"),
        ("audio", "workspace/fake-folder/fake-speech.mp3"),
        ("file", "workspace/fake-folder/fake-doc.pdf"),
        ("video", "workspace/imagine_media/fake-video.mp4"),
    ]


def test_user_upload_forms_are_not_generated_media() -> None:
    message = _page().transcript.messages[0]
    assert message.media == ()


def test_image_path_form_is_extracted_from_recorded_fixture() -> None:
    message = _page().transcript.messages[1]
    assert any(
        link.source == "workspace/imagine_media/fake-image.webp"
        for link in message.media
    )


def test_resource_uri_form_is_extracted_from_recorded_fixture() -> None:
    message = _page().transcript.messages[2]
    assert message.media[0].source == "workspace/imagine_media/fake-video.mp4"


def test_payload_video_path_form_is_extracted_from_recorded_fixture() -> None:
    page = _page()
    assert any(
        link.source.endswith("fake-generated.mp4")
        for link in page.transcript.messages[1].media
    )


def test_payload_file_path_form_is_extracted_from_recorded_fixture() -> None:
    page = _page()
    assert any(
        link.source.endswith("fake-doc.pdf")
        for link in page.transcript.messages[1].media
    )


def test_payload_audio_path_form_is_extracted_from_recorded_fixture() -> None:
    page = _page()
    assert any(
        link.source.endswith("fake-speech.mp3")
        for link in page.transcript.messages[1].media
    )


def test_unknown_source_form_is_counted() -> None:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["result"]["chat_events"][2]["resources"].append(
        {"kind": "video", "uri": "https://invalid.example/media.mp4"}
    )
    page = parse_history(payload, None)
    assert page.transcript.messages[2].unknown_media == 1
