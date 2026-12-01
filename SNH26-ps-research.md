# SNH'26 — Problem Statement Selection Research

Researched 29 Nov 2026. Sources: snh.hiringspectov.com (rules, submission format), Firecrawl searches per PS, GitHub/product checks.

---

## 1. Constraints that decide everything

| Constraint | Value | Consequence |
|---|---|---|
| Participants | **Individual only, no teams** | Scope must be solo-buildable |
| Build window | **1–6 Dec 2026 = 6 days** | Depth over breadth; no research projects |
| Registration | ₹149, closes **30 Nov**, **244/250 filled** | Decide + register now |
| Judging | Technical 25 · Innovation 20 · Impact 20 · UX 15 · Demo 10 · Scalability 10 | Technical + novelty dominate; a pretty CRUD app loses |
| Submission | GitHub repo + **live demo** + **demo video** + docs | Web deploys win on demo accessibility |
| AI checklist | tokens used, latency, GPU/VRAM, model names | Any AI build must log real numbers |

**Implication:** the winning shape is a *narrow* system with one provable claim, a legible 60-second demo, and one measured number that beats a baseline. Not a platform.

---

## 2. Scorecard (all 15)

Weighted to the official rubric + a solo-feasibility gate: `25·Tech + 20·Innov + 20·Impact + 25·Demo/UX + 10·Feasibility` (each /5).

| PS | Name | Tech | Innov | Impact | Demo | Feas | **Score** |
|---|---|---|---|---|---|---|---|
| AI-01 | CausalTwin | 5 | 4.5 | 5 | 4 | 4 | **91.0** |
| AI-04 | SenseFusion | 4.5 | 4.5 | 4.5 | 4.5 | 3 | **87.0** |
| WD-01 | StateSync Web | 4 | 4 | 4 | 5 | 4 | **85.0** |
| AD-04 | DeviceMesh | 5 | 4 | 4 | 4.5 | 1.5 | **82.5** ⚠ |
| WD-04 | WebPulse | 4 | 3.5 | 4 | 4 | 4 | **78.0** |
| AI-02 | NeuroRoute | 4.5 | 2.5 | 4 | 4 | 4.5 | **77.5** |
| WD-05 | WebIntentOS | 4 | 2 | 4 | 4.5 | 4 | **74.5** |
| WD-02 | WebMorph | 4 | 2.5 | 3.5 | 4.5 | 3.5 | **73.5** |
| WD-03 | DataShadow | 4 | 3.5 | 4 | 3 | 3.5 | **72.0** |
| AI-05 | TrustChain | 3.5 | 3 | 4 | 3 | 4.5 | **69.5** |
| AD-03 | BatteryTwin | 3.5 | 3 | 4 | 3 | 2.5 | **65.5** |
| AI-03 | MemoryMesh | 4 | 2 | 3.5 | 3 | 4 | **65.0** |
| AD-05 | LifeCache | 4 | 1.5 | 3.5 | 4 | 2.5 | **65.0** |
| AD-01 | ContextOS | 3 | 2.5 | 3.5 | 3.5 | 3.5 | **63.5** |
| AD-02 | HapticLang | 3 | 3 | 3.5 | 2.5 | 3.5 | **60.5** |

⚠ AD-04 scores high but fails the feasibility gate — 6 days solo cannot deliver discovery + negotiation + partitioning + migration + failure handling + security. Do not attempt.

---

## 3. Per-PS evidence

### 01SNH-AI-01 · CausalTwin — **91/100, pick this**
**Prior art (verified):**
- Nokia Bell Labs `causal-digital-twin` — research repro code for a 2021 paper on 5G network fault mimicking. Research code, not a product, not interactive. https://github.com/Nokia-Bell-Labs/causal-digital-twin
- `causRCA` — manufacturing root-cause benchmark dataset (CIRPe 2025). https://github.com/causalgraph/causRCA
- `causal-edge` — predictive-maintenance twin, enterprise-flavoured. https://github.com/CodeVoyager7777/causal-edge
- DoWhy / PyWhy — mature causal inference library: identification, do-calculus, refutation tests. https://github.com/py-why/dowhy
- Academic field is deep (causal discovery, optimal intervention). Product space is empty.

**White space:** nobody ships an interactive "cheapest intervention" engine. Every existing tool stops at *effect estimation*; the PS demands *intervention search under a cost constraint* — "smallest change that prevents failure". That's the differentiator and it is genuinely hard.
**Name check:** "CausalTwin" returns zero product hits. Clean.
**Why it wins:** technical depth is 25% of the score and this is the only PS where a judge can verify you did real math, not an LLM wrapper. Closed-loop proof is possible: you build the simulator with a *known* causal graph, recover it from data, then apply your recommended intervention and show the failure probability actually drop.

---

### 01SNH-AI-04 · SenseFusion — **87/100**
**Prior art (verified):**
- ICML/CVPR-tier work on missing-modality learning: "Are you SURE?" (uncertainty + reconstruction, 2025) https://arxiv.org/html/2504.13465v1, ICCV 2025 unbiased missing-modality, MICCAI 2025 unified imputation.
- Field is medical-imaging dominated (MRI modality dropout), not device/IoT.
- No product, no polished demo, no open-source end-to-end prototype.
**White space:** the *honesty layer* — visually separating "observed" from "inferred" — is specified in the PS but absent from the literature's demos.
**Risk:** 3 modalities + reconstruction + calibration + recalibration in 6 days is tight, and hardware failure on demo day is real. If you have a phone + a spare sensor, this has the highest wow-per-line-of-code in the whole list.

---

### 01SNH-WD-01 · StateSync Web — **85/100**
**Prior art (verified):**
- Yjs (CRDT infra, not a product) https://github.com/yjs/yjs · Loro — "CRDTs are not enough: from CRDTs to a local-first sync engine" https://loro.dev/blog/crdt-is-not-enough
- Native browser/OS session restore only restores *tabs/apps*, not operational state.
- Enterprise "session restore" exists only inside CRMs (Dynamics 365) and means "same page", not "same unsaved work at the same workflow stage".
**White space:** exact *operational* state — unsaved edits, workflow stage, selection, pending actions — across devices. Nobody sells it. Yjs gives you the transport; the PS's difficulty is defining state capture + intent-level conflict resolution on top.
**Why it's the safe high-scorer:** best demo in the entire list (kill laptop mid-edit → tablet resumes at the exact cursor with unsaved text), and it ships as a live URL judges can click. Wins the 15% UX + 10% demo outright.

---

### 01SNH-AI-02 · NeuroRoute — **77.5/100**
**Prior art (verified):**
- Saturated research field: ICML 2025 "Unified Approach to Routing and Cascading" https://github.com/eth-sri/cascade-routing, a 2026 survey (arXiv 2603.04445), FrugalGPT (−98% cost claims), RouteLLM lineage.
- **Name collision: "NeuroRoute AI — Smarter, Cheaper AI Inference" is an existing product** (neuroroutes.com) and a commercial gateway (neuroroute.sislcloudworx.ai).
**Verdict:** the model-router space is the most crowded AI subfield right now, and your project would share a name with a shipping competitor. Only viable differentiator is the *tool-graph* (retrieval/vision/verification nodes), not model selection — and even then you're re-treading 2025–26 literature.

---

### 01SNH-AI-03 · MemoryMesh — **65/100**
**Prior art (verified):**
- Zep/Graphiti: temporal knowledge graph memory that literally markets "knows when a fact stops being true" — the PS's headline example. https://github.com/getzep/graphiti · https://arxiv.org/abs/2501.13956
- Mem0 (fact extraction + reconciliation against existing memories), Letta/MemGPT.
- **Name collision: `MemoryMesh` is already an MCP memory plugin.** https://github.com/CheMiguel23/MemoryMesh
**Verdict:** the PS describes a shipped, funded product category. You'd be rebuilding Zep. Skip unless you have a genuinely new angle (e.g., contradiction *repair* across organizational multi-agent memory).

---

### 01SNH-AI-05 · TrustChain — **69.5/100**
**Prior art (verified):**
- "Decision audit trail" is now a vendor category: DecisionX, DecisionKeep, Collibra, plus 2026 provenance research (SSRN 6744399) and TechTarget coverage.
- **Name collision: trustchainai.app exists** (legal-tech).
**White space:** the *outcome feedback loop* — comparing predicted vs actual and re-calibrating future confidence — is the only part not commoditized.
**Verdict:** if you build it, it looks like a dashboard. Low technical legibility in a 60-second demo.

---

### 01SNH-AD-04 · DeviceMesh — **82.5/100, but vetoed**
**Prior art (verified):** Petals — collaborative inference/fine-tuning across a swarm over the internet (NeurIPS 2023). Distributed/edge inference is well-trodden.
**Verdict:** highest ceiling in the App track and the most impressive demo imaginable (two phones splitting one task). Also the only PS that is flat-out impossible solo in 6 days: discovery, capability negotiation, task partitioning, migration on failure, privacy, and security — each is a week of work. **Do not.**

---

### 01SNH-WD-04 · WebPulse — **78/100**
**Prior art (verified):** prefetch prediction is 1998-era research (Kleinrock) through PocketWeb (2012); service workers + Network Information API give you `effectiveType` but it's coarse and reactive. Early network-degradation detection exists in networking research (arXiv 2407.06637) but not in browser apps.
**White space:** *predicting* degradation rather than reading current state. Honest demo requires you to control the network (DevTools throttling / a proxy) and show a measurable win — doable, and measurable numbers score well.
**Verdict:** solid, unsexy. Judges have seen "offline-first" a hundred times.

---

### 01SNH-WD-05 · WebIntentOS — **74.5/100**
**Prior art (verified):** **WebMCP** — a browser-native standard for exposing structured app actions to AI agents, actively promoted in 2025–26 (javascript-conference.com, dev.to coverage). Plus computer-use agents everywhere.
**Verdict:** the PS's core novelty claim ("not a chatbot overlay, manipulate real app state") is exactly what WebMCP standardised. Every AI-track and web-track entrant will build an agent-that-clicks-things. Crowded, and your demo will look like six others.

---

### 01SNH-WD-02 · WebMorph — **73.5/100**
**Prior art (verified):** "Generative UI" is the dominant 2026 design trend — multiple 2026 articles describe intent-driven component selection from pre-approved libraries.
**Verdict:** high demo appeal, low novelty, and it's the most likely PS to attract a dozen near-identical submissions. Only works if your intent inference is measurably better, which is hard to prove in 6 days.

---

### 01SNH-WD-03 · DataShadow — **72/100**
**Prior art (verified):** local-first software (Kleppmann, 2019) is the canonical theory; zero-trust *browsers* are a commercial category (Surf, Menlo, NordLayer) but solve access, not computation placement.
**Verdict:** the interesting claim is invisible — "we didn't send your data" needs a network inspector to prove, and judges score what they see. Good engineering, weak theatre.

---

### 01SNH-AD-03 · BatteryTwin — **65.5/100**
**Prior art (verified):** battery digital twins are a mature *EV/BMS* field (2026 Frontiers review, cloud twin architectures). **Name collision: BatteryTwin is a shipping open-source simulator** (Spaceborn).
**Verdict:** the phone-workload angle is genuinely open, but honest validation needs hours of real discharge cycles — more wall-clock than the hackathon has. A simulated demo reads as fake.

---

### 01SNH-AD-05 · LifeCache — **65/100**
**Prior art (verified):** Microsoft Recall ships on Copilot+ PCs; Screenpipe is open-source; LUCI/TwinMind replaced Rewind after Meta acquired Limitless (Dec 2025) and Rewind shut down.
**Verdict:** the category is crowded and the PS is "Recall, on a phone". The one real gap — distinguishing direct evidence from AI inference — is a UI detail, not a product.

---

### 01SNH-AD-01 · ContextOS — **63.5/100**
**Prior art:** Android already ships Adaptive Battery, Doze, App Standby buckets; Tasker/Automate do context rules; iOS Focus modes do policy switching. GitHub is full of context-monitoring student apps.
**Verdict:** you'd be building a better Tasker. "Measurable performance improvements" requires instrumented before/after runs — more measurement than build time allows.

---

### 01SNH-AD-02 · HapticLang — **60.5/100**
**Prior art (verified):** tactile alphabets / haptic phonemes are a 2000s–2020s research line (skin-stretch tactile alphabets, 2018; haptic language via squeeze+vibration).
**Fatal flaw:** **judges cannot feel haptics in a video.** Your strongest evidence — recognition accuracy — is a number in a table, while the 25% demo+UX score depends on a sensation you cannot transmit through the submission format. Beautiful PS, wrong medium.

---

## 4. Recommendation (superseded — see §7)

> Section 7 replaces this. It scores on absolute merit; §7 scores on *expected value against the actual crowd*, which is the number that decides a prize.

### Pick: **01SNH-AI-01 — CausalTwin** (AI track)

Reason: it is the only PS where (a) prior art is academic-only, (b) the name is clean, (c) the deliverable contains real, checkable mathematics, and (d) the demo has a *closed loop* — you can prove the recommendation works by applying it.

### 6-day plan

**The honesty trick that makes this winnable:** build the plant simulator yourself so you own the ground-truth causal graph. Then the story is a proof, not a claim:
> "We know the true graph. Our system recovers it from data alone. Its interventions actually work when applied."

| Day | Deliverable |
|---|---|
| 1 | Simulator: 10–12 variables (coolant flow, ambient temp, load, vibration, pressure, valve, pump RPM, filter clog, failure), structural equations, noise, a hidden confounder, lags. Streams at 1 Hz. Plus a baseline failure classifier. |
| 2 | Causal discovery: PCMCI+ (tigramite) for lagged graphs or GES/NOTEARS (causal-learn). **Validate against ground truth** — precision/recall/SHD. This table is your technical-25% evidence. |
| 3 | Effect estimation via DoWhy: `do(X=x)` → failure probability, with backdoor identification and refutation (placebo, random common cause). Counterfactual rollout engine. |
| 4 | **Intervention optimiser** — the differentiator. Cost-aware greedy/beam search over discretised deltas: minimise `cost(Δ) + λ·risk(Δ)` subject to `risk ≤ target`. Output: "reduce parameter X by 7% → failure 82%→11%, cost ₹low, confidence 0.86". |
| 5 | UI: live causal graph, failure countdown, what-if sliders, recommendation card with expected Δrisk + cost + confidence + causal path. "Apply intervention" button that drives the simulator and shows the realised drop. |
| 6 | Video (60–90s: fail → explain → intervene → survive), README with the recovery table + token/latency/VRAM numbers, deploy, record a backup demo. |

**Guardrails**
- Do not let it degrade into a correlation dashboard. If discovery validation isn't shown, the whole thing collapses under one judge question.
- Use a real public dataset as a second validation if time allows (Tennessee Eastman Process, or `causRCA`).
- Cap the variable count. 52-variable graphs look impressive and demo terribly.

### Runner-up: **01SNH-WD-01 — StateSync Web** (Web track)
Choose this instead if you'd rather guarantee a polished, clickable, zero-math-risk submission. Best demo in the list, live URL, and the technical work (state capture model + intent-level conflict resolution above a CRDT) is real. 6-day shape: demo app (dashboard builder or invoice reconciliation) → Yjs doc holding layout + unsaved fields + workflow stage + selection → IndexedDB persistence → offline queue → tablet resume → deliberate conflict → visible merge rule. The killer screen is a "while you were away" resume card.

### Third: **01SNH-AI-04 — SenseFusion**
Only if you have two devices/sensors to spare. Highest wow factor of the three, highest demo-day risk.

---

## 5. Traps

| Trap | Why |
|---|---|
| AI-02 NeuroRoute | Existing product with the same name; field has a 2026 survey |
| AI-03 MemoryMesh | Zep/Graphiti already ship exactly this; name taken by an MCP plugin |
| AD-04 DeviceMesh | Not solo-feasible in 6 days |
| AD-02 HapticLang | Haptics don't survive video |
| AD-05 LifeCache | "Recall clone" — and Recall already ships |
| AD-03 BatteryTwin | Needs hours of real discharge to be honest; name taken |
| WD-05 WebIntentOS | WebMCP standardised the premise in 2025–26 |

---

## 6. Submission tactics (from the official format)

- **Technical 25%** is the largest single block: ship one metrics table (causal recovery F1, SHD, intervention success rate, latency) rather than a feature list.
- **AI checklist is mandatory-feeling:** model/provider, dataset, token usage for 2–3 scenarios, end-to-end latency, GPU + VRAM. Log these as you build — reconstructing them on day 6 is where submissions lose points.
- **Demo 10% + UX 15%:** record the video *before* the last feature. A working 70% beats a broken 100%.
- Disclose third-party libs (DoWhy, tigramine, causal-learn) — the rules require it and it costs nothing.
- Originality check: the repo must look built during 1–6 Dec. Start the commit history on day 1.

---

## 7. Crowding analysis — what everyone else will pick

Added after the obvious objection: *if every LLM recommends CausalTwin, the field floods.*

That objection is correct, and it is the most important finding in this document.

### 7.1 Prize structure changes the unit of competition

From the homepage: prizes are **per track**, not per problem statement.

| Place | Prize |
|---|---|
| Winner (per track) | ₹2,00,000 + internship |
| 1st runner-up | ₹1,00,000 + internship |
| 2nd runner-up | ₹50,000 + internship |
| Top 10 performers, each track | ₹10,000 each + internship |

Judging runs **7–13 December** — a full week of scoring, meaning judges read many submissions in batches and fatigue compounds.

Consequence: picking a rare problem statement does **not** reduce your competition, because you are ranked against your whole track. What a rare problem statement does buy you is **distinctiveness in a fatigued reader's memory** — and that is worth more than it sounds when they are on submission #60.

### 7.2 Why LLM advice converges

Every major model optimises for two things when answering "which should I pick": what sounds impressive to a judge, and what it can generate working code for. That produces a narrow, predictable set:

- **Preferred:** dashboards, API orchestration, RAG, agent memory, model routing — anything with a cost/latency metric and no hardware.
- **Avoided:** physical devices, human-subject studies, multi-day data collection, and anything it believes is "already solved."

So LLM-recommended ≈ easy to generate ≈ **will flood**. The advice is a public signal; publishing it destroys its own edge. Read it as a map of the crowd, then invert it.

### 7.3 Estimated distribution (my forecast, not site data)

| Rank | PS | Est. share of its track | Why |
|---|---|---|---|
| 1 | AI-02 NeuroRoute | ~30% | Easiest to fake, clearest metrics, LLM default answer |
| 2 | WD-05 WebIntentOS | ~27% | Every entrant is building an agent |
| 3 | **AI-01 CausalTwin** | **~23%** | LLM-recommended, sounds impressive, mostly faked |
| 4 | AD-05 LifeCache | ~32% (App) | "AI photo timeline" sounds fun and easy |
| 5 | WD-02 WebMorph | ~24% | Generative UI is the 2026 buzzword |
| 6 | AI-03 MemoryMesh | ~18% | Mem0/LangChain tutorials everywhere |
| 7 | AI-05 TrustChain | ~17% | Audit dashboards look easy |
| 8 | AD-01 ContextOS | ~24% (App) | Automation apps are familiar |
| 9 | WD-03 DataShadow | ~18% | Safe-sounding privacy story |
| 10 | WD-04 WebPulse | ~16% | "Offline-first" feels known |
| 11 | AD-03 BatteryTwin | ~18% (App) | Measurable, but needs patience |
| 12 | AI-04 SenseFusion | ~12% | Hardware friction scares LLMs off |
| 13 | AD-04 DeviceMesh | ~14% attempts, ~0 finish | Sounds epic, nobody can land it |
| 14 | **WD-01 StateSync** | **~15%** | LLM says "Yjs already solved this" — wrong |
| 15 | AD-02 HapticLang | ~12% (App) | Nobody wants to fight haptics |

### 7.4 Why CausalTwin is the *worst* kind of crowded

CausalTwin is not crowded with good projects. It is crowded with **convincing fakes**: a correlation heatmap relabelled "causal graph", a what-if slider that re-runs the same classifier, a "confidence" number with no calibration.

Judges see four of those, then learn to discount the category. Your real implementation then has to spend its demo proving it is not a fake — which is strictly worse than starting from zero trust. A crowded category of *good* work is fine; a crowded category of *theatre* poisons the honest entry.

This is the specific failure mode that makes the highest-scoring PS on paper the wrong pick in practice.

### 7.5 Revised ranking — expected value

`EV ≈ quality × distinctiveness ÷ credible competitors`

| Rank | PS | EV | Reason |
|---|---|---|---|
| **1** | **WD-01 StateSync** | **highest** | Fewest credible competitors, undeniable demo, live URL, solo-safe |
| 2 | AI-04 SenseFusion | very high | Hardest to fake, judges never see it, one phone supplies 3 modalities |
| 3 | WD-04 WebPulse | high | Thin field, measurable claim, low glamour |
| 4 | AD-03 BatteryTwin | medium | Only if App track is thin — check §7.6 |
| 5 | AI-01 CausalTwin | medium | Highest ceiling, worst trust environment |
| 6+ | LLM-popular set | low | Flogged |

**Why StateSync wins on EV despite scoring 85 vs 91:** every LLM reads "state sync" as solved infrastructure and steers people away. It is not solved — Yjs gives you transport and nothing about *operational* state (unsaved edits, workflow stage, pending actions, intent-level merge). That gap between "LLM thinks it's solved" and "nobody ships it" is the mispricing.

**Correction to §3 on SenseFusion:** I over-weighted hardware risk. One phone already provides camera + microphone + IMU, so three modalities need no extra hardware. And it has the same closed-loop proof property as CausalTwin: record a session with all sensors, replay it with the camera channel masked, and measure reconstruction error against the real camera feed. That is an honest, numeric evaluation with a thin crowd.

### 7.6 The one unknown that changes everything

Track sizes. If App Development draws ~40 people and AI draws ~125, App track has roughly a 3× better prize rate with the same effort. Verify before registering — check the hackathon community channel for track polls or count intros. Do not assume; the whole EV table shifts on this number.

### 7.7 The "ChatGPT project" tells

Judges will see the same submission ~40 times. Avoid every one of these:

- shadcn/Tailwind purple-to-blue gradient hero
- the four KPI cards ("Total Cost Saved / Latency / Accuracy / Requests")
- a chat input pinned to the bottom centre
- a "Powered by GPT-4o" badge
- Streamlit for anything labelled AI
- a "confidence: 87%" with no calibration behind it
- tabs: Dashboard / History / Settings

The winning shape is **one screen doing one thing that should not be possible** — not a control panel for a product that does not exist.

---

## 8. Judge Audit Layer

A second scoring pass, run **on your submission** instead of on the problem statements. Sections 2–7 ask *what to build*. This asks *whether a tired judge, on submission #60 of 125, will see it*.

Note: this is a presentation audit, not a product feature — though one of its devices (the receipts page, §8.7) is literally an in-product audit panel.

### 8.1 The judge's actual experience

They do not read your submission. They **scan** it, in this order:

1. Title in a spreadsheet row — 5 seconds
2. Live demo link, or the video's first frame — 15 seconds
3. 30–45 seconds of video, **often muted**
4. README skim — 60 seconds
5. Six rubric numbers — 20 seconds

Total: about **three minutes**, once, in a batch of 20–30 that day. Judging runs 7–13 December, so this repeats ~600 times across the panel.

Design for that, not for a 20-minute pitch.

### 8.2 Five gates

| Gate | Question | Fails when |
|---|---|---|
| 0 · Open | Will they click it at all? | Title is an acronym or a noun phrase |
| 1 · 10s | Do I know what this does? | Needs the README to make sense |
| 2 · 30s | Did I see something I didn't believe? | Demo is a dashboard being described |
| 3 · 3min | Can I break it, or is it staged? | No answer to "did you hardcode this" |
| 4 · After | What sentence do I repeat? | Nothing memorable; it blends |

A submission that clears all five beats a technically better one that clears three. That is the whole point of this layer.

---

### 8.3 Gate 0 — the title

**Formula:** `[verb the judge can do] + [result they can picture]`. Three working patterns.

| Pattern | Weak | Strong |
|---|---|---|
| The dare | "SenseFusion: Multimodal Missing-Sensor Intelligence" | **"SenseFusion — cover the camera. It keeps working, and tells you what it's guessing."** |
| The consequence | "StateSync Web: Cross-Device Operational State Reconstruction" | **"StateSync — close the laptop. Your unsaved work is already on the tablet."** |
| The number | "CausalTwin: A Causal Digital Twin Framework" | **"CausalTwin — this machine fails in 8 minutes. A 7% change stops it."** |

Rules: no acronyms, no "platform", no "framework", no "AI-powered". The colon is a tell — use an em dash and a sentence.

**Thumbnail:** the repo's social preview and the video's first frame should both be the money shot, not a logo. One image, no text smaller than 40px.

---

### 8.4 Gate 1 — the 10-second read

One screen, four elements, in this order:

1. **GIF of the money shot** (autoplaying, ≤5s loop, no audio)
2. **One sentence** — the title line again
3. **One number** (§8.6)
4. **One command** — `docker compose up` or the live URL

Nothing else above the fold. No badges, no architecture diagram, no feature list, no table of contents.

**Test:** show the repo to someone for 10 seconds, close it, ask what it does. If they can't answer in one sentence, gate failed.

---

### 8.5 Gate 2 — the money shot

**Definition:** a 4-second clip where a **physical action** causes software to do something it shouldn't. That is the only unit judges remember.

| Pick | The action | What shouldn't be possible |
|---|---|---|
| StateSync | Close the laptop lid mid-sentence | Tablet wakes with the cursor blinking in the same word, unsaved text intact |
| SenseFusion | A hand covers the camera | The "OBSERVED" badge flips to "INFERRED", uncertainty band widens, app keeps running |
| CausalTwin | Drag one slider | Failure countdown drops 82%→11% and the graph highlights the causal path |
| WebPulse | Pull the network cable | A "degradation in 12s" gauge fires, app pre-fetches, playback doesn't stutter |
| NeuroRoute | Paste a trivial question | Router picks the 8B model, 120ms, cost shown as ₹0.003 |
| DeviceMesh | Unplug phone B | Phone A's task continues, progress bar unbroken |

**Rules:** no cursor wandering, no narration needed, under 5 seconds, filenames `01-money-shot.mp4`. If you cannot name your money shot in one line, you do not have one yet — and that is the single biggest predictor of a low score.

**Muted test:** 60–70% of batch reviewers watch with sound off. Every claim must be on screen as text. If your video only makes sense with narration, it fails for most of the panel.

---

### 8.6 Gate 3 — the one number

Every winning submission carries exactly **one** falsifiable number. Not a dashboard of six metrics — one number, with its method stated.

| Pick | The number | How it's produced honestly |
|---|---|---|
| StateSync | "Restored 100% of 47 state atoms across 4 devices, 0 keystrokes lost, 1.2s median restore" | Enumerate the state atoms; script the kill-and-resume loop; log each |
| SenseFusion | "Masked-camera reconstruction MAE 0.08 vs 0.31 baseline; 94% of inferences correctly labelled inferred" | Record with all sensors, replay with camera masked, score against the real feed |
| CausalTwin | "Recovered 11/12 true edges (F1 0.92, SHD 2); interventions cut failure 82%→11% at 1/9 the cost of brute force" | You own the simulator, so you own ground truth |
| WebPulse | "72% of degradations predicted ≥8s early; 0 dropped frames during 3 throttled sessions" | Scripted throttle events, timestamped |

**Anti-pattern:** a bare "accuracy: 96%" with no baseline, no dataset size, no method. Judges read that as decoration. Always show **the baseline you beat**.

---

### 8.7 Gate 3b — surviving "is this fake?"

The one question that kills hackathon submissions. Build a **receipts page** at `/evidence` — this doubles as a real in-product audit panel:

- Dataset or simulation config, with seed
- Hardware and versions
- The exact commands to reproduce every number
- Raw output logs, unedited
- A **"run it yourself"** button for the headline claim
- A **limitations list** (§8.8)

Then the four trust devices, in order of strength:

1. **The kill switch.** A visible control labelled *"break it"* — "Kill my laptop", "Blind the camera", "Inject a fault". Handing control to the judge converts suspicion into participation. Nothing else in this document is as effective per line of code.
2. **The second client.** A completely different app running on the same engine (a second editor for StateSync, a second scene for SenseFusion). This is the only real answer to "did you build a demo or a platform?" — and almost nobody does it.
3. **The diff view.** For "isn't this just Yjs / just an LLM wrapper?" — a side-by-side of *what the library stores* vs *what your layer stores*. Two JSON blobs. Ten seconds. Settles it.
4. **The commit graph.** Rules explicitly disqualify previously-built work. Six days of daily commits **is your compliance evidence**. Screenshot it in the README.

---

### 8.8 The failure CV

A README section titled **"What this does not do"**, five bullets, each with the reason.

> - Does not sync binary attachments — CRDT overhead exceeds the 6-day budget.
> - Merge is last-writer-wins per field; concurrent edits to the same field are detected and surfaced, not auto-resolved.
> - Tested on Chrome/Android only; Safari's storage eviction breaks the offline queue.
> - Restore assumes the same account; cross-account handoff is not implemented.
> - 47 state atoms is the tested ceiling; above ~200 the restore exceeds 3s.

Counter-intuitive, and it works: judges read a limitations list as *"this person knows what they built"*, whereas a claim list reads as *"this person is selling"*. It also pre-empts the question that would otherwise end your demo.

---

### 8.9 The 90-second video, beat by beat

| Time | Shot | On-screen text |
|---|---|---|
| 0–4s | Cold open: the failure. Laptop lid closing, half-typed sentence. No logo, no intro | "You just lost 40 minutes of work." |
| 4–8s | Hard cut. Tablet screen wakes. Cursor blinking mid-word | same sentence, restored |
| 8–18s | The hard part: unsaved field values, workflow stage, selected widget, scroll position | "Not a saved draft. The exact state." |
| 18–30s | Airplane mode. Edit on tablet. Reconnect. Merge | "Offline. Then reconciled." |
| 30–40s | The conflict case, deliberately triggered | "Two devices, one field. It tells you." |
| 40–52s | Architecture, 5 boxes, one red arrow | "The red part is the new part." |
| 52–65s | The number, one table, one bolded cell | "47/47 state atoms, 0 keystrokes lost, 1.2s" |
| 65–75s | The kill switch, a hand pressing it | "Break it yourself." |
| 75–90s | Limitations, 5 lines, then repo QR | "What it doesn't do." |

**Rules:** no intro animation, no "hello judges", no background music that hides narration, hard cuts only, captions burned in. 90 seconds maximum — the panel stops watching at 90 regardless.

---

### 8.10 The 60-second live demo script

Rehearse this exact order. Do not improvise; judges can tell.

1. *(0s)* Open on the **working app**, mid-task, not the landing page.
2. *(5s)* "I'm going to close this laptop. Watch the tablet."
3. *(10s)* Close it. Tablet is already live. Say nothing for three seconds — let them see it.
4. *(20s)* "That's unsaved text, the current workflow stage, and the selected widget. Not a draft."
5. *(30s)* "It also survives going offline." Toggle airplane mode, keep typing, re-enable.
6. *(40s)* "Here's where it gets hard." Trigger the conflict. Show the resolution rule on screen.
7. *(50s)* "Your turn — press whatever you want." Hand over the kill switch.
8. *(60s)* "47 of 47 state atoms, zero keystrokes lost, 1.2 seconds. Repo's in the PDF."

**Never** open with architecture. **Never** start with a login screen. **Never** say "we used cutting-edge AI". **Never** demo on localhost when you have a deployed URL.

---

### 8.11 The 12 questions, with answers

Each answer ≤2 sentences and ends by pointing at an artifact. Memorise these; they are asked in almost this order.

| # | Question | Answer + artifact |
|---|---|---|
| 1 | Isn't this just Yjs / an LLM wrapper? | "Yjs stores the document. Here's the diff of the 34 operational atoms it doesn't store." → §8.7 diff view |
| 2 | Did you hardcode the demo? | "Press the kill switch and pick your own state." → live control |
| 3 | What happens when it fails? | "Watch" — then break it live. → failure path |
| 4 | How do you know it's accurate? | "We own ground truth: 47 atoms enumerated, 30 scripted kill-resume loops." → metrics table |
| 5 | What didn't you build? | Recite the failure CV, top three. |
| 6 | Why this approach and not X? | `DECISIONS.md`, tradeoff #2. → one file |
| 7 | Does it scale? | "At 200 atoms restore passes 3s. That's the next thing to fix." → honest ceiling |
| 8 | Who is this for? | One named persona, one sentence. Not "developers". |
| 9 | What's new versus [closest paper/product]? | The comparison table — including the row where you lose |
| 10 | How long did this take? | "Six days." → commit graph |
| 11 | What would you do with a month? | Three items, ranked, no hand-waving |
| 12 | Show me the code. | Open **one pre-chosen file**, 20 lines, explain the loop |

Question 12 is where most candidates die. Pick the file in advance — the merge function, the causal estimator, the modality-mask handler — and know it cold.

**The comparison table** deserves its own slide. Include your closest competitor and one row where they beat you. Judges trust a table that admits a loss more than one that doesn't.

---

### 8.12 Rubric → artifact map

Paste this into the submission. It makes the judge's scoring job mechanical, which is exactly what a tired judge wants.

| Criterion | Weight | Artifact | Where |
|---|---|---|---|
| Technical implementation | 25% | Metrics table + 5-box architecture + the one file | README §3, video 40–65s |
| Innovation & originality | 20% | Prior-art comparison table incl. the row you lose | README, slide 5 |
| Problem solving & impact | 20% | Before/after clip + one named persona | video 0–18s |
| User experience | 15% | 90s muted-cut video + one-screen principle | video, live demo |
| Scalability & feasibility | 10% | The 10× number and what breaks | README §6 |
| Presentation & demo | 10% | This entire layer | submission |

If a criterion has no artifact, it is a claim — and claims score at the panel's discretion, not yours.

---

### 8.13 Nine slides, if slides are requested

1. The failure, as a photograph of the problem
2. What exists today, and the one sentence where it stops
3. Your one sentence
4. The money shot, as a GIF
5. Five boxes, one red arrow
6. The number — a two-row table with one bolded cell
7. What doesn't work (five lines)
8. What's next (three items)
9. Repo QR + your name

Nine. No appendix. If a slide needs a legend, it is two slides.

---

### 8.14 Twenty presentation devices

Ranked by leverage per hour of work.

1. Kill switch the judge can press
2. Money shot under 5 seconds, muted-safe
3. One falsifiable number with its baseline
4. Second client app (platform proof)
5. Diff view vs the library you're accused of using
6. Failure CV
7. Commit graph as compliance evidence
8. Receipts page with raw logs
9. Adversarial demo — judge chooses the input
10. Before/after clip with a stopwatch overlay
11. Comparison table that admits a loss
12. One pre-chosen code file, explained cold
13. Named persona instead of "users"
14. 10× ceiling number
15. QR code on the last slide
16. Architectural diagram with one red arrow
17. Side-by-side device split screen
18. Latency/cost overlay burned into the demo
19. A 20-second version of the video for the spreadsheet row
20. The repo's first screen: GIF, sentence, number, command

Devices 1–4 are worth more than the other sixteen combined.

---

### 8.15 Anti-patterns that read as generic

- Purple-to-blue gradient hero
- Four KPI cards at the top
- Chat input pinned bottom-centre
- "Powered by GPT-4o" badge
- Streamlit for anything labelled AI
- A confidence percentage with no calibration
- Tabs: Dashboard / History / Settings
- An intro animation before the demo starts
- A logo slide
- Architecture on slide 1
- Six metrics instead of one
- "Revolutionary", "seamless", "cutting-edge"
- A login screen in a demo video

One of these is forgivable. Three makes you submission #61.

---

## 9. Market check — does this already exist as a company?

Sections 3–7 checked papers and open-source. This checks **shipping products and funded companies**, which is the harder test: a funded competitor means judges can name it, and a demo can be dismissed as "that's just X".

Status key: **DEAD** = a funded company sells exactly this · **CONTESTED** = the category has funded players but nobody sells your specific framing · **OPEN** = no company sells it.

| PS | Status | Closest real players | What is actually left open |
|---|---|---|---|
| AI-01 CausalTwin | CONTESTED | causaLens ($45M Series A), Geminos, Axiom; causal-AI market ~$761M by 2031 | A cost-constrained *minimal intervention* engine, sold as a demo-able product |
| AI-02 NeuroRoute | **DEAD** | **NeuroRoute AI** (same name), OpenRouter, Martian, RouteLLM, every gateway (Cloudflare, Vercel, LiteLLM, Portkey) ships routing | Nothing at the model-routing layer |
| AI-03 MemoryMesh | **DEAD** | Mem0, Zep, Letta — all funded, all shipping temporal memory with contradiction handling | Nothing |
| AI-04 SenseFusion | CONTESTED | "Virtual sensor" / "soft sensor" is an established industrial category (indx.com, BitRefine); medical missing-modality research | The *provenance-typed* framing — observed vs inferred as a first-class type, recalibration on sensor return |
| AI-05 TrustChain | **DEAD** | Credo AI, Holistic AI, plus LangSmith / Langfuse / Arize / Fiddler / Galileo | Only the post-decision outcome feedback loop |
| AD-01 ContextOS | **DEAD** | Android Adaptive Battery + Doze (built into the OS), Tasker, MacroDroid, Automate | Nothing |
| AD-02 HapticLang | CONTESTED | Immersion (IP licensing), Lofelt (acquired by Meta), Qualcomm-backed haptic standards work | A consumer-facing semantic haptic language — but still unshowable in video |
| AD-03 BatteryTwin | **DEAD** | TWAICE ($26M+), Voltaiq, Eatron for EV; AccuBattery as a real business for phones | Nothing commercially |
| AD-04 DeviceMesh | CONTESTED | Exo, Petals, SharedLLM, Kalavai — distributed LLM inference is a live 2026 race | Multimodal task partitioning across phones; not productised |
| AD-05 LifeCache | **DEAD** | Limitless (Meta-acquired), Microsoft Recall, Screenpipe, LUCI, TwinMind | Only the evidence-vs-inference distinction |
| WD-01 StateSync | **OPEN, narrowing** | **Google is shipping cross-device continuity** for adaptive apps; patent WO2016032987A1; Ably sells AI session continuity | Exact *operational* state — unsaved edits, workflow stage, pending actions — as a general SDK |
| WD-02 WebMorph | **DEAD** | Thesys ("The Generative UI Company"), CopilotKit, v0, Lovable | Nothing |
| WD-03 DataShadow | CONTESTED | On-device inference everywhere (Picovoice, Chrome built-in AI, Sigma); local-first sync (Automerge, Jazz, ElectricSQL) | Computation-placement as an architecture, not a product |
| WD-04 WebPulse | **OPEN** | ThousandEyes / Selector.ai monitor networks; ABR does reactive bitrate | Client-side *predictive* adaptation before degradation |
| WD-05 WebIntentOS | **DEAD** | MultiOn, Browser Use, 11+ browser-agent vendors, WebMCP standard | Nothing |

### Corrections to earlier sections

Two claims in this document were too strong and are withdrawn:

1. **"Nobody ships StateSync."** Google is actively shipping cross-device continuity for adaptive apps, and a 2016 patent covers cross-device task continuity. What remains open is *depth* — operational state as a general model — not the category.
2. **"SenseFusion has no product."** "Virtual sensor" is a real industrial product category selling missing-measurement reconstruction to factories. The PS's framing (typed provenance, uncertainty, recalibration) is not productised, but the *concept* is sold.

### The actual conclusion

Only **WD-04 WebPulse** is cleanly open, and it presents badly. The other two open-or-near-open options survive on **framing, not category**: StateSync on depth of state, SenseFusion on provenance typing.

That reframes the whole choice. "No competitor" is not the goal — a category with funded players but no product for *your specific framing* is stronger than an empty category, because the market has already proved the problem is real. Judges ask "who else does this?" and the safe answer is "these companies, but none of them do this part" — not "nobody", which sounds like you didn't look.
