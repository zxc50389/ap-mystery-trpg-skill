import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import memory
import table


class Game(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "offline"
        self.cli("memory", "init", "--name", "甲", "--data-dir", str(self.root))
        self.run_op("bind", "1", {"role": "甲", "handout": "HO-A"})
        self.run_op("bind", "1", {"role": "乙"}, "2")

    def cli(self, script, *args, workspace=None, fail=False):
        env = os.environ.copy()
        env.pop("AP_MYSTERY_WORKSPACE", None)
        if workspace:
            env["AP_MYSTERY_WORKSPACE"] = str(workspace)
        proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / (script + ".py")), *args],
                              cwd=self.base, capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode == 0, not fail, proc.stderr)
        return proc.stdout

    def run_op(self, op, event, data, uid="1"):
        return table.execute(self.root, "甲", uid, event, op, data, private=True, host=True)

    def doc(self):
        return memory.load_memory(self.root, "甲")

    def test_redaction(self):
        doc = self.doc()
        doc["state"]["investigators"]["a"] = dict(name="甲", visibility="public", public="到場",
            status="SECRET_AP", location="SECRET_PLACE", keeper="SECRET_GM")
        doc["summaries"]["public"] = "SECRET_CACHE"
        doc["clues"]["a"] = dict(id="公開", text="線索", visibility="public", points_to="SECRET_TARGET")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            memory.print_recall(doc)
        self.assertNotIn("SECRET", out.getvalue())
        self.assertNotIn("HO-A", out.getvalue())
        self.assertIn("到場", out.getvalue())

    def test_visibility(self):
        self.run_op("bind", "1", {"role": "丙"}, "3")
        for i in ("1", "2"):
            self.run_op("faction", "2", {"name": "東"}, i)
        for scope in ("public", "shared", "player", "keeper", "faction"):
            self.run_op("note", scope, {"visibility": scope, "text": scope, "to": [2]})
        t = self.doc()["table"]
        self.assertEqual(table.view(t)["notes"], ["public"])
        self.assertEqual(table.view(t, "2")["notes"], ["public", "shared", "faction"])
        self.assertEqual(table.view(t, "3")["notes"], ["public"])
        self.assertEqual(table.view(t, "1")["notes"], ["HO-A", "public", "shared", "player", "faction"])
        self.assertNotIn("pressure", table.view(t, "1")["self"])
        with self.assertRaises(ValueError):
            self.run_op("bind", "new", {"role": "甲"}, "4")

    def test_atomic_roll_and_restore(self):
        action = {"kind": "risk", "trait": "身手", "clue": {"op": "gain", "id": "C", "text": "證物"}}
        with patch.object(table.secrets, "randbelow", side_effect=[2, 2]) as rng:
            result = self.run_op("act", "2", action)
            self.assertEqual(result["total"], 7)
            self.assertEqual(self.run_op("act", "2", action), result)
            self.assertEqual(rng.call_count, 2)
            with self.assertRaises(ValueError):
                self.run_op("act", "2", {"kind": "search"})
            with self.assertRaises(ValueError):
                self.run_op("act", "3", {"kind": "search"})
        self.run_op("choose", "3", {"choice": "ap"})
        self.assertEqual(self.run_op("view", "", {})["self"]["ap"], 2)
        self.run_op("act", "4", {"kind": "meeting", "clue": {"op": "transfer", "id": "C", "to": 2}})
        self.run_op("act", "5", {"kind": "destroy", "clue": {"op": "destroy", "id": "C"}}, "2")
        saved, _ = memory.write_save_file(self.root, self.doc())
        restored, _ = memory.read_save_file(self.root, saved)
        self.assertEqual(self.doc()["table"], restored["table"])
        self.assertTrue(restored["table"]["evidence"]["C"]["destroyed"])

    def test_pressure_cards_and_ap(self):
        self.run_op("effect", "2", {"pressure": 3, "loss": 5})
        self.run_op("advance", "3", {})
        p = self.run_op("view", "", {})["self"]
        self.assertEqual((p["ap"], p["composure"]), (3, 2))
        action = {"kind": "risk", "trait": "機敏", "card": 1}
        self.assertNotIn("dice", self.run_op("act", "4", action))
        with self.assertRaises(ValueError):
            self.run_op("act", "5", action)
        self.run_op("act", "6", {"kind": "search"})
        with patch.object(table.secrets, "randbelow", side_effect=[2, 3]):
            out = self.run_op("act", "7", {"kind": "risk", "trait": "權勢"})
        self.assertEqual(out["choices"], ["pressure"])
        self.run_op("choose", "8", {"choice": "pressure"})
        with self.assertRaises(ValueError):
            self.run_op("act", "9", {"kind": "search"})
        self.run_op("advance", "10", {"finale": True})
        self.assertEqual(self.run_op("view", "", {})["self"]["ap"], 2)

    def test_bridge_identity(self):
        for gid in (-10, -20):
            root = self.base / str(gid)
            root.mkdir()
            ctx = dict(chat_id=gid, user_id=11, update_id=123, private=False, host=False, members=[11, 12])
            path = root / ".bridge-trpg.json"
            path.write_text(json.dumps(ctx))
            self.cli("memory", "init", "--name", "相同團名", workspace=root)
            self.cli("table", "bind", "--data", json.dumps({"role": "HO1", "handout": str(gid)}), workspace=root)
            self.cli("table", "view", "--private", workspace=root, fail=True)
            self.cli("table", "view", "--user", "12", workspace=root, fail=True)
            self.cli("memory", "recall", "--keeper", "--name", "相同團名", workspace=root, fail=True)
            self.cli("memory", "list", "--data-dir", str(self.root), workspace=root, fail=True)
            self.assertNotIn("self", json.loads(self.cli("table", "view", workspace=root)))
            ctx.update(private=True)
            path.write_text(json.dumps(ctx))
            self.assertEqual(json.loads(self.cli("table", "view", workspace=root))["notes"], [str(gid)])
            ctx.update(user_id=12)
            path.write_text(json.dumps(ctx))
            self.assertEqual(json.loads(self.cli("table", "view", workspace=root))["notes"], [])

    def test_concurrent_retry_and_recovery(self):
        from concurrent.futures import ThreadPoolExecutor
        data = {"kind": "risk", "trait": "權勢"}
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _: self.run_op("act", "100", data), range(4)))
        self.assertEqual(outcomes, [outcomes[0]] * 4)
        self.assertEqual(self.run_op("view", "", {})["self"]["ap"], 3)
        self.assertEqual(self.run_op("view", "", {})["last_decision"]["outcome"], outcomes[0])
        self.assertNotIn("last_decision", self.run_op("view", "", {}, "2"))
        backup, _ = memory.read_save_file(self.root, "saves/甲.autosave.apmsave.json")
        self.assertEqual(backup["table"], self.doc()["table"])

    def test_failed_action_does_not_spend_or_roll(self):
        with patch.object(table.secrets, "randbelow") as rng:
            with self.assertRaises(ValueError):
                self.run_op("act", "err", {"kind": "plant", "clue": {"op": "transfer", "id": "absent", "to": 2}})
            rng.assert_not_called()
        self.assertEqual(self.run_op("view", "", {})["self"]["ap"], 4)
