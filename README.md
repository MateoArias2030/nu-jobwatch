# NU Job Watch
#### Video Demo: https://youtu.be/Q3JSx41mNOE
#### Description:

Northwestern University lists its on-campus student jobs on a Power BI dashboard (Power BI is a Microsoft tool for showing data in interactive tables and charts). The dashboard has no alerts, so finding new postings means checking it by hand.

NU Job Watch is a Python program that checks the board automatically. It hides two kinds of jobs: ones that require Federal Work-Study, a U.S. financial aid program that international students on F-1 visas can't use, and ones open only to graduate students. It then ranks the remaining new postings by keywords, with research and lab roles first, and sends a push notification to your phone through ntfy, a free notification app.

## How it works
1. **Collect:** Playwright, a library that controls a web browser from Python, opens the dashboard in a hidden browser and captures the JSON data Power BI downloads (its `querydata` responses).
2. **Decode:** `parse_dsr()` decodes Power BI's compressed format (repeated values, empty values, lookup lists) into normal rows.
3. **Compare:** `find_new()` compares the postings with the ones saved (with pickle) in `data/seen_postings.pkl`.
4. **Filter and rank:** each posting is a `Posting` object; `filter_postings()` skips roles that require Federal Work-Study or are graduate-only, and ranks the rest with `Posting.score()` and the weights in `KEYWORDS`.
5. **Notify:** `format_alert()` and `send_notification()` send one summary to the ntfy app. Every new posting is also logged in `data/history.csv` for later analysis.

## Files
- **`project.py`:** the whole program: collecting, decoding, comparing, filtering, ranking and notifying, as described above.
- **`test_project.py`:** tests for the main functions with pytest. They check that `parse_dsr()` decodes the compressed data into the right rows, that `find_new()` only returns postings that haven't been seen, that `filter_postings()` hides Federal Work-Study and graduate-only roles and ranks the rest correctly, and that `format_alert()` builds the right message. The tests run on saved data, so they never open a browser or send a notification.
- **`sample_response.json`:** real job board data I saved on November 18, 2026. The tests use it, and it is also useful for practice runs when I don't want to load the live dashboard.
- **`requirements.txt`:** the three libraries the project needs: `playwright` (to load the dashboard), `requests` (to send notifications to ntfy) and `pytest` (to run the tests). Playwright also needs its own browser, which is installed with the extra `python -m playwright install chromium` step.
- **`run.bat`:** a small Windows script that moves into the project folder, runs `project.py` with Python, and adds everything the program prints, including errors, to `data/run_log.txt`. This is what Task Scheduler runs. If `python` isn't on your PATH, replace it with the full path to your Python.
- **Files the program creates in `data/`:**
  - `seen_postings.pkl`: every posting the program has already seen, so it knows which ones are new.
  - `history.csv`: one row for every new posting, with the date it was found.
  - `raw_responses.json`: the raw Power BI responses saved by `discover` mode.
  - `run_log.txt`: the output of each scheduled run, written by `run.bat`.

## Design choices
- **A browser instead of `requests`:** the dashboard page itself has no job data in it. After the page loads, Power BI downloads the data separately as JSON. A plain `requests` call only gets the empty page, so I use Playwright to load the page like a real browser and catch those JSON responses.
- **Picking the biggest table:** the dashboard has several visuals, such as filters and a search box, and each one sends its own response. The program picks the table with the most rows, and if several tables tie, the one with the most columns. A tie really happens: in `sample_response.json`, the search box, the job list and another table all have 36 rows, but the job list has the most columns because each posting has many fields.
- **Whole-word keywords:** keywords only match whole words, so "lab" doesn't match "available" and give a posting points it shouldn't get.
- **No alert on the first run:** on the first run every posting is "new", so it would send one huge notification. Instead, the first run saves everything as seen, and later runs only alert on postings that appear after that.
- **Pickle and CSV:** the seen postings are only read by the program, so pickle saves and loads the Python objects exactly as they are with one line. The history is meant for me to read and analyze later, so it is a CSV, which opens in Excel and works with numpy.
- **ntfy:** ntfy sends a push notification with a single web request, with no account or API key, and it has a free phone app. Anyone who knows a topic name can read its messages, so the topic name should be long and random, like a password.
- **`discover` and `dry-run` modes:** `discover` saves the raw responses and prints the columns it finds, which helped me understand the data and is useful if the dashboard changes. `dry-run` prints the current postings without sending anything or updating the seen list, so I can test changes safely.

## Setup (Windows)
1. Install Python 3.11+ from python.org and check **"Add Python to PATH"** during setup.
2. Open **Command Prompt** in this folder. In File Explorer, type `cmd` in the address bar and press Enter.
3. Run:
   ```
   pip install -r requirements.txt
   python -m playwright install chromium
   ```
4. Install the **ntfy** app on your phone, tap **+**, and subscribe to a topic with a long random name (e.g. `nu-jobwatch-<your-name>-<random-numbers>`). Put the same name in `NTFY_TOPIC` at the top of `project.py`.

## First runs
```
python project.py discover       # saves data/raw_responses.json and prints the columns found
python project.py dry-run        # prints current postings, sends nothing
python project.py                # first real run saves everything as "seen"; later runs alert on new ones
python -m pytest test_project.py # runs the tests
```

## Run it automatically (Task Scheduler)
Task Scheduler runs `run.bat` instead of `project.py` directly, so every run is logged in `data/run_log.txt`. First open `run.bat` and change the Python path in it to the one on your computer (run `where python` in Command Prompt to find it). Then, in Command Prompt, replace the path below with this folder's path and run:
```
schtasks /create /tn "NU Job Watch" /sc hourly /mo 4 /tr "C:\path\to\jobwatch\run.bat"
```
This checks every 4 hours while your computer is on. To remove it: `schtasks /delete /tn "NU Job Watch"`.

## Ideas for later
- Run it in the cloud on a schedule with GitHub Actions, so it works when your laptop is off.
- Analyze `history.csv` with numpy and matplotlib: average pay by department, which offices hire most, and when postings appear.
- Add a deadline column and remind yourself before applications close.

## Sources and references
- **CS50's duck debugger (ddb):** [cs50.ai](https://cs50.ai). It helped me plan this README: what it needs to cover, how to describe libraries not taught in CS50 and cite where I learned them, how to document the extra files the program uses, and what belongs in `requirements.txt`.
- **`pickle`:** learned in GEN ENG 150: Programming for Engineers, taught by Professor Sara Sood at Northwestern University's McCormick School of Engineering.
- **Playwright** (loading the page and catching network responses): [Getting started - Library | Playwright Python](https://playwright.dev/python/docs/library)
- **Power BI data format** (how `querydata` responses compress rows): worked out on my own by studying the raw responses saved with `discover` mode. I didn't find any documentation of this format.
- **ntfy** (sending notifications with a web request): [ntfy.sh](https://ntfy.sh/)
- **`datetime.fromtimestamp` with `timezone`** (turning Power BI's timestamps into dates): [Python docs: datetime.fromtimestamp](https://docs.python.org/3/library/datetime.html#datetime.datetime.fromtimestamp)
- **Bitmasks** (reading which values are repeated or empty): [Python docs: Bitwise operations on integer types](https://docs.python.org/3/library/stdtypes.html#bitwise-operations-on-integer-types)
- **`raise_for_status` and `timeout`** in `requests`: [Requests Quickstart](https://requests.readthedocs.io/en/latest/user/quickstart/)
- **`os.makedirs` and `os.path`** (creating the `data/` folder and building file paths): [Python docs: os](https://docs.python.org/3/library/os.html) and [Python docs: os.path](https://docs.python.org/3/library/os.path.html)
- **`extrasaction`** in `csv.DictWriter`: [Python docs: csv.DictWriter](https://docs.python.org/3/library/csv.html#csv.DictWriter)
- **`schtasks` and the `.bat` file:** [Microsoft Learn: schtasks create](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/schtasks-create)
