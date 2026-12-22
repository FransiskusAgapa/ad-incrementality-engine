"""
drill.py  -  two failures caused on purpose, timed, and undone.

An alarm that has never rung is a hope. This script rings two of them for real.

DRILL A  the crowd changes
    Sends the drift check's "clean" score, then its "shifted" score, to CloudWatch.
    Measures how long the drift alarm takes to go to ALARM.

DRILL B  a broken table goes live
    T0  overwrites the targeting table the API reads with a file that is not a table
    T1  the API rereads it (within about a minute) and starts answering with errors
    T2  the server-errors alarm goes to ALARM          time to DETECT = T2 - T0
    T3  the previous good table is restored from the bucket's version history
    T4  the API answers correctly again                time to RECOVER = T4 - T2
    T5  the alarm returns to OK

Whatever happens, the good table is put back before the script ends.
The project must be unparked, and a pipeline run must have published a table.

Run from the project root:
    python ops/drill.py
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE_KEY = "pipeline/serving/targeting_table.json"
BROKEN_TABLE = b"THIS IS NOT A TARGETING TABLE. It was put here on purpose by ops/drill.py."


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def seconds_between(start: datetime, end: datetime | None) -> float | None:
    return round((end - start).total_seconds(), 1) if end else None


class Drill:
    """Everything that touches the outside world goes through this object, so the flow can be tested without AWS."""

    def __init__(self, s3, cloudwatch, api_url: str, bucket: str, alarms: dict, sleep=time.sleep, log=print):
        self.s3, self.cloudwatch, self.api_url, self.bucket, self.alarms = s3, cloudwatch, api_url.rstrip("/"), bucket, alarms
        self.sleep, self.log = sleep, log

    # ---- small helpers ----
    def health(self) -> int:
        """The status code of GET /health. 200 means the API has a table it can read."""
        try:
            with urllib.request.urlopen(self.api_url + "/health", timeout=10) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code
        except Exception:
            return -1

    def alarm_state(self, name: str) -> str:
        found = self.cloudwatch.describe_alarms(AlarmNames=[name])["MetricAlarms"]
        return found[0]["StateValue"] if found else "MISSING"

    def wait_for(self, what: str, check, timeout: int, every: int = 5, keep_calling_api: bool = False) -> datetime | None:
        """Call check() until it is true. Returns the moment it became true, or None if time ran out."""
        started = now()
        while (now() - started).total_seconds() < timeout:
            if keep_calling_api:
                self.health()                      # traffic, so the API keeps producing numbers for the alarm
            if check():
                moment = now()
                self.log(f"    {stamp(moment)}  {what}  (after {seconds_between(started, moment)} s)")
                return moment
            self.sleep(every)
        self.log(f"    TIMED OUT after {timeout} s waiting for: {what}")
        return None

    # ---- drill A ----
    def drill_a(self, clean_score: float, shifted_score: float, namespace: str) -> dict:
        name = self.alarms["drift"]
        self.log("\n===== DRILL A: the crowd changes =====")

        def send(value: float) -> None:
            self.cloudwatch.put_metric_data(Namespace=namespace, MetricData=[{"MetricName": "MaxFeaturePSI", "Value": value, "Unit": "None"}])

        send(clean_score)
        self.log(f"    sent the CLEAN score {clean_score}. Waiting 75 s to see the alarm stay quiet ...")
        self.sleep(75)
        state_after_clean = self.alarm_state(name)
        self.log(f"    alarm state after the clean score: {state_after_clean}")

        sent_at = now()
        send(shifted_score)
        self.log(f"    {stamp(sent_at)}  sent the SHIFTED score {shifted_score}")
        rang_at = self.wait_for("drift alarm is in ALARM", lambda: self.alarm_state(name) == "ALARM", timeout=300, every=10)
        return {"alarm": name, "clean_score": clean_score, "shifted_score": shifted_score,
                "state_after_clean_score": state_after_clean, "stayed_quiet_on_clean": state_after_clean != "ALARM",
                "shifted_score_sent_at_utc": stamp(sent_at), "alarm_rang_at_utc": stamp(rang_at) if rang_at else None,
                "seconds_to_detect": seconds_between(sent_at, rang_at), "passed": bool(rang_at) and state_after_clean != "ALARM"}

    # ---- drill B ----
    def drill_b(self) -> dict:
        name = self.alarms["server_errors"]
        self.log("\n===== DRILL B: a broken table goes live =====")
        result = {"alarm": name, "passed": False}

        if self.health() != 200:
            self.log("    STOPPED: the API is not healthy before the drill. Nothing was broken.")
            result["stopped"] = "API not healthy before the drill"
            return result
        good_version = self.s3.head_object(Bucket=self.bucket, Key=TABLE_KEY).get("VersionId")
        if not good_version or good_version == "null":
            self.log("    STOPPED: the bucket has no version history for the table, so a rollback is impossible. Nothing was broken.")
            result["stopped"] = "no version history"
            return result
        result["good_version"] = good_version
        restored = False
        try:
            t0 = now()
            self.s3.put_object(Bucket=self.bucket, Key=TABLE_KEY, Body=BROKEN_TABLE)
            self.log(f"    {stamp(t0)}  T0  the table was overwritten with a broken file")

            t1 = self.wait_for("T1  the API started answering with errors", lambda: self.health() >= 500, timeout=180)
            t2 = self.wait_for("T2  server-errors alarm is in ALARM", lambda: self.alarm_state(name) == "ALARM",
                               timeout=300, every=5, keep_calling_api=True)

            t3 = now()
            self.s3.copy_object(Bucket=self.bucket, Key=TABLE_KEY,
                                CopySource={"Bucket": self.bucket, "Key": TABLE_KEY, "VersionId": good_version})
            restored = True
            self.log(f"    {stamp(t3)}  T3  ROLLBACK: the previous good table was restored from version history")

            t4 = self.wait_for("T4  the API answers correctly again", lambda: self.health() == 200, timeout=180)
            t5 = self.wait_for("T5  server-errors alarm is back to OK", lambda: self.alarm_state(name) == "OK",
                               timeout=360, every=10, keep_calling_api=True)

            result.update({
                "T0_broken_table_published_utc": stamp(t0), "T1_api_errors_began_utc": stamp(t1) if t1 else None,
                "T2_alarm_rang_utc": stamp(t2) if t2 else None, "T3_rollback_utc": stamp(t3),
                "T4_api_healthy_utc": stamp(t4) if t4 else None, "T5_alarm_ok_utc": stamp(t5) if t5 else None,
                "seconds_until_errors_began": seconds_between(t0, t1),
                "seconds_to_detect": seconds_between(t0, t2),
                "seconds_to_recover_after_rollback": seconds_between(t3, t4),
                "seconds_from_alarm_to_healthy": seconds_between(t2, t4) if t2 else None,
                "passed": bool(t1 and t2 and t4),
            })
            if not t2:
                # Help for the write-up: which labels does the API's error count actually carry?
                listed = self.cloudwatch.list_metrics(Namespace="AWS/ApiGateway", MetricName="5xx").get("Metrics", [])
                result["error_metric_labels_seen"] = [sorted(d["Name"] for d in m["Dimensions"]) for m in listed]
                self.log(f"    The alarm did not ring. Label sets on the API's error count: {result['error_metric_labels_seen']}")
        finally:
            if not restored:
                self.s3.copy_object(Bucket=self.bucket, Key=TABLE_KEY,
                                    CopySource={"Bucket": self.bucket, "Key": TABLE_KEY, "VersionId": good_version})
                self.log("    The good table was restored after an interrupted drill.")
        return result


def terraform_outputs() -> dict:
    raw = subprocess.run(["terraform", f"-chdir={ROOT / 'infra'}", "output", "-json"], capture_output=True, text=True)
    outputs = {key: item["value"] for key, item in json.loads(raw.stdout or "{}").items()}
    if "api_url" not in outputs:
        raise SystemExit("STOPPED: no Terraform outputs. The project is parked. Run ops\\unpark.ps1 first.")
    return outputs


def main() -> int:
    import boto3

    outputs = terraform_outputs()
    drift_report = json.loads((ROOT / "reports" / "14_drift_check.json").read_text(encoding="utf-8"))
    alarm_names = outputs["alarm_names"]
    alarms = {"server_errors": next(n for n in alarm_names if n.endswith("server-errors")),
              "drift": next(n for n in alarm_names if n.endswith("feature-drift"))}
    session = boto3.Session(profile_name="portfolio", region_name="us-west-2")
    drill = Drill(session.client("s3"), session.client("cloudwatch"), outputs["api_url"], outputs["data_bucket"], alarms)

    started = now()
    a = drill.drill_a(drift_report["clean"]["max_psi"], drift_report["shifted"]["max_psi"], outputs["metric_namespace"])
    b = drill.drill_b()

    report = {"started_at_utc": stamp(started), "finished_at_utc": stamp(now()),
              "drill_a_drift_alarm": a, "drill_b_broken_table_and_rollback": b}
    (ROOT / "reports" / "15_incident_drill.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n================ DRILL RESULTS ================")
    print(f"DRILL A  drift alarm:        {'PASS' if a['passed'] else 'FAIL'}   quiet on the clean score: {a['stayed_quiet_on_clean']}   "
          f"time to detect the shift: {a['seconds_to_detect']} s")
    print(f"DRILL B  broken table:       {'PASS' if b['passed'] else 'FAIL'}   errors began after: {b.get('seconds_until_errors_began')} s   "
          f"time to detect: {b.get('seconds_to_detect')} s   healthy again after rollback: {b.get('seconds_to_recover_after_rollback')} s")
    print("Saved: reports\\15_incident_drill.json")
    print("===============================================\n")
    return 0 if a["passed"] and b["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
