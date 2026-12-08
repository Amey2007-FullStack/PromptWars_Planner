# ShopFloor Planner

Deterministic job-shop scheduling, rule comparison, and breakdown recovery for small factories.

## Chosen Vertical

Industries — discrete manufacturing and small job-shop production planning.

## Live Application

[ShopFloor Planner on Streamlit Community Cloud](https://proplanx.streamlit.app/)

The built-in sample dataset loads automatically when you open the app, so you can explore schedules, KPIs, and breakdown simulations immediately.

## Problem Identified

Small job-shop factories often schedule customer orders by hand in Excel spreadsheets. When many jobs compete for a small set of shared machines, manual scheduling leads to:

- Late deliveries and missed customer commitments.
- Hidden bottlenecks on heavily loaded machine groups.
- Chaotic, guess-based manual re-planning whenever a machine breaks down.
- Scheduling knowledge locked in one person's head.
- No clear explanation of why an order is late or at risk.

Existing tools do not fit small manufacturing units: enterprise ERP/APS planning software is costly and heavy to configure, while static spreadsheets cannot simulate dispatching rules, enforce operation sequences, or re-plan automatically around machine downtime.

## Target Audience

- Owners and production planners of small job-shop and MSME manufacturers.
- Shop-floor supervisors who need fast, reliable re-planning during machine disruptions.
- Operations and industrial-engineering students and trainers studying job-shop scheduling.

**Primary Persona:** A production planner at a small job-shop factory (5-8 machines) who schedules by hand in Excel and struggles to recover when a machine breaks down.

## Proposed Solution

ShopFloor Planner is a deterministic Streamlit web application that lets a planner load the built-in sample dataset or upload their own CSV files, pick a plan start date, choose a scheduling rule (or accept the Rule Advisor's recommendation), and inspect the resulting plan across five tabs:

- **Schedule:** Six KPI cards, a plain-language plan headline, an interactive Gantt chart (using both colour and bar patterns for status, plus a table alternative), and a machine-load table with utilization progress bars.
- **Rule Advisor:** Side-by-side comparison of all four dispatching rules on the same data with a plain-language recommendation.
- **Jobs:** Filterable per-job status table and expandable plain-language explanations for why late or at-risk jobs missed or threaten their deadlines.
- **Breakdown what-if:** Interactive machine breakdown simulator with before/after KPI deltas, before/after Gantt charts, affected-jobs table, and post-breakdown rule recovery advice.
- **Data:** Read-only inspection of the loaded jobs, operations, and machines tables.
- **Summary:** A plain-language summary of what the data shows, why it happens, what could go wrong, and what to do, built from fixed rules (not AI).

## Approach and Logic

The application follows a deterministic pipeline: validate inputs, build a schedule, compute metrics, compare rules, generate explanations, and re-plan around disruptions.

- **Time Model:** The scheduler works internally in working hours counted from the plan start (rolled forward to the next working day if needed). Defaults in `config.py` are `8` working hours per day, Monday to Saturday (`WORKING_WEEKDAYS = (0, 1, 2, 3, 4, 5)`), shift start `08:00`. A job's deadline is the end of its `due_date` working day (`HOURS_PER_DAY` per working day from plan start; non-working due dates end at the preceding working day).
- **List-Scheduling Algorithm:** Whenever a machine becomes free at the earliest feasible event time `t`, the engine collects all jobs whose next unscheduled operation requires that machine's type, whose previous operation has finished by `t`, and that have not already been assigned in that step. It orders those candidates using the selected dispatching rule and assigns the most urgent one. Operations run strictly in `op_seq` order per job, are non-preemptive, and one machine runs one operation at a time. Ties are broken by `job_id`, then `op_seq` (and machines are visited in ascending `machine_id` order), making every schedule deterministic.
- **Dispatching Rules (lower score is more urgent):**
  - **EDD:** Earliest deadline (`deadline_h`) first.
  - **SPT:** Shortest current operation (`duration_hours`) first.
  - **CR:** Critical ratio `(deadline_h - now) / remaining_h` (lowest first; a ratio below `1.0` indicates an at-risk job).
  - **SMART:** Weighted sum `0.4 * priority_norm + 0.4 * slack_norm + 0.2 * remaining_norm` (weights from `config.SMART_WEIGHTS`), where `priority_norm = (priority - 1) / 2` and `slack_norm` / `remaining_norm` are min-max normalized across the current candidate list (`0.0` if all values are equal).
- **Job Statuses:** `Late` when `finish_h > deadline_h + 1e-6`; `At risk` when not late and `deadline_h - finish_h < 4.0` (`config.AT_RISK_BUFFER_HOURS`); `On time` otherwise.
- **Rule Advisor:** Runs all four rules on the same data, ranks them by `(late_count, total_tardiness_h, makespan_h)` ascending, and formats a one-line recommendation reason from deterministic templates.
- **Bottleneck Detection:** Selects the machine type with the highest total operation queueing wait time (`total_wait_h > 0`), breaking ties by highest utilization then alphabetically; returns none if no operation waited.
- **Breakdown Handling:** Completed operations (ending by breakdown start `b`) and operations already running at `b` on other machines stay fixed. Any operation running on the broken machine at `b` is interrupted—its partial work (`b - start_h`) is reported as lost work and the full operation restarts from scratch. All remaining and interrupted operations are re-planned from `b` using the chosen rule, with the broken machine unavailable until `b + duration_h`.
- **Rule-Based Explanations:** All job and impact explanations are generated deterministically from templates over computed metrics—no AI or LLM is used.

## Technology Stack

- **Python 3.12** (compatible with Python 3.11+)
- **Streamlit** (`1.68.0`) for the web interface
- **pandas** (`3.1.2`) for CSV parsing and table formatting
- **Plotly** (`7.2.0`) for interactive Gantt charts
- **pytest** (`9.2.0`) for automated testing

All exact versions are pinned in `requirements.txt`. No external API, LLM, API key, or database is used; all computation runs inside the app session.

## How It Works

1. In the sidebar under **1. Choose data**, keep **Use sample data** selected or switch to **Upload my own CSV files** (downloadable CSV templates are provided in the sidebar).
2. Under **2. Plan start date**, pick the schedule start date (non-working days automatically roll forward to the next working day at `08:00`).
3. At the top of the main area under **Schedule using**, choose **Recommended** or any individual dispatching rule (`EDD`, `SPT`, `CR`, `SMART`).
4. Review the **Schedule**, **Rule Advisor**, **Jobs**, **Breakdown what-if**, **Data**, and **Summary** tabs.
5. Open the **Summary** tab for a plain-language overview, glossary, and downloadable text report.

**Input CSV Formats** (`priority` must be `1` high, `2` medium, or `3` low; `due_date` must be `YYYY-MM-DD`; `duration_hours` must be `> 0`):

| File | Required Columns | Notes |
| :--- | :--- | :--- |
| `jobs.csv` | `job_id`, `customer`, `product`, `priority`, `due_date` | Unique `job_id`, `priority` in `{1, 2, 3}`, `due_date` `YYYY-MM-DD` |
| `operations.csv` | `job_id`, `op_seq`, `machine_type`, `duration_hours` | `op_seq` contiguous `1..n` per job, `duration_hours > 0` |
| `machines.csv` | `machine_id`, `machine_type` | Unique `machine_id`, exact `machine_type` match |

**Input Limits (`config.py`):** Maximum upload size `1,000,000` bytes (`1 MB`) per CSV, up to `200` jobs, `1,000` operations, and `50` machines; IDs up to `30` characters; single operation duration up to `200.0` hours (warning above `40` hours); accepted date range `2020-01-01` to `2100-12-31`.

## Sample Results

The figures below are illustrative outputs computed on the bundled synthetic sample dataset (`12` jobs, `44` operations, `7` machines, `plan_start = 2026-12-09`) and are not measurements from a real factory.

| Rule | Jobs on time | Jobs late | On time (%) | Total lateness (h) | Plan finishes (hour) | Avg utilization (%) | Recommended |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `CR` | 12 | 0 | 100.0 | 0.0 | 34.0 | 53.4 | Recommended |
| `EDD` | 12 | 0 | 100.0 | 0.0 | 36.0 | 50.4 | |
| `SMART` | 12 | 0 | 100.0 | 0.0 | 36.5 | 49.7 | |
| `SPT` | 12 | 0 | 100.0 | 0.0 | 37.0 | 49.0 | |

- **Recommended Rule:** `CR` — *"CR is recommended: 12/12 jobs on time (100.0%) and 0.0h total lateness, versus 12/12 jobs on time (100.0%) and 0.0h total lateness for SPT. Closest alternative: EDD (12/12 on time, 0.0h lateness)."*
- **Bottleneck Machine Type (`CR`):** `Cutting`
- **Default Breakdown Example (`WELD-1` down from working hour `10.0` to `18.0`):**
  - Impact summary: `WELD-1` is down from working hour `10.0` to `18.0` (`8.0h`). `34` operation(s) were re-planned, and `5.0h` of active work on the interrupted operation was lost.
  - Before vs. After (`CR`): On-time jobs stayed `100.0%` (`100.0%` to `100.0%`), total lateness stayed `0.0h` (`0.0h` to `0.0h`), and plan finish moved from working hour `34.0` to `40.5`.
  - Post-breakdown Rule Advisor (`CR` remains best): *"CR is recommended: 12/12 jobs on time (100.0%) and 0.0h total lateness, versus 11/12 jobs on time (91.7%) and 4.0h total lateness for SPT. Closest alternative: EDD (12/12 on time, 0.0h lateness)."*

## Testing

Run the full test suite with:

```bash
pytest -q
```

Latest verified run: `165 passed` in under `6s`. The suite covers:

- Hand-verified scheduling, calendar, metrics, Rule Advisor, breakdown, and explanation scenarios.
- Calendar equivalence against naive day-by-day loops and O(1) speed on large date spans.
- Input validation and hardening against malformed CSVs, invalid types, NaN/infinity, and out-of-range dates.
- Randomized end-to-end invariant checks across 40 seeded problems for all four rules and breakdowns.
- Performance benchmarks on a maximum-size problem (`200` jobs, `1,000` operations, `20` machines).
- UI frame/chart tests and Streamlit `AppTest` smoke and interaction tests.
- Security and architecture checks verifying import boundaries, no dangerous calls, no HTML injection, and no secrets.

## Security and Privacy

- No external services, API keys, or credentials exist anywhere in the repository (`tests/test_security.py`).
- CSV uploads are capped at `1,000,000` bytes (`maxUploadSize = 1` MB in `.streamlit/config.toml`) and validated before use.
- Input validation catches malformed data and returns plain-language messages without raising unhandled exceptions.
- No user data is stored on disk or transmitted outside the active browser session.
- No raw HTML rendering (`unsafe_allow_html`) is used anywhere in the codebase.

## Project Structure

```text
PromptWars_Planner/
├── app.py                     # Streamlit entry point and tab orchestrator
├── config.py                  # Central constants, limits, colours, and labels
├── pytest.ini                 # Pytest configuration
├── requirements.txt           # Pinned Python dependencies
├── README.md                  # Project documentation
├── .gitignore                 # Git ignore rules
├── .streamlit/config.toml     # Light theme, upload cap, and headless settings
├── data/                      # Bundled synthetic sample CSV files
├── scheduler/                 # Pure-Python scheduling, metrics, advisor, disruption, and explanation logic
├── utils/                     # Safe CSV I/O and input validation
├── ui/                        # Pipeline, pandas frames, Plotly Gantt chart, sidebar, and Streamlit views
└── tests/                     # Automated pytest suite
```

## Deployment Instructions

**Running Locally:**

1. Clone the repository and enter the folder:
   ```bash
   git clone <repository-url>
   cd PromptWars_Planner
   ```
2. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows (Command Prompt): .venv\Scripts\activate.bat
   # Windows (PowerShell): .venv\Scripts\Activate.ps1
   # macOS / Linux: source .venv/bin/activate
   ```
3. Install dependencies, run tests, and start the app:
   ```bash
   pip install -r requirements.txt
   pytest -q
   streamlit run app.py
   ```

**Streamlit Community Cloud:** Connect the GitHub repository, select branch `main`, set main file path to `app.py`, choose Python 3.11 or 3.12, and deploy (no secrets required).

## Assumptions and Limitations

- Operation durations are known and fixed in advance.
- Single factory site sharing one configurable working calendar.
- Operations are non-preemptive (cannot be split or paused mid-run except when interrupted by a breakdown).
- No sequence-dependent setup times, raw-material constraints, or worker/operator shift schedules.
- Heuristic dispatching rules provide fast, practical schedules but do not guarantee mathematical optimality.
- Machine breakdowns are entered manually (no live machine telemetry or PLC integration).
- An operation interrupted on a broken machine restarts from scratch after repair or on another machine.
- The plan always starts at the beginning of the first working shift on the chosen plan start date.
- Input sizes are bounded by the limits in `config.py`.
- Bundled sample data is synthetic.
