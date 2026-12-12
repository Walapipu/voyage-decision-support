import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from voyage.chat import chat_reply
from voyage.plan import DEFAULT_CONTROLS
from voyage.plan_requests import parse_plan_request
from voyage.plan_session import apply_plan_actions
from voyage.tools import execute_tool


class State(dict):
    __setattr__ = dict.__setitem__


class PlanChatTests(unittest.TestCase):
    def test_plain_commands_and_read_only_questions(self):
        self.assertEqual(parse_plan_request("please swap mf2 and mv3"),
                         dict(action="swap", vessel_id="MF-02", other_vessel="MV-03"))
        self.assertIsNone(parse_plan_request("What if I swap mf2 and mv3?"))
        self.assertIn("error", execute_tool("edit_fleet_plan", '{"action":"reset","vessel_id":"MF-01"}'))

    def test_failed_followup_leaves_original_plan_intact(self):
        state = State(fleet_controls=DEFAULT_CONTROLS)
        with patch("voyage.plan_session.st", SimpleNamespace(session_state=state)), self.assertRaises(ValueError):
            apply_plan_actions([dict(action="rule", vessel_id="MF-01", rule="idle"),
                                dict(action="pin", vessel_id="MF-01", cargo_id="CC-01")])
        self.assertEqual(state, {"fleet_controls": DEFAULT_CONTROLS})

    def test_provider_edits_pass_through_validation_before_ui_commit(self):
        args = {"action": "charter_rule", "rule": "committed"}
        call = {"id": "1", "function": {"name": "edit_fleet_plan", "arguments": json.dumps(args)}}
        result = {"choices": [{"message": {"tool_calls": [call]}}]}
        with patch("voyage.chat.load_settings", return_value=("test", "openrouter/free")), \
             patch("voyage.chat.is_in_scope", return_value=True), patch("voyage.chat.api_request", return_value=result):
            def reply(text):
                return chat_reply([{"role": "user", "content": text}])
            self.assertEqual(reply("Restrict all charters to commitments")["plan_edits"], [args])
            self.assertNotIn("plan_edits", reply("What if I restricted all charters to commitments?"))

    def test_shippy_updates_overview_and_can_reset(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
        app.chat_input[0].set_value("restrict all charters to committed cargo only").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.fleet_controls.charter_rule, "committed")
        self.assertIn("4,697,193", app.session_state.messages[-1]["content"])
        self.assertIn("4,697,193", "".join(h.proto.body for h in app.get("html")))
        app.chat_input[0].set_value("reset plan edits").run()
        self.assertEqual(app.session_state.fleet_controls, DEFAULT_CONTROLS)
        self.assertIn("5,654,557", app.session_state.messages[-1]["content"])
