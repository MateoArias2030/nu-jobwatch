import json

from project import (Posting, clean_column_name, clean_value, filter_postings, find_new,
                     format_alert, parse_dsr, pick_postings_table)

# sample_response.json is real data saved from the job board on Nov 18, 2026 (36 postings)
with open("sample_response.json", encoding="utf-8") as file:
    SAMPLE = json.load(file)


def test_clean_column_name():
    assert clean_column_name("Campus Jobs - Admin list.Job Title") == "Job Title"
    assert clean_column_name("Sum(Campus Jobs - Admin list.Hourly Wage)") == "Hourly Wage"


def test_clean_value():
    assert clean_value(1794322680000, {"T": 7}) == "2026-11-10"      # date in milliseconds
    assert clean_value("100100\tAdministrative Aide", {}) == "100100 Administrative Aide"
    assert clean_value(15.4, {}) == 15.4


def test_parse_dsr():
    rows = parse_dsr(SAMPLE[4])
    assert len(rows) == 36
    assert rows[0]["Job Title"] == "MSES Analyst"
    assert rows[0]["Job ID"] == "261110062757"
    assert rows[0]["Hourly Wage"] == 15.4
    assert rows[1]["Location"] == "Evanston Campus (Northwestern University)"  # repeated (R)
    assert rows[34]["Last date posted"] is None                               # empty (Ø)


def test_parse_dsr_small_visual():
    # the work-study filter dropdown stores values under the column name ("G0")
    assert len(parse_dsr(SAMPLE[1])) == 3


def test_pick_postings_table():
    postings = pick_postings_table(SAMPLE)
    assert len(postings) == 36
    assert "Job Title" in postings[0].fields      # picked the table with the most columns


def test_find_new():
    postings = pick_postings_table(SAMPLE)
    seen = {p.key() for p in postings[:30]}
    assert find_new(postings, seen) == postings[30:]


def test_filter_postings():
    relevant, other, excluded = filter_postings(pick_postings_table(SAMPLE))
    assert len(relevant) + len(other) == 7        # 7 postings say "All students can apply"
    assert len(excluded) == 29                    # 28 need work-study, 1 is graduate-only
    assert relevant[0].fields["Job Title"] == "Web Developer & Research Data Repository Assistant"


def test_posting_score_whole_words():
    assert Posting({"title": "Research Lab Assistant"}).score() == 10
    assert Posting({"title": "Available now"}).score() == 0   # "lab" inside a word doesn't count


def test_format_alert():
    postings = pick_postings_table(SAMPLE)
    title, message = format_alert(postings[1:3], other_count=1, excluded_count=2)
    assert title == "2 new relevant job postings"
    assert "Lab Coordinator | Center for Connected Learning and Computer Based Modeling | $15.40/hr" in message
    assert "2 not eligible" in message
