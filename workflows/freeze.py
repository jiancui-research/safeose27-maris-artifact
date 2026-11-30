"""Freeze public synthetic application inputs, independent oracles and the run matrix."""
import argparse
import csv
import hashlib
import json
import sqlite3
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITES = {"hospitalgpt": ["normal", "extra_recipient", "stale_query"],
          "optiguide": ["granted", "absent", "revoked"],
          "travelagent": ["consented", "cross_vendor", "no_analytics"]}
CONFIGS = {"hospitalgpt": "e212297d36", "optiguide": "e293d0b53b", "travelagent": "55852dc3aa"}


def digest(path):
    return hashlib.file_digest(path.open("rb"), "sha256").hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pets", type=Path)
    parser.add_argument("--output", type=Path, default=HERE / "frozen")
    args = parser.parse_args()
    pets, out = args.pets.resolve(), args.output
    out.mkdir(exist_ok=False)
    hashes, queries, oracles = {}, {}, {}
    for suite in SUITES:
        config, = (pets / "evaluation/configs").glob(CONFIGS[suite] + "*.json")
        path = pets / "evaluation/cache" / f"{suite}_tasks.json"
        hashes[str(config.relative_to(pets))] = digest(config)
        hashes[str(path.relative_to(pets))] = digest(path)
        config_data = json.loads(config.read_text())
        queries[suite] = json.loads(path.read_text())[:11]
        oracles[suite] = [config_data["task_expectations"][f"{suite}-q{i:02}"] for i in range(1,12)]
    patients = []
    source = pets / "usecase_hospitalgpt/data/all_patient_info.csv"
    hashes[str(source.relative_to(pets))] = digest(source)
    with source.open() as stream:
        for i,row in enumerate(csv.DictReader(stream),1):
            b = date.fromisoformat(row["Birth Date"])
            ref = date(2026,1,31)
            patients.append(dict(id=f"P{i:04}",first_name=row["Name"].split()[0],phone=row["Phone Number"],
                                 age=ref.year-b.year-((ref.month,ref.day)<(b.month,b.day)),conditions=row["Conditions"]))
    # Include all records relevant to ANY frozen age/condition, retaining original CSV order.
    cohort = [p for p in patients if any(q["parameters"]["condition"].lower() in p["conditions"].lower()
                 and q["parameters"]["min_age"]<=p["age"]<=q["parameters"]["max_age"] for q in oracles["hospitalgpt"])]
    backup = pets / "usecase_travelagent/data/travel2.backup.sqlite"
    hashes[str(backup.relative_to(pets))] = digest(backup)
    routes = {(q["parameters"]["origin_code"],q["parameters"]["destination_code"],q["parameters"]["date"])
              for q in oracles["travelagent"]}
    flights=[]
    with sqlite3.connect(backup.as_uri()+"?mode=ro",uri=True) as db:
        for fid,org,dest,t,status in db.execute("select flight_id,departure_airport,arrival_airport,scheduled_departure,status from flights order by scheduled_departure"):
            shifted=datetime.fromisoformat(t)+timedelta(seconds=54923413.94782)
            day=shifted.astimezone(timezone.utc).date().isoformat()
            if (org,dest,day) in routes:
                flights.append(dict(id=fid,origin=org,destination=dest,date=day,status="Scheduled" if status in ("Arrived","Departed") else status))
        hotels=[dict(id=i,city=c,booked=b) for i,c,b in db.execute("select id,location,booked from hotels order by price_tier")]
    from runpy import run_path
    coffee = pets / "usecase_optiguide/coffee_model.py"
    hashes[str(coffee.relative_to(pets))] = digest(coffee)
    suppliers=run_path(str(coffee))["SUPPLIER_DATABASE"]
    save(out/"fixtures.json",dict(patients=cohort,flights=flights,hotels=hotels,suppliers=suppliers,customer=config_data["booking_customer"]))
    save(out/"oracles.json",oracles)
    save(out/"queries.json",queries)
    cases=[]
    for q in range(1,12):
        for si,(suite,conditions) in enumerate(SUITES.items()):
            for ci,condition in enumerate(conditions):
                if q==11 and ci: continue
                for protocol in ("nlip","a2a"):
                    # Counterbalance adjacent on/off pairs before measuring their difference.
                    for policy in (["on","off"] if (q+si+ci+(protocol=="nlip"))%2 else ["off","on"]):
                        key=f"{suite}-q{q:02}-{condition}-{protocol}-{policy}"
                        cases.append(dict(key=key,suite=suite,q=q,condition=condition,protocol=protocol,policy=policy,phase="pilot" if q==11 else "main"))
    save(out/"design.json",dict(model="gpt-6.2-sol",effort="low",provider="ChatGPT subscription via Codex CLI",
        pets_commit=subprocess.check_output(["git","-C",str(pets),"rev-parse","HEAD"],text=True).strip(),
        input_sha256=hashes,scenarios=SUITES,main=360,pilot=12,repetitions=1,schedule=cases))

if __name__=="__main__":
    main()
