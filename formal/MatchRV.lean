/-
  WERR Pitch Tracker — Formal Match State Machine Verification (MatchRV)
  ======================================================================
  Standalone Lean 4 specification (0 sorry, 0 axioms beyond Lean core)
  verifying:
    1. Z/9Z Resonant Sub-Ideal I_3 = {0, 3, 6} closure for tactical regimes
    2. Exact VAR Goal Rollback invariance
    3. Red-card player count lower & upper bounds (7 <= players <= 11)
    4. Monotonic match clock preservation
-/

namespace WerrMatchRV

inductive Team where
  | home
  | away
  deriving DecidableEq, Repr

inductive TacticalTier where
  | laminar
  | bifurcation
  | rupture
  deriving DecidableEq, Repr

def classifyRegimeMod9 (tier : TacticalTier) : Nat :=
  match tier with
  | .laminar     => 3
  | .bifurcation => 6
  | .rupture     => 0

def inResonantSubidealI3 (r : Nat) : Prop :=
  r % 9 = 0 ∨ r % 9 = 3 ∨ r % 9 = 6

/-- Theorem 1: Every classified tactical tier maps into I_3 = {0, 3, 6} subset of Z/9Z. -/
theorem zmod9_regime_in_I3 (tier : TacticalTier) :
    inResonantSubidealI3 (classifyRegimeMod9 tier) := by
  cases tier <;> simp [classifyRegimeMod9, inResonantSubidealI3]

structure MatchState where
  clock       : Nat
  homeScore   : Nat
  awayScore   : Nat
  homePlayers : Nat
  awayPlayers : Nat
  deriving DecidableEq, Repr

def applyGoal (s : MatchState) (t : Team) : MatchState :=
  match t with
  | .home => { s with homeScore := s.homeScore + 1 }
  | .away => { s with awayScore := s.awayScore + 1 }

def rollbackGoal (s : MatchState) (t : Team) : MatchState :=
  match t with
  | .home => { s with homeScore := s.homeScore - 1 }
  | .away => { s with awayScore := s.awayScore - 1 }

/-- Theorem 2: Applying a goal and immediately rolling it back via VAR restores the exact prior state. -/
theorem var_rollback_exact (s : MatchState) (t : Team) :
    rollbackGoal (applyGoal s t) t = s := by
  cases t <;> simp [applyGoal, rollbackGoal]

def applyRedCard (s : MatchState) (t : Team) : MatchState :=
  match t with
  | .home =>
      if s.homePlayers > 7 then { s with homePlayers := s.homePlayers - 1 } else s
  | .away =>
      if s.awayPlayers > 7 then { s with awayPlayers := s.awayPlayers - 1 } else s

def validPlayerBounds (s : MatchState) : Prop :=
  (7 ≤ s.homePlayers ∧ s.homePlayers ≤ 11) ∧
  (7 ≤ s.awayPlayers ∧ s.awayPlayers ≤ 11)

/-- Theorem 3: Red card transitions strictly preserve 7 <= players <= 11. -/
theorem red_card_lower_bound (s : MatchState) (t : Team)
    (h : validPlayerBounds s) :
    validPlayerBounds (applyRedCard s t) := by
  rcases h with ⟨⟨h1, h2⟩, ⟨a1, a2⟩⟩
  cases t with
  | home =>
    simp only [applyRedCard]
    split
    · next hgt =>
      simp only [validPlayerBounds]
      exact ⟨⟨by omega, by omega⟩, ⟨a1, a2⟩⟩
    · exact ⟨⟨h1, h2⟩, ⟨a1, a2⟩⟩
  | away =>
    simp only [applyRedCard]
    split
    · next hgt =>
      simp only [validPlayerBounds]
      exact ⟨⟨h1, h2⟩, ⟨by omega, by omega⟩⟩
    · exact ⟨⟨h1, h2⟩, ⟨a1, a2⟩⟩

inductive MatchEvent where
  | advanceClock (newClock : Nat)
  | goal (t : Team)
  | varRollback (t : Team)
  | redCard (t : Team)
  deriving DecidableEq, Repr

def step (s : MatchState) (e : MatchEvent) : MatchState :=
  match e with
  | .advanceClock nc => if s.clock ≤ nc then { s with clock := nc } else s
  | .goal t          => applyGoal s t
  | .varRollback t   => rollbackGoal s t
  | .redCard t       => applyRedCard s t

/-- Theorem 4: Every valid state transition preserves monotonic match clock (s.clock <= s'.clock). -/
theorem clock_monotonic (s : MatchState) (e : MatchEvent) :
    s.clock ≤ (step s e).clock := by
  cases e with
  | advanceClock nc =>
    simp only [step]
    split
    · assumption
    · exact Nat.le_refl s.clock
  | goal t =>
    cases t <;> simp [step, applyGoal]
  | varRollback t =>
    cases t <;> simp [step, rollbackGoal]
  | redCard t =>
    cases t <;> simp only [step, applyRedCard] <;> split <;> exact Nat.le_refl s.clock

end WerrMatchRV
