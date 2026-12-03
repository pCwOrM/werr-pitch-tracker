import assert from "node:assert/strict";
import {
  FeedIntegrityFilter,
  MatchStateMachine,
  WerrStreamBridge,
  classifyZMod9Regime,
  computeProceduralWeights,
  evaluatePitchTelemetry,
  isResonantSubidealI3,
  synthesizeTacticalPlayers,
} from "../src/werr_pitch_kernel.js";

// 1. Procedural weights determinism & bounds
const wA = computeProceduralWeights(-0.745, 0.186, 2.4, 16, 24);
const wB = computeProceduralWeights(-0.745, 0.186, 2.4, 16, 24);
assert.equal(wA.w1, wB.w1);
assert.equal(wA.bias, wB.bias);
assert.ok(wA.w1 >= -3 && wA.w1 <= 3);

// 2. Z/9Z I_3 closure
for (const reg of [
  classifyZMod9Regime(0.2, 0.01, 50, null),
  classifyZMod9Regime(0.5, 0.05, 60, null),
  classifyZMod9Regime(0.8, 0.1, 92, null),
  classifyZMod9Regime(0.3, 0.0, 50, "goal"),
]) {
  assert.ok(isResonantSubidealI3(reg));
}

// 3. Paper 16 FeedIntegrityFilter
const flt = new FeedIntegrityFilter();
assert.equal(flt.filter(1.0, 50, 50, true).integrity_ok, true);
const tp = flt.filter(1.05, 95, 50, false);
assert.equal(tp.integrity_ok, false);
assert.equal(tp.reason, "ball_teleport_spike");
assert.equal(tp.x, 50);

// 4. MatchStateMachine VAR rollback & red card lower bound
const sm = new MatchStateMachine();
sm.applyEvent({ type: "goal", team: "home", t_sec: 120 });
assert.equal(sm.homeScore, 1);
sm.applyEvent({ type: "var_rollback", team: "home", t_sec: 135 });
assert.equal(sm.homeScore, 0);
for (let i = 0; i < 6; i++) {
  sm.applyEvent({ type: "red_card", team: "away", t_sec: 200 + i });
}
assert.equal(sm.awayPlayers, 7);

// 5. Telemetry evaluation
const tel = evaluatePitchTelemetry({ x: 88, y: 50 }, [{ team: "home", x: 85, y: 49 }]);
assert.ok([0, 3, 6].includes(tel.regime_mod9));

// 6. WerrStreamBridge 60fps Cubic Hermite + OED Homeostatic Damping
const bridge = new WerrStreamBridge();
const pInit = synthesizeTacticalPlayers({ x: 50, y: 50 }, 0);
const pNext = synthesizeTacticalPlayers({ x: 60, y: 54 }, 0.1);
bridge.pushAnchor({ ball: { x: 50, y: 50, z: 0 }, players: pInit, werr: { regime_mod9: 3 } }, 1000);
bridge.pushAnchor({ ball: { x: 60, y: 54, z: 0 }, players: pNext, werr: { regime_mod9: 3 } }, 1100);
const mid = bridge.sample(1150);
assert.ok(mid.ball.x > 50 && mid.ball.x < 60, "Midpoint interpolation must lie strictly between anchors");
assert.equal(mid.players.length, 22);
const gap = bridge.sample(1600); // 500ms network gap -> OED damping
assert.ok(Number.isFinite(gap.ball.x) && gap.ball.x >= 1 && gap.ball.x <= 99);
assert.ok(gap.gapMs > 0);

// Verify C1 continuity across anchor boundary (no stop-start zero derivative snap)
const bridgeC1 = new WerrStreamBridge();
bridgeC1.pushAnchor({ ball: { x: 40, y: 50, z: 0 }, players: pInit, werr: { regime_mod9: 3 } }, 2000);
bridgeC1.pushAnchor({ ball: { x: 50, y: 50, z: 0 }, players: pInit, werr: { regime_mod9: 3 } }, 2100);
const b1 = bridgeC1.sample(2195).ball.x;
bridgeC1.pushAnchor({ ball: { x: 60, y: 50, z: 0 }, players: pNext, werr: { regime_mod9: 3 } }, 2200);
const b2 = bridgeC1.sample(2205).ball.x;
assert.ok(b2 > b1 && Math.abs(b2 - b1) < 3.0, "C1 boundary transition must advance smoothly without snapping");

// 7. Parametric Bridge Toggle (off vs oed_60fps)
bridgeC1.setEnabled(false);
assert.equal(bridgeC1.isEnabled(), false);
const rawSample = bridgeC1.sample(2250);
assert.equal(rawSample.bridged, false);
assert.equal(rawSample.ball.x, 60);
bridgeC1.setEnabled(true);
assert.equal(bridgeC1.isEnabled(), true);
const resumed = bridgeC1.sample(2280);
assert.equal(resumed.bridged, true);

console.log("ALL JS KERNEL TESTS PASSED");
