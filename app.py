"""
Reading Tracker
---------------
A Streamlit app for keeping track of the books you are reading.

* Book details (title, author, page count, rating) live in books.csv
* Daily reading logs and the yearly goal live in reading_log.json
* Progress, finish dates, weekly reading speed and monthly finish
  counts are worked out from those two files

Run locally with:

    streamlit run app.py --server.address localhost --server.port 8501

Then open http://localhost:8501 in your browser.
"""

import csv
import json
import math
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
BOOKS_FILE = BASE_DIR / "books.csv"
LOG_FILE = BASE_DIR / "reading_log.json"

BOOK_FIELDS = [
    "book_id",
    "title",
    "author",
    "total_pages",
    "start_date",
    "rating",
    "finished_date",
]
DEFAULT_YEARLY_GOAL = 12
MONTH_NAMES = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


# ---------------------------------------------------------------------------
# Loading and saving the data files
# ---------------------------------------------------------------------------

def parse_date(value):
    """Turn a stored value into a date, or return None if it cannot be read."""
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def ensure_data_files():
    """Create books.csv / reading_log.json with empty defaults if missing."""
    if not BOOKS_FILE.exists():
        with BOOKS_FILE.open("w", newline="", encoding="utf-8") as file:
            csv.DictWriter(file, fieldnames=BOOK_FIELDS).writeheader()

    if not LOG_FILE.exists():
        save_log_data({"yearly_goal": DEFAULT_YEARLY_GOAL, "logs": []})


def load_books(path=BOOKS_FILE):
    """Read books.csv into a list of dictionaries with proper types."""
    if not Path(path).exists():
        return []

    books = []
    with Path(path).open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            try:
                rating = int(float(row.get("rating") or 0))
                books.append(
                    {
                        "book_id": int(row["book_id"]),
                        "title": (row.get("title") or "Untitled").strip(),
                        "author": (row.get("author") or "").strip(),
                        "total_pages": max(1, int(float(row["total_pages"]))),
                        "start_date": parse_date(row.get("start_date")) or date.today(),
                        "rating": min(5, max(0, rating)),
                        "finished_date": parse_date(row.get("finished_date")),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue  # skip a malformed row rather than crash the app

    return sorted(books, key=lambda book: book["book_id"])


def save_books(books, path=BOOKS_FILE):
    """Write the book list back to books.csv."""
    with Path(path).open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=BOOK_FIELDS)
        writer.writeheader()
        for book in books:
            writer.writerow(
                {
                    "book_id": book["book_id"],
                    "title": book["title"],
                    "author": book["author"],
                    "total_pages": book["total_pages"],
                    "start_date": book["start_date"].isoformat()
                    if book["start_date"]
                    else "",
                    "rating": book["rating"] if book["rating"] > 0 else "",
                    "finished_date": book["finished_date"].isoformat()
                    if book["finished_date"]
                    else "",
                }
            )


def load_log_data(path=LOG_FILE):
    """Read reading_log.json: the yearly goal plus every daily log entry."""
    data = {"yearly_goal": DEFAULT_YEARLY_GOAL, "logs": []}
    if not Path(path).exists():
        return data

    try:
        with Path(path).open(encoding="utf-8") as file:
            raw = json.load(file)
    except (json.JSONDecodeError, OSError):
        return data

    try:
        goal = int(raw.get("yearly_goal", DEFAULT_YEARLY_GOAL))
        data["yearly_goal"] = min(500, max(1, goal))
    except (TypeError, ValueError):
        pass

    for entry in raw.get("logs", []):
        log_date = parse_date(entry.get("date"))
        if log_date is None:
            continue
        try:
            pages = int(entry["pages"])
            if pages <= 0:
                continue
            data["logs"].append(
                {
                    "log_id": int(entry["log_id"]),
                    "book_id": int(entry["book_id"]),
                    "date": log_date,
                    "pages": pages,
                }
            )
        except (KeyError, TypeError, ValueError):
            continue

    data["logs"].sort(key=lambda log: (log["date"], log["log_id"]))
    return data


def save_log_data(data, path=LOG_FILE):
    """Write the yearly goal and log entries back to reading_log.json."""
    serialisable = {
        "yearly_goal": data["yearly_goal"],
        "logs": [
            {
                "log_id": log["log_id"],
                "book_id": log["book_id"],
                "date": log["date"].isoformat(),
                "pages": log["pages"],
            }
            for log in data["logs"]
        ],
    }
    with Path(path).open("w", encoding="utf-8") as file:
        json.dump(serialisable, file, indent=2)


def next_id(rows, key):
    """Next free id: one more than the largest id already in use."""
    if not rows:
        return 1
    return max(row[key] for row in rows) + 1


# ---------------------------------------------------------------------------
# Working things out from the books + logs
# ---------------------------------------------------------------------------

def finished_date_for(book, logs):
    """Date the book's pages reached its total, or None if not finished."""
    total = 0
    book_logs = sorted(
        (log for log in logs if log["book_id"] == book["book_id"]),
        key=lambda log: (log["date"], log["log_id"]),
    )
    for log in book_logs:
        total += log["pages"]
        if total >= book["total_pages"]:
            return log["date"]
    return None


def sync_finished_dates(books, logs):
    """Refresh every book's finished_date from the logs."""
    for book in books:
        book["finished_date"] = finished_date_for(book, logs)


def pace_estimate(book, logs, today, pages_left):
    """
    Estimate a finish date from the last 30 days of reading.

    Returns (pages_per_day, estimated_finish_date). Either may be None
    when there is not enough recent reading to estimate a pace.
    """
    if pages_left <= 0:
        return None, None

    book_logs = [
        log
        for log in logs
        if log["book_id"] == book["book_id"] and log["date"] <= today
    ]
    if not book_logs:
        return None, None

    window_start = today - timedelta(days=29)
    first_log = min(log["date"] for log in book_logs)
    effective_start = max(first_log, window_start)
    day_count = (today - effective_start).days + 1

    recent_pages = sum(
        log["pages"] for log in book_logs if log["date"] >= window_start
    )
    if recent_pages <= 0 or day_count <= 0:
        return None, None

    pace = recent_pages / day_count
    days_left = math.ceil(pages_left / pace)
    return pace, today + timedelta(days=days_left)


def enrich_books(books, logs, today):
    """Copies of the books with progress / pace figures attached."""
    enriched = []
    for book in books:
        book_logs = [log for log in logs if log["book_id"] == book["book_id"]]
        pages_read = sum(log["pages"] for log in book_logs)
        pages_left = max(0, book["total_pages"] - pages_read)
        progress = min(100.0, pages_read / book["total_pages"] * 100)
        pace, estimate = pace_estimate(book, logs, today, pages_left)

        enriched.append(
            {
                **book,
                "pages_read": pages_read,
                "pages_left": pages_left,
                "progress": progress,
                "finished": pages_read >= book["total_pages"],
                "last_log_date": max(
                    (log["date"] for log in book_logs), default=None
                ),
                "pace": pace,
                "estimated_finish": estimate,
            }
        )
    return enriched


def weekly_reading_dataframe(logs, today, weeks=12):
    """Total pages per week (weeks start on Monday) for the recent chart."""
    current_monday = today - timedelta(days=today.weekday())
    first_monday = current_monday - timedelta(weeks=weeks - 1)

    totals = {
        first_monday + timedelta(weeks=i): 0 for i in range(weeks)
    }
    for log in logs:
        if first_monday <= log["date"] <= today:
            monday = log["date"] - timedelta(days=log["date"].weekday())
            if monday in totals:
                totals[monday] += log["pages"]

    return pd.DataFrame(
        [
            {"Week starting": day.isoformat(), "Pages read": pages}
            for day, pages in sorted(totals.items())
        ]
    )


def finished_per_month_dataframe(books, year):
    """How many books were finished in each month of the given year."""
    counts = Counter(
        book["finished_date"].month
        for book in books
        if book["finished_date"] and book["finished_date"].year == year
    )
    return pd.DataFrame(
        [
            {"Month": MONTH_NAMES[month - 1], "Books finished": counts.get(month, 0)}
            for month in range(1, 13)
        ]
    )


def star_rating(rating):
    """Five-star text display, e.g. rating 4 -> '★★★★☆'."""
    if rating <= 0:
        return "Not rated"
    return "★" * rating + "☆" * (5 - rating)


def create_sample_data(today):
    """A little starter data so the dashboard is not empty on first run."""
    books = [
        {
            "book_id": 1,
            "title": "Atomic Habits",
            "author": "James Clear",
            "total_pages": 320,
            "start_date": today - timedelta(days=35),
            "rating": 4,
            "finished_date": None,
        },
        {
            "book_id": 2,
            "title": "The Midnight Library",
            "author": "Matt Haig",
            "total_pages": 304,
            "start_date": today - timedelta(days=49),
            "rating": 5,
            "finished_date": None,
        },
        {
            "book_id": 3,
            "title": "Deep Work",
            "author": "Cal Newport",
            "total_pages": 296,
            "start_date": today - timedelta(days=6),
            "rating": 0,
            "finished_date": None,
        },
    ]
    plan = [
        (2, today - timedelta(days=18), 60),
        (1, today - timedelta(days=16), 24),
        (2, today - timedelta(days=12), 70),
        (1, today - timedelta(days=9), 16),
        (2, today - timedelta(days=7), 80),
        (3, today - timedelta(days=6), 10),
        (2, today - timedelta(days=3), 94),   # finishes The Midnight Library
        (1, today - timedelta(days=2), 12),
        (3, today - timedelta(days=1), 14),
    ]
    logs = [
        {"log_id": i + 1, "book_id": book_id, "date": day, "pages": pages}
        for i, (book_id, day, pages) in enumerate(plan)
    ]
    sync_finished_dates(books, logs)
    return books, logs


def set_flash(message):
    """Show a success message after the next rerun."""
    st.session_state["flash"] = message


# ---------------------------------------------------------------------------
# The Streamlit pages
# ---------------------------------------------------------------------------

def main():
    st.set_page_config(page_title="Reading Tracker", layout="wide")

    if "flash" in st.session_state:
        st.success(st.session_state.pop("flash"))

    ensure_data_files()
    today = date.today()
    books = load_books()
    log_data = load_log_data()
    logs = log_data["logs"]
    sync_finished_dates(books, logs)
    stats = enrich_books(books, logs, today)
    stats_by_id = {book["book_id"]: book for book in stats}

    known_ids = {book["book_id"] for book in books}
    if any(log["book_id"] not in known_ids for log in logs):
        st.warning(
            "Some reading-log entries belong to books that are no longer in "
            "books.csv, so they are being ignored."
        )

    # --- Sidebar: yearly goal -------------------------------------------
    st.sidebar.title("📚 Reading Tracker")
    new_goal = st.sidebar.number_input(
        "Yearly goal (books)",
        min_value=1,
        max_value=500,
        value=log_data["yearly_goal"],
    )
    if new_goal != log_data["yearly_goal"]:
        log_data["yearly_goal"] = int(new_goal)
        save_log_data(log_data)
    st.sidebar.caption(
        "Books are stored in `books.csv` and daily logs in "
        "`reading_log.json`."
    )

    # --- Dashboard --------------------------------------------------------
    st.title("Reading Tracker")
    st.caption("Log a few pages at a time and watch the finishes pile up.")

    finished_this_year = [
        book
        for book in stats
        if book["finished_date"] and book["finished_date"].year == today.year
    ]
    in_progress = [book for book in stats if not book["finished"]]
    current_monday = today - timedelta(days=today.weekday())
    pages_this_week = sum(
        log["pages"] for log in logs if current_monday <= log["date"] <= today
    )
    pages_this_year = sum(
        log["pages"] for log in logs if log["date"].year == today.year
    )

    dashboard_tab, books_tab, log_tab, analytics_tab = st.tabs(
        ["📖 Dashboard", "📚 Books", "✍️ Log Reading", "📈 Analytics"]
    )

    with dashboard_tab:
        col1, col2, col3, col4 = st.columns(4)
        col1.metric(
            "Finished this year",
            f"{len(finished_this_year)} / {log_data['yearly_goal']}",
        )
        col2.metric("Books in progress", len(in_progress))
        col3.metric("Pages read this week", pages_this_week)
        col4.metric("Pages read this year", pages_this_year)

        goal = log_data["yearly_goal"]
        st.progress(min(1.0, len(finished_this_year) / goal))
        remaining_books = max(0, goal - len(finished_this_year))
        if remaining_books == 0:
            st.write("🎉 Yearly goal reached — nice work!")
        else:
            st.write(
                f"**{remaining_books}** more book(s) to reach your "
                f"{today.year} goal of {goal}."
            )

        if not books:
            st.info(
                "No books yet. Add your first book in the Books tab, or load "
                "a little sample data to explore the dashboard."
            )
            if st.button("Load sample data"):
                sample_books, sample_logs = create_sample_data(today)
                save_books(sample_books)
                save_log_data({"yearly_goal": goal, "logs": sample_logs})
                set_flash("Sample data loaded.")
                st.rerun()

        st.subheader("Continue reading")
        if not in_progress:
            st.write("Nothing in progress right now.")
        else:
            active = sorted(
                in_progress,
                key=lambda book: book["last_log_date"] or date.min,
                reverse=True,
            )
            for row_start in range(0, len(active), 2):
                row = active[row_start : row_start + 2]
                columns = st.columns(2)
                for column, book in zip(columns, row):
                    with column.container(border=True):
                        st.markdown(f"**{book['title']}** — {book['author']}")
                        st.caption(
                            f"{star_rating(book['rating'])} · "
                            f"{book['pages_read']} of {book['total_pages']} pages"
                        )
                        st.progress(book["progress"] / 100)
                        if book["pace"] is not None:
                            st.caption(
                                f"Pace: {book['pace']:.1f} pages/day · "
                                f"Estimated finish: "
                                f"{book['estimated_finish'].isoformat()}"
                            )
                        else:
                            st.caption(
                                "No recent reading pace yet — log some pages "
                                "to estimate a finish date."
                            )

        recently_finished = sorted(
            finished_this_year,
            key=lambda book: book["finished_date"],
            reverse=True,
        )
        if recently_finished:
            st.subheader("Recently finished")
            for book in recently_finished[:5]:
                st.write(
                    f"- **{book['title']}** ({star_rating(book['rating'])}) — "
                    f"finished {book['finished_date'].isoformat()}"
                )


    with books_tab:
        st.subheader("Add a book")
        with st.form("add_book_form"):
            title = st.text_input("Title")
            author = st.text_input("Author")
            total_pages = st.number_input(
                "Total pages", min_value=1, max_value=100000, value=300
            )
            start_date = st.date_input(
                "Start date", value=today, max_value=today
            )
            rating = st.slider(
                "Rating (0 = not rated yet)", 0, 5, 0
            )
            submitted = st.form_submit_button("Add book")

        if submitted:
            if not title.strip():
                st.error("Please enter a book title.")
            else:
                books.append(
                    {
                        "book_id": next_id(books, "book_id"),
                        "title": title.strip(),
                        "author": author.strip(),
                        "total_pages": int(total_pages),
                        "start_date": start_date,
                        "rating": int(rating),
                        "finished_date": None,
                    }
                )
                save_books(books)
                set_flash(f"Added '{title.strip()}'. Happy reading!")
                st.rerun()

        st.subheader("My books")
        search = st.text_input("Search by title or author").strip().lower()
        status_filter = st.selectbox(
            "Show", ["All", "In progress", "Finished", "Not rated"]
        )

        def matches_filter(book):
            if search and search not in book["title"].lower() \
                    and search not in book["author"].lower():
                return False
            if status_filter == "In progress" and book["finished"]:
                return False
            if status_filter == "Finished" and not book["finished"]:
                return False
            if status_filter == "Not rated" and book["rating"] > 0:
                return False
            return True

        visible = [book for book in stats if matches_filter(book)]
        if not visible:
            st.write("No books match.")
        for book in visible:
            status = "Finished" if book["finished"] else "In progress"
            heading = (
                f"{book['title']} — {book['author']} "
                f"({book['progress']:.0f}% · {status})"
            )
            with st.expander(heading):
                st.write(
                    f"Pages read: **{book['pages_read']}** of "
                    f"{book['total_pages']} · Rating: "
                    f"**{star_rating(book['rating'])}**"
                )
                if book["finished"]:
                    st.write(
                        f"Finished on **{book['finished_date'].isoformat()}**"
                    )
                elif book["estimated_finish"] is not None:
                    st.write(
                        f"At the current pace ({book['pace']:.1f} "
                        f"pages/day) you should finish around "
                        f"**{book['estimated_finish'].isoformat()}**."
                    )

                with st.form(f"edit_book_{book['book_id']}"):
                    new_title = st.text_input(
                        "Title", value=book["title"], key=f"title_{book['book_id']}"
                    )
                    new_author = st.text_input(
                        "Author",
                        value=book["author"],
                        key=f"author_{book['book_id']}",
                    )
                    new_total = st.number_input(
                        "Total pages",
                        min_value=1,
                        max_value=100000,
                        value=book["total_pages"],
                        key=f"pages_{book['book_id']}",
                    )
                    new_start = st.date_input(
                        "Start date",
                        value=book["start_date"],
                        max_value=today,
                        key=f"start_{book['book_id']}",
                    )
                    new_rating = st.slider(
                        "Rating (0 = not rated yet)",
                        0,
                        5,
                        book["rating"],
                        key=f"rating_{book['book_id']}",
                    )
                    save_clicked = st.form_submit_button("Save changes")

                if save_clicked:
                    if not new_title.strip():
                        st.error("Title cannot be empty.")
                    else:
                        for stored in books:
                            if stored["book_id"] == book["book_id"]:
                                stored["title"] = new_title.strip()
                                stored["author"] = new_author.strip()
                                stored["total_pages"] = int(new_total)
                                stored["start_date"] = new_start
                                stored["rating"] = int(new_rating)
                        sync_finished_dates(books, logs)
                        save_books(books)
                        set_flash("Book updated.")
                        st.rerun()

                confirm_key = f"confirm_delete_{book['book_id']}"
                if st.button("Delete book", key=f"delete_{book['book_id']}"):
                    st.session_state[confirm_key] = True
                if st.session_state.get(confirm_key):
                    st.warning(
                        "Delete this book and all of its reading logs?"
                    )
                    yes_col, no_col = st.columns(2)
                    if yes_col.button(
                        "Yes, delete", key=f"delete_yes_{book['book_id']}"
                    ):
                        books = [
                            b for b in books
                            if b["book_id"] != book["book_id"]
                        ]
                        logs = [
                            log for log in logs
                            if log["book_id"] != book["book_id"]
                        ]
                        log_data["logs"] = logs
                        save_books(books)
                        save_log_data(log_data)
                        set_flash("Book deleted.")
                        st.rerun()
                    if no_col.button(
                        "Cancel", key=f"delete_no_{book['book_id']}"
                    ):
                        st.session_state.pop(confirm_key, None)
                        st.rerun()

    with log_tab:
        st.subheader("Log pages read")
        if not in_progress:
            st.info("Add a book that is not finished yet before logging pages.")
        else:
            with st.form("log_reading_form"):
                choices = {
                    f"{book['title']} ({book['pages_left']} pages left)": book
                    for book in in_progress
                }
                choice = st.selectbox("Book", list(choices))
                selected = choices[choice]
                log_date = st.date_input(
                    "Date", value=today, max_value=today
                )
                pages = st.number_input(
                    "Pages read", min_value=1, max_value=100000, value=10
                )
                log_submitted = st.form_submit_button("Save log entry")

            if log_submitted:
                if pages > selected["pages_left"]:
                    st.error(
                        f"That is more than the {selected['pages_left']} "
                        "pages left in this book. Check the page count, "
                        "or log fewer pages."
                    )
                else:
                    logs.append(
                        {
                            "log_id": next_id(logs, "log_id"),
                            "book_id": selected["book_id"],
                            "date": log_date,
                            "pages": int(pages),
                        }
                    )
                    logs.sort(key=lambda log: (log["date"], log["log_id"]))
                    log_data["logs"] = logs
                    sync_finished_dates(books, logs)
                    save_books(books)
                    save_log_data(log_data)

                    updated = enrich_books(books, logs, today)
                    updated_book = next(
                        b for b in updated
                        if b["book_id"] == selected["book_id"]
                    )
                    if updated_book["finished"]:
                        set_flash(
                            f"Finished '{selected['title']}' on "
                            f"{log_date.isoformat()} — congratulations! 🎉"
                        )
                    else:
                        set_flash(
                            f"Logged {int(pages)} pages. "
                            f"'{selected['title']}' is now "
                            f"{updated_book['progress']:.0f}% read."
                        )
                    st.rerun()

        st.subheader("Recent log entries")
        if not logs:
            st.write("No reading logged yet.")
        else:
            recent = sorted(
                logs, key=lambda log: (log["date"], log["log_id"]), reverse=True
            )[:15]
            for entry in recent:
                book = stats_by_id.get(entry["book_id"])
                title = book["title"] if book else "Unknown book"
                date_col, title_col, pages_col, delete_col = st.columns(
                    [1, 3, 1, 1]
                )
                date_col.write(entry["date"].isoformat())
                title_col.write(title)
                pages_col.write(f"{entry['pages']} pages")
                if delete_col.button(
                    "Delete", key=f"delete_log_{entry['log_id']}"
                ):
                    logs = [
                        log for log in logs
                        if log["log_id"] != entry["log_id"]
                    ]
                    log_data["logs"] = logs
                    sync_finished_dates(books, logs)
                    save_books(books)
                    save_log_data(log_data)
                    set_flash("Log entry deleted.")
                    st.rerun()

    with analytics_tab:
        st.subheader(f"Books finished in {today.year}")
        if books:
            monthly = finished_per_month_dataframe(books, today.year)
            st.bar_chart(monthly.set_index("Month"))
        else:
            st.info("Add some books to see monthly finishes.")

        st.subheader("Reading speed (pages per week)")
        if logs:
            weekly = weekly_reading_dataframe(logs, today, weeks=12)
            st.line_chart(weekly.set_index("Week starting"))
            average = weekly["Pages read"].mean()
            st.caption(
                f"Average over the last 12 weeks: {average:.0f} pages/week."
            )
        else:
            st.info("Log some pages to see your weekly reading speed.")

        st.subheader("Pages read per book")
        if stats:
            by_book = pd.DataFrame(
                [
                    {"Book": book["title"], "Pages read": book["pages_read"]}
                    for book in stats
                ]
            ).sort_values("Pages read", ascending=False)
            st.bar_chart(by_book.set_index("Book"))
        else:
            st.write("No books yet.")

        st.subheader("Current pace by book")
        if in_progress:
            pace_rows = []
            for book in in_progress:
                pace_rows.append(
                    {
                        "Book": book["title"],
                        "Progress": f"{book['progress']:.0f}%",
                        "Pages left": book["pages_left"],
                        "Pages/day (last 30 days)": (
                            f"{book['pace']:.1f}"
                            if book["pace"] is not None
                            else "—"
                        ),
                        "Estimated finish": (
                            book["estimated_finish"].isoformat()
                            if book["estimated_finish"]
                            else "—"
                        ),
                    }
                )
            st.dataframe(pd.DataFrame(pace_rows), hide_index=True)
        else:
            st.write("Nothing in progress right now.")

        months_left = 12 - today.month + 1
        if remaining_books > 0:
            per_month = math.ceil(remaining_books / months_left)
            st.write(
                f"To hit the {today.year} goal you need about "
                f"**{per_month} book(s) per month** for the rest of the year."
            )
        else:
            st.write("Yearly goal already reached. 🎉")


if __name__ == "__main__":
    main()
