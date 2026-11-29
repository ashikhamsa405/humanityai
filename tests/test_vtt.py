from classq.ingest.vtt import fmt_ts, parse_vtt, parse_vtt_text, split_speaker


def test_parses_all_cues_with_speakers(class_vtt):
    cues = parse_vtt(class_vtt)
    assert len(cues) == 15
    assert cues[0].start == 5.0 and cues[0].end == 8.0
    assert cues[0].speaker == "Coach Brindlewood"
    assert cues[0].text.startswith("Good evening everyone")


def test_audio_shared_lines_are_flagged_and_attributed(class_vtt):
    shared = [c for c in parse_vtt(class_vtt) if c.shared]
    assert len(shared) == 2
    assert all(c.speaker == "Coach Brindlewood" for c in shared)
    assert shared[0].text.startswith("In this video")


def test_labels_differing_in_case_are_merged(class_vtt):
    labels = {c.speaker for c in parse_vtt(class_vtt)}
    assert "coach brindlewood" not in labels


def test_mangled_and_device_labels_kept_as_speakers(class_vtt):
    labels = {c.speaker for c in parse_vtt(class_vtt)}
    assert "__ZEPHYRINE__OSK__" in labels
    assert "Marlowe's iPhone" in labels


def test_handles_bom_crlf_no_ids_multiline_hours_and_junk():
    raw = (
        "﻿WEBVTT\r\n\r\nNOTE this is a comment\r\n\r\n"
        "01:02:03.500 --> 01:02:05.000 align:start\r\nAlpha Tester: first line\r\nsecond line\r\n\r\n"
        "garbage block without timing\r\n\r\n"
        "00:10.000 --> 00:12.250\r\nno speaker label here\r\n\r\n"
        "00:00:20.000 --> 00:00:21.000\r\n\r\n"
    )
    cues = parse_vtt_text(raw)
    assert len(cues) == 2
    assert cues[0].start == 10.0 and cues[0].speaker is None
    assert cues[1].start == 3723.5
    assert cues[1].text == "first line second line"
    assert cues[1].speaker == "Alpha Tester"


def test_split_speaker_rejects_long_prefixes():
    speaker, text, shared = split_speaker("so the answer to this long question is clearly this: e4")
    assert speaker is None and not shared
    assert split_speaker("Audio shared by Some Host: music") == ("Some Host", "music", True)


def test_fmt_ts_does_not_wrap_minutes():
    assert fmt_ts(0) == "00:00"
    assert fmt_ts(65.4) == "01:05"
    assert fmt_ts(3725) == "62:05"
