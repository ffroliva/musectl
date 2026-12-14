import pytest

from musectl.domain.script import MAX_SCRIPT_CHARS, ScriptIssue, check_script


def test_a_rare_cjk_character_is_not_an_emoji():
    assert ScriptIssue.EMOJI not in check_script("The name is \U00020bb7 today.")


@pytest.mark.parametrize(
    "emoji", ["\u231a", "\u23f0", "\u2b50", "\u25b6\ufe0f", "\u25fd"]
)
def test_an_emoji_below_the_main_blocks_is_refused(emoji):
    assert ScriptIssue.EMOJI in check_script(f"Well done {emoji} today.")


def test_an_html_entity_is_refused_before_it_is_sent():
    assert ScriptIssue.ENTITY in check_script("Tom &amp; Jerry came home.")
    assert check_script("Tom & Jerry came home.") == frozenset()


def test_text_like_r_and_d_is_not_an_entity():
    assert ScriptIssue.ENTITY not in check_script("We met at R&D; then left.")


@pytest.mark.parametrize("text", ["&amp;", "&#39;", "&#x41;", "&frac12;"])
def test_real_entities_are_refused(text):
    assert ScriptIssue.ENTITY in check_script(text)


@pytest.mark.parametrize("text", ["Tom &#X26; Jerry.", "Code &#XAB; here."])
def test_capital_x_hex_entity_is_refused(text):
    assert ScriptIssue.ENTITY in check_script(text)


def test_hex_without_x_is_not_an_entity():
    assert ScriptIssue.ENTITY not in check_script("code &#beef; here")


def test_clean_script_has_no_issues():
    assert check_script("She showed up at three in the morning.") == frozenset()


@pytest.mark.parametrize(
    ("text", "issue"),
    [
        ("She arrived at 3 a.m.", ScriptIssue.DIGITS),
        ("It cost $40.", ScriptIssue.CURRENCY),
        ("See https://example.com for more.", ScriptIssue.LINK),
        ("Write to me at a@b.com please.", ScriptIssue.LINK),
        ("She smiled 😀 at me.", ScriptIssue.EMOJI),
        ("[angrily] Get out of my house.", ScriptIssue.TAGS),
        ("Wait <break> then go.", ScriptIssue.TAGS),
        ("This is **important** news.", ScriptIssue.MARKDOWN),
        ("# Heading\nthen words.", ScriptIssue.MARKDOWN),
        ("That woman has NO SHAME at all.", ScriptIssue.SHOUTING),
        ("Marcus: I told her to leave.", ScriptIssue.SPEAKER_LABELS),
    ],
)
def test_flags_what_a_voice_would_read_wrongly(text, issue):
    assert issue in check_script(text)


def test_single_acronym_is_not_shouting():
    assert ScriptIssue.SHOUTING not in check_script("She called the FBI that night.")


def test_too_long_script_is_flagged():
    assert ScriptIssue.TOO_LONG not in check_script("a" * MAX_SCRIPT_CHARS)
    assert ScriptIssue.TOO_LONG in check_script("a" * (MAX_SCRIPT_CHARS + 1))


def test_single_letter_caps_words_are_not_shouting():
    assert ScriptIssue.SHOUTING not in check_script("I A am here.")


def test_indented_speaker_label_is_detected():
    assert ScriptIssue.SPEAKER_LABELS in check_script("  Lan: hi")


@pytest.mark.parametrize(
    ("low", "high"),
    [
        (0x1F000, 0x1FAFF),
        (0x2600, 0x27BF),
        (0x231A, 0x231B),
        (0x25FD, 0x25FE),
        (0x23E9, 0x23FA),
        (0x2B05, 0x2B07),
        (0x2B1B, 0x2B1C),
        (0x2B50, 0x2B55),
        (0xFE0F, 0xFE0F),
    ],
)
def test_emoji_range_boundaries(low, high):
    assert ScriptIssue.EMOJI not in check_script(chr(low - 1))
    assert ScriptIssue.EMOJI in check_script(chr(low))
    assert ScriptIssue.EMOJI in check_script(chr(high))
    assert ScriptIssue.EMOJI not in check_script(chr(high + 1))


def test_script_issue_messages():
    assert MAX_SCRIPT_CHARS == 4000
    assert (
        ScriptIssue.DIGITS
        == "contains digits: write numbers, prices, dates and units in words"
    )
    assert (
        ScriptIssue.CURRENCY
        == "contains %, $ or another currency symbol: write it out in words"
    )
    assert (
        ScriptIssue.LINK
        == "contains a link or email address: say it in words or leave it out"
    )
    assert ScriptIssue.ENTITY == "contains an HTML entity: write the character itself"
    assert ScriptIssue.EMOJI == "contains emoji: they are skipped or read out as names"
    assert (
        ScriptIssue.TAGS == "contains brackets or tags like [whispers]: remove the tags"
    )
    assert ScriptIssue.MARKDOWN == "contains markdown: write plain spoken text"
    assert (
        ScriptIssue.SHOUTING
        == "contains consecutive words in capitals: a voice may spell them out"
    )
    assert (
        ScriptIssue.SPEAKER_LABELS
        == "contains speaker labels like 'Lan:': labels are read aloud in a single-voice clip"
    )
    assert (
        ScriptIssue.TOO_LONG
        == "is longer than 4000 characters: split it into several clips"
    )


def test_speaker_labels_are_required_in_a_dialogue_not_an_issue():
    script = "Marcus: I told her to leave.\nElena: And what did she do?"
    assert check_script(script, multi_speaker=True) == frozenset()


def test_the_tag_message_names_no_flag_that_does_not_exist():
    assert "--turn-description" not in ScriptIssue.TAGS
    assert "remove the tags" in ScriptIssue.TAGS


@pytest.mark.parametrize(
    ("text", "linked"),
    [
        ("a@b.com", True),
        ("mail a@b.co.uk now", True),
        ("a@b..c", True),
        ("x@y@.c", True),
        ("@b.com", False),
        ("a@.c", False),
        ("a@b.", False),
        ("a@b .c", False),
        ("meet me @ noon.", False),
    ],
)
def test_what_counts_as_an_email_address(text, linked):
    assert (ScriptIssue.LINK in check_script(text)) is linked


@pytest.mark.parametrize(
    ("text", "labelled"),
    [
        ("Lan: hi", True),
        ("Mary Ann: hi", True),
        ("Bà Tư: chào", True),
        ("A1: hi", False),
        ("A_b: hi", False),
        ("Mr. Fox: hi", False),
        ("lan: hi", False),
        ("Lan:hi", False),
    ],
)
def test_what_counts_as_a_speaker_label(text, labelled):
    assert (ScriptIssue.SPEAKER_LABELS in check_script(text)) is labelled
