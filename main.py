import argparse
import os
import uuid
from dotenv import load_dotenv

from src.agent import ServiceMateAgent
from src.db import init_db


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="ServiceMate V28 CLI (Pet Grooming + Shared Family Account)")
    parser.add_argument("--session", default=f"CLI_{uuid.uuid4().hex[:6]}", help="Session ID (reuse to resume after restart)")
    parser.add_argument("--account", default="FAM_101", help="Family Account ID (FAM_101 or FAM_202)")
    parser.add_argument("--member", default="MEM_A", help="Active Member ID (MEM_A=Riya, MEM_B=Aarav)")
    parser.add_argument("--date", default="2026-11-15", help="Simulated session date (YYYY-MM-DD)")
    parser.add_argument("--reset-db", action="store_true", help="Reset SQLite DB to clean synthetic seed")
    args = parser.parse_args()

    if args.reset_db or not os.path.exists(os.path.join("data", "servicemate.db")):
        init_db(reset=args.reset_db)

    agent = ServiceMateAgent()
    print(f"\n=== PawCare ServiceMate (Variant V28) ===")
    print(f"Session: {args.session} | Account: {args.account} | Member: {args.member} | Date: {args.date}")
    print("Type 'exit' to quit (state is auto-saved after every turn for restart recovery).\n")

    while True:
        try:
            user_in = input(f"[{args.member}] You: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n[Session interrupted — state saved to SQLite. Restart with the same --session ID to resume.]")
            break

        if not user_in:
            continue
        if user_in.lower() in {"exit", "quit"}:
            print("Goodbye!")
            break

        out = agent.handle_turn(
            session_id=args.session,
            account_id=args.account,
            member_id=args.member,
            session_date=args.date,
            user_message=user_in,
        )
        print(f"ServiceMate: {out['reply']}")
        print(f"  [Trace: {' -> '.join(out['trace'])}]\n")


if __name__ == "__main__":
    main()