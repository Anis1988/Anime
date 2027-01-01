from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from models import Episode, SeriesProject, Shot  # noqa: E402
from services import cast_director, voice_engine, voice_guardian  # noqa: E402


def _make_shot(
    shot_id: str,
    speaker_name: str = "",
    voice_preset: str = "narrator",
    dialogue: str = "",
) -> Shot:
    return Shot(
        id=shot_id,
        image_filename=f"{shot_id}.png",
        image_url=f"/media/panels/{shot_id}.png",
        speaker_name=speaker_name,
        voice_preset=voice_preset,  # type: ignore[arg-type]
        dialogue=dialogue,
    )


class VoiceGuardianEndToEndTests(unittest.TestCase):
    def test_real_saved_episode_fixes_claire_drift_on_shot_25(self) -> None:
        """Verify our real saved Episode 1 catches and fixes Claire's wrong [female_lead] tag on shot 25."""
        projects_file = BACKEND_ROOT / "storage" / "projects.json"
        if not projects_file.exists():
            self.skipTest("projects.json not present")

        raw = json.loads(projects_file.read_text(encoding="utf-8"))
        project = SeriesProject.model_validate(raw)
        ep = project.episodes[0]

        shot_25 = next((s for s in ep.shots if s.id == "3ff298537c"), None)
        self.assertIsNotNone(shot_25)
        assert shot_25 is not None

        report = voice_guardian.audit_and_enforce_episode_voices(
            ep,
            voice_bible=project.voice_bible,
            use_ai=False,
            strict=True,
        )
        self.assertTrue(report.passed, f"Unexpected violations: {report.violations}")
        self.assertEqual(report.violations, [])

        # Shot 25 turn 1 ("Take care of him, Hana.") MUST be locked to Claire|female_mature!
        turns_25 = voice_engine.parse_dialogue_turns_detailed(
            shot_25.dialogue,
            shot_25.voice_preset,
            default_speaker=shot_25.speaker_name,
        )
        self.assertEqual(len(turns_25), 2)
        self.assertEqual(turns_25[0][1], "Claire")
        self.assertEqual(turns_25[0][0], "female_mature")
        self.assertEqual(turns_25[1][0], "protagonist")

        # Every single named turn across all 30 shots MUST match voice_bible with zero exceptions
        for s in ep.shots:
            if not s.dialogue.strip():
                continue
            for preset, sp, _ in voice_engine.parse_dialogue_turns_detailed(
                s.dialogue, s.voice_preset, default_speaker=s.speaker_name
            ):
                if sp in project.voice_bible:
                    self.assertEqual(
                        preset,
                        project.voice_bible[sp],
                        f"Character {sp} drifted to {preset} instead of {project.voice_bible[sp]}",
                    )

    def test_voice_bible_rebind_propagates_everywhere(self) -> None:
        """Rebinding a character in voice_bible updates single-speaker, emotion-suffixed, and multi-speaker shots."""
        ep = Episode(
            id="ep_rebind",
            number=1,
            title="Rebind Test",
            shots=[
                _make_shot("s1", "Hana (angry)", "female", "[female] Don't walk away!"),
                _make_shot(
                    "s2",
                    "",
                    "female_lead",
                    "[Hana|female_lead] Wait for me!\n[Julian|protagonist] I'm right here, Hana.",
                ),
                _make_shot("s3", "Julian", "male", "[male] We finish this tonight."),
            ],
        )
        bible = {"Hana": "female_soft", "Julian": "male_deep"}
        report = voice_guardian.audit_and_enforce_episode_voices(
            ep, voice_bible=bible, use_ai=False, strict=True
        )
        self.assertTrue(report.passed)
        self.assertEqual(ep.shots[0].speaker_name, "Hana")
        self.assertEqual(ep.shots[0].voice_preset, "female_soft")
        self.assertEqual(ep.shots[0].dialogue, "Don't walk away!")

        turns_s2 = voice_engine.parse_dialogue_turns_detailed(
            ep.shots[1].dialogue, ep.shots[1].voice_preset, ep.shots[1].speaker_name
        )
        self.assertEqual([(p, sp) for p, sp, _ in turns_s2], [("female_soft", "Hana"), ("male_deep", "Julian")])

        self.assertEqual(ep.shots[2].speaker_name, "Julian")
        self.assertEqual(ep.shots[2].voice_preset, "male_deep")
        self.assertEqual(ep.shots[2].dialogue, "We finish this tonight.")

    def test_two_bubbles_same_character_merge_to_one_voice(self) -> None:
        """Two consecutive bubbles pointing to the same character become ONE locked voice."""
        preset, speaker, script = cast_director._consolidate_panel_turns(
            [
                ("female", "Claire", "Listen to me carefully."),
                ("female_soft", "Claire", "I won't repeat this twice."),
            ],
            voice_bible={"Claire": "female_mature"},
        )
        self.assertEqual(preset, "female_mature")
        self.assertEqual(speaker, "Claire")
        self.assertEqual(script, "Listen to me carefully. I won't repeat this twice.")

    def test_strict_verification_detects_drift(self) -> None:
        """verify_episode_voice_lock must catch any drifted character preset."""
        ep = Episode(
            id="ep_drift",
            number=1,
            title="Drift Test",
            shots=[
                _make_shot("s1", "Hana", "female_lead", "First line."),
                _make_shot("s2", "Hana", "female_soft", "Second line."),
            ],
        )
        violations = voice_guardian.verify_episode_voice_lock(ep, {"Hana": "female_lead"})
        self.assertTrue(len(violations) >= 1)
        self.assertTrue(any("Hana" in v for v in violations))

    def test_kokoro_never_swaps_actor_on_battle_mood(self) -> None:
        """Kokoro must keep the exact same voice actor even when mood switches to battle."""
        recorded_voices: list[str] = []

        def fake_kokoro_synth(text: str, voice: str, speed: float, out_wav: Path, **_: object) -> bool:
            recorded_voices.append(voice)
            out_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
            return True

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with (
                patch.object(voice_engine, "VOICE_CACHE_DIR", tmp_dir / "cache"),
                patch.object(voice_engine._QWEN3_BASE, "available", return_value=False),
                patch.object(voice_engine._QWEN3, "available", return_value=False),
                patch.object(voice_engine._KOKORO, "available", return_value=True),
                patch.object(voice_engine._KOKORO, "synthesize", side_effect=fake_kokoro_synth),
                patch.object(
                    voice_engine,
                    "_master_voice_clip",
                    side_effect=lambda raw, out, *_: (out.write_bytes(raw.read_bytes()), out)[1],
                ),
            ):
                for preset in ("protagonist", "female_mature", "female"):
                    recorded_voices.clear()
                    asyncio.run(
                        voice_engine.synthesize_speech(
                            "Calm quiet morning.",
                            preset,  # type: ignore[arg-type]
                            tmp_dir / f"{preset}_normal.wav",
                            voice_engine="local",
                            speaker_name="Hero",
                        )
                    )
                    asyncio.run(
                        voice_engine.synthesize_speech(
                            "LOOK OUT!! RUN NOW!! ATTACK!!",
                            preset,  # type: ignore[arg-type]
                            tmp_dir / f"{preset}_battle.wav",
                            vfx="speed_lines",
                            camera_move="action_shake",
                            voice_engine="local",
                            speaker_name="Hero",
                        )
                    )
                    self.assertEqual(len(recorded_voices), 2)
                    self.assertEqual(
                        recorded_voices[0],
                        recorded_voices[1],
                        f"Kokoro swapped actor for {preset}: {recorded_voices}",
                    )

    def test_multi_speaker_turns_pass_canonical_speaker_to_anchor(self) -> None:
        """Multi-speaker [Speaker|preset] turns pass each speaker's exact name to Qwen3 anchor lock."""
        self.assertEqual(
            voice_engine._canonical_anchor_speaker("Claire (cold)"),
            voice_engine._canonical_anchor_speaker("Claire"),
        )
        seen_anchors: list[tuple[str, str]] = []

        def fake_anchor(preset: str, speaker_name: str = "") -> tuple[Path, str]:
            seen_anchors.append((preset, speaker_name))
            return Path("/tmp/fake_anchor.wav"), "Reference line."

        def fake_clone(text: str, ref_audio: Path, ref_text: str, out_wav: Path, temperature: float = 0.78) -> bool:
            out_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
            return True

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with (
                patch.object(voice_engine, "VOICE_CACHE_DIR", tmp_dir / "cache"),
                patch.object(voice_engine._QWEN3_BASE, "available", return_value=True),
                patch.object(voice_engine, "_ensure_voice_anchor", side_effect=fake_anchor),
                patch.object(voice_engine._QWEN3_BASE, "clone", side_effect=fake_clone),
                patch.object(
                    voice_engine,
                    "_master_voice_clip",
                    side_effect=lambda raw, out, *_: (out.write_bytes(raw.read_bytes()), out)[1],
                ),
                patch.object(
                    voice_engine,
                    "_stitch_turn_clips",
                    side_effect=lambda paths, out, **_: (out.write_bytes(paths[0].read_bytes()), out)[1],
                ),
            ):
                script = "[Claire|female_mature] Control yourself.\n[Hana|female_lead] Never."
                asyncio.run(
                    voice_engine.synthesize_speech(
                        script,
                        "female_mature",
                        tmp_dir / "multi.wav",
                        voice_engine="local",
                    )
                )
        self.assertEqual(
            seen_anchors,
            [("female_mature", "Claire"), ("female_lead", "Hana")],
        )

    def test_ollama_ai_audit_corrections_applied_and_locked(self) -> None:
        """When local Ollama AI returns a speaker attribution fix, Guardian applies and locks it to Voice Bible."""
        ep = Episode(
            id="ep_ai",
            number=1,
            title="AI Audit Test",
            shots=[
                _make_shot("s1", "", "female_lead", "[female_lead] I forged the letter."),
            ],
        )
        bible = {"Claire": "female_mature", "Hana": "female_lead"}
        with patch.object(
            voice_guardian,
            "_run_ollama_voice_audit",
            return_value=(True, "qwen3-vl:8b", {(0, 0): "Claire"}),
        ):
            report = voice_guardian.audit_and_enforce_episode_voices(
                ep, voice_bible=bible, use_ai=True, strict=True
            )
        self.assertTrue(report.passed)
        self.assertTrue(report.ai_checked)
        self.assertEqual(report.ai_model, "qwen3-vl:8b")
        self.assertEqual(ep.shots[0].speaker_name, "Claire")
        self.assertEqual(ep.shots[0].voice_preset, "female_mature")
        self.assertEqual(ep.shots[0].dialogue, "I forged the letter.")

    def test_fastapi_put_project_and_audit_endpoint(self) -> None:
        """PUT /api/project and POST /api/episodes/{id}/audit-voices enforce Voice Bible end-to-end."""
        import main

        with tempfile.TemporaryDirectory() as tmp:
            tmp_projects = Path(tmp) / "projects.json"
            with patch.object(main, "PROJECTS_FILE", tmp_projects):
                payload = SeriesProject(
                    title="HTTP Test",
                    voice_bible={"Claire": "female_mature", "Hana": "female_lead"},
                    episodes=[
                        Episode(
                            id="ep1",
                            number=1,
                            title="Ep 1",
                            shots=[
                                _make_shot("s1", "Claire", "female", "[female] Wrong tag!"),
                                _make_shot(
                                    "s2",
                                    "",
                                    "female_lead",
                                    "[female_lead] Take care of him, Hana.\n[protagonist] Thank you, Claire.",
                                ),
                            ],
                        )
                    ],
                )
                saved = main.update_project(payload)
                self.assertEqual(saved.episodes[0].shots[0].voice_preset, "female_mature")
                self.assertEqual(saved.episodes[0].shots[0].dialogue, "Wrong tag!")

                body = main.audit_episode_voices("ep1")
                self.assertTrue(body["audit"]["passed"])
                self.assertEqual(body["audit"]["violations"], [])
                self.assertIn("[Claire|female_mature]", body["episode"].shots[1].dialogue)


if __name__ == "__main__":
    unittest.main(verbosity=2)
