import asyncio
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from paths import draw_ground_path
from scene_spec import SceneChanges, SceneSpec
from server import apply_low_poly_path, build_revision, latest_revision, revise_low_poly_scene


class GroundPathTest(unittest.TestCase):
    def test_length_timing_and_global_clock(self):
        scene = SceneSpec(name="cena", animation={
            "fps": 10, "frames": 21, "speed_windows": [{"start": 0.5, "end": 1.5, "rate": 0.5}],
        })
        _, route = draw_ground_path(scene, "camera", [(1, 1), (1, 1), (1, 3), (7, 3)], 6, 21)
        self.assertEqual([key.frame for key in route.keyframes], [6, 8.5, 16])
        self.assertEqual(route.keyframes[-1].position, (7, 3))

    def test_invalid_paths_do_not_move_a_target(self):
        scene = SceneSpec(name="cena", animation={
            "fps": 24, "frames": 24, "speed_windows": [{"start": 0, "end": 0.5, "rate": 0}],
        })
        with self.assertRaisesRegex(ValueError, "parado"):
            draw_ground_path(scene, "camera", [(1, 1), (2, 1)], 1, 13)
        with self.assertRaisesRegex(ValueError, "diferentes"):
            draw_ground_path(scene, "camera", [(1, 1), (1, 1)])
        with self.assertRaisesRegex(ValueError, "não existe"):
            draw_ground_path(scene, "personagem", [(1, 1), (2, 1)])
        with self.assertRaises(ValidationError):
            SceneSpec(name="cena", ground_paths={"solto": {"keyframes": [
                {"frame": 1, "position": [0, 0]}, {"frame": 2, "position": [1, 0]},
            ]}})


class PathPublicationTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LOW_POLY_WORKSPACE_DIR": temp}))
        self.barrier = None

        def build(script, *args, timeout):
            Path(args[args.index("--out") + 1], "scene.html").touch()
            if self.barrier:
                self.barrier.wait(timeout=5)

        self.enterContext(patch("server.run_node", side_effect=build))
        scene = SceneSpec(name="cena", objects=[{"id": "camera", "kind": "cube", "location": [5, 4, 3]}],
                          cameras=[{"id": "lateral", "name": "Lateral", "location": [3, 1, 5], "target": [0, 0, 0]}])
        self.base = build_revision("filme", "cena", scene)["revision"]

    async def test_independent_camera_targets_and_idempotence(self):
        points = [(2, 3), (5, 9)]
        first = await apply_low_poly_path("filme", "cena", self.base, "object:camera", points)
        self.assertIn("object:camera", first["scene"]["ground_paths"])
        self.assertEqual(first["scene"]["objects"][0]["location"], [5, 4, 3])
        named = await apply_low_poly_path("filme", "cena", first["revision"], "camera:lateral", points)
        reused = await apply_low_poly_path("filme", "cena", named["revision"], "camera:lateral", points)
        self.assertEqual(reused["revision"], named["revision"])
        self.assertEqual(set(reused["scene"]["ground_paths"]), {"object:camera", "camera:lateral"})
        with self.assertRaisesRegex(ValueError, "outra revisão"):
            await apply_low_poly_path("filme", "cena", self.base, "camera", points)

    async def test_racing_chat_and_drawing_publish_one_then_explicit_branch_still_works(self):
        self.barrier = threading.Barrier(2)
        results = await asyncio.gather(
            apply_low_poly_path("filme", "cena", self.base, "camera", [(0, 0), (3, 0)]),
            revise_low_poly_scene("cena", self.base, "filme", changes=SceneChanges(lighting="overcast")),
            return_exceptions=True,
        )
        successes = [entry for entry in results if isinstance(entry, dict)]
        self.assertEqual(len(successes), 1, results)
        self.assertTrue(any(isinstance(entry, ValueError) and "outra revisão" in str(entry) for entry in results))
        self.assertEqual(latest_revision("filme", "cena").name, successes[0]["revision"])
        self.barrier = None
        branch = await revise_low_poly_scene("cena", self.base, "filme", changes=SceneChanges(lighting="golden_hour"))
        self.assertEqual(branch["parent_revision"], self.base)

    async def test_removing_a_subject_also_removes_its_path(self):
        routed = await apply_low_poly_path("filme", "cena", self.base, "object:camera", [(0, 0), (3, 0)])
        removed = await revise_low_poly_scene("cena", routed["revision"], "filme", remove_objects=["camera"])
        self.assertEqual(removed["parent_revision"], routed["revision"])
        folder = latest_revision("filme", "cena")
        updated = SceneSpec.model_validate_json((folder / "scene.json").read_text())
        self.assertEqual(updated.ground_paths, {})
