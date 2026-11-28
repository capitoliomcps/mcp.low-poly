"""Exported videos stay downloadable by revision without exposing arbitrary files."""

import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import Client, StdioServerParameters

from server import export_low_poly_scene, read_exported_video


class ExportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"LOW_POLY_WORKSPACE_DIR": str(self.root)}))
        self.revision = "0123456789ab"
        self.path = self.root / "filme" / "ensaio" / "revisions" / self.revision
        self.path.mkdir(parents=True)
        (self.path / "revision.json").write_text(json.dumps({"scene_id": "ensaio", "revision": self.revision}))
        (self.path / "scene.json").write_text("{}")
        (self.path / "scene.html").write_text("<!doctype html>")
        self.payload = b"\x00\x00\x00\x18ftypmp42-export-test"

    def ready_video(self):
        target = self.path / "video"
        target.mkdir()
        (target / "preview.png").write_bytes(b"preview")
        (target / "scene.mp4").write_bytes(self.payload)

    async def test_cached_export_keeps_artifacts_and_supplies_download_metadata(self):
        self.ready_video()
        with patch("server.run_node") as renderer:
            result = await export_low_poly_scene("ensaio", self.revision, "filme")
            renderer.assert_not_called()
        self.assertEqual(result["artifacts"]["video"]["path"], str(self.path / "video" / "scene.mp4"))
        self.assertEqual(result["download"], {
            "uri": f"low-poly://exports/filme/ensaio/{self.revision}/scene.mp4",
            "name": f"ensaio-{self.revision}.mp4", "mimeType": "video/mp4", "size": len(self.payload),
        })
        self.assertEqual(read_exported_video("filme", "ensaio", self.revision), self.payload)

    async def test_still_export_does_not_offer_a_video_download(self):
        target = self.path / "preview"
        target.mkdir()
        (target / "preview.png").write_bytes(b"preview")
        with patch("server.run_node") as renderer:
            result = await export_low_poly_scene("ensaio", self.revision, "filme", video=False)
            renderer.assert_not_called()
        self.assertIn("preview", result["artifacts"])
        self.assertNotIn("download", result)

    def test_resource_requires_an_existing_export_and_valid_scope(self):
        with self.assertRaisesRegex(ValueError, "ainda não foi exportado"):
            read_exported_video("filme", "ensaio", self.revision)
        self.ready_video()
        for project, scene, revision in [
            ("../filme", "ensaio", self.revision),
            ("filme", "../ensaio", self.revision),
            ("filme", "ensaio", "../0123456789ab"),
            ("filme", "ensaio", "000000000000"),
        ]:
            with self.subTest(project=project, scene=scene, revision=revision), self.assertRaises(ValueError):
                read_exported_video(project, scene, revision)

    def test_resource_rejects_a_video_symlink_outside_its_revision(self):
        self.ready_video()
        outside = self.root / "unrelated.mp4"
        outside.write_bytes(b"private")
        target = self.path / "video" / "scene.mp4"
        target.unlink()
        target.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "vínculo simbólico"):
            read_exported_video("filme", "ensaio", self.revision)

    async def test_resource_template_delivers_binary_mp4_through_mcp(self):
        self.ready_video()
        params = StdioServerParameters(
            command=sys.executable, args=["-B", str(Path(__file__).resolve().parents[1] / "server.py")],
            env={"LOW_POLY_WORKSPACE_DIR": str(self.root), "LOW_POLY_UPDATE_CHECK": "0"},
        )
        async with Client(params, read_timeout_seconds=15) as client:
            templates = (await client.list_resource_templates()).resource_templates
            self.assertTrue(any(str(template.uri_template) ==
                                "low-poly://exports/{project}/{scene_id}/{revision}/scene.mp4"
                                for template in templates))
            result = await client.read_resource(f"low-poly://exports/filme/ensaio/{self.revision}/scene.mp4")
            self.assertEqual(result.contents[0].mime_type, "video/mp4")
            self.assertEqual(base64.b64decode(result.contents[0].blob), self.payload)
