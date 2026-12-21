"""Run a local, simulated bank backend project. No external workers or services."""
import argparse
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/swarm-it/scripts"))
from swarm_core.engine import SwarmEngine
from swarm_core.server import run_server


# Each entry pairs a task with its latest update. An empty update means unstarted.
THREADS = [
    ("accounts", "Accounts", "Open accounts and report available balances", [
        ("accounts-api", "Define the accounts API", "[done] Agreed on the workflow for opening and closing accounts."),
        ("balances", "Calculate available balances", "[done] Available balances now exclude pending holds."),
        ("holds", "Track card holds", "[done] Cancelling a payment releases the hold exactly once."),
        ("accounts-qa", "Verify account statements", "[done] Balances matched in all 24 test cases.")]),
    ("transfers", "Transfers", "Move funds between accounts without duplicate debits", [
        ("orders", "Accept payment orders", "[done] Added a sample transfer between two accounts."),
        ("dedup", "Handle duplicate submissions", "[done] Repeated requests return the original transaction ID."),
        ("posting", "Link transfers to ledger entries", "Checking entry IDs after a retry."),
        ("reversals", "Process transfer reversals", "Testing a partial reversal."),
        ("transfer-qa", "Test repeated requests", "Waiting for sample cancelled transfers.")]),
    ("cards", "Cards", "Sync card status with the simulated processor", [
        ("card-list", "List customer cards", "[done] Added test cards in three different states."),
        ("card-events", "Handle card issuance events", "[blocked] The test processor does not emit card issuance events."),
        ("freeze", "Support card freezes", "Waiting for the new event samples."),
        ("card-qa", "Test card reactivation", "")]),
    ("profiles", "Customers", "Update customer profiles and track changes", [
        ("customers", "Create customer profiles", "[done] Created a profile using synthetic data."),
        ("contacts", "Store contact details", "[done] Added examples with two addresses."),
        ("preferences", "Save customer preferences", "[done] Language preferences persist across sessions."),
        ("profile-qa", "Test profile changes", "[done] Verified all profile update scenarios.")]),
    ("rates", "Exchange rates", "Calculate conversions using sample exchange rates", [
        ("quotes", "Fetch exchange rates", "Waiting for the sample rates file."),
        ("fx-cache", "Cache rate snapshots", "Waiting for confirmation of the cache lifetime."),
        ("rounding", "Apply currency rounding", ""),
        ("rates-qa", "Verify converted amounts", "")]),
    ("ledger", "Ledger", "Match journal entries to transactions", [
        ("journal", "Record paired entries", "[done] Both entries share the same transaction ID."),
        ("reconcile", "Reconcile account balances", "Comparing ledger entries with closing balances."),
        ("snapshots", "Save daily snapshots", "Recalculating balances for the selected date."),
        ("ledger-qa", "Verify balanced entries", "Waiting for the second day of snapshots.")]),
    ("reports", "Reports", "Summarize daily transactions", [
        ("daily", "Calculate daily totals", ""), ("turnover", "Calculate turnover", ""),
        ("csv", "Export reports to CSV", ""), ("reports-qa", "Verify daily summaries", "")]),
    ("limits", "Limits", "Show the remaining limit before and after each transaction", [
        ("rules", "Define spending limits", "[done] Added daily and per-transaction limits."),
        ("daily-limit", "Update daily spending totals", "[blocked] The test branch needs a time zone."),
        ("limit-view", "Return remaining limits", "Waiting for a decision on the daily reset time."),
        ("limits-qa", "Test midnight rollover", "")]),
    ("notifications", "Notifications", "Deliver transaction alerts through a test queue", [
        ("outbox", "Queue transaction events", "[done] Events now save alongside each transaction."),
        ("templates", "Write alert templates", "[done] Added deposit and refund messages."),
        ("delivery", "Retry failed deliveries", "Checking the delay between delivery attempts."),
        ("notify-qa", "Prevent duplicate alerts", "Comparing events before and after a restart.")]),
    ("statements", "Statements", "Generate statements for a selected date range", [
        ("filters", "Filter transactions by date", "Waiting for confirmation of date boundaries."),
        ("pagination", "Paginate transaction history", "Waiting for the agreed sort order."),
        ("pdf", "Generate PDF statements", ""), ("statement-qa", "Verify totals in the PDF", "")]),
    ("audit", "Audit", "Trace each action back to its request and events", [
        ("trace", "Add request IDs", "[done] All events now include a request ID."),
        ("events", "Record audit events", "[done] Cancellations and refunds have separate records."),
        ("timeline", "Reconstruct transaction history", "[done] Events appear in chronological order."),
        ("audit-qa", "Verify audit coverage", "[done] Found both entries for every transfer.")]),
    ("deposits", "Deposits", "Simulate a term deposit from opening to maturity", [
        ("products", "Define deposit products", ""), ("interest", "Calculate accrued interest", ""),
        ("maturity", "Handle deposit maturity", ""), ("deposit-qa", "Test deposit closure", "")]),
]
ACTIVE = {"posting", "reversals", "reconcile", "snapshots", "delivery", "notify-qa"}


def seed(engine, *, full=False):
    threads = THREADS
    if not full:
        # Four workers per thread plus the coordinator.
        threads = [(key, title, goal, team[:4]) for key, title, goal, team in THREADS
                   if key in {"accounts", "transfers", "cards", "rates", "ledger", "reports"}]
    tasks = {name: task for _, _, _, team in threads for name, task, _ in team}
    sectors = [dict(id=key, title=title, goal=goal, tasks=[m[0] for m in team])
               for key, title, goal, team in threads]
    engine.swarm("plan", goal=dict(title="Banking Backend",
                 line="Process transfers, reconcile the ledger and verify account balances using simulated data."),
                 tasks=tasks, sectors=sectors)
    for key, _, _, team in threads:
        for name, brief, _ in team:
            engine.swarm("add", name=name, brief=brief, sectors=[key], backend="script",
                         role="reviewer" if name.endswith("-qa") else "worker", auto_start=False)
    for key, _, _, team in threads:
        for i, (name, _, update) in enumerate(team):
            if update:
                target = team[i+1][0] if update.startswith("[done]") and i+1 < len(team) else "coordinator"
                engine.post_message(f"@{target} {update}", sender=name, sector=key)
    engine.post_message("@posting [done] Recorded both ledger entries for transfer T-042.", sender="journal", sector="ledger")
    if full:
        engine.post_message("@delivery Transfer T-042 is in the queue. Please check delivery.", sender="posting", sector="transfers")
        engine.post_message("@notify-qa [ready] Received exactly one notification for T-042.", sender="delivery", sector="notifications")
    state = engine.store.load_swarm()
    for i, member in enumerate(state["members"]):
        if member["name"] in ACTIVE:
            member["state"] = "working"
        if member["role"] != "coordinator":
            member["tier"] = ("high", "medium", "low")[i % 3]
    engine.store.save_swarm(state)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--full", action="store_true", help="Show all 50 members and 12 threads")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="swarm-bank-") as workspace:
        with SwarmEngine(workspace, auto_dispatch=False) as engine:
            seed(engine, full=args.full)
        run_server(workspace, port=args.port, auto_dispatch=False)
