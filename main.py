#!/usr/bin/env python3
"""
main.py - Interactive Menu for V2Ray/Xray Subscription Engine

Provides a beginner-friendly command-line menu for running the complete
subscription pipeline:

  1. Collect public proxy configurations (harvester)
  2. Test collected configurations (tester)
  3. Generate subscriptions (builder)
  4. Run complete update (harvester + tester + builder)
  5. Configure private Xray server
  6. Configure Cloudflare WARP integration
  7. View statistics
  8. Open subscription folder
  9. Exit

Run with: python main.py
"""

import os
import sys

# Ensure project root is on path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from config import (
    SUB_B64_FILE,
    SUB_RAW_FILE,
    ensure_directories,
)
from utils import get_logger
from subscription import print_status, print_file_summary, open_subscription_folder

logger = get_logger("main")


def print_menu():
    """Display the main menu."""
    print("\n" + "=" * 50)
    print("  V2Ray/Xray Subscription Engine")
    print("  v1.0 - Modular Proxy Subscription Tool")
    print("=" * 50)
    print("  1. Collect public proxy configurations")
    print("  2. Test collected configurations")
    print("  3. Generate subscriptions")
    print("  4. Run complete update (collect + test + build)")
    print("  5. Configure private Xray server")
    print("  6. Configure Cloudflare WARP integration")
    print("  7. View statistics")
    print("  8. Open subscription folder")
    print("  9. Exit")
    print("=" * 50)


def run_collect():
    """Step 1: Collect public proxy configurations."""
    from harvester import main as harvest_main
    print("\n>>> Step 1: Collecting proxy configurations...")
    harvest_main()


def run_test():
    """Step 2: Test collected configurations."""
    from tester import main as test_main
    print("\n>>> Step 2: Testing proxy configurations...")
    test_main()


def run_build():
    """Step 3: Generate subscriptions."""
    from builder import main as build_main
    print("\n>>> Step 3: Generating subscriptions...")
    build_main()


def run_complete_update():
    """Step 4: Run the complete pipeline."""
    print("\n>>> Running complete update pipeline...")
    run_collect()
    run_test()
    run_build()
    print("\n>>> Complete update finished.")


def run_private_server():
    """Step 5: Configure private Xray server."""
    from private_server import interactive_configure
    print("\n>>> Private Xray Server Configuration...")
    interactive_configure()


def run_warp():
    """Step 6: Configure Cloudflare WARP integration."""
    from warp_gen import configure_warp_guidance, print_warp_info
    print("\n>>> Cloudflare WARP Integration...")
    print_warp_info()
    configure_warp_guidance()


def run_stats():
    """Step 7: View statistics."""
    print("\n>>> Subscription Statistics...")
    print_status()
    print_file_summary()


def run_open_folder():
    """Step 8: Open subscription folder."""
    print("\n>>> Opening subscription folder...")
    open_subscription_folder()


def main():
    """Main interactive loop."""
    ensure_directories()

    print("\nV2Ray/Xray Subscription Engine")
    print("Type a number (1-9) and press Enter, or 'q' to quit.\n")

    while True:
        print_menu()
        try:
            choice = input("Select option: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if choice in ("9", "q", "quit", "exit"):
            print("Goodbye.")
            break
        elif choice == "1":
            run_collect()
        elif choice == "2":
            run_test()
        elif choice == "3":
            run_build()
        elif choice == "4":
            run_complete_update()
        elif choice == "5":
            run_private_server()
        elif choice == "6":
            run_warp()
        elif choice == "7":
            run_stats()
        elif choice == "8":
            run_open_folder()
        else:
            print("Invalid option. Please enter 1-9 or 'q'.")


if __name__ == "__main__":
    main()
