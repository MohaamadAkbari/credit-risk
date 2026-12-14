"""Phase 9 step 7 (ADR 0014, D247): the runbook covers every alert source of the thresholds it is written against,
so it cannot drift from the config. Each entry's heading carries a tag built from the config."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RUNBOOK = ROOT / "docs" / "runbook.md"
CONFIG = ROOT / "configs" / "monitoring_v2.yaml"


def expected_tags(cfg: dict) -> set[str]:
    tags = {f"[budget {e['monitor']} {e['statistic']}]" for e in cfg["weekly"]["statistics"]}
    tags |= {f"[fixed {f['monitor']} {f['statistic']}{' ' + f['key'] if f['key'] else ''} {f['window']}]"
             for f in cfg["fixed"]}
    tags |= {f"[reported {e['monitor']} {e['statistic']}]" for e in cfg["reported"]}
    if cfg["monthly"]["statistics"]:
        tags.add("[monthly M7 oe_lower]")
    return tags | {"[reported M9]"}


def entries(text: str) -> dict[str, str]:
    """Tag -> the entry's text (up to the next heading)."""
    out, parts = {}, re.split(r"^### ", text, flags=re.M)
    for part in parts[1:]:
        m = re.search(r"`(\[[^\]]+\])`", part.splitlines()[0])
        if m:
            out[m.group(1)] = part
    return out


def test_every_alert_source_of_the_v2_config_has_an_entry():
    cfg = yaml.safe_load(CONFIG.read_text())
    got = entries(RUNBOOK.read_text())
    missing = sorted(expected_tags(cfg) - set(got))
    assert not missing, f"runbook entries missing for {missing}"
    assert not sorted(set(got) - expected_tags(cfg)), "runbook entries for alert sources the config does not have"


def test_every_entry_says_what_to_check_who_decides_and_what_is_allowed():
    for tag, text in entries(RUNBOOK.read_text()).items():
        if tag.startswith("[reported"):
            assert "**Actions:**" in text, tag
            continue
        for part in ("**Measures:**", "**Scenarios:**", "**First checks:**", "**Decides:**", "**Actions:**"):
            assert part in text, f"{tag}: no {part}"


def test_the_runbook_names_the_config_it_is_written_against_and_d195s_actions():
    cfg = yaml.safe_load(CONFIG.read_text())
    text = RUNBOOK.read_text()
    assert cfg["fingerprint"][:8] in text and "--config v2" in text
    for phrase in ("reasonless decision", "registry's `production`", "total** upstream feed loss",
                   "send everything to review"):
        assert phrase in text, phrase


def test_section_3_states_d255_partial_feed_loss_never_pauses():
    text = RUNBOOK.read_text()
    sec = text[text.index("## 3."):text.index("## 4.")]
    for phrase in ("D255", "A partial feed loss never pauses scoring", "same day", "decision ids", "re-decided",
                   "**total**", "95% of a whole day"):
        assert phrase in sec, phrase
    assert "set after the scenarios" in sec and "(D256)" in text[text.index("## 5."):text.index("## 6.")]
