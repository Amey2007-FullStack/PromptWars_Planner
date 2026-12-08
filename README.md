# ShopFloor Planner

Deterministic job-shop scheduling, rule comparison, and breakdown recovery for small factories.

Status: work in progress. Some features described below are being built.

## Chosen Vertical

Industries (Campus & Industries | Build Smarter Ecosystems).

## Problem Identified

Small job-shop factories often schedule orders by hand in Excel spreadsheets. When many jobs compete for a small set of machines, manual scheduling leads to:

- Late deliveries and missed customer commitments.
- Hidden bottlenecks on shared machines.
- Chaotic, guess-based manual re-planning whenever a machine breaks down.
- Scheduling knowledge locked in one person's head.
- No clear explanation of why a specific order is late or at risk.

Existing tools do not fit small manufacturing units: enterprise ERP/APS planning software is expensive, complex, and heavy to configure, while static spreadsheets cannot simulate dispatching rules, enforce operation sequences, or re-plan automatically around downtime.

## Target Audience

- Owners and production planners at small job-shop and MSME manufacturers.
- Shop-floor supervisors who need fast, reliable re-planning during disruptions.
- Operations and industrial-engineering students and trainers studying job-shop scheduling.

**Primary Persona:** A production planner at a small job-shop factory (5-8 machines) who currently schedules by hand in Excel and struggles to recover when a machine breaks down.

## Proposed Solution

ShopFloor Planner is a lightweight Streamlit web application that lets a planner:

- Upload their own CSV files or load built-in sample jobs, operations, and machines.
- Generate a deterministic schedule displayed as an interactive Gantt chart.
- View key performance indicators (KPIs) and see which jobs are on time, at risk, or late.
- Read plain-language explanations for why late or at-risk jobs missed or threaten their deadlines.
- Use the **Rule Advisor** to compare dispatching rules on the same data and receive a recommendation.
- Simulate a machine breakdown and inspect a before/after impact comparison.

## Approach and Logic

The application follows a deterministic, modular pipeline:

1. Validate input CSVs for schema, types, sequence integrity, and cross-references.
2. Build the schedule using greedy list scheduling over a working calendar.
3. Compute schedule metrics (on-time percentage, total tardiness, makespan).
4. Compare all dispatching rules in the Rule Advisor.
5. Generate plain-language explanations for late and at-risk jobs.
6. Re-plan remaining work around machine breakdowns and compare before vs. after.

### Decision Rules

- **Time Model:** The scheduler works internally in working hours from a plan start, mapped to real datetimes through a configurable working calendar (default: 8 hours per day, Monday to Saturday, shift start 08:00). A job's deadline is the end of its `due_date` working day.
- **Scheduling Method:** List scheduling (greedy dispatching). Whenever a machine becomes free, it selects from waiting eligible operations using the chosen dispatching rule. Operations run strictly in `op_seq` order per job, are non-preemptive, and each machine runs one operation at a time. Ties are broken deterministically by `job_id`, then `op_seq`.
- **Dispatching Rules:**
  - **EDD (Earliest Due Date):** Prioritizes jobs with the earliest due date first.
  - **SPT (Shortest Processing Time):** Prioritizes the shortest current operation first.
  - **CR (Critical Ratio):** `time until due / remaining processing time`, lowest first; a ratio below `1.0` indicates an at-risk job.
  - **SMART:** A weighted mix of job priority, slack, and remaining work (weights are configurable in `config.py`).
- **Rule Advisor:** Runs every dispatching rule on the same data, compares on-time percentage, total tardiness, and makespan, and recommends the best rule with a one-line reason.
- **Breakdown Handling:** Completed work stays fixed, remaining operations are re-planned around the machine downtime window, and the schedule impact is shown as before versus after.

## Technology Stack

- **Python 3.11+**
- **Streamlit** (web UI)
- **pandas** (CSV parsing and tabular data handling)
- **Plotly** (interactive Gantt chart and visualizations)
- **pytest** (unit and integration testing)

No external APIs or LLMs are used, and no API keys are required. All scheduling logic and explanations are deterministic and self-contained.

## How It Works (Features and Usage)

1. Open the app and either load the built-in sample dataset or upload your own `jobs.csv`, `operations.csv`, and `machines.csv` files.
2. Review any validation messages or warnings.
3. Select a dispatching rule (or run the Rule Advisor to compare all rules).
4. Inspect the Gantt chart, KPI summary, job status table, and plain-language delay explanations.
5. Optionally enter a machine breakdown window to re-plan remaining operations and review the before/after impact.

### Input CSV Formats

`priority` is `1` (high), `2` (medium), or `3` (low). `due_date` must use `YYYY-MM-DD` format.

**`jobs.csv`**

| Column | Description |
| :--- | :--- |
| `job_id` | Unique job identifier (e.g., `J01`) |
| `customer` | Customer name |
| `product` | Product or part name |
| `priority` | Integer priority: `1` (high), `2` (medium), `3` (low) |
| `due_date` | Due date in `YYYY-MM-DD` format |

**`operations.csv`**

| Column | Description |
| :--- | :--- |
| `job_id` | Matching job identifier from `jobs.csv` |
| `op_seq` | Operation sequence number (`1..n` per job, no gaps) |
| `machine_type` | Required machine type matching `machines.csv` |
| `duration_hours` | Positive processing time in working hours |

**`machines.csv`**

| Column | Description |
| :--- | :--- |
| `machine_id` | Unique machine identifier (e.g., `CUT-1`) |
| `machine_type` | Machine capability group (multiple machines may share a type) |

## Project Structure

```text
PromptWars_Planner/
├── app.py                        # Streamlit web application entry point
├── config.py                     # Central configuration constants and thresholds
├── pytest.ini                    # Pytest configuration
├── requirements.txt              # Minimal pinned Python dependencies
├── README.md                     # Project documentation
├── .streamlit/config.toml        # Accessible light theme and server settings
├── data/                         # Sample synthetic CSV datasets
├── scheduler/                    # Pure-Python scheduling engine and domain logic
│   ├── models.py                 # Job, Operation, Machine, and ProblemData models
│   ├── engine.py                 # Deterministic list-scheduling engine
│   ├── rules.py                  # EDD, SPT, CR, and SMART dispatching rules
│   ├── metrics.py                # On-time %, tardiness, and makespan calculations
│   ├── advisor.py                # Rule Advisor comparison and recommendation
│   ├── disruption.py             # Machine breakdown rescheduling and impact diff
│   ├── explain.py                # Plain-language delay and risk explanations
│   └── working_calendar.py       # Working-hours to datetime calendar mapping
├── utils/                        # Input loading and validation helpers
│   ├── io.py                     # Safe CSV reading and ProblemData builder
│   └── validation.py             # Schema, type, and consistency checks
└── tests/                        # Automated pytest suite
```

## Deployment Instructions (Running Locally)

1. Clone the repository:
   ```bash
   git clone <repository-url>
   cd PromptWars_Planner
   ```
2. Create and activate a Python virtual environment:
   ```bash
   python -m venv .venv
   # Windows (Command Prompt)
   .venv\Scripts\activate.bat
   # Windows (PowerShell)
   .venv\Scripts\Activate.ps1
   # macOS / Linux
   source .venv/bin/activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Run the Streamlit app:
   ```bash
   streamlit run app.py
   ```
5. Run the test suite:
   ```bash
   pytest -q
   ```

**Streamlit Community Cloud:** Connect the GitHub repository, select branch `main`, and set the main file path to `app.py`. The app runs directly from `requirements.txt` with no secrets required.

## Assumptions and Limitations

- Operation durations are known and fixed in advance.
- Single factory site with one shared working calendar.
- Operations are non-preemptive (cannot be interrupted once started).
- No live machine telemetry or PLC integration.
- No sequence-dependent setup times or raw-material inventory constraints.
- Heuristic dispatching rules produce fast, practical schedules but do not guarantee mathematical optimality.
- Machine breakdowns are entered manually by the planner.
- Included sample data is synthetic.

## Live Application Link

To be added after deployment.
