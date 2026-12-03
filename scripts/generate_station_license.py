"""CLI tool to issue signed offline station licenses (DD-LIC-...)."""
import argparse
import os
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))


def main():
    parser = argparse.ArgumentParser(description="Generate a signed offline Police Station license key.")
    parser.add_argument("--station", required=True, help="Police Station name, e.g. 'Cyber Crime PS Jhargram'")
    parser.add_argument("--district", default="JHARGRAM P D", help="District name")
    parser.add_argument("--plan", default="STATION_OFFLINE_PRO", help="Plan tier")
    parser.add_argument("--max-officers", type=int, default=25, help="Maximum officers allowed")
    parser.add_argument("--expires", default=None, help="ISO expiry date, e.g. 2027-12-31T23:59:59+00:00")
    parser.add_argument("--machine-id", default="", help="Optional hardware/machine ID lock")
    parser.add_argument("--secret", default="", help="Signing secret (must match LICENSE_SIGNING_SECRET or JWT_SECRET_KEY)")
    args = parser.parse_args()

    if args.secret:
        os.environ["LICENSE_SIGNING_SECRET"] = args.secret

    from services.license_service import generate_signed_license

    key = generate_signed_license(
        station_name=args.station,
        district=args.district,
        plan_tier=args.plan,
        max_officers=args.max_officers,
        expires_at=args.expires,
        machine_id=args.machine_id,
    )
    print("\n=== SIGNED OFFLINE STATION LICENSE ===")
    print(key)
    print("======================================\n")


if __name__ == "__main__":
    main()
