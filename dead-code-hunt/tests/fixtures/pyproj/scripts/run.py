"""Driver script for the test fixture: outside the scanned tree."""
from app.service import save_runs


def main():
    records = [{"id": 1}]
    save_runs(records)
    # `sample` here is a loop variable, not a call to Repo.sample.
    for verdict, sample in zip([True], ["a"]):
        print(verdict, sample)
