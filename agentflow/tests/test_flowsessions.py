#!/usr/bin/env python3
"""scripts/flowsessions.py: the account a Maestro flow signs in with, and the sign-ins it wastes."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import flowsessions  # noqa: E402

FORM = """url: ${STAGING_URL}
---
- openLink: ${STAGING_URL}/login
- tapOn: Email
- inputText:
    text: ${EMAIL}
    label: Type the account
- tapOn: Password
- inputText:
    text: '${EMAIL == ADMIN_EMAIL ? ADMIN_PASSWORD : PASSWORD}'
"""
CHECKED = """url: ${STAGING_URL}
---
- openLink: ${STAGING_URL}/account
- runFlow:
    when:
      notVisible: ${EMAIL}
    file: form.yaml
"""


class FlowSessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.write("shared/form.yaml", FORM)
        self.write("shared/sign-in.yaml", CHECKED)
        self.write("shared/sign-out.yaml", "url: x\n---\n- tapOn: Sign out\n")

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def flow(self, body, head="url: x\n"):
        return self.write("flow.yaml", head + "---\n" + body)

    def test_the_account_is_what_the_caller_passes_down(self):
        path = self.flow("- runFlow:\n    file: shared/sign-in.yaml\n    env:\n      EMAIL: ${MERCHANT_EMAIL}\n- tapOn: Orders\n")
        self.assertEqual(flowsessions.accounts(path), ["MERCHANT_EMAIL"])

    def test_the_default_of_the_sign_in_file(self):
        self.assertEqual(flowsessions.accounts(self.flow("- runFlow: shared/sign-in.yaml\n")), ["EMAIL"])
        self.assertEqual(flowsessions.accounts(self.flow("- runFlow: shared/sign-in.yaml\n", "url: x\nenv:\n  EMAIL: ${SHOP_EMAIL}\n")), ["SHOP_EMAIL"])

    def test_two_roles_in_order_and_once_each(self):
        role = "- runFlow:\n    file: shared/sign-in.yaml\n    env:\n      EMAIL: ${%s}\n"
        path = self.flow(role % "B_EMAIL" + role % "A_EMAIL" + role % "B_EMAIL")
        self.assertEqual(flowsessions.accounts(path), ["B_EMAIL", "A_EMAIL"])

    def test_an_account_typed_without_a_secret_or_given_to_a_script_is_no_sign_in(self):
        path = self.flow("- tapOn: Search\n- inputText: ${FREE_EMAIL}\n- pressKey: Enter\n"
                         "- runScript:\n    file: scripts/seed.js\n    env:\n      EMAIL: ${ADMIN_EMAIL}\n      PASSWORD: ${PASSWORD}\n")
        self.assertEqual(flowsessions.accounts(path), [])

    def test_a_sign_in_typed_in_the_flow_and_a_literal_account(self):
        self.assertEqual(flowsessions.accounts(self.flow("- inputText: ${FREE_EMAIL}\n- inputText: ${PASSWORD}\n")), ["FREE_EMAIL"])
        self.assertEqual(flowsessions.accounts(self.flow("- inputText: demo@shop.test\n- inputText: ${PASSWORD}\n")), ["demo@shop.test"])
        self.assertEqual(flowsessions.accounts(self.flow("- inputText: ${EMAIL}\n- tapOn:\n    id: login_password\n- inputText: hunter2\n")), ["EMAIL"])
        self.assertEqual(flowsessions.accounts(self.flow("- inputText: ${EMAIL}\n- tapOn: Note\n- inputText: hello\n")), [])

    def test_nested_commands_and_missing_or_looping_files(self):
        nested = ("- retry:\n    maxRetries: 1\n    commands:\n      - launchApp\n      - runFlow:\n          file: shared/sign-in.yaml\n"
                  "          env:\n            EMAIL: ${NESTED_EMAIL}\n")
        self.assertEqual(flowsessions.accounts(self.flow(nested)), ["NESTED_EMAIL"])
        self.assertEqual(flowsessions.accounts(self.flow("- runFlow: flow.yaml\n- runFlow: gone.yaml\n- runFlow: ${WHICH}\n")), [])
        self.assertEqual(flowsessions.accounts(os.path.join(self.dir, "none.yaml")), [])

    def test_waste_of_a_flow_that_throws_the_session_away(self):
        path = self.flow("- launchApp:\n    clearState: true\n- runFlow: shared/form.yaml\n- tapOn: Orders\n- runFlow: shared/sign-out.yaml\n")
        out = flowsessions.waste(path)
        self.assertEqual((out["clear"], out["sign_out"], os.path.basename(out["unchecked"])), (True, True, "form.yaml"))

    def test_a_flow_that_keeps_its_session_wastes_nothing(self):
        kept = {"clear": False, "sign_out": False, "unchecked": None}
        self.assertEqual(flowsessions.waste(self.flow("- runFlow: shared/sign-in.yaml\n- tapOn: Orders\n")), kept)
        guest = self.flow("- launchApp:\n    clearState: true\n- tapOn: Orders\n")  # a guest starts clean, that is no sign-in lost
        self.assertEqual(flowsessions.waste(guest), kept)
        inline = "- runFlow:\n    when:\n      visible: Sign in\n    commands:\n      - inputText: ${EMAIL}\n      - inputText: ${PASSWORD}\n"
        self.assertEqual(flowsessions.waste(self.flow(inline)), kept)
        middle = "- runFlow: shared/sign-in.yaml\n- runFlow: shared/sign-out.yaml\n- assertVisible: Sign in\n"  # what the flow is about
        self.assertEqual(flowsessions.waste(self.flow(middle)), kept)

    def test_a_flow_that_uses_the_app_before_it_signs_in_wastes_nothing(self):
        guest = "- launchApp:\n    clearState: true\n- openLink: x/shared/1\n- tapOn: Save\n- runFlow: shared/form.yaml\n- assertVisible: Saved\n"
        self.assertEqual(flowsessions.waste(self.flow(guest)), {"sign_out": False, "clear": False, "unchecked": None})
        direct = flowsessions.waste(self.flow("- runScript: seed.js\n- runFlow: shared/form.yaml\n"))
        self.assertTrue(direct["unchecked"].endswith("form.yaml"), direct)


if __name__ == "__main__":
    unittest.main()
