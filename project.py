"""
NU Job Watch
Checks Northwestern's student job board (a Power BI dashboard) for new postings,
skips roles an F-1 student can't take (Federal Work-Study only), ranks the rest
by keywords, and sends a push notification to your phone through the ntfy app.

How to run it (from this folder):
    python project.py discover                          # first time: show what the board contains
    python project.py dry-run                           # print new postings, don't notify or save
    python project.py                                   # check, save, and notify
    python project.py dry-run sample_response.json      # practice on saved data, no browser
"""

import csv
import json
import os
import pickle
import sys
from datetime import date, datetime, timezone

import requests  # third-party (pip install requests): sends the phone notification

# ---------------------------------------------------------------------------
# Settings you can change
# ---------------------------------------------------------------------------

REPORT_URL = (
    "https://app.powerbi.com/view?r=eyJrIjoiMmUwNDhmNjEtMGRhMS00OTlhLWE1NjQtM2VkZjFlYTg3MzNhIiwi"
    "dCI6IjdkNzZkMzYxLTgyNzctNDcwOC1hNDc3LTY0ZTgzNjZjZDFiYyIsImMiOjN9&pageName=ReportSection"
)

# Pick a long, random topic name: anyone who knows it can see your alerts.
NTFY_TOPIC = "nu-jobwatch-<your-name>-<random-numbers>"
ALERT_EMAIL = ""

# Keywords and how many points each one adds to a posting's score.
KEYWORDS: dict[str, int] = {
    # Research comes first
    "research": 5, "lab": 5, "labs": 5, "laboratory": 5, "data collection": 4,
    # Data and technical work
    "python": 4, "data": 3, "analyst": 3, "analytics": 3, "coding": 3, "programming": 3,
    "statistics": 3, "iems": 3, "engineering": 2, "excel": 2,
    # Business and other interests
    "economics": 3, "finance": 2, "consulting": 2, "energy": 2, "sustainability": 2,
    "spanish": 2, "business": 1,
}

# A posting containing any of these is skipped: F-1 students can't take work-study jobs,
# and some postings are for graduate students only.
EXCLUDE_PHRASES: list[str] = [
    "federal work-study required", "only graduate students can apply",
]

# Column names on Northwestern's job board (found with 'python project.py discover')
TITLE, DEPARTMENT, WAGE, JOB_ID = "Job Title", "Alternative Department Name", "Hourly Wage", "Job ID"

DATA_FOLDER = "data"
# os.path: https://docs.python.org/3/library/os.path.html
SEEN_FILE = os.path.join(DATA_FOLDER, "seen_postings.pkl")
HISTORY_FILE = os.path.join(DATA_FOLDER, "history.csv")


# ---------------------------------------------------------------------------
# The Posting class: one job posting
# ---------------------------------------------------------------------------

class Posting:
    def __init__(self, fields: dict) -> None:
        # fields holds every column from the board, e.g. {"Job Title": ..., "Department": ...}
        self.fields = fields

    def text(self) -> str:
        """All of the posting's values as one lowercase string, with punctuation turned
        into spaces and a space at each end, so " lab " matches the word lab but not "available"."""
        text = " ".join(str(v) for v in self.fields.values() if v is not None).lower()
        cleaned = "".join(ch if ch.isalnum() or ch == "-" else " " for ch in text)
        return " " + " ".join(cleaned.split()) + " "

    def key(self) -> str:
        """An ID that stays the same between runs: the board's Job ID if it has one,
        otherwise all the values joined together."""
        if self.fields.get(JOB_ID):
            return str(self.fields[JOB_ID])
        return " | ".join(str(v) for v in self.fields.values())

    def label(self) -> str:
        """A short description like 'Research Assistant | Institute for Policy Research | $18.00/hr'."""
        if TITLE in self.fields:
            parts = [str(self.fields[TITLE]), str(self.fields.get(DEPARTMENT, ""))]
            if isinstance(self.fields.get(WAGE), (int, float)):
                parts.append(f"${self.fields[WAGE]:.2f}/hr")
            return " | ".join(part for part in parts if part)
        values = [str(v) for v in self.fields.values() if v not in (None, "")]
        return " | ".join(values[:2]) if values else "(untitled posting)"

    def score(self, keywords: dict[str, int] = KEYWORDS) -> int:
        """Add up the points of every keyword found in the posting (whole words only)."""
        text = self.text()
        return sum(points for word, points in keywords.items() if f" {word} " in text)

    def is_excluded(self, phrases: list[str] = EXCLUDE_PHRASES) -> bool:
        text = self.text()
        return any(phrase in text for phrase in phrases)

    def __str__(self) -> str:
        return self.label()


# ---------------------------------------------------------------------------
# Step 1: get the raw data from the dashboard (the only part that needs a browser)
# ---------------------------------------------------------------------------

def fetch_raw_responses(url: str, wait_seconds: int = 20) -> list[dict]:
    """Open the dashboard in a hidden browser and collect the data Power BI downloads.

    Power BI pages load their data separately, as JSON, from a web address containing
    'querydata'. Playwright (pip install playwright) lets Python control a real browser,
    so we open the page and keep a copy of every one of those data responses.
    """
    # Playwright: https://playwright.dev/python/docs/library
    from playwright.sync_api import sync_playwright

    captured = []

    def save_if_data(response) -> None:
        if "querydata" in response.url:
            try:
                captured.append(response.json())
            except Exception:
                pass  # not JSON, ignore it

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1200})
        page.on("response", save_if_data)  # run save_if_data on every response the page gets
        page.goto(url, wait_until="networkidle", timeout=90_000)
        page.wait_for_timeout(wait_seconds * 1000)  # give every chart and table time to load
        browser.close()
    return captured


# ---------------------------------------------------------------------------
# Step 2: decode Power BI's compressed format into normal rows
# ---------------------------------------------------------------------------

def parse_dsr(response: dict) -> list[dict]:
    """Turn one Power BI data response into a list of rows (one dict per row).

    The rows live deep inside the response:
    results -> result -> data -> dsr -> DS -> PH -> DM0
    and the column names are in data -> descriptor -> Select.
    """
    # Power BI querydata format: worked out on my own from the raw responses saved with discover mode
    rows = []
    for result in response.get("results", []):
        data = result.get("result", {}).get("data", {})
        names = {}
        for column in data.get("descriptor", {}).get("Select", []):
            names[column["Value"]] = clean_column_name(column.get("Name", column["Value"]))
        for ds in data.get("dsr", {}).get("DS", []):
            lookups = ds.get("ValueDicts", {})
            for ph in ds.get("PH", []):
                for key, compressed_rows in ph.items():
                    if key.startswith("DM"):
                        rows.extend(decode_rows(compressed_rows, names, lookups))
    return rows


def decode_rows(compressed_rows: list[dict], names: dict, lookups: dict) -> list[dict]:
    """Power BI saves space when it sends a table:
      - "S" (only in the first row) lists the columns
      - "C" holds the values that are new in this row
      - "R" marks columns that repeat the value from the row above
      - "Ø" marks columns that are empty
      - a column with "DN" stores a position in a lookup list instead of the text itself
      - small tables sometimes put a value under the column's own name, e.g. {"G0": "text"}
      - dates (type "T": 7) arrive as milliseconds since January 1, 1970

    R and Ø are bitmasks: a number whose binary digits are on/off switches.
    R = 5 is 101 in binary, so columns 0 and 2 repeat. (1 << i) checks column i.
    """
    columns = None
    previous: list = []
    decoded = []
    for row in compressed_rows:
        if "S" in row:
            columns = row["S"]
            previous = [None] * len(columns)
        if columns is None:
            continue
        # Bitmasks: https://docs.python.org/3/library/stdtypes.html#bitwise-operations-on-integer-types
        repeat = row.get("R", 0)
        empty = row.get("Ø", 0)
        new_values = list(row.get("C", []))
        current = []
        for i, column in enumerate(columns):
            if column["N"] in row:
                value = row[column["N"]]
            elif repeat & (1 << i):
                value = previous[i]
            elif empty & (1 << i):
                value = None
            else:
                value = new_values.pop(0) if new_values else None
                if "DN" in column and isinstance(value, int):
                    value = lookups.get(column["DN"], [])[value]
            current.append(clean_value(value, column))
        previous = current
        decoded.append({names.get(col["N"], col["N"]): current[i] for i, col in enumerate(columns)})
    return decoded


def clean_value(value, column: dict):
    """Turn Power BI dates into 'YYYY-MM-DD' and tidy up odd spaces and tabs in text."""
    # datetime.fromtimestamp with timezone: https://docs.python.org/3/library/datetime.html#datetime.datetime.fromtimestamp
    if column.get("T") == 7 and isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).date().isoformat()
    if isinstance(value, str):
        return " ".join(value.split())  # also removes tabs and non-breaking spaces
    return value


def clean_column_name(name: str) -> str:
    """'Sum(Jobs.Hourly Rate)' -> 'Hourly Rate' and 'Jobs.Job Title' -> 'Job Title'."""
    if "(" in name and name.endswith(")"):
        name = name[name.index("(") + 1:-1]
    return name.split(".")[-1].strip()


def pick_postings_table(responses: list[dict]) -> list[Posting]:
    """The dashboard has several visuals (filters, a search box, the jobs table).
    The jobs table is the one with the most rows; if two tie, the one with more columns."""
    best: list[dict] = []
    for response in responses:
        rows = parse_dsr(response)
        if rows and (len(rows), len(rows[0])) > (len(best), len(best[0]) if best else 0):
            best = rows
    return [Posting(row) for row in best]


# ---------------------------------------------------------------------------
# Step 3: compare, filter, and rank
# ---------------------------------------------------------------------------

def find_new(postings: list[Posting], seen_keys: set[str]) -> list[Posting]:
    """Keep only the postings we haven't seen in an earlier run."""
    return [p for p in postings if p.key() not in seen_keys]


def filter_postings(postings: list[Posting]) -> tuple[list[Posting], list[Posting], list[Posting]]:
    """Split postings into (relevant, other, excluded); relevant is sorted best first."""
    relevant, other, excluded = [], [], []
    for p in postings:
        if p.is_excluded():
            excluded.append(p)
        elif p.score() > 0:
            relevant.append(p)
        else:
            other.append(p)
    relevant.sort(key=lambda p: p.score(), reverse=True)
    return relevant, other, excluded


# ---------------------------------------------------------------------------
# Step 4: tell the user
# ---------------------------------------------------------------------------

def format_alert(relevant: list[Posting], other_count: int, excluded_count: int,
                 limit: int = 8) -> tuple[str, str]:
    """Build the notification's title and message."""
    s = "" if len(relevant) == 1 else "s"
    title = f"{len(relevant)} new relevant job posting{s}"
    lines = [f"- {p}" for p in relevant[:limit]]
    if len(relevant) > limit:
        lines.append(f"...and {len(relevant) - limit} more")
    lines.append(f"Also new: {other_count} other, {excluded_count} not eligible (skipped)")
    return title, "\n".join(lines)


def send_notification(title: str, message: str) -> None:
    """Send the alert to the ntfy app (ntfy.sh is free, no account needed),
    and also by email if ALERT_EMAIL is set."""
    # ntfy: https://ntfy.sh/
    headers = {"Title": title, "Click": REPORT_URL, "Tags": "briefcase"}
    if ALERT_EMAIL:
        headers["Email"] = ALERT_EMAIL  # ntfy forwards the alert to this address
    # raise_for_status and timeout: https://requests.readthedocs.io/en/latest/user/quickstart/
    response = requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()  # raises an error if the notification failed


# ---------------------------------------------------------------------------
# Saving what we've seen (pickle) and a history log (CSV)
# ---------------------------------------------------------------------------

def load_seen() -> set[str]:
    # pickle: learned in GEN ENG 150 (Northwestern)
    try:
        with open(SEEN_FILE, "rb") as file:
            return pickle.load(file)
    except FileNotFoundError:
        return set()  # first run: nothing seen yet


def save_seen(keys: set[str]) -> None:
    # os.makedirs: https://docs.python.org/3/library/os.html#os.makedirs
    os.makedirs(DATA_FOLDER, exist_ok=True)
    # pickle: learned in GEN ENG 150 (Northwestern)
    with open(SEEN_FILE, "wb") as file:
        pickle.dump(keys, file)


def add_to_history(postings: list[Posting]) -> None:
    """Add every new posting to history.csv with the date it was first seen."""
    if not postings:
        return
    os.makedirs(DATA_FOLDER, exist_ok=True)
    columns = ["first_seen"] + list(postings[0].fields.keys())
    is_new_file = not os.path.exists(HISTORY_FILE)
    with open(HISTORY_FILE, "a", newline="", encoding="utf-8") as file:
        # extrasaction: https://docs.python.org/3/library/csv.html#csv.DictWriter
        writer = csv.DictWriter(file, fieldnames=columns, extrasaction="ignore")
        if is_new_file:
            writer.writeheader()
        for p in postings:
            writer.writerow({"first_seen": date.today().isoformat(), **p.fields})


# ---------------------------------------------------------------------------
# Main program
# ---------------------------------------------------------------------------

def load_responses(args: list[str]) -> list[dict]:
    """Use a saved .json file if one was given, otherwise open the real job board."""
    for arg in args:
        if arg.endswith(".json"):
            with open(arg, encoding="utf-8") as file:
                data = json.load(file)
            return data if isinstance(data, list) else [data]
    print("Opening the job board...")
    return fetch_raw_responses(REPORT_URL)


def discover(responses: list[dict]) -> None:
    """Save the raw data and print what each part of the dashboard contains."""
    os.makedirs(DATA_FOLDER, exist_ok=True)
    path = os.path.join(DATA_FOLDER, "raw_responses.json")
    with open(path, "w", encoding="utf-8") as file:
        json.dump(responses, file, indent=1, ensure_ascii=False)
    print(f"Saved {len(responses)} data responses to {path}")
    for i, response in enumerate(responses):
        rows = parse_dsr(response)
        columns = list(rows[0].keys()) if rows else []
        print(f"  response {i}: {len(rows)} rows, columns: {columns}")


def main() -> None:
    args = sys.argv[1:]
    responses = load_responses(args)

    if "discover" in args:
        discover(responses)
        return

    postings = pick_postings_table(responses)
    if not postings:
        sys.exit("No postings found. Run 'python project.py discover' and check the saved file.")

    seen = load_seen()
    new = find_new(postings, seen)
    relevant, other, excluded = filter_postings(new)

    print(f"{len(postings)} postings on the board, {len(new)} new "
          f"({len(relevant)} relevant, {len(other)} other, {len(excluded)} not eligible)")
    for p in relevant:
        print(f"  [{p.score()}] {p}")

    if "dry-run" in args:
        return
    if not seen:
        print("First run: saving current postings without notifying. Later runs alert on new ones.")
    elif relevant:
        send_notification(*format_alert(relevant, len(other), len(excluded)))
        print("Notification sent.")
    save_seen(seen | {p.key() for p in postings})
    add_to_history(new)


if __name__ == "__main__":
    main()
