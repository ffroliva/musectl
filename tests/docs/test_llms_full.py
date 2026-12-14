from pathlib import Path

from conftest import ROOT


def test_llms_full_contains_navigation_pages_and_no_excluded_pages(
    built_site: Path,
) -> None:
    text = (built_site / "llms-full.txt").read_text(encoding="utf-8")
    docs = ROOT / "docs"
    pages = (
        ("INDEX.md", "https://ffroliva.github.io/musectl/"),
        ("AUTHENTICATION.md", "https://ffroliva.github.io/musectl/authentication/"),
        ("USAGE.md", "https://ffroliva.github.io/musectl/usage/"),
        ("RECIPES.md", "https://ffroliva.github.io/musectl/recipes/"),
        ("MCP.md", "https://ffroliva.github.io/musectl/mcp/"),
        ("problems.md", "https://ffroliva.github.io/musectl/problems/"),
        ("VOICES.md", "https://ffroliva.github.io/musectl/voices/"),
        ("ARCHITECTURE.md", "https://ffroliva.github.io/musectl/architecture/"),
        ("CONFIGURATION.md", "https://ffroliva.github.io/musectl/configuration/"),
        ("DEVELOPMENT.md", "https://ffroliva.github.io/musectl/development/"),
        ("SECURITY.md", "https://ffroliva.github.io/musectl/security/"),
        ("PRIVACY.md", "https://ffroliva.github.io/musectl/privacy/"),
        (
            "LIVE_VERIFICATION_v0.2.0.md",
            "https://ffroliva.github.io/musectl/live-verification-v0.2.0/",
        ),
    )
    for source, url in pages:
        markdown = (docs / source).read_text(encoding="utf-8").strip()
        assert url in text
        assert markdown in text
    assert "Voice list: Muse text to speech" not in text
    assert (docs / "reference" / "voice-list.md").read_text(
        encoding="utf-8"
    ).strip() not in text


def test_llms_txt_links_to_llms_full(built_site: Path) -> None:
    text = (built_site / "llms.txt").read_text(encoding="utf-8")
    assert "https://ffroliva.github.io/musectl/llms-full.txt" in text
