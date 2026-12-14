from dataclasses import FrozenInstanceError

import pytest

from musectl.domain.library import (
    LibraryItem,
    LibraryView,
    MediaRef,
    SignedUrl,
    WorkspaceFile,
    WorkspacePath,
)
from musectl.domain.problem import MuseProblem

ALLOWED_HOSTS = frozenset({"cdn.muse.ai", "media.muse.ai"})


@pytest.mark.parametrize(
    ("raw_url", "secret_fragment"),
    [
        ("http://cdn.muse.ai/files/a.png?sig=secret1", "secret1"),
        ("https://evil.example/files/a.png?sig=secret2", "evil.example"),
        ("https://cdn.muse.ai.evil.example/a.png?sig=secret3", "evil.example"),
        ("file:///etc/passwd", "etc/passwd"),
        ("ftp://cdn.muse.ai/a.png", "cdn.muse.ai"),
        ("", None),
        ("https:///no-host/a.png", "no-host"),
    ],
)
def test_signed_url_refuses_http_and_unlisted_hosts(
    raw_url: str, secret_fragment: str | None
) -> None:
    with pytest.raises(MuseProblem) as exc_info:
        SignedUrl.parse(raw_url, ALLOWED_HOSTS)
    problem = exc_info.value.problem
    assert problem.type.endswith("#invalid-input")
    assert problem.detail
    if secret_fragment is not None:
        assert secret_fragment not in problem.detail


@pytest.mark.parametrize(
    "raw_url",
    [
        "https://user@cdn.muse.ai/a.png",
        "https://user:pass@cdn.muse.ai/a.png",
        "https://:pass@cdn.muse.ai/a.png",
        "https://@cdn.muse.ai/a.png",
        "https://cdn.muse.ai:8443/a.png",
        "https://cdn.muse.ai:80/a.png",
        "https://cdn.muse.ai:abc/a.png",
        "https://cdn.muse.ai:99999/a.png",
        "https://cdn.muse.ai/a.png\r\nX-Injected: 1",
        "https://cdn.muse.ai/a.png\x00",
    ],
)
def test_signed_url_refuses_userinfo_bad_port_and_control_chars(raw_url: str) -> None:
    with pytest.raises(MuseProblem) as exc_info:
        SignedUrl.parse(raw_url, ALLOWED_HOSTS)
    problem = exc_info.value.problem
    assert problem.type.endswith("#invalid-input")
    assert "cdn.muse.ai" not in problem.detail


def test_signed_url_accepts_port_443_and_case_insensitive_host() -> None:
    url = SignedUrl.parse(
        "https://CDN.MUSE.AI:443/assets/clip.mp4?token=abc",
        frozenset({"CDN.Muse.AI"}),
    )
    assert url.url == "https://CDN.MUSE.AI:443/assets/clip.mp4?token=abc"
    assert url.display() == "https://cdn.muse.ai/assets/clip.mp4"


def test_signed_url_repr_and_str_hide_query_and_fragment() -> None:
    signed = SignedUrl.parse(
        "https://cdn.muse.ai/files/render.png?X-Sig=topsecret&expires=999#frag",
        ALLOWED_HOSTS,
    )
    expected_display = "https://cdn.muse.ai/files/render.png"
    assert signed.display() == expected_display
    assert str(signed) == expected_display
    assert expected_display in repr(signed)
    assert "topsecret" not in repr(signed)
    assert "expires" not in repr(signed)
    assert "frag" not in repr(signed)

    no_path = SignedUrl.parse("https://cdn.muse.ai?X-Sig=secret", ALLOWED_HOSTS)
    assert no_path.display() == "https://cdn.muse.ai"
    assert "secret" not in repr(no_path)

    item = LibraryItem(
        id="i1",
        view=LibraryView.IMAGES,
        title="Render",
        created_at=None,
        size=None,
        mime_type="image/png",
        ref=signed,
    )
    assert "topsecret" not in repr(item)


def test_signed_url_cannot_be_instantiated_directly() -> None:
    with pytest.raises(TypeError):
        SignedUrl("https://cdn.muse.ai/a.png")  # type: ignore[call-arg]


def test_media_ref_immutability_equality_and_exhaustive_match() -> None:
    wf = WorkspaceFile(path=WorkspacePath.parse("a/b.png"))
    su = SignedUrl.parse("https://cdn.muse.ai/a/b.png?sig=1", ALLOWED_HOSTS)
    su_same = SignedUrl.parse("https://cdn.muse.ai/a/b.png?sig=1", ALLOWED_HOSTS)

    assert su == su_same
    assert hash(su) == hash(su_same)

    for obj, field in ((wf, "path"), (su, "url")):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, "changed")

    def describe(ref: MediaRef) -> str:
        match ref:
            case WorkspaceFile(path):
                return f"workspace:{path.text}"
            case SignedUrl(url):
                assert url.startswith("https://")
                return f"signed:{ref.display()}"

    assert describe(wf) == "workspace:a/b.png"
    assert describe(su) == "signed:https://cdn.muse.ai/a/b.png"
