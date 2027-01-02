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

from PIL import Image  # noqa: E402

from models import CharacterPortrait, CustomVoiceAnchor, Episode, SeriesProject, Shot, VoicePreviewRequest  # noqa: E402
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
    def test_real_saved_episode_audits_with_zero_violations(self) -> None:
        """Verify our real saved Episode 1 audits cleanly with 0 Voice Bible violations."""
        projects_file = BACKEND_ROOT / "storage" / "projects.json"
        if not projects_file.exists():
            self.skipTest("projects.json not present")

        raw = json.loads(projects_file.read_text(encoding="utf-8"))
        project = SeriesProject.model_validate(raw)
        if not project.episodes:
            self.skipTest("No episodes in projects.json")
        ep = project.episodes[0]

        report = voice_guardian.audit_and_enforce_episode_voices(
            ep,
            voice_bible=project.voice_bible,
            use_ai=False,
            strict=True,
        )
        self.assertTrue(report.passed, f"Unexpected violations: {report.violations}")
        self.assertEqual(report.violations, [])

        # Every single named turn across all shots MUST match voice_bible with zero exceptions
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

    def test_reply_addressee_fixes_swapped_hana_claire_exchange(self) -> None:
        """When Turn 1 replies 'lost you, Hana' to Turn 0 mis-tagged as Claire, Guardian fixes Turn 0 to Hana."""
        ep = Episode(
            id="ep_reply_fix",
            number=1,
            title="Reply Fix Test",
            shots=[
                _make_shot(
                    "s10",
                    "",
                    "female_mature",
                    "[Claire|female_mature] Seven years, Julian. What did you expect?\n"
                    "[Julian|protagonist] My future stopped the night I lost you, Hana.",
                ),
                _make_shot(
                    "s25",
                    "",
                    "female_lead",
                    "[female_lead] Take care of him, Hana.\n"
                    "[protagonist] Thank you, Claire.",
                ),
            ],
        )
        bible = {"Claire": "female_mature", "Hana": "female_lead", "Julian": "protagonist"}
        report = voice_guardian.audit_and_enforce_episode_voices(
            ep, voice_bible=bible, use_ai=False, strict=True
        )
        self.assertTrue(report.passed, f"Unexpected violations: {report.violations}")

        turns_10 = voice_engine.parse_dialogue_turns_detailed(
            ep.shots[0].dialogue, ep.shots[0].voice_preset, ep.shots[0].speaker_name
        )
        self.assertEqual([(p, sp) for p, sp, _ in turns_10], [("female_lead", "Hana"), ("protagonist", "Julian")])

        turns_25 = voice_engine.parse_dialogue_turns_detailed(
            ep.shots[1].dialogue, ep.shots[1].voice_preset, ep.shots[1].speaker_name
        )
        self.assertEqual(turns_25[0][1], "Claire")
        self.assertEqual(turns_25[0][0], "female_mature")

    def test_qwen3_voice_anchor_is_shared_across_aliases_for_same_preset(self) -> None:
        """Aliases like Julian, Mr Kang, and unnamed protagonist MUST share ONE master preset_protagonist.wav anchor."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            anchor_dir = tmp_dir / "anchors"
            anchor_dir.mkdir(parents=True, exist_ok=True)

            def fake_design(text: str, instruct: str, out_wav: Path, **_: object) -> bool:
                out_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
                return True

            with (
                patch.object(voice_engine, "VOICE_ANCHOR_DIR", anchor_dir),
                patch.object(voice_engine._QWEN3, "available", return_value=True),
                patch.object(voice_engine._QWEN3, "synthesize", side_effect=fake_design) as mock_design,
            ):
                p1, _ = voice_engine._ensure_voice_anchor("protagonist", "Julian")
                p2, _ = voice_engine._ensure_voice_anchor("protagonist", "Mr Kang")
                p3, _ = voice_engine._ensure_voice_anchor("protagonist", "")
                self.assertEqual(p1, p2)
                self.assertEqual(p2, p3)
                self.assertEqual(p1.name, "preset_protagonist.wav")
                # VoiceDesign must only be called ONCE for the master preset anchor!
                self.assertEqual(mock_design.call_count, 1)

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
                    side_effect=lambda raw, out, *_, **__: (out.write_bytes(raw.read_bytes()), out)[1],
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
                    side_effect=lambda raw, out, *_, **__: (out.write_bytes(raw.read_bytes()), out)[1],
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

    def test_character_aliases_merge_same_person_but_keep_shared_surname_relatives_separate(self) -> None:
        """Julian == Mr. Kang == Julian Kang (same voice), while elderly Chairman Kang / Grandfather keeps mentor voice."""
        ep = Episode(
            id="ep_kang_family",
            number=1,
            title="The Chairman's Fury",
            shots=[
                _make_shot(
                    "s1",
                    "",
                    "protagonist",
                    "[Mr. Kang|male] The sign says you repair things everyone else gives up on, Hana.\n"
                    "[Hana|female_lead] I fix broken clocks, Mr. Kang.",
                ),
                _make_shot(
                    "s2",
                    "Julian Kang",
                    "male_calm",
                    "Keep the name, Grandfather. You are about to need it more than I do.",
                ),
                _make_shot(
                    "s3",
                    "",
                    "protagonist",
                    "[Julian|protagonist] Keep the name, Grandfather.\n"
                    "[Chairman Kang|mentor] Step onto that stage now or I strip you of the Kang name tonight!",
                ),
                _make_shot(
                    "s4",
                    "Grandfather",
                    "mentor",
                    "You bring this clockmaker into my gala?",
                ),
            ],
        )
        bible = {
            "Julian": "protagonist",
            "Chairman Kang": "mentor",
            "Hana": "female_lead",
        }
        aliases = {
            "Mr Kang": "Julian",
            "Julian Kang": "Julian",
            "Grandfather": "Chairman Kang",
        }
        report = voice_guardian.audit_and_enforce_episode_voices(
            ep,
            voice_bible=bible,
            character_aliases=aliases,
            use_ai=False,
            strict=True,
        )
        self.assertTrue(report.passed, f"Unexpected violations: {report.violations}")

        # Shot 1: Mr. Kang resolved to Julian|protagonist (NOT male), Hana stayed female_lead
        turns_1 = voice_engine.parse_dialogue_turns_detailed(
            ep.shots[0].dialogue, ep.shots[0].voice_preset, ep.shots[0].speaker_name
        )
        self.assertEqual([(p, sp) for p, sp, _ in turns_1], [("protagonist", "Julian"), ("female_lead", "Hana")])

        # Shot 2: Julian Kang resolved to Julian|protagonist
        self.assertEqual(ep.shots[1].speaker_name, "Julian")
        self.assertEqual(ep.shots[1].voice_preset, "protagonist")

        # Shot 3: Julian (protagonist) AND Chairman Kang (mentor) MUST stay 2 different people & voices!
        turns_3 = voice_engine.parse_dialogue_turns_detailed(
            ep.shots[2].dialogue, ep.shots[2].voice_preset, ep.shots[2].speaker_name
        )
        self.assertEqual(
            [(p, sp) for p, sp, _ in turns_3],
            [("protagonist", "Julian"), ("mentor", "Chairman Kang")],
        )

        # Shot 4: Grandfather resolved to Chairman Kang|mentor (NEVER Julian!)
        self.assertEqual(ep.shots[3].speaker_name, "Chairman Kang")
        self.assertEqual(ep.shots[3].voice_preset, "mentor")

        # Even if an elderly mentor line was mistakenly labeled "Mr. Kang", the age-role guard
        # refuses to collapse an elderly mentor into young protagonist Julian!
        canon_elder = voice_guardian.canonicalize_speaker(
            "Mr. Kang",
            ["Julian", "Chairman Kang"],
            character_aliases=aliases,
            preset_hint="mentor",
            effective_bible=bible,
        )
        self.assertNotEqual(canon_elder, "Julian")

    def test_custom_voice_anchor_honors_aliases_and_salts_cache(self) -> None:
        """Custom Voice Bible clips resolve via character aliases, salt cache on ref_text change, and drive Qwen3 Base cloning."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            anchor_dir = tmp_dir / "anchors"
            anchor_dir.mkdir(parents=True, exist_ok=True)
            custom_wav = anchor_dir / "custom_julian_1234.wav"
            custom_wav.write_bytes(b"RIFF" + b"\x00" * 5000)

            anchors = {
                "Julian": CustomVoiceAnchor(
                    filename=custom_wav.name,
                    audio_url=f"/media/voice-anchors/{custom_wav.name}",
                    ref_text="I came back for the clock.",
                    duration_sec=4.2,
                )
            }
            aliases = {"Mr Kang": "Julian"}

            with patch.object(voice_engine, "VOICE_ANCHOR_DIR", anchor_dir):
                resolved = voice_engine.resolve_custom_voice_anchor(
                    "Mr. Kang",
                    custom_voice_anchors=anchors,
                    character_aliases=aliases,
                )
                self.assertIsNotNone(resolved)
                assert resolved is not None
                path1, ref1, salt1 = resolved
                self.assertEqual(path1, custom_wav)
                self.assertEqual(ref1, "I came back for the clock.")

                anchors["Julian"].ref_text = "I came back for the promise."
                resolved2 = voice_engine.resolve_custom_voice_anchor(
                    "Julian",
                    custom_voice_anchors=anchors,
                    character_aliases=aliases,
                )
                assert resolved2 is not None
                self.assertNotEqual(salt1, resolved2[2])

                cloned_calls: list[tuple[Path, str]] = []

                def fake_clone(text: str, ref_audio: Path, ref_text: str, out_wav: Path, temperature: float = 0.78) -> bool:
                    cloned_calls.append((ref_audio, ref_text))
                    out_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
                    return True

                with (
                    patch.object(voice_engine, "VOICE_CACHE_DIR", tmp_dir / "cache"),
                    patch.object(voice_engine._QWEN3_BASE, "available", return_value=True),
                    patch.object(voice_engine._QWEN3_BASE, "clone", side_effect=fake_clone),
                    patch.object(
                        voice_engine,
                        "_master_voice_clip",
                        side_effect=lambda raw, out, *_, **__: (out.write_bytes(raw.read_bytes()), out)[1],
                    ),
                ):
                    asyncio.run(
                        voice_engine.synthesize_speech(
                            "We leave tonight.",
                            "protagonist",
                            tmp_dir / "out.wav",
                            voice_engine="local",
                            speaker_name="Mr Kang",
                            custom_voice_anchors=anchors,
                            character_aliases=aliases,
                        )
                    )
                self.assertEqual(len(cloned_calls), 1)
                self.assertEqual(cloned_calls[0][0], custom_wav)
                self.assertEqual(cloned_calls[0][1], "I came back for the promise.")

    def test_chatterbox_expressive_clones_and_falls_back_gracefully(self) -> None:
        """Chatterbox MLX clones custom clips with emotion exaggeration and auto-falls back to Qwen3 when absent."""
        req = VoicePreviewRequest(
            text="Don't touch that clock!",
            voice_preset="protagonist",
            voice_engine="chatterbox",
            speaker_name="Julian",
        )
        self.assertEqual(req.voice_engine, "chatterbox")
        self.assertEqual(req.speaker_name, "Julian")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            anchor_dir = tmp_dir / "anchors"
            anchor_dir.mkdir(parents=True, exist_ok=True)
            custom_wav = anchor_dir / "custom_julian_9999.wav"
            custom_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
            anchors = {
                "Julian": CustomVoiceAnchor(
                    filename=custom_wav.name,
                    audio_url=f"/media/voice-anchors/{custom_wav.name}",
                    ref_text="",
                    duration_sec=5.0,
                )
            }

            cb_calls: list[tuple[Path, float]] = []

            def fake_cb(
                text: str,
                ref_audio: Path,
                out_wav: Path,
                exaggeration: float = 0.55,
                cfg_weight: float = 0.50,
                temperature: float = 0.75,
            ) -> bool:
                cb_calls.append((ref_audio, exaggeration))
                out_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
                return True

            with (
                patch.object(voice_engine, "VOICE_ANCHOR_DIR", anchor_dir),
                patch.object(voice_engine, "VOICE_CACHE_DIR", tmp_dir / "cache1"),
                patch.object(voice_engine._CHATTERBOX, "available", return_value=True),
                patch.object(voice_engine._CHATTERBOX, "synthesize", side_effect=fake_cb),
                patch.object(
                    voice_engine,
                    "_master_voice_clip",
                    side_effect=lambda raw, out, *_, **__: (out.write_bytes(raw.read_bytes()), out)[1],
                ),
            ):
                asyncio.run(
                    voice_engine.synthesize_speech(
                        "STOP RIGHT THERE!!",
                        "protagonist",
                        tmp_dir / "cb_out.wav",
                        vfx="speed_lines",
                        voice_engine="chatterbox",
                        speaker_name="Julian",
                        custom_voice_anchors=anchors,
                    )
                )
            self.assertEqual(len(cb_calls), 1)
            self.assertEqual(cb_calls[0][0], custom_wav)
            self.assertGreater(cb_calls[0][1], 0.6)

            fallback_calls: list[Path] = []

            def fake_qwen_clone(text: str, ref_audio: Path, ref_text: str, out_wav: Path, temperature: float = 0.78) -> bool:
                fallback_calls.append(ref_audio)
                out_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
                return True

            with (
                patch.object(voice_engine, "VOICE_ANCHOR_DIR", anchor_dir),
                patch.object(voice_engine, "VOICE_CACHE_DIR", tmp_dir / "cache2"),
                patch.object(voice_engine._CHATTERBOX, "available", return_value=False),
                patch.object(voice_engine._QWEN3_BASE, "available", return_value=True),
                patch.object(voice_engine._QWEN3_BASE, "clone", side_effect=fake_qwen_clone),
                patch.object(
                    voice_engine,
                    "_master_voice_clip",
                    side_effect=lambda raw, out, *_, **__: (out.write_bytes(raw.read_bytes()), out)[1],
                ),
            ):
                asyncio.run(
                    voice_engine.synthesize_speech(
                        "Fallback works cleanly.",
                        "protagonist",
                        tmp_dir / "fb_out.wav",
                        voice_engine="chatterbox",
                        speaker_name="Julian",
                        custom_voice_anchors=anchors,
                    )
                )
            self.assertEqual(fallback_calls, [custom_wav])

    def test_emotion_director_tags_preserved_by_guardian_and_stripped_for_subtitles(self) -> None:
        """Per-line [emotion] tags survive Voice Guardian enforcement but are stripped from subtitles."""
        self.assertEqual(
            voice_engine.extract_line_emotion("[whisper] Don't let him hear us."),
            ("whisper", "Don't let him hear us."),
        )
        self.assertEqual(
            voice_engine.extract_line_emotion("Plain unmarked line."),
            ("", "Plain unmarked line."),
        )
        self.assertEqual(
            voice_engine.strip_preset_tags_preserve_emotion("[Hana|female_lead] [heartbroken] Seven years..."),
            "[heartbroken] Seven years...",
        )
        self.assertEqual(
            voice_engine.strip_voice_tags_for_display(
                "[Hana|female_lead] [whisper] Stay behind me.\n[Julian|protagonist] [angry] Never again!"
            ),
            "Stay behind me. Never again!",
        )

        ep = Episode(
            id="ep_emotion_lock",
            number=1,
            title="Emotion Lock Test",
            shots=[
                _make_shot("s1", "Hana", "female", "[female] [heartbroken] You never came back."),
                _make_shot(
                    "s2",
                    "",
                    "protagonist",
                    "[Julian|male] [whisper] Do not push me tonight.\n[Chairman Kang|male_deep] [angry] Step away from her!",
                ),
            ],
        )
        bible = {"Hana": "female_lead", "Julian": "protagonist", "Chairman Kang": "mentor"}
        report = voice_guardian.audit_and_enforce_episode_voices(
            ep, voice_bible=bible, use_ai=False, strict=True
        )
        self.assertTrue(report.passed, f"Unexpected violations: {report.violations}")
        self.assertEqual(ep.shots[0].voice_preset, "female_lead")
        self.assertEqual(ep.shots[0].dialogue, "[heartbroken] You never came back.")

        turns_s2 = voice_engine.parse_dialogue_turns_detailed(
            ep.shots[1].dialogue, ep.shots[1].voice_preset, ep.shots[1].speaker_name
        )
        self.assertEqual(
            [(p, sp) for p, sp, _ in turns_s2],
            [("protagonist", "Julian"), ("mentor", "Chairman Kang")],
        )
        self.assertEqual(voice_engine.extract_line_emotion(turns_s2[0][2])[0], "whisper")
        self.assertEqual(voice_engine.extract_line_emotion(turns_s2[1][2])[0], "angry")

    def test_chatterbox_and_multi_speaker_apply_per_line_emotion_and_pauses(self) -> None:
        """Per-line emotions drive distinct Chatterbox params, mastering emotions, and stitch pauses."""
        cb_params: list[tuple[str, float, float, float]] = []
        master_emotions: list[str] = []
        stitch_pauses: list[list[float]] = []

        def fake_anchor(preset: str, speaker_name: str = "") -> tuple[Path, str]:
            return Path("/tmp/fake_anchor.wav"), "Reference line."

        def fake_cb(
            text: str,
            ref_audio: Path,
            out_wav: Path,
            exaggeration: float = 0.55,
            cfg_weight: float = 0.50,
            temperature: float = 0.75,
        ) -> bool:
            cb_params.append((text, exaggeration, cfg_weight, temperature))
            out_wav.write_bytes(b"RIFF" + b"\x00" * 5000)
            return True

        def fake_master(raw: Path, out: Path, preset: str, mood: str = "normal", emotion: str = "") -> Path:
            master_emotions.append(emotion)
            out.write_bytes(raw.read_bytes())
            return out

        def fake_stitch(paths: list[Path], out: Path, pause_sec: float = 0.28, pause_secs: list[float] | None = None) -> Path:
            stitch_pauses.append(list(pause_secs or []))
            out.write_bytes(paths[0].read_bytes())
            return out

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with (
                patch.object(voice_engine, "VOICE_CACHE_DIR", tmp_dir / "cache"),
                patch.object(voice_engine._CHATTERBOX, "available", return_value=True),
                patch.object(voice_engine._CHATTERBOX, "synthesize", side_effect=fake_cb),
                patch.object(voice_engine, "_ensure_voice_anchor", side_effect=fake_anchor),
                patch.object(voice_engine, "_master_voice_clip", side_effect=fake_master),
                patch.object(voice_engine, "_stitch_turn_clips", side_effect=fake_stitch),
            ):
                script = (
                    "[Julian|protagonist] [whisper] Stay quiet and follow me.\n"
                    "[Chairman Kang|mentor] [angry] Enough of this nonsense!"
                )
                asyncio.run(
                    voice_engine.synthesize_speech(
                        script,
                        "protagonist",
                        tmp_dir / "multi_emotion.wav",
                        voice_engine="chatterbox",
                    )
                )

        self.assertEqual(len(cb_params), 2)
        self.assertEqual(cb_params[0][0], "Stay quiet and follow me.")
        self.assertEqual(cb_params[1][0], "Enough of this nonsense!")
        # Angry exaggeration must be higher than whisper exaggeration
        self.assertGreater(cb_params[1][1], cb_params[0][1])
        self.assertEqual(master_emotions, ["whisper", "angry"])
        self.assertEqual(len(stitch_pauses), 1)
        self.assertEqual(
            stitch_pauses[0],
            [
                voice_engine.get_emotion_pause_sec("whisper"),
                voice_engine.get_emotion_pause_sec("angry"),
            ],
        )

    def test_character_reference_portraits_attached_to_vision_and_deleted_cleanly(self) -> None:
        """Uploaded Voice Bible portraits are forwarded to Vision auto-cast and deleted cleanly."""
        import main

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            portrait_dir = tmp_dir / "portraits"
            portrait_dir.mkdir(parents=True, exist_ok=True)
            panel_path = tmp_dir / "panel_01.png"
            Image.new("RGB", (640, 360), color=(30, 40, 60)).save(panel_path, format="PNG")
            portrait_path = portrait_dir / "portrait_julian_abc.jpg"
            Image.new("RGB", (400, 400), color=(20, 20, 25)).save(portrait_path, format="JPEG")

            portraits = {
                "Julian": CharacterPortrait(
                    filename=portrait_path.name,
                    image_url=f"/media/character-portraits/{portrait_path.name}",
                    visual_notes="black hair, dark coat, young man",
                )
            }

            with patch.object(cast_director, "CHARACTER_PORTRAIT_DIR", portrait_dir):
                extra_imgs, prompt_lines = cast_director._load_character_portrait_refs(portraits)
                prompt_block = "\n".join(prompt_lines)
                self.assertEqual(len(extra_imgs), 1)
                self.assertIn("Image 2", prompt_block)
                self.assertIn("Julian", prompt_block)
                self.assertIn("black hair, dark coat, young man", prompt_block)

                seen_extra: list[list[str]] = []
                seen_prompts: list[str] = []

                def fake_ollama(
                    prompt: str,
                    b64_img: str,
                    filename_hint: str = "",
                    voice_bible: object = None,
                    known_cast: object = None,
                    character_aliases: object = None,
                    extra_b64_images: list[str] | None = None,
                    vision_model: str | None = None,
                ) -> tuple[str, str, str]:
                    seen_extra.append(list(extra_b64_images or []))
                    seen_prompts.append(prompt)
                    line = cast_director._apply_detected_emotion("Stay back!", "angry")
                    return ("protagonist", "Julian", line)

                with patch.object(cast_director, "_call_ollama_vision_cast", side_effect=fake_ollama):
                    cast_result = cast_director.auto_cast_panel_with_vision(
                        panel_path,
                        voice_bible={"Julian": "protagonist"},
                        character_portraits=portraits,
                    )
                self.assertIsNotNone(cast_result)
                assert cast_result is not None
                preset, speaker, dialogue = cast_result
                self.assertEqual(len(seen_extra), 1)
                self.assertEqual(len(seen_extra[0]), 1)
                self.assertIn("Image 2", seen_prompts[0])
                self.assertEqual(preset, "protagonist")
                self.assertEqual(speaker, "Julian")
                self.assertEqual(dialogue, "[angry] Stay back!")

            # Verify DELETE endpoint removes both disk file and project record
            tmp_projects = tmp_dir / "projects.json"
            with (
                patch.object(main, "PROJECTS_FILE", tmp_projects),
                patch.object(main, "CHARACTER_PORTRAIT_DIR", portrait_dir),
            ):
                proj = SeriesProject(
                    title="Portrait Delete Test",
                    voice_bible={"Julian": "protagonist"},
                    character_portraits=portraits,
                    episodes=[],
                )
                main._save_project(proj)
                res = main.delete_character_portrait("Julian")
                self.assertFalse(portrait_path.exists())
                self.assertNotIn("Julian", res.character_portraits)

    def test_vision_model_switcher_lists_selects_and_falls_back_cleanly(self) -> None:
        """Vision model switcher lists installed Ollama VL models, honors selection, and falls back when unpulled."""
        import main

        installed_all = ["llama3.2:3b", "qwen3-vl:8b", "gemma4:26b", "qwen3-vl:32b"]
        with patch.object(cast_director, "_fetch_ollama_model_names", return_value=installed_all):
            info_auto = cast_director.list_ollama_vision_models("auto")
            self.assertTrue(info_auto["ollama_running"])
            self.assertEqual(
                info_auto["installed_vision_models"],
                ["gemma4:26b", "qwen3-vl:32b", "qwen3-vl:8b"],
            )
            self.assertEqual(info_auto["active_vision_model"], "gemma4:26b")
            self.assertGreaterEqual(len(info_auto["recommended_vision_models"]), 3)

            # Selecting an installed model uses it directly
            self.assertEqual(cast_director.discover_ollama_vision_model("qwen3-vl:8b"), "qwen3-vl:8b")
            self.assertEqual(cast_director.discover_ollama_vision_model("qwen3-vl:32b"), "qwen3-vl:32b")

            # Selecting a non-installed model falls back cleanly to best installed (gemma4:26b)
            self.assertEqual(cast_director.discover_ollama_vision_model("nonexistent-vl:99b"), "gemma4:26b")

            with tempfile.TemporaryDirectory() as tmp:
                tmp_projects = Path(tmp) / "projects.json"
                with patch.object(main, "PROJECTS_FILE", tmp_projects):
                    proj = SeriesProject(title="Vision Switch Test", vision_model="qwen3-vl:32b", episodes=[])
                    main._save_project(proj)
                    vm = main.get_vision_models()
                    self.assertEqual(vm["active_vision_model"], "qwen3-vl:32b")
                    health = main.health()
                    self.assertTrue(health["ollama_running"])
                    self.assertEqual(health["active_vision_model"], "qwen3-vl:32b")

    def test_fast_4k_camera_frame_pipe_and_pipelined_render(self) -> None:
        """Fast OpenCV camera generator + piped FFmpeg render work end-to-end without PNG disk writes."""
        from services import anime_renderer

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            panels_dir = tmp_dir / "panels"
            bgm_dir = tmp_dir / "bgm"
            work_dir = tmp_dir / "work"
            out_dir = tmp_dir / "out"
            panels_dir.mkdir(parents=True, exist_ok=True)
            bgm_dir.mkdir(parents=True, exist_ok=True)

            panel_path = panels_dir / "p1.png"
            Image.new("RGB", (640, 360), color=(45, 70, 120)).save(panel_path, format="PNG")

            # 1. prepare_styled_frame with write_to_disk=False skips PNG disk write
            missing_png = work_dir / "should_not_exist.png"
            written_path, styled_bgr = anime_renderer.prepare_styled_frame(
                panel_path,
                missing_png,
                target_w=320,
                target_h=180,
                style="original",
                vfx="none",
                write_to_disk=False,
            )
            self.assertIsNone(written_path)
            self.assertFalse(missing_png.exists())
            self.assertEqual(styled_bgr.shape, (225, 400, 3))

            # 2. _iter_fast_camera_frames produces exact BGR24 byte counts for constant-zoom and zooming moves
            expected_bytes = 320 * 180 * 3
            for move in ("static", "pan_left", "push_in", "punch_zoom_shake"):
                chunks = list(
                    anime_renderer._iter_fast_camera_frames(
                        styled_bgr, move, frames=6, target_w=320, target_h=180  # type: ignore[arg-type]
                    )
                )
                self.assertEqual(len(chunks), 6)
                self.assertTrue(all(len(c) == expected_bytes for c in chunks))

            # 3. End-to-end piped preview render with libx264 (sandbox-safe) produces valid MP4 without preview_styled.png
            shot = Shot(
                id="s_fast",
                image_filename="p1.png",
                image_url="/media/panels/p1.png",
                duration_sec=1.0,
                camera_move="push_in",
                transition="cut",
                vfx="none",
                parallax_25d=False,
                sfx="none",
                speaker_name="",
                voice_preset="narrator",
                dialogue="",
            )
            ep = Episode(
                id="ep_fast",
                number=1,
                title="Fast Pipe Test",
                anime_style="original",
                aspect_ratio="16:9",
                resolution="1080p",
                fps=24,
                burn_subtitles=False,
                bgm_mood="none",
                bgm_volume=0.0,
                use_hw_accel=False,
                shots=[shot],
            )
            preview_mp4 = out_dir / "preview_fast.mp4"
            rendered = anime_renderer.render_shot_preview(
                episode=ep,
                shot=shot,
                panels_dir=panels_dir,
                bgm_dir=bgm_dir,
                work_dir=work_dir,
                out_mp4=preview_mp4,
            )
            self.assertTrue(rendered.exists())
            self.assertGreater(rendered.stat().st_size, 2048)
            self.assertFalse((work_dir / "preview_styled.png").exists())

    def test_scene_aware_ambient_audio_resolves_and_synthesizes(self) -> None:
        """Scene-aware ambient audio auto-matches environments, synthesizes 48 kHz stereo WAVs, and exposes API preview."""
        import wave

        import main
        from models import AmbientAudioPreviewRequest
        from services import sound_fx

        self.assertEqual(sound_fx.resolve_ambient_audio("auto", ambient_vfx="rain"), "rain")
        self.assertEqual(
            sound_fx.resolve_ambient_audio("auto", dialogue="I fix broken clocks, Mr. Kang."),
            "clock_tick",
        )
        self.assertEqual(
            sound_fx.resolve_ambient_audio("auto", chapter_marker="The Chairman's Gala"),
            "gala_crowd",
        )
        self.assertEqual(
            sound_fx.resolve_ambient_audio("auto", dialogue="The wind on this rooftop is freezing."),
            "wind",
        )
        self.assertEqual(
            sound_fx.resolve_ambient_audio("auto", dialogue="Sit beside the warm fireplace."),
            "fireplace",
        )
        self.assertEqual(
            sound_fx.resolve_ambient_audio("auto", dialogue="Under the midnight moonlight."),
            "night_crickets",
        )
        self.assertEqual(sound_fx.resolve_ambient_audio("gala_crowd", ambient_vfx="rain"), "gala_crowd")
        self.assertEqual(sound_fx.resolve_ambient_audio("none", ambient_vfx="rain"), "none")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for bed in ("rain", "clock_tick", "gala_crowd", "wind", "fireplace", "night_crickets"):
                wav_path = sound_fx.generate_ambient_audio_bed(
                    bed, tmp_dir / f"{bed}.wav", duration_sec=1.2  # type: ignore[arg-type]
                )
                self.assertIsNotNone(wav_path)
                assert wav_path is not None
                self.assertTrue(wav_path.exists())
                with wave.open(str(wav_path), "rb") as wf:
                    self.assertEqual(wf.getnchannels(), 2)
                    self.assertEqual(wf.getframerate(), 48000)
                    self.assertGreater(wf.getnframes(), 48000)

            health = main.health()
            self.assertIn("ambient_audio_options", health)
            self.assertGreaterEqual(len(health["ambient_audio_options"]), 7)

            resp = main.preview_ambient_audio(AmbientAudioPreviewRequest(ambient_audio="clock_tick"))
            self.assertEqual(resp.media_type, "audio/wav")
            self.assertTrue(Path(resp.path).exists())

    def test_active_speaker_focus_schedule_and_spotlight_render(self) -> None:
        """Multi-speaker panels locate speech bubbles, build timed focus windows, and render with speaker focus + ambient audio."""
        import cv2
        import numpy as np
        from services import anime_renderer

        # Synthetic panel with two bright speech bubbles (left & right) on dark background
        canvas = np.full((360, 640, 3), 45, dtype=np.uint8)
        cv2.rectangle(canvas, (90, 90), (230, 175), (250, 250, 250), -1)
        cv2.rectangle(canvas, (410, 100), (550, 185), (250, 250, 250), -1)

        anchors = anime_renderer._detect_speaker_focus_anchors(canvas, num_turns=2)
        self.assertEqual(len(anchors), 2)
        self.assertLess(anchors[0][0], 0.45)
        self.assertGreater(anchors[1][0], 0.55)

        multi_shot = Shot(
            id="s_focus",
            image_filename="p_focus.png",
            image_url="/media/panels/p_focus.png",
            duration_sec=1.6,
            camera_move="push_in",
            transition="cut",
            vfx="none",
            parallax_25d=False,
            sfx="none",
            ambient_audio="clock_tick",
            speaker_name="",
            voice_preset="protagonist",
            dialogue=(
                "[Julian|protagonist] Keep the name, Grandfather.\n"
                "[Chairman Kang|mentor] Step onto that stage now!"
            ),
        )
        schedule = anime_renderer._compute_speaker_focus_schedule(
            multi_shot,
            speech_duration=1.4,
            effective_duration=1.6,
            styled_bgr=canvas,
            enabled=True,
        )
        self.assertEqual(len(schedule), 2)
        self.assertLess(schedule[0][2], 0.45)
        self.assertGreater(schedule[1][2], 0.55)

        # Disabled or single-speaker returns empty schedule
        self.assertEqual(
            anime_renderer._compute_speaker_focus_schedule(
                multi_shot, 1.4, 1.6, canvas, enabled=False
            ),
            [],
        )
        single_shot = multi_shot.model_copy(update={"dialogue": "Just one speaker."})
        self.assertEqual(
            anime_renderer._compute_speaker_focus_schedule(
                single_shot, 1.4, 1.6, canvas, enabled=True
            ),
            [],
        )

        # End-to-end piped preview with speaker_focus=True and ambient_audio="clock_tick"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            panels_dir = tmp_dir / "panels"
            bgm_dir = tmp_dir / "bgm"
            work_dir = tmp_dir / "work"
            out_dir = tmp_dir / "out"
            panels_dir.mkdir(parents=True, exist_ok=True)
            bgm_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(panels_dir / "p_focus.png"), canvas)

            ep = Episode(
                id="ep_focus",
                number=1,
                title="Focus Test",
                anime_style="original",
                aspect_ratio="16:9",
                resolution="1080p",
                fps=24,
                burn_subtitles=False,
                bgm_mood="none",
                bgm_volume=0.0,
                use_hw_accel=False,
                speaker_focus=True,
                shots=[multi_shot],
            )
            with patch.object(anime_renderer, "synthesize_sync", return_value=None):
                out_mp4 = anime_renderer.render_shot_preview(
                    episode=ep,
                    shot=multi_shot,
                    panels_dir=panels_dir,
                    bgm_dir=bgm_dir,
                    work_dir=work_dir,
                    out_mp4=out_dir / "preview_focus.mp4",
                )
            self.assertTrue(out_mp4.exists())
            self.assertGreater(out_mp4.stat().st_size, 2048)


if __name__ == "__main__":
    unittest.main(verbosity=2)
