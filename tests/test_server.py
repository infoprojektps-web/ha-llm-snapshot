import asyncio
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from aiohttp import web
import server


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_background_generation_and_conflict(self):
        started = asyncio.Event()
        finish = asyncio.Event()
        expected = {"filename": "test.zip", "counts": {"entities": 1}, "bytes": 42}

        class Builder:
            def __init__(self, options):
                pass
            async def build(self):
                started.set()
                await finish.wait()
                return expected

        service = server.SnapshotService()
        with patch.object(server, "SnapshotBuilder", Builder):
            service.start()
            self.assertTrue(service.status()["generating"])
            with self.assertRaises(web.HTTPConflict):
                service.start()
            await started.wait()
            finish.set()
            await service.task
        self.assertFalse(service.status()["generating"])
        self.assertEqual(service.status()["last_result"], expected)

    async def test_failure_is_reported(self):
        class Builder:
            def __init__(self, options):
                pass
            async def build(self):
                raise ValueError("private text")
        service = server.SnapshotService()
        with patch.object(server, "SnapshotBuilder", Builder):
            service.start()
            await service.task
        status = service.status()
        self.assertFalse(status["generating"])
        self.assertIn("last_error", status)
        self.assertNotIn("private text", status["last_error"])

    def test_config_and_translations(self):
        root = Path(__file__).resolve().parents[1] / "ha_llm_snapshot"
        config = yaml.safe_load((root / "config.yaml").read_text())
        self.assertEqual(config["version"], "0.4.3")
        self.assertEqual(config["stage"], "stable")
        self.assertEqual(config["options"]["keep_snapshots"], 1)
        self.assertEqual(config["options"]["history_max_mb"], 200)
        self.assertEqual(config["options"]["history_timeout_minutes"], 20)
        self.assertEqual(config["options"]["history_profile"], "standard")
        self.assertFalse(config["options"]["archive_pv_forecasts"])
        self.assertEqual(set(config["options"]), set(config["schema"]))
        self.assertEqual(config["schema"]["history_timeout_minutes"], "int(1,60)")
        self.assertEqual(config["schema"]["history_priority_entities"], "str")
        for language in ("en", "pl"):
            translated = yaml.safe_load((root / f"translations/{language}.yaml").read_text())
            self.assertEqual(set(config["options"]), set(translated["configuration"]))
