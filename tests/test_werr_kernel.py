import json
import math
import unittest
from pathlib import Path

from backend.adapters.kloppy_adapter import load_pitchstream_json
from backend.werr_pitch_kernel import (
    FeedIntegrityFilter,
    MatchStateMachine,
    classify_zmod9_regime,
    compute_procedural_weights,
    constructive_inverse_mod,
    evaluate_pitch_telemetry,
    is_resonant_subideal_i3,
)

ROOT = Path(__file__).resolve().parent.parent


class TestWerrPitchKernel(unittest.TestCase):
    def test_procedural_weights_deterministic_and_bounded(self):
        r1 = compute_procedural_weights(-0.745, 0.186, 2.4, 16, 24)
        r2 = compute_procedural_weights(-0.745, 0.186, 2.4, 16, 24)
        self.assertEqual(r1["w1"], r2["w1"])
        self.assertEqual(r1["bias"], r2["bias"])
        for k in ("w1", "w2", "w3", "bias"):
            self.assertTrue(math.isfinite(r1[k]))
            self.assertGreaterEqual(r1[k], -3.0)
            self.assertLessEqual(r1[k], 3.0)

    def test_zmod9_regime_in_i3(self):
        cases = [
            (0.20, 0.01, 50.0, None, 3),
            (0.50, 0.05, 60.0, None, 6),
            (0.80, 0.10, 92.0, None, 0),
            (0.30, 0.00, 50.0, "goal", 0),
            (0.30, 0.00, 50.0, "corner", 6),
        ]
        for danger, delta, bx, ev, expected in cases:
            reg = classify_zmod9_regime(danger, delta, bx, ev)
            self.assertEqual(reg, expected)
            self.assertTrue(is_resonant_subideal_i3(reg))

    def test_constructive_inverse_mod9(self):
        self.assertEqual((2 * constructive_inverse_mod(2, 9)) % 9, 1)
        self.assertEqual((4 * constructive_inverse_mod(4, 9)) % 9, 1)
        with self.assertRaises(ValueError):
            constructive_inverse_mod(3, 9)

    def test_feed_integrity_filter_blocks_teleport_and_backward_time(self):
        flt = FeedIntegrityFilter()
        ok1 = flt.filter(1.0, 50.0, 50.0, is_reset=True)
        self.assertTrue(ok1["integrity_ok"])

        # Teleport 45 units (~47.25m) in 0.05s => ~945 m/s > 45 m/s
        bad_tp = flt.filter(1.05, 95.0, 50.0, is_reset=False)
        self.assertFalse(bad_tp["integrity_ok"])
        self.assertEqual(bad_tp["reason"], "ball_teleport_spike")
        self.assertEqual(bad_tp["x"], 50.0)

        # Backward timestamp
        bad_ts = flt.filter(0.9, 51.0, 50.0, is_reset=False)
        self.assertFalse(bad_ts["integrity_ok"])
        self.assertEqual(bad_ts["reason"], "non_monotonic_timestamp")
        self.assertEqual(flt.anomalies_filtered, 2)

    def test_match_state_machine_var_rollback_and_red_card_bound(self):
        sm = MatchStateMachine()
        sm.apply_event({"type": "goal", "team": "home", "t_sec": 120})
        self.assertEqual(sm.home_score, 1)
        sm.apply_event({"type": "var_rollback", "team": "home", "t_sec": 135})
        self.assertEqual(sm.home_score, 0)

        for i in range(6):
            sm.apply_event({"type": "red_card", "team": "away", "t_sec": 200 + i})
        self.assertEqual(sm.away_players, 7)

    def test_sample_replay_and_telemetry(self):
        frames = load_pitchstream_json(ROOT / "data" / "sample_match_replay.json")
        self.assertGreaterEqual(len(frames), 100)
        tel = evaluate_pitch_telemetry(frames[0]["ball"], frames[0]["players"])
        self.assertIn(tel["regime_mod9"], (0, 3, 6))

    def test_cv_ingest_bearer_verification(self):
        from backend.werr_pitch_kernel import verify_ingest_bearer

        self.assertTrue(verify_ingest_bearer("Bearer secret_tok_123", "secret_tok_123"))
        self.assertFalse(verify_ingest_bearer("Bearer wrong_tok", "secret_tok_123"))
        self.assertFalse(verify_ingest_bearer("Basic secret_tok_123", "secret_tok_123"))
        self.assertFalse(verify_ingest_bearer(None, "secret_tok_123"))
        self.assertFalse(verify_ingest_bearer("Bearer anything", ""))

    def test_validate_cv_config_security_and_bounds(self):
        from backend.ws_server import validate_cv_config

        ok, cfg = validate_cv_config({
            "detector": "openvino_yolo",
            "source_type": "local_file",
            "video_name": "high_press_derby.mp4",
            "loop": True,
            "keyframe_interval": 6,
            "src_corners": [[100, 60], [540, 60], [620, 340], [20, 340]],
        })
        self.assertTrue(ok, cfg)
        self.assertEqual(cfg["detector"], "openvino_yolo")

        # Reject path traversal
        ok, _ = validate_cv_config({"source_type": "local_file", "video_name": "../../etc/passwd"})
        self.assertFalse(ok)

        # Reject SSRF / loopback
        ok, _ = validate_cv_config({"source_type": "rtsp", "stream_url": "http://127.0.0.1:8765/health"})
        self.assertFalse(ok)
        ok, _ = validate_cv_config({"source_type": "rtsp", "stream_url": "rtsp://10.0.0.5/live"})
        self.assertFalse(ok)

        # Reject invalid detector and out-of-range corners/interval
        ok, _ = validate_cv_config({"detector": "rm_rf_detector"})
        self.assertFalse(ok)
        ok, _ = validate_cv_config({"keyframe_interval": 99})
        self.assertFalse(ok)
        ok, _ = validate_cv_config({"src_corners": [[900, 10], [500, 60], [600, 330], [30, 330]]})
        self.assertFalse(ok)

        ok, cfg_u = validate_cv_config({"source_type": "user_video", "video_name": "my_match.mp4"})
        self.assertTrue(ok, cfg_u)

    def test_membership_approval_and_video_quota(self):
        import tempfile
        from pathlib import Path
        from backend.membership import MembershipStore, MAX_USER_VIDEOS

        with tempfile.TemporaryDirectory() as td:
            st = MembershipStore(Path(td) / "test_mem.db")
            ok, usr, dec_tok = st.register_applicant("Ali Veli", "ali@example.com", "Match analysis", "tr")
            self.assertTrue(ok)
            self.assertEqual(usr["status"], "pending")
            self.assertIsNone(st.verify_api_key("anything", admin_token=""))

            ok_dec, app_usr, raw_key = st.apply_decision(dec_tok, approve=True)
            self.assertTrue(ok_dec)
            self.assertEqual(app_usr["status"], "approved")
            self.assertTrue(raw_key.startswith("wpt_"))

            principal = st.verify_api_key(raw_key, admin_token="")
            self.assertIsNotNone(principal)
            self.assertEqual(principal["email"], "ali@example.com")

            # Add 5 videos -> 6th blocked -> delete frees slot
            for i in range(MAX_USER_VIDEOS):
                v_ok, _ = st.add_user_video(principal["user_id"], f"clip_{i}.mp4", 1024 * 1024)
                self.assertTrue(v_ok)
            v6_ok, _ = st.add_user_video(principal["user_id"], "clip_extra.mp4", 1024)
            self.assertFalse(v6_ok)

            # Shared demo cannot be deleted
            s_ok, _ = st.delete_user_video(principal["user_id"], "sample_broadcast.mp4")
            self.assertFalse(s_ok)

            # Cross-user isolation
            self.assertFalse(st.has_user_video("usr_other", "clip_0.mp4"))

            d_ok, _ = st.delete_user_video(principal["user_id"], "clip_0.mp4")
            self.assertTrue(d_ok)
            v_new_ok, _ = st.add_user_video(principal["user_id"], "clip_extra.mp4", 2048)
            self.assertTrue(v_new_ok)


if __name__ == "__main__":
    unittest.main()
