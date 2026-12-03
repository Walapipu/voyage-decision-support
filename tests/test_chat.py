import json
import unittest
from unittest.mock import patch

from voyage.chat import chat_reply
from voyage.plan import RULES
from voyage.tools import execute_tool


def response(message):
    return {"model": "test/free", "choices": [{"message": message, "finish_reason": "stop"}]}


class ChatTests(unittest.TestCase):
    @patch("voyage.chat.load_settings", return_value=("test-secret", "openrouter/free"))
    def test_rule_help_reaches_the_analyst_without_editing_the_plan(self, settings):
        topic = "Assignment pins, swaps and reset"
        first = response({"role": "assistant", "tool_calls": [{
            "id": "help", "type": "function", "function": {
                "name": "read_kingfish_guide", "arguments": json.dumps({"topics": [topic]})}}]})
        with patch("voyage.chat.is_in_scope", return_value=True), patch("voyage.chat.api_request", side_effect=[
            first, response({"role": "assistant", "content": "Unpin releases the assignment lock."})]) as api:
            answer = chat_reply([{"role": "user", "content": "How does Any cargo differ from unpinning?"}])
        messages = api.call_args.args[2]["messages"]
        for label in RULES.values():
            self.assertIn(f"| {label} |", messages[0]["content"])
        self.assertIn("**All charters**", messages[0]["content"])
        excerpts = json.loads(messages[-1]["content"])["sections"]
        self.assertEqual(list(excerpts), [topic])
        self.assertIn("unpin MF-02", excerpts[topic])
        self.assertNotIn("plan_edits", answer)
        self.assertIn("error", execute_tool("read_kingfish_guide", '{"topics":["../config"]}'))

    @patch("voyage.chat.load_settings", return_value=("test-secret", "openrouter/free"))
    def test_guide_excerpts_survive_commentary_failure(self, settings):
        topics = ["Laycan slack, display units and pricing month", "Analytics filters, lift and rankings"]
        first = response({"role": "assistant", "tool_calls": [{
            "id": "help", "type": "function", "function": {
                "name": "read_kingfish_guide", "arguments": json.dumps({"topics": topics})}}]})
        with patch("voyage.chat.is_in_scope", return_value=True), patch("voyage.chat.api_request", side_effect=[
            first, ValueError("Unavailable")]):
            answer = chat_reply([{"role": "user", "content": "Explain lift and slack in Analytics."}])
        for topic in topics:
            self.assertIn(topic, answer["content"])
        self.assertNotIn("Impose rules", answer["content"])
        self.assertNotIn("plan_edits", answer)

    @patch("voyage.chat.load_settings", return_value=("test-secret", "openrouter/free"))
    def test_model_tools_engine_explanation(self, settings):
        first = response({"role": "assistant", "content": None, "tool_calls": [{"id": "one", "type": "function", "function": {
            "name": "compare_vessels", "arguments": '{"cargo_id":"CC-02","lift_tonnes":164000}'}}]})
        second = response({"role": "assistant", "content": "MF-02 has higher contribution."})
        with patch("voyage.chat.is_in_scope", return_value=True), patch("voyage.chat.api_request", side_effect=[first, second]) as api:
            answer = chat_reply([{"role": "user", "content": "Compare CC-02 at 164000 tonnes"}])
        self.assertEqual(api.call_count, 2)
        self.assertEqual(answer["evidence"][0]["result"]["rows"][0]["vessel_id"], "MF-02")
        request = api.call_args.args[2]
        self.assertEqual(request["tool_choice"], "none")
        self.assertTrue(any(m["role"] == "tool" for m in request["messages"]))
        self.assertEqual(request["provider"]["max_price"], {"prompt": 0, "completion": 0})

    @patch("voyage.chat.load_settings", return_value=("test-secret", "openrouter/free"))
    def test_engine_results_survive_explanation_failure(self, settings):
        first = response({"role": "assistant", "tool_calls": [{"id": "one", "type": "function", "function": {
            "name": "compare_vessels", "arguments": '{"cargo_id":"CC-02","lift_tonnes":164000}'}}]})
        with patch("voyage.chat.is_in_scope", return_value=True), patch("voyage.chat.api_request", side_effect=[first, ValueError("Rate limited")]):
            answer = chat_reply([{"role": "user", "content": "Compare"}])
        self.assertEqual(len(answer["evidence"][0]["result"]["rows"]), 4)
        self.assertIn("unavailable", answer["notice"])
        self.assertIn("186,749", answer["content"])
        self.assertIn("Fuel replenishment assumed covered", answer["content"])
        self.assertIn("8.557 t short", answer["content"])

    @patch("voyage.chat.load_settings", return_value=("test-secret", "openrouter/free"))
    def test_cut_off_commentary_does_not_flag_engine_briefing(self, settings):
        first = response({"role": "assistant", "tool_calls": [{"id": "one", "type": "function", "function": {
            "name": "compare_vessels", "arguments": '{"cargo_id":"CC-02","lift_tonnes":164000}'}}]})
        cut = {"model": "test/free", "choices": [{"message": {"role": "assistant", "content": '{"assessment": "MF'}, "finish_reason": "length"}]}
        with patch("voyage.chat.is_in_scope", return_value=True), patch("voyage.chat.api_request", side_effect=[first, cut]):
            answer = chat_reply([{"role": "user", "content": "Compare all vessels for CC-02 at 164,000 t by contribution"}])
        self.assertFalse(answer["truncated"])
        self.assertIn("could not be verified", answer["notice"])
        self.assertIn("**Decision.**", answer["content"])

    @patch("voyage.chat.load_settings", return_value=("test-secret", "openrouter/free"))
    def test_cut_off_plain_answer_is_flagged(self, settings):
        cut = {"model": "test/free", "choices": [{"message": {"role": "assistant", "content": "TCE is daily"}, "finish_reason": "length"}]}
        with patch("voyage.chat.is_in_scope", return_value=True), patch("voyage.chat.api_request", side_effect=[cut]):
            answer = chat_reply([{"role": "user", "content": "What is TCE?"}])
        self.assertTrue(answer["truncated"])

    @patch("voyage.chat.load_settings", return_value=("test-secret", "paid-model"))
    def test_paid_model_blocked_before_network(self, settings):
        with patch("voyage.chat.api_request") as api, self.assertRaises(ValueError):
            chat_reply([{"role": "user", "content": "Hello"}])
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
