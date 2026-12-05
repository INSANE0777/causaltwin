# Submission copy

Paste-ready text for the entry form. Every number here is in a committed file
and reproducible from the repo; nothing is rounded up.

## One line

A causal digital twin that finds the *cheapest* change which stops a machine
failing, certifies it at 95% confidence, and proves it by applying it.

## What it does

The plant emits 12 sensor channels. The system recovers the causal graph from
3,000 steps of that data (PCMCI+, 0.9 s), fits a structural model on the
recovered parents, and answers a question a dashboard cannot:

> Which single actuator move is the cheapest that keeps failure risk under the
> operator's ceiling, at 95% confidence?

At the demo state: risk **26.2%**, ceiling **30%**, the answer is **valve 55 → 65
for ₹10**, certified at **`p_upper` 2.01%** from **2 of 311** twin rollouts. Press
Apply and two plant clones run the same 120 steps: the move realises **10.2%**.

The correlation-only baseline opens the valve to 100, costs **₹45**, and realises
0.006% — better on outcome, **4.5× the cost**, and its number is a model forecast,
not a certificate.

## What is measured

| claim | evidence |
|---|---|
| certificate is honest | 0 of 20 false across independent states; bound covers the validation estimate on 19 of 20 |
| the old rule fails where ours holds | model-p95 rule certifies actions with up to 25.5% true exceedance at τ = 0.25/0.20/0.18; the twin certificate certifies none |
| the proposer sets the price | 470 points, Spearman 0.91, all 285 abstentions are empty screens — the certificate never rejected a proposal |
| causation beats correlation on cost | ₹10 vs ₹45 for the same certified standard, cost ratio 4.5×, 10/10 seeds |
| real-data attribution | pooled MAP@3 **0.823** vs causRCA's published **0.753**; beats their published PCMCI pipeline on every cell |
| discovery | 16/16 edges on the served trace; median precision 0.889 over 20 seeds, 15/20 pass |
| reproducibility | 140 tests, clean-clone install verified, 1.6 s cached startup |

## What does not work, stated up front

- **Root-cause attribution answers with a shortlist inside a cycle.** It scores
  60/60 when the cause is a root and 0.823 pooled on causRCA. On Tennessee Eastman
  - labels inside a 38-node SCC - a pre-registered onset window plus the SCC rule
  reaches **88 top-1 of 6,500 (1.35%)**, 1,606 top-3 and 1,801 shortlists,
  carried almost entirely by step faults; nine of thirteen families still fail.
- **Discovery is cubic-ish and its precision needs help above ~12 variables.**
  At `pc_alpha = 0.05` median precision is 0.792 at 12 variables and 0.731 at 24.
  Benjamini-Hochberg on the MCI p-values raises that to 0.880 and 0.884 at no
  time cost, but it deletes true edges when a real edge's |partial correlation|
  is near 0.10, so it ships opt-in rather than on.
- **The certificate is prior art** (Vincent, Feldman & Schwager, IEEE T-RO 2024,
  arXiv:2309.10874). What that work does not do is propose the candidates.
- **A deployment needs two things we cannot supply**: a designed excitation
  experiment, and a twin validated to roughly 5% one-sided.
- **The closed loop is synthetic.** causRCA and TEP supply real-data transfer
  evidence; neither supports an intervention.

## Links

- Repo: https://github.com/INSANE0777/causaltwin
- Run: `uv sync`, then `uv run uvicorn app.api:app --port 8010`
- Demo runbook, shot by shot: `docs/DEMO.md`
- Limitations, all of them: `README.md` → "What this does not do"
