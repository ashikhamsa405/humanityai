"""Name redaction inside utterance text. All names are INVENTED."""

from classq.evidence import ClassEvidence
from classq.signals.pseudonym import Pseudonymiser, build_label_map, label_token_patterns, scrub

LABELS = build_label_map("Coach Thessaly Vornick", ["Zara Quennell", "Oriel's iPad", "__DAVROS__KEM__"])
# TUTOR, S1 = Zara, S2 = Oriel (device label), S3 = Davros (mangled label)


def _redact(text: str) -> str:
    return Pseudonymiser(LABELS).redact(text)[0]


def test_mid_sentence_and_sentence_initial_names():
    out = _redact("Okay so Zara played well. Zara. Good day, Oriel. Davros is next.")
    assert "Zara" not in out and "Oriel" not in out and "Davros" not in out
    assert out.count("S1") == 2 and "S2" in out and "S3" in out


def test_possessives_case_and_spelling_variants():
    out = _redact("That was zara's move, ZARA. Zahra and Oriell agree; davross too.")
    for name in ("zara", "zahra", "oriel", "davros"):
        assert name not in out.lower(), name
    assert "S1" in out and "S2" in out and "S3" in out


def test_tutor_name_in_text_becomes_tutor():
    out = _redact("Say thank you to Vornick sir. Thessaly is your coach.")
    assert "Vornick" not in out and "Thessaly" not in out and out.count("TUTOR") == 2


def test_unknown_lone_name_at_sentence_start_is_redacted():
    # a child who never spoke (not a speaker label) greeting at the start of a cue
    pz = Pseudonymiser(LABELS)
    out, _ = pz.redact("Merrowyn. Good day, sir.")
    assert "Merrowyn" not in out and out.startswith("[NAME].")
    out, _ = pz.redact("Merrowyn")
    assert out == "[NAME]"
    assert pz.redact("Okay. Exactly. Yep.")[0] == "Okay. Exactly. Yep."  # ordinary one-word sentences stay


def test_safety_pass_scrubs_every_string_field_and_counts():
    ev = ClassEvidence(recording_id="x", transcript_source="vtt",
                       opening_excerpt="[00:01] S1: hi Zara's friend",
                       key_moments=[{"t": "00:02", "dimension": "D1", "text": "QUENNELL waved"}],
                       language_notes="ok")
    payload, hits = scrub(ev.model_dump(mode="json"), label_token_patterns(LABELS))
    assert hits == 2
    blob = str(payload).lower()
    assert "zara" not in blob and "quennell" not in blob
    ClassEvidence.model_validate(payload)


def test_device_and_common_tokens_are_not_patterns():
    pats = {p.pattern.lower() for p, _ in label_token_patterns(build_label_map("Will Good", ["Sam's iPhone"]))}
    assert not any("ipad" in p or "iphone" in p or "will" in p or "good" in p for p in pats)
    assert any("sam" in p for p in pats)
