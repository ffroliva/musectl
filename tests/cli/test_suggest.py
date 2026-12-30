import argparse
import json
import shlex

import pytest

from musectl.cli import advice, build_parser, run

CORRECTIONS = [
    (["vidoe", "t2v", "x"], "video t2v x"),
    (["video", "t2", "x"], "video t2v x"),
    (["t2v", "x"], "video t2v x"),
    (["tts", "hi", "--voice", "Helio"], "voice tts hi --voice Helio"),
    (["login"], "auth login"),
    (["cred", "--json"], "credits --json"),
    (["--json", "credits"], "credits --json"),
    (["vidoe", "t2v", "x", "--aspcet", "9:16"], "video t2v x --aspect 9:16"),
    (["video", "t2v", "x", "--aspcet=9x16"], "video t2v x --aspect=9:16"),
    (["video", "t2v", "x", "--aspect", "16x9"], "video t2v x --aspect 16:9"),
    (["video", "t2v", "x", "--aspect", "16-9"], "video t2v x --aspect 16:9"),
    (["video", "t2v", "x", "--out", "d"], "video t2v x --out-dir d"),
    (["voice", "tts", "hi", "--out", "d"], "voice tts hi --out-dir d"),
    (["image", "t2i", "x", "--outdir", "d"], "image t2i x --out-dir d"),
    (["video", "t2v", "x", "--duration", "5"], "video t2v x"),
    (["video", "t2v", "--model", "m", "x"], "video t2v x"),
    (["image", "t2i", "x", "--count=2", "--json"], "image t2i x --json"),
    (["video", "i2v", "x.png", "--aspect", "9:16"], "video i2v x.png"),
    (["vidoe", "t2v", "--", "--aspcet"], "video t2v -- --aspcet"),
    (["--transport", "nosie", "auth", "status"], "--transport noise auth status"),
    (["--transport", "nosie", "chat", "lst"], "--transport noise chat list"),
    (["--transport=brwser", "auth", "status"], "--transport=browser auth status"),
    (["--debug-wire", "vidoe", "t2v", "x"], "--debug-wire video t2v x"),
    (["video", "t2v", "x", "--duration"], "video t2v x"),
]


@pytest.fixture(autouse=True)
def _run_in_tmp_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def _rejected(argv, deps, capsys) -> str:
    """Run a wrong command line without --json and return what stderr says."""
    with pytest.raises(SystemExit) as exc:
        run(argv, deps)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("usage: musectl")
    assert ": error: " in err
    return err


def _suggested(text: str) -> list[str]:
    line = text.split("Did you mean: ")[1].splitlines()[0]
    program, *argv = shlex.split(line)
    assert program == "musectl"
    return argv


@pytest.mark.parametrize(("argv", "corrected"), CORRECTIONS, ids=str)
def test_a_typo_gets_a_command_line_the_parser_accepts(
    argv, corrected, deps, gateway, capsys
):
    if "--json" in argv:
        assert run(argv, deps) == 2
        advised = json.loads(capsys.readouterr().out)["error"]["remediation"]
    else:
        advised = _rejected(argv, deps, capsys)

    assert _suggested(advised) == corrected.split()
    build_parser().parse_args(_suggested(advised))
    assert gateway.turns == []


@pytest.mark.parametrize(
    "argv",
    [
        [*command, *(["--nope"] if option == "--out=" else []), option]
        for command in (
            ["image", "t2i", "x"],
            ["video", "t2v", "x"],
            ["voice", "tts", "hi"],
        )
        for option in ("--out", "--out=", "--out-dir")
    ],
    ids=str,
)
def test_trailing_output_option_is_a_usage_error_without_a_traceback(
    argv, deps, gateway, capsys
):
    with pytest.raises(SystemExit) as exc:
        run(argv, deps)

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("usage: musectl")
    assert ": error: " in captured.err
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out
    assert gateway.turns == []


@pytest.mark.parametrize(
    ("argv", "words"),
    [
        (["video", "t2v", "x", "--duration", "5"], "write the length in the prompt"),
        (["video", "t2v", "x", "--model", "m"], "no model control"),
        (["image", "t2i", "x", "--count", "2"], "no count control"),
        (["video", "i2v", "x.png", "--aspect", "9:16"], "source picture's shape"),
    ],
)
def test_an_option_muse_does_not_have_says_why(argv, words, deps, capsys):
    assert words in _rejected(argv, deps, capsys)


def test_with_json_the_advice_is_the_remediation(deps, capsys):
    assert run(["vidoe", "t2v", "x", "--json"], deps) == 2

    captured = capsys.readouterr()
    error = json.loads(captured.out)["error"]
    assert error["remediation"] == "Did you mean: musectl video t2v x --json"
    assert "invalid choice" in error["detail"]
    assert captured.err == ""


@pytest.mark.parametrize(
    ("argv", "command"),
    [
        (["video", "t2v"], "video t2v"),
        (["video", "r2v", "x"], "video r2v"),
        (["vidoe", "r2v", "x"], "video r2v"),
        (["image", "i2i", "--json"], "image i2i"),
    ],
)
def test_a_missing_argument_shows_the_commands_example(argv, command, deps, capsys):
    run_json = [*argv, *([] if "--json" in argv else ["--json"])]

    assert run(run_json, deps) == 2

    error = json.loads(capsys.readouterr().out)["error"]
    assert error["remediation"] == f"Example: {advice.EXAMPLES[command]}"


@pytest.mark.parametrize(
    ("argv", "words"),
    [
        (["video"], "`musectl video` needs a subcommand: t2v, i2v, r2v"),
        (["auth"], "needs a subcommand: login, status, logout"),
        (["vidoe"], "`musectl video` needs a subcommand"),
        ([], "`musectl --help`"),
        ([], "`musectl docs`"),
        (["nonsense"], "`musectl docs`"),
    ],
)
def test_advice_without_a_command_to_propose(argv, words, deps, capsys):
    err = _rejected(argv, deps, capsys)

    assert words in err
    assert "Did you mean" not in err


@pytest.mark.parametrize(
    "argv",
    [
        ["video", "t2v", "x", "--nope"],
        ["video", "t2v", "x", "--aspect", "1:1"],
        ["video", "t2v", "x", "y"],
        ["video", "t2v", "x", "--aspect"],
        ["credits", "--aspect", "9:16"],
        ["image", "t2i", "x", "--aspect", "1:2"],
        ["image", "t2i", "x", "--aspect", "6:9"],
    ],
)
def test_no_advice_is_better_than_a_guess(argv, deps, capsys):
    err = _rejected(argv, deps, capsys)

    assert "Did you mean" not in err
    assert err.rstrip().splitlines()[-1].startswith("musectl")


@pytest.mark.parametrize(
    ("platform", "value", "quoted"),
    [
        ("win32", "a red fox", '"a red fox"'),
        ("win32", "it's & more", '"it\'s & more"'),
        ("win32", "costs $5", "'costs $5'"),
        ("win32", 'say "hi" it\'s', "'say \"hi\" it''s'"),
        ("win32", "C:\\my dir\\", '"C:\\my dir\\\\"'),
        ("win32", "", '""'),
        ("win32", "plain\\path.png", "plain\\path.png"),
        ("linux", "it's a $fox", "'it'\"'\"'s a $fox'"),
        ("linux", "plain", "plain"),
    ],
)
def test_the_users_arguments_are_quoted_for_the_platform(
    platform, value, quoted, monkeypatch
):
    monkeypatch.setattr(advice.sys, "platform", platform)

    assert advice.command_line([value]) == f"musectl {quoted}"


def test_checking_a_suggestion_prints_no_help(deps, capsys):
    with pytest.raises(SystemExit):
        run(["vidoe", "t2v", "--help"], deps)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Did you mean: musectl video t2v --help" in captured.err


def _advice(*argv: str) -> str:
    from musectl.cli import build_parser
    from musectl.cli.advice import advise

    return advise(build_parser(), list(argv)) or ""


@pytest.mark.parametrize(
    ("argv", "suggested"),
    [
        # A right subcommand under the wrong group never changes the media kind.
        (["image", "t2v", "x"], "video t2v x"),
        (["video", "t2i", "x"], "image t2i x"),
        # A file name is not turned into a directory.
        (["video", "t2v", "x", "--out", "clip.mp4"], "video t2v x --out-file clip.mp4"),
        (["video", "t2v", "x", "--out=clip.mp4"], "video t2v x --out-file=clip.mp4"),
        (["video", "t2v", "x", "--out=clips"], "video t2v x --out-dir=clips"),
        (["voice", "tts", "x", "--out=takes"], "voice tts x --out-dir=takes"),
        (["voice", "tts", "x", "--out", "a.mp3"], "voice tts x --out-file a.mp3"),
        (["image", "t2i", "x", "--out-dir", "a.webp"], "image t2i x --out-file a.webp"),
    ],
)
def test_a_suggestion_keeps_what_the_user_meant(
    argv: list[str], suggested: str
) -> None:
    assert f"Did you mean: musectl {suggested}" in _advice(*argv)


@pytest.mark.parametrize(
    "argv",
    [["voice", "tts", "x", "--speed", "2"], ["video", "t2v", "x", "--no-json"]],
)
def test_an_unrelated_option_is_not_offered(argv: list[str]) -> None:
    assert "Did you mean" not in _advice(*argv)


def test_the_wrong_group_of_a_command_that_needs_more_shows_its_example() -> None:
    assert "Example: musectl image i2i" in _advice("video", "i2i", "x")


def test_powershell_quote_characters_are_escaped(monkeypatch) -> None:
    from musectl.cli.advice import command_line

    monkeypatch.setattr("sys.platform", "win32")
    assert command_line(["$5 at the fox\u2019s"]) == (
        "musectl '$5 at the fox\u2019\u2019s'"
    )
    assert command_line(["say \u201chi\u201d"]) == "musectl 'say \u201chi\u201d'"


@pytest.mark.parametrize(
    ("argv", "suggested"),
    [
        (["image", "t2i", "x", "--outdir", "d"], "image t2i x --out-dir d"),
        (["video", "t2v", "x", "--outdir", "a.MP4"], "video t2v x --out-file a.MP4"),
        (["image", "i2i", "x", "--rfe", "a.png"], "image i2i x --ref a.png"),
    ],
)
def test_plain_typos_of_short_options_are_corrected(
    argv: list[str], suggested: str
) -> None:
    assert f"Did you mean: musectl {suggested}" in _advice(*argv)


@pytest.mark.parametrize(
    "argv",
    [
        ["image", "t2i", "x", "--out-dir", "fox.png"],
        ["image", "t2i", "x", "--out-dir", "hi.mp3"],
        ["voice", "tts", "x", "--out", "a.wav"],
        ["voice", "tts", "x", "--out", "hi.m4a"],
        ["image", "t2i", "x", "--out-dir", "a.gif"],
        ["image", "t2i", "x", "--out=fox.png"],
        ["image", "t2i", "--out=fox.png"],
        ["video", "t2v", "x", "--out=a.mov"],
        ["video", "t2v", "--out=a.mov"],
        ["video", "t2v", "x", "--out", "a.mov"],
        ["image", "t2i", "x", "--outfile", "fox.png"],
        ["image", "t2i", "x", "--out-fiel", "fox.mp4"],
    ],
)
def test_a_file_the_command_cannot_write_gets_no_rewrite(argv: list[str]) -> None:
    assert "Did you mean" not in _advice(*argv)


@pytest.mark.parametrize("path", ["image t2i", "video t2v", "voice tts"])
def test_ambiguous_out_always_prefers_directory_option(path: str) -> None:
    assert "--out-dir" in _advice(*path.split(), "x", "--out", "d")


@pytest.mark.parametrize("argv", [["--out", "x.mp3"], ["--outdir", "x"]])
def test_a_parser_without_commands_gets_advice_not_a_crash(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(exit_on_error=False)
    parser.add_argument("--out-dir")
    advice.advise(parser, argv)
