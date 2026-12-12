#!/usr/bin/env python3
"""Tests for the gated removal of audio PCI aliases from GPU flavors."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gpu_flavor_audio_alias", ROOT / "deploy/kolla/ansible/roles/afterglow/files/gpu_flavor_audio_alias.py")
TOOL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(TOOL)

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
ALIASES = {
    "GTX-1080ti": "10de:1b06",
    "GP102-audio": "10de:10ef",
    "RTX-3090": "10de:2204",
    "GA102-audio": "10de:1aef",
    "sound": "10de:10ef",
}


def report(host, models, *, age=timedelta(hours=1), mates=("10de:10ef:19da:1470",)):
    gpus = [
        {"model": model, "ready": ready, "group_mates": [{"id": mate, "class": "0x040300"} for mate in mates]}
        for model, ready in models.items()
    ]
    return {
        "host": host,
        "generated_at": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ready": all(models.values()) if models else None,
        "models": dict(models),
        "gpus": gpus,
    }


def flavor(name, alias, **extra):
    return {"ID": f"id-{name}", "Name": name, "Properties": {"pci_passthrough:alias": alias, **extra}}


class PlanTests(unittest.TestCase):
    def reports(self):
        return {
            "dms-compute3": report("dms-compute3", {"10de:1b06": True}),
            "dms-compute8": report("dms-compute8", {"10de:1b06": True}),
            "dms-compute11": report("dms-compute11", {"10de:2204": False}),
        }

    def rows(self, flavors, reports=None):
        result = TOOL.plan(flavors, ALIASES, reports or self.reports())
        return {row["name"]: row for row in result["flavors"]}, result

    def test_ready_model_manual_flavor_is_planned_without_the_audio_alias(self):
        rows, _ = self.rows([flavor("gpu.1080ti_8c_16g", "GTX-1080ti:2,GP102-audio:2")])
        row = rows["gpu.1080ti_8c_16g"]
        self.assertEqual((row["status"], row["new_alias"]), ("would_update", "GTX-1080ti:2"))

    def test_managed_flavor_is_never_planned_for_a_native_edit(self):
        rows, _ = self.rows([flavor("gpu.gtx-1080tix1_1c_4g", "GTX-1080ti:1,GP102-audio:1", **{"afterglow:managed_by": "domain-compute-v1"})])
        self.assertEqual(rows["gpu.gtx-1080tix1_1c_4g"]["status"], "admin_profile_save_required")

    def test_model_with_one_unready_host_blocks_and_names_the_host(self):
        rows, result = self.rows([flavor("gpu.3090_8c_16g", "RTX-3090:1,GA102-audio:1")])
        self.assertEqual(rows["gpu.3090_8c_16g"]["status"], "blocked")
        self.assertIn("dms-compute11", rows["gpu.3090_8c_16g"]["blocked"][0])
        self.assertFalse(result["models"]["10de:2204"]["ready"])

    def test_model_ready_on_all_but_one_host_is_blocked(self):
        reports = self.reports()
        reports["dms-compute8"] = report("dms-compute8", {"10de:1b06": False})
        rows, _ = self.rows([flavor("gpu.1080ti_8c_16g", "GTX-1080ti:1,GP102-audio:1")], reports)
        self.assertEqual(rows["gpu.1080ti_8c_16g"]["status"], "blocked")
        self.assertIn("dms-compute8", rows["gpu.1080ti_8c_16g"]["blocked"][0])

    def test_flavor_without_audio_alias_is_left_out(self):
        rows, _ = self.rows([flavor("gpu.plain", "GTX-1080ti:1"), {"ID": "cpu", "Name": "cpu.1c", "Properties": {}}])
        self.assertEqual(rows, {})

    def test_alias_unknown_to_nova_configuration_blocks(self):
        rows, _ = self.rows([flavor("gpu.mystery", "mystery:1,GP102-audio:1")])
        self.assertEqual(rows["gpu.mystery"]["status"], "blocked")

    def test_model_absent_from_every_report_blocks(self):
        reports = {"dms-compute3": report("dms-compute3", {"10de:1b06": True})}
        rows, _ = self.rows([flavor("gpu.3090_8c_16g", "RTX-3090:1,GA102-audio:1")], reports)
        self.assertIn("no host report carries model", rows["gpu.3090_8c_16g"]["blocked"][0])

    def test_audio_alias_is_recognised_by_device_class_not_only_by_name(self):
        rows, _ = self.rows([flavor("gpu.odd", "GTX-1080ti:1,sound:1")])
        self.assertEqual(rows["gpu.odd"]["new_alias"], "GTX-1080ti:1")

    def test_only_audio_alias_is_reported_not_edited(self):
        rows, _ = self.rows([flavor("gpu.audioonly", "GP102-audio:1")])
        self.assertEqual(rows["gpu.audioonly"]["status"], "only_audio_alias")

    def test_property_string_forms_are_understood(self):
        self.assertEqual(TOOL.parse_properties("a='1', pci_passthrough:alias='X:1,Y-audio:1'")["pci_passthrough:alias"], "X:1,Y-audio:1")
        self.assertEqual(TOOL.parse_properties("{'k': 'v'}"), {"k": "v"})
        self.assertEqual(TOOL.parse_properties(None), {})


class GateTests(unittest.TestCase):
    def write(self, directory, host, data):
        (Path(directory) / f"{host}.json").write_text(json.dumps(data))

    def load(self, directory, hosts, **kwargs):
        return TOOL.load_reports(Path(directory), hosts, now=NOW, max_age=timedelta(hours=6), **kwargs)

    def test_a_missing_host_report_blocks_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "dms-compute3", report("dms-compute3", {"10de:1b06": True}))
            with self.assertRaisesRegex(TOOL.GateError, "dms-compute8: report missing"):
                self.load(tmp, ["dms-compute3", "dms-compute8"])

    def test_a_stale_report_blocks_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "dms-compute3", report("dms-compute3", {"10de:1b06": True}, age=timedelta(hours=7)))
            with self.assertRaisesRegex(TOOL.GateError, "older than"):
                self.load(tmp, ["dms-compute3"])

    def test_a_host_without_a_gpu_is_accepted_with_an_empty_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = report("dms-compute4", {})
            data["reason"] = "no_nova_gpu"
            self.write(tmp, "dms-compute4", data)
            self.assertIn("dms-compute4", self.load(tmp, ["dms-compute4"]))

    def test_alias_names_are_read_from_nova_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nova.conf"
            path.write_text('[pci]\nalias = { "vendor_id":"10de", "product_id":"1B06", "name":"GTX-1080ti" }\nalias = not json\nother = 1\n')
            self.assertEqual(TOOL.read_aliases([path]), {"GTX-1080ti": "10de:1b06"})


class FakeOpenStack:
    def __init__(self, flavors):
        self.alias = {item["ID"]: item["Properties"]["pci_passthrough:alias"] for item in flavors}
        self.commands = []
        self.ignore_sets = False

    def __call__(self, command):
        self.commands.append(command)
        if command[1:3] == ["flavor", "show"]:
            return json.dumps({"properties": {"pci_passthrough:alias": self.alias[command[3]]}})
        if command[1:3] == ["flavor", "set"] and not self.ignore_sets:
            self.alias[command[-1]] = command[command.index("--property") + 1].split("=", 1)[1]
        return ""


class LiveListingTests(unittest.TestCase):
    def test_private_managed_flavors_are_included_in_the_live_query(self):
        commands = []

        def run(command):
            commands.append(command)
            return json.dumps([{"ID": "1", "Name": "gpu.rtx-3060x1_1c_4g"}])

        self.assertEqual(TOOL.live_flavors(run)[0]["Name"], "gpu.rtx-3060x1_1c_4g")
        self.assertIn("--all", commands[0], "managed GPU flavors are private and hidden without --all")


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.flavors = [flavor("gpu.1080ti_8c_16g", "GTX-1080ti:2,GP102-audio:2"), flavor("gpu.3090_8c_16g", "RTX-3090:1,GA102-audio:1")]
        reports = {
            "dms-compute3": report("dms-compute3", {"10de:1b06": True}),
            "dms-compute11": report("dms-compute11", {"10de:2204": False}),
        }
        self.result = TOOL.plan(self.flavors, ALIASES, reports)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.backup = Path(self._tmp.name) / "backup.json"

    def test_apply_edits_only_planned_flavors_and_writes_the_backup_first(self):
        run = FakeOpenStack(self.flavors)
        done = TOOL.apply_plan(self.result, run, self.backup)
        self.assertEqual([item["name"] for item in done], ["gpu.1080ti_8c_16g"])
        self.assertEqual(run.alias["id-gpu.1080ti_8c_16g"], "GTX-1080ti:2")
        self.assertEqual(run.alias["id-gpu.3090_8c_16g"], "RTX-3090:1,GA102-audio:1", "the blocked model must stay untouched")
        self.assertEqual(json.loads(self.backup.read_text())[0]["old_alias"], "GTX-1080ti:2,GP102-audio:2")

    def test_restore_replays_the_backup(self):
        run = FakeOpenStack(self.flavors)
        TOOL.apply_plan(self.result, run, self.backup)
        TOOL.restore_backup(self.backup, run)
        self.assertEqual(run.alias["id-gpu.1080ti_8c_16g"], "GTX-1080ti:2,GP102-audio:2")

    def test_alias_changed_since_the_plan_aborts_before_any_edit(self):
        run = FakeOpenStack(self.flavors)
        run.alias["id-gpu.1080ti_8c_16g"] = "GTX-1080ti:4,GP102-audio:4"
        with self.assertRaisesRegex(TOOL.GateError, "changed since the plan"):
            TOOL.apply_plan(self.result, run, self.backup)
        self.assertFalse([command for command in run.commands if command[1:3] == ["flavor", "set"]])

    def test_failed_read_back_is_an_error(self):
        run = FakeOpenStack(self.flavors)
        run.ignore_sets = True
        with self.assertRaisesRegex(TOOL.GateError, "read-back"):
            TOOL.apply_plan(self.result, run, self.backup)

    def test_model_allow_list_leaves_other_ready_models_untouched(self):
        aliases = {**ALIASES, "RTX-3060": "10de:2487", "GA104-audio": "10de:228b"}
        flavors = self.flavors + [flavor("gpu.3060_8c_16g", "RTX-3060:1,GA104-audio:1")]
        reports = {
            "dms-compute3": report("dms-compute3", {"10de:1b06": True}),
            "dms-compute12": report("dms-compute12", {"10de:2487": True}),
            "dms-compute11": report("dms-compute11", {"10de:2204": False}),
        }
        result = TOOL.plan(flavors, aliases, reports, ["10de:1b06"])
        status = {row["name"]: row["status"] for row in result["flavors"]}
        self.assertEqual(status, {"gpu.1080ti_8c_16g": "would_update", "gpu.3060_8c_16g": "not_selected", "gpu.3090_8c_16g": "blocked"})
        run = FakeOpenStack(flavors)
        TOOL.apply_plan(result, run, self.backup)
        self.assertEqual(run.alias["id-gpu.3060_8c_16g"], "RTX-3060:1,GA104-audio:1", "a ready model outside --models must stay untouched")

    def test_model_allow_list_requires_every_model_of_a_mixed_flavor(self):
        aliases = {**ALIASES, "RTX-3060": "10de:2487"}
        flavors = [flavor("gpu.mixed", "GTX-1080ti:1,RTX-3060:1,GP102-audio:1")]
        reports = {"dms-compute3": report("dms-compute3", {"10de:1b06": True}), "dms-compute12": report("dms-compute12", {"10de:2487": True})}
        result = TOOL.plan(flavors, aliases, reports, ["10de:1b06"])
        self.assertEqual(result["flavors"][0]["status"], "not_selected")
        self.assertEqual(TOOL.plan(flavors, aliases, reports, ["10de:1b06", "10de:2487"])["flavors"][0]["status"], "would_update")

    def test_model_allow_list_cannot_unblock_a_model_that_is_not_ready(self):
        result = TOOL.plan(self.flavors, ALIASES, {"dms-compute11": report("dms-compute11", {"10de:2204": False})}, ["10de:2204"])
        self.assertEqual({row["name"]: row["status"] for row in result["flavors"]}["gpu.3090_8c_16g"], "blocked")

    def test_model_allow_list_with_an_unknown_model_is_an_error(self):
        with self.assertRaisesRegex(TOOL.GateError, "10de:dead"):
            TOOL.plan(self.flavors, ALIASES, {"dms-compute3": report("dms-compute3", {"10de:1b06": True})}, ["10de:dead"])


if __name__ == "__main__":
    unittest.main()
