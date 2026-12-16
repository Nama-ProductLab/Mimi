# Mimi Roadmap: Seven Phases

This plan is grounded in current research on streaming speech recognition,
computer-use agent safety, layered memory systems, and on-device inference.
Each phase lists the goal, the research basis, the concrete work, and the
exit criteria that prove it landed. Phases are ordered by user-visible value
per unit of risk. Nothing here ships without measured evidence.

## Phase 1: Stability and lifecycle hardening

Goal: the app opens fast, never wedges, and closes instantly, every time.

Research basis: pywebview close semantics (a handler returning False cancels
the close), computer-use guidance on avoiding blocking dialogs, and standard
desktop lifecycle practice (hide first, destroy second, guarantee exit).

Work:

- Quit and close paths audited and fixed: window close minimizes to the orb,
  quit hides instantly, runs memory consolidation in the background, and has
  a guaranteed exit timer. Verified live: power quit exits in under 5 seconds.
- Single-instance guard with wake-existing behavior on second launch.
- Structured rotating logs (desktop, server, overlay, errors) with a size cap.
- Watchdog for the hotkey loop and recording pipeline: any thread failure is
  logged, surfaced in the UI as a friendly sentence, and recovered in place.
- Latency budget instrumentation: startup to interactive, hotkey to listening,
  release to final transcript, request to first token, per brain.

Exit criteria: cold start to interactive under 3 seconds on the reference
machine, quit under 2 seconds worst case, zero silent thread deaths in a
24 hour soak with hotkey, voice, and agent cycles exercised.

## Phase 2: Voice pipeline v2 (streaming partials done right)

Goal: words appear while speaking with sub-second perceived latency, in
English and Swahili, without the user watching a spinner.

Research basis: two-pass streaming ASR (a fast causal CTC branch proposes
partials, the Whisper decoder reranks and finalizes on endpoint), the
Whisper-Streaming local agreement policy (a prefix confirmed by two
consecutive passes is treated as settled), partial-result stabilization
(only the last few words may change), and VAD-driven utterance chunking
instead of fixed timers. Published systems reach 0.2 to 1.0 second per-word
latency on laptop-class hardware with a base-size model.

Work:

- Persistent recognizer process instead of subprocess-per-partial, so model
  load cost is paid once per session.
- Voice activity detection for endpointing, replacing hold-and-hope timing.
- Local agreement stabilization in the UI layer: stable prefix locks in,
  only the tail rewrites. Partials render in place, finals append.
- Barge-in: speaking while Mimi talks stops playback cleanly and listens.
- Final transcript reuse from the last partial pass when coverage allows
  (shipped early version in Phase 1 era; keep and measure).

Exit criteria: median partial lag under 700ms on the reference CPU with the
default engine, final transcript within 1 second of release for utterances
under 20 seconds, zero lost recognitions across 50 spoken test utterances
including Swahili samples.

## Phase 3: Brain speed (routing, warmth, prefix reuse)

Goal: first token fast enough that conversation feels instant, on both the
free cloud brain and the local fallback.

Research basis: KV cache prefix reuse cuts time-to-first-token by reusing
the shared system prompt and history prefix instead of re-prefilling every
turn (published gains of 1.3x to 5x depending on context length), cold-start
page faults dominate first-token latency after launch (warm on intent, not
at boot), and task routing (small fast model for intent and confirmations,
large model for answers) is the standard pattern in production assistants.

Work:

- Keep the fast local model resident with a disciplined keep-alive policy,
  and warm on intent (hotkey press warms the brain while the user speaks).
- Stable prompt prefix layout: system, profile, and memory blocks ordered
  for maximum prefix-cache hits in Ollama and on OpenRouter.
- Task router: confirmations, intent classification, and memory extraction
  go to the smallest capable model. Long answers go to the primary brain.
- Per-brain latency budgets with automatic fallback tuned by measured
  time-to-first-token, not by fixed timeouts.
- Sentence-streamed speech output (shipped) extended with generation ahead:
  synthesize sentence two while sentence one plays.

Exit criteria: warm local first token under 1.5 seconds, cloud first token
under 4 seconds at p50 on the free tier, zero cold-start surprises after the
first warm-up in a session.

## Phase 4: Overlay and generative UI maturity

Goal: the active cursor and drawn overlays feel like a native product
surface on any screen, display, and motion setting.

Research basis: Astryx motion tokens (fast 175ms, medium 410ms, exit on the
accelerating curve), computer-use guidance to re-ground targets after every
screen change, and visual confirmation gate design (target, payload, and
expected postcondition shown before consequential actions).

Work:

- Typed action contract for overlay and UI actions: every action carries a
  precondition, a target reference, timeouts, and a postcondition check.
  Coordinates are treated as observations, never permanent identities.
- Multi-monitor and DPI matrix pass: 100, 125, 150, and 200 percent scaling,
  mixed-DPI secondary displays, window drag across monitors mid-task.
- Reduced-motion mode honoring the OS setting: cross-fade only, capped at
  200ms, no travel.
- Sprite-cached rendering extended to all overlay primitives (shipped for
  the orb), with an idle skip so a settled cursor costs zero CPU.
- Draw-on animation for arrows and strokes on the medium token, matched
  exit direction, contextual anchoring of every card to its trigger.

Exit criteria: overlay frame cost under 8ms while animating and zero while
idle, no clipped cards at any tested DPI, confirmation balloons fully
visible in orb, pill, and studio during live mode switches.

## Phase 5: Memory v2 (four tiers, with forgetting)

Goal: memory that is accurate, editable, and allowed to forget, instead of
an ever-growing vector pile.

Research basis: the four-tier model used across production assistants
(working context, episodic log, semantic facts with provenance, procedural
skills), sleep consolidation that merges duplicates and resolves
contradictions in favor of newer evidence, and forgetting as a feature:
time decay, conflict resolution, and explicit deletion that cascades to
summaries, indexes, and caches. Retrieval combines relevance, recency, and
importance, and temporal questions need time-filtered episode search.

Work:

- Split recording (management view, full fidelity) from recall view (what
  the model may see this turn, filtered by strength and relevance).
- Semantic facts gain provenance, confidence, and supersession history.
  Contradictions resolve explicitly instead of silently coexisting.
- Decay passes during sleep consolidation: day to week to month rollups,
  stale fact confidence lowered until re-confirmed.
- User memory panel: view, edit, forget one item, forget by topic, pause
  memory, and temp chats that write nothing.
- Procedural tier promotion: repeated successful workflows become named,
  versioned skills the user can inspect and disable.

Exit criteria: recall of a fact planted 30 days of simulated episodes ago,
correct supersession after a preference change, forget-by-topic removes the
item from log, summaries, and vector index (verified by probe queries).

## Phase 6: Agent safety and skills ecosystem

Goal: autonomy that earns wider permissions through proof, with every
consequential action gated, logged, and reversible where possible.

Research basis: action tiers by reversibility (observe, draft, edit, send,
irreversible), specific approval at execution time instead of blanket
session approval, visual confirmation gates showing target and payload,
least-privilege scoping with per-app allowances, full audit trails with
redaction, emergency stop, and evaluation in three layers (outcome,
trajectory, safety) rather than demo success alone.

Work:

- Classify every tool action by reversibility tier. Tiers above draft
  require balloon confirmation with the exact command, target, and expected
  result. Approval never carries across a changed screen.
- Per-app and per-domain allowlists inside the existing permit system.
  Deny overrides saved approvals. Always-allow exists only for read-only.
- Audit log of actions, approvals, denials, and outcomes with sensitive
  payload redaction and short retention.
- Emergency stop that halts agent, speech, and overlay motion immediately,
  reachable by hotkey, pill, studio, and tray.
- Skill packs become versioned, inspectable units with their own tests.
  Learned skills are proposed by consolidation, approved by the user.
- Evaluation harness: scripted tasks per tier measuring outcome success,
  steps, retries, approvals asked, and blocked harmful attempts.

Exit criteria: zero unconfirmed consequential actions in eval, 100 percent
audit coverage of agent runs, stop latency under 500ms from any surface.

## Phase 7: Productization

Goal: an installable, updatable product that respects the machine it runs
on, ready for users beyond this desk.

Research basis: launcher-versus-bundled-runtime tradeoffs (a self-contained
bundle beats a venv-dependent launcher for supportability), privacy-first
crash reporting (counts and timings, never content), and onboarding research
showing first-run success depends on one voice test and one visible win
inside the first minute.

Work:

- Self-contained packaging: bundle the runtime so install does not depend
  on a development venv. Keep the fast launcher path for development.
- Signed updates with one-click apply and rollback. No telemetry by default;
  crash reports are opt-in and content-free.
- First-run flow rework: name, voice test, one useful overlay moment, done
  in under a minute, skippable at every step (step-by-step onboarding with
  Nama Labs terms already in place).
- Swahili-first localization pass for onboarding and status language,
  with the Zamadam bridge documented generically for public users.
- Release checklist: clean-room install test on a fresh Windows profile,
  DPI matrix, upgrade from previous version, uninstall leaves no residue
  outside the app folder unless the user keeps memory.

Exit criteria: clean install to first voice reply in under five minutes,
upgrade preserves memory and settings, uninstall removes shortcuts and
tray entries, public repo stays free of private paths and secrets by
automated scan in CI.
