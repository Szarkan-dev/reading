# Reading Tracker

A small Streamlit app for tracking books you start (and actually finish):
log pages read each day, watch your progress bars fill up, see your
reading speed per week, and chase a yearly book goal.

## Data files

- `books.csv` — book title, author, total pages, start date, rating, finish date
- `reading_log.json` — daily page logs and your yearly goal

Both files are created automatically the first time the app runs.

## Run locally

```bash
cd reading_tracker
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py --server.address localhost --server.port 8501
```

> If `python3 -m venv` fails because `ensurepip` is missing, install it
> first with `sudo apt install python3.13-venv`, then re-run the steps
> above. On this machine the packages were installed into `.venv` with
> pip directly, so the server can also be started with
> `.venv/bin/python -m streamlit run app.py --server.address localhost --server.port 8501`.

Then open <http://localhost:8501> in your browser.

If port 8501 is already in use, pick another one, for example:

```bash
streamlit run app.py --server.address localhost --server.port 8502
```

## Features

- Add/edit/delete books with page counts and 1–5 star ratings
- Log pages read per day; progress percentage updates automatically
- Estimated finish date based on your last-30-days reading pace
- Reading speed chart (pages per week, last 12 weeks)
- Books-finished-per-month chart for the current year
- Yearly reading goal with progress bar
