"""Recognise unambiguous planner instructions even when the chat provider is offline."""
import re


def parse_plan_request(text):
    command = re.sub(r"^(?:/plan\s+|please\s+)+", "", text.lower().strip()).rstrip(".!")
    command = re.sub(r"\b(mf|mv|cc|mc)[ -]?(\d{1,2})\b",
                     lambda m: f"{m[1].upper()}-{int(m[2]):02d}", command)
    vessel, cargo = r"(M[FV]-\d{2})", r"([CM]C-\d{2})"
    if match := re.fullmatch(fr"(?:assign|pin|put|move) {vessel} (?:to|on|onto) {cargo}", command):
        return dict(action="pin", vessel_id=match[1], cargo_id=match[2])
    if match := re.fullmatch(fr"(?:replace (?:the vessel (?:on|for) )?{cargo}(?:'s vessel)? with|give {cargo} to) {vessel}", command):
        return dict(action="pin", vessel_id=match[3], cargo_id=match[1] or match[2])
    if match := re.fullmatch(fr"swap {vessel} (?:and|with) {vessel}", command):
        return dict(action="swap", vessel_id=match[1], other_vessel=match[2])
    if match := re.fullmatch(fr"unpin {vessel}", command):
        return dict(action="unpin", vessel_id=match[1])
    if match := re.fullmatch(fr"(?:keep|leave) {vessel} idle", command):
        return dict(action="rule", vessel_id=match[1], rule="idle")
    if match := re.fullmatch(fr"impose (committed|market) cargo(?:es)? only on {vessel}", command):
        return dict(action="rule", vessel_id=match[2], rule=match[1])
    if match := re.fullmatch(fr"allow {vessel} to carry any cargo", command):
        return dict(action="rule", vessel_id=match[1], rule="any")
    if re.fullmatch(r"(?:restrict (?:all )?charters to committed cargo(?:es)?(?: only)?|impose committed cargo(?:es)? only on (?:all )?charters)", command):
        return dict(action="charter_rule", rule="committed")
    if command in {"allow charters to carry any cargo", "let charters carry any cargo"}:
        return dict(action="charter_rule", rule="any")
    if command in {"reset plan edits", "reset the plan", "reset the fleet plan"}:
        return dict(action="reset")
    return None


def parse_replacement_request(text):
    """A request to replace a cargo's vessel without naming the new one, such as "help replace MC-05
    with another vessel with laycan more than 3 days". Returns (cargo_id, min_slack_days or None)."""
    lowered = text.lower()
    if not re.search(r"\b(?:replac\w*|reassign\w*|swap out|another vessel|different vessel)\b", lowered):
        return None
    cargoes = {f"{m[1].upper()}-{int(m[2]):02d}" for m in re.finditer(r"\b(cc|mc)[ -]?0*(\d{1,2})\b", lowered)}
    if len(cargoes) != 1 or re.search(r"\b(?:mf|mv)[ -]?\d{1,2}\b", lowered):
        return None
    slack = None
    if re.search(r"\b(?:slack|laycan|buffer|margin)\b", lowered):
        if match := re.search(r"(\d+(?:\.\d+)?)\s*(?:\+\s*)?(?:days?|d)\b", lowered):
            slack = float(match[1])
    return cargoes.pop(), slack
