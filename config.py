"""Configuration constants for ShopFloor Planner."""

APP_TITLE = "ShopFloor Planner"
APP_TAGLINE = (
    "Deterministic job-shop scheduling, rule comparison, "
    "and breakdown recovery for small factories."
)

# Working calendar defaults
HOURS_PER_DAY = 8
WORKING_WEEKDAYS = (0, 1, 2, 3, 4, 5)  # Monday=0 ... Saturday=5
SHIFT_START_HOUR = 8

# Dispatching rules and risk thresholds
RULE_NAMES = ("EDD", "SPT", "CR", "SMART")
AT_RISK_CR_THRESHOLD = 1.0
AT_RISK_BUFFER_HOURS = (
    4.0  # A job that meets its deadline with less slack than this is "At risk"
)
EPSILON = 1e-6  # Tolerance when comparing working-hour values

# Job priority and schedule status labels
PRIORITY_LABELS = {1: "High", 2: "Medium", 3: "Low"}
STATUS_ON_TIME = "On time"
STATUS_AT_RISK = "At risk"
STATUS_LATE = "Late"

# Weights for the SMART dispatching rule (tunable later)
SMART_WEIGHTS = {"priority": 0.4, "slack": 0.4, "remaining": 0.2}

# Required CSV input schemas
REQUIRED_COLUMNS = {
    "jobs": ["job_id", "customer", "product", "priority", "due_date"],
    "operations": ["job_id", "op_seq", "machine_type", "duration_hours"],
    "machines": ["machine_id", "machine_type"],
}

# Sample data defaults
SAMPLE_PLAN_START = "2026-12-09"  # Wednesday; sample due dates are built around it
SAMPLE_FILES = {
    "jobs": "data/sample_jobs.csv",
    "operations": "data/sample_operations.csv",
    "machines": "data/sample_machines.csv",
}

# Validation limits and allowed values
VALID_PRIORITIES = (1, 2, 3)
MAX_UPLOAD_BYTES = 1_000_000  # 1 MB upload cap per CSV
MAX_JOBS = 200
MAX_OPERATIONS = 1000
MAX_MACHINES = 50
MAX_ID_LENGTH = 30
LONG_DURATION_WARN_HOURS = 40  # Warn when a single operation exceeds one workweek
MAX_DURATION_HOURS = 200.0  # Largest allowed single operation duration
PLAN_DATE_MIN = "2020-01-01"  # Earliest accepted date for due dates and plan start
PLAN_DATE_MAX = "2100-12-31"  # Latest accepted date for due dates and plan start
TIME_PRECISION = 6  # Decimals used to round working-hour values (avoids float noise)
MAX_LISTED_JOBS = 5  # Maximum per-job lines listed in an impact explanation

# UI labels, colours, patterns, and formatting
RECOMMENDED_CHOICE = "Recommended"
RULE_LABELS = {
    "EDD": "EDD: earliest due date first",
    "SPT": "SPT: shortest operation first",
    "CR": "CR: critical ratio (least time left per hour of work first)",
    "SMART": "SMART: weighted mix of priority, slack and remaining work",
}
STATUS_COLORS = {
    STATUS_ON_TIME: "#0072B2",
    STATUS_AT_RISK: "#E69F00",
    STATUS_LATE: "#B34700",
}
STATUS_TEXT_COLORS = {
    STATUS_ON_TIME: "#FFFFFF",
    STATUS_AT_RISK: "#000000",
    STATUS_LATE: "#FFFFFF",
}
STATUS_PATTERNS = {
    STATUS_ON_TIME: "",
    STATUS_AT_RISK: "/",
    STATUS_LATE: "x",
}  # Shape differs per status so colour is never the only cue
GANTT_ROW_HEIGHT_PX = 48
GANTT_MIN_HEIGHT_PX = 320
DATE_FORMAT_SHORT = "%a %d %b"
DATETIME_FORMAT = "%a %d %b %H:%M"
SOURCE_SAMPLE = "Use sample data"
SOURCE_UPLOAD = "Upload my own CSV files"
STATUS_ORDER = (STATUS_LATE, STATUS_AT_RISK, STATUS_ON_TIME)

# Breakdown what-if defaults and chart styling
BREAKDOWN_STEP_H = 0.5
BREAKDOWN_MAX_DURATION_H = 40.0
DEFAULT_BREAKDOWN_DURATION_H = 8.0
DEFAULT_BREAKDOWN_START_FRACTION = (
    0.3  # Fraction of the plan length at which the default breakdown starts
)
DOWNTIME_LABEL = "Machine down"
DOWNTIME_COLOR = "#4D4D4D"
DOWNTIME_TEXT_COLOR = "#FFFFFF"
DOWNTIME_PATTERN = "+"
TAB_NAMES = ("Schedule", "Rule Advisor", "Jobs", "Breakdown what-if", "Data", "Summary")
BREAKDOWN_KPI_LABELS = (
    "On-time jobs after breakdown",
    "Late jobs after breakdown",
    "Total lateness after breakdown",
    "Plan finishes after breakdown",
)

# Plain-language Summary tab constants
HIGH_UTILIZATION = 0.85  # A machine type busier than this is called heavily loaded
RULE_PLAIN = {
    "EDD": "earliest deadline first",
    "SPT": "shortest operation first",
    "CR": "least time left per hour of work first",
    "SMART": "a weighted mix of priority, slack and remaining work",
}
SUMMARY_TITLES = (
    "The big picture",
    "What the data shows",
    "Why this is happening",
    "What could go wrong",
    "What you can do",
    "How the scheduling methods compare",
)
GLOSSARY = (
    (
        "Working hours",
        "Hours counted only while the factory is open (8 per day, Mon-Sat by default).",
    ),
    (
        "On time",
        "The job finishes before its deadline with comfortable spare time.",
    ),
    (
        "At risk",
        "The job still meets its deadline, but with very little spare time.",
    ),
    ("Late", "The job finishes after its deadline."),
    (
        "Bottleneck",
        "The machine type where jobs wait the longest; it slows everything else down.",
    ),
    ("Utilization", "The share of time a machine is busy."),
    (
        "Scheduling method",
        "The rule used to decide which job a free machine works on next.",
    ),
)
SUMMARY_FILE_NAME = "plan_summary.txt"

# In-app dark mode colours
DARK_BG_COLOR = "#0E1117"  # Main background for in-app dark mode
DARK_SECONDARY_BG_COLOR = "#1B2230"  # Sidebar background for in-app dark mode
DARK_TEXT_COLOR = "#F3F4F6"  # Primary text colour for in-app dark mode

# Accessibility dynamic chart summary templates
GANTT_SUMMARY_TEMPLATE = (
    "Showing {ops} operations across {machines} machines "
    "({late} late, {risk} at risk)."
)
GANTT_OUTAGE_SUMMARY_TEMPLATE = (
    "Showing {ops} operations across {machines} machines "
    "({late} late, {risk} at risk); {machine} is down for {duration:.1f}h "
    "from working hour {start:.1f}."
)
