"""
The pipeline: five stations in a fixed order, with a gate.

    Prepare (Processing job) -> Train (Processing job, see TRAIN_ON) -> Grade (Processing job)
        -> Gate (Condition step) --yes--> Register (Model Registry) + Plan (targeting table for the API)
                                 --no---> the run ends, nothing is registered

This file does two things, chosen by the first word after the file name:

    python pipeline/pipeline.py deploy
        Uploads the shared recipe files, then saves the pipeline definition in SageMaker.
        Costs nothing. No job runs.

    python pipeline/pipeline.py run --sample-fraction 0.05
        Starts one execution and watches it until it ends. THIS is what costs money
        (the three jobs, billed per second while they run).

The dials you can turn per run, without editing this file:
    --sample-fraction   share of the usual data size (0.05 = cheap test run, 1.0 = full run)
    --qini-bar          the gate's pass mark for gate.margin_ci_low (default 0.0)
    --learner           s, t or x
    --outcome           visit or conversion
    --settings          common (tuned for visits) or rare (tuned for a rare outcome such as conversions)

Names of AWS resources (bucket, role, registry shelf) are read from Terraform's outputs,
so no account number or address is written in this file.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
import warnings
from pathlib import Path

import boto3

PROJECT_ROOT = Path(__file__).resolve().parents[1]
INFRA_DIR = PROJECT_ROOT / "infra"
LIB_FILES = ["uplift_learners.py", "uplift_metrics.py"]   # shared recipe files, kept in scripts/

AWS_PROFILE = "portfolio"
REGION = "us-west-2"
PIPELINE_NAME = "aie-uplift-training"
SKLEARN_VERSION = "1.4-2"            # AWS's ready-made scikit-learn image
INSTANCE_TYPE = "ml.t3.xlarge"       # 4 processors, 16 GB of memory. The job machine this account may use today.
SERVING_INSTANCE = "ml.m5.xlarge"    # only a label on the registered model: "this model can be served on this size"

# Which kind of SageMaker job runs the TRAIN station.
#   "processing"  a Processing job runs train.py. Used now: this new account has machines
#                 for Processing jobs, and AWS declined the request for Training job machines.
#   "training"    a Training job runs train.py. The textbook choice. Switch to it by changing
#                 this one word once AWS grants a Training job machine (set INSTANCE_TYPE to match).
# The script, the data and the result are identical either way. Only the wrapper differs.
TRAIN_ON = "processing"
MAX_RUNTIME_SECONDS = 1800           # hard stop per job: 30 minutes
POLL_SECONDS = 20

# SAFETY: every AWS call made anywhere in this process, including calls the SDK makes
# on its own, uses the portfolio login and region. Set before the SDK is imported.
os.environ["AWS_PROFILE"] = AWS_PROFILE
os.environ["AWS_DEFAULT_REGION"] = REGION

# The SDK has a built-in role check that expects permissions for private networking (VPC).
# This project does not use a VPC, and its role is deliberately smaller (least privilege),
# so that check would reject a role that is correct for us. It is switched off here.
# The real test of the role is the run itself: a missing permission fails the job with a clear message.
os.environ.setdefault("SAGEMAKER_VALIDATE_ROLE", "false")

logging.getLogger("sagemaker").setLevel(logging.ERROR)   # keep the SDK's chatter off the screen


def terraform_outputs() -> dict:
    """Read the resource names that Terraform created."""
    raw = subprocess.run(["terraform", f"-chdir={INFRA_DIR}", "output", "-json"], capture_output=True, text=True)
    if raw.returncode != 0 or not raw.stdout.strip() or raw.stdout.strip() == "{}":
        raise SystemExit("STOPPED: no Terraform outputs. The project is parked. Run ops\\unpark.ps1 first.")
    return {name: item["value"] for name, item in json.loads(raw.stdout).items()}


def mask(text: str) -> str:
    """Hide the first 8 digits of any 12-digit account number before printing."""
    import re
    return re.sub(r"\d{8}(\d{4})", r"********\1", str(text))


def quiet_the_sdk() -> None:
    """Keep the SDK's own progress chatter off the screen. Real errors still show."""
    warnings.filterwarnings("ignore", category=UserWarning)
    for name in list(logging.root.manager.loggerDict):
        if name.startswith(("sagemaker", "botocore", "boto3")):
            logging.getLogger(name).setLevel(logging.ERROR)


def check_account(out: dict, boto_session) -> None:
    """Stop unless this login is in the same account that Terraform built the project in."""
    here = boto_session.client("sts").get_caller_identity()["Account"]
    expected = out["sagemaker_role_arn"].split(":")[4]
    if here != expected:
        raise SystemExit(f"STOPPED: logged in to account ending {here[-4:]}, but the project lives in the one ending {expected[-4:]}.")
    print(f"Account check passed: portfolio account ending {here[-4:]}.")


def build_pipeline(out: dict, boto_session):
    """Describe the six stations and how they connect. Nothing runs here."""
    from sagemaker.core import image_uris
    from sagemaker.core.processing import ScriptProcessor
    from sagemaker.core.shapes import (MetricsSource, ModelMetrics, ModelQuality, ProcessingInput, ProcessingOutput,
                                       ProcessingS3Input, ProcessingS3Output)
    from sagemaker.core.workflow.conditions import ConditionGreaterThanOrEqualTo
    from sagemaker.core.workflow.execution_variables import ExecutionVariables
    from sagemaker.core.workflow.functions import Join, JsonGet
    from sagemaker.core.workflow.parameters import ParameterFloat, ParameterString
    from sagemaker.core.workflow.pipeline_context import PipelineSession
    from sagemaker.core.workflow.properties import PropertyFile
    from sagemaker.mlops.workflow.condition_step import ConditionStep
    from sagemaker.mlops.workflow.model_step import ModelStep
    from sagemaker.mlops.workflow.pipeline import Pipeline
    from sagemaker.mlops.workflow.steps import ProcessingStep, TrainingStep
    from sagemaker.serve.model_builder import ModelBuilder
    from sagemaker.train import ModelTrainer
    from sagemaker.train.configs import Compute, InputData, OutputDataConfig, SourceCode, StoppingCondition

    quiet_the_sdk()

    bucket, role = out["data_bucket"], out["sagemaker_role_arn"]
    base = f"s3://{bucket}/pipeline"
    lib_uri = f"{base}/lib/"

    # A PipelineSession records what each job WOULD do, instead of starting it now.
    # default_bucket keeps every file the SDK uploads inside this project's own bucket.
    session = PipelineSession(boto_session=boto_session, default_bucket=bucket, default_bucket_prefix="pipeline/sdk")
    image = image_uris.retrieve(framework="sklearn", region=REGION, version=SKLEARN_VERSION,
                                py_version="py3", instance_type=INSTANCE_TYPE)

    # ---- the dials (pipeline parameters) ----
    sample_fraction = ParameterFloat(name="SampleFraction", default_value=1.0)
    qini_bar = ParameterFloat(name="QiniBar", default_value=0.0)
    learner = ParameterString(name="Learner", default_value="s", enum_values=["s", "t", "x"])
    outcome = ParameterString(name="Outcome", default_value="visit", enum_values=["visit", "conversion"])
    settings = ParameterString(name="Settings", default_value="common", enum_values=["common", "rare"])

    # Every run writes into its own folder, named by the run's id, so runs never overwrite each other.
    def run_folder(name: str):
        return Join(on="/", values=[base, "runs", ExecutionVariables.PIPELINE_EXECUTION_ID, name])

    def s3_in(name: str, uri, local: str) -> ProcessingInput:
        return ProcessingInput(input_name=name, s3_input=ProcessingS3Input(
            s3_uri=uri, local_path=local, s3_data_type="S3Prefix", s3_input_mode="File"))

    def s3_out(name: str, local: str) -> ProcessingOutput:
        return ProcessingOutput(output_name=name, s3_output=ProcessingS3Output(
            s3_uri=run_folder(name), local_path=local, s3_upload_mode="EndOfJob"))

    def processor(job_name: str, job_role: str = role) -> ScriptProcessor:
        return ScriptProcessor(role=job_role, image_uri=image, command=["python3"], instance_count=1,
                               instance_type=INSTANCE_TYPE, max_runtime_in_seconds=MAX_RUNTIME_SECONDS,
                               base_job_name=job_name, sagemaker_session=session)

    # ---- station 1: PREPARE ----
    prepare_args = processor("aie-prepare").run(
        code="pipeline/process.py",
        inputs=[s3_in("build", out["build_s3_uri"], "/opt/ml/processing/input/build")],
        outputs=[s3_out("train", "/opt/ml/processing/output/train"),
                 s3_out("val", "/opt/ml/processing/output/val"),
                 s3_out("report", "/opt/ml/processing/output/report")],
        arguments=["--sample-fraction", sample_fraction.to_string()],
    )
    prepare = ProcessingStep(name="Prepare", step_args=prepare_args)
    prepared = prepare.properties.ProcessingOutputConfig.Outputs

    # ---- station 2: TRAIN ----
    if TRAIN_ON == "processing":
        # train.py runs inside a Processing job. --pack-model makes it write model.tar.gz itself.
        train_args = processor("aie-train").run(
            code="pipeline/train.py",
            inputs=[s3_in("train", prepared["train"].S3Output.S3Uri, "/opt/ml/processing/input/train"),
                    s3_in("lib", lib_uri, "/opt/ml/processing/input/lib")],
            outputs=[s3_out("model", "/opt/ml/processing/output/model")],
            arguments=["--train-dir", "/opt/ml/processing/input/train",
                       "--model-dir", "/opt/ml/processing/output/model",
                       "--lib-dir", "/opt/ml/processing/input/lib",
                       "--learner", learner, "--outcome", outcome, "--settings", settings, "--pack-model"],
        )
        train = ProcessingStep(name="Train", step_args=train_args)
        model_folder = train.properties.ProcessingOutputConfig.Outputs["model"].S3Output.S3Uri
        model_for_grading = model_folder                                         # folder holding model.joblib
        model_file = Join(on="/", values=[model_folder, "model.tar.gz"])        # packed file for the registry
    else:
        trainer = ModelTrainer(
            training_image=image, role=role, sagemaker_session=session, base_job_name="aie-train",
            source_code=SourceCode(source_dir="pipeline", entry_script="train.py"),
            compute=Compute(instance_type=INSTANCE_TYPE, instance_count=1, volume_size_in_gb=30),
            stopping_condition=StoppingCondition(max_runtime_in_seconds=MAX_RUNTIME_SECONDS),
            output_data_config=OutputDataConfig(s3_output_path=f"{base}/models"),
            hyperparameters={"learner": learner, "outcome": outcome, "settings": settings},
            input_data_config=[
                InputData(channel_name="train", data_source=prepared["train"].S3Output.S3Uri),
                InputData(channel_name="lib", data_source=lib_uri),
            ],
        )
        train = TrainingStep(name="Train", step_args=trainer.train())
        model_file = train.properties.ModelArtifacts.S3ModelArtifacts            # SageMaker packed it already
        model_for_grading = model_file

    # ---- station 3: GRADE ----
    grade_args = processor("aie-grade").run(
        code="pipeline/evaluate.py",
        inputs=[s3_in("model", model_for_grading, "/opt/ml/processing/input/model"),
                s3_in("val", prepared["val"].S3Output.S3Uri, "/opt/ml/processing/input/val"),
                s3_in("lib", lib_uri, "/opt/ml/processing/input/lib")],
        outputs=[s3_out("evaluation", "/opt/ml/processing/output/evaluation")],
    )
    # A property file = a result file the pipeline is allowed to open.
    report = PropertyFile(name="EvaluationReport", output_name="evaluation", path="evaluation.json")
    grade = ProcessingStep(name="Grade", step_args=grade_args, property_files=[report])

    # ---- station 5: RECORD (defined before the gate, because the gate points at it) ----
    evaluation_uri = Join(on="/", values=[grade.properties.ProcessingOutputConfig.Outputs["evaluation"].S3Output.S3Uri,
                                         "evaluation.json"])
    builder = ModelBuilder(s3_model_data_url=model_file, image_uri=image, sagemaker_session=session, role_arn=role)
    register = ModelStep(name="Register", step_args=builder.register(
        model_package_group_name=out["model_package_group"],
        content_types=["text/csv"], response_types=["text/csv"],
        inference_instances=[SERVING_INSTANCE], transform_instances=[SERVING_INSTANCE],
        # THE GATE IS THE APPROVAL. A model is recorded only after the gate's written rule says yes,
        # so it is recorded as Approved. Recording it as "pending a person's approval" while its
        # targeting table was already live would describe a review step that does not exist.
        approval_status="Approved",
        description="Uplift model that cleared the gate: better than every benchmark after reweighting. Approved by the gate's rule.",
        customer_metadata_properties={"learner": learner, "outcome": outcome, "settings": settings},
        model_metrics=ModelMetrics(model_quality=ModelQuality(
            statistics=MetricsSource(content_type="application/json", s3_uri=evaluation_uri))),
    ))

    # ---- station 6: PLAN (behind the gate, and only after the model is recorded) ----
    # Writes the targeting table twice: once in this run's own folder (history),
    # once in the fixed "serving" folder the API reads (always the newest approved table).
    # This is the ONLY job that wears the publisher role, the one role allowed to write the
    # serving folder. Every other job is refused there by its own role.
    plan_args = processor("aie-plan", job_role=out["publisher_role_arn"]).run(
        code="pipeline/plan.py",
        inputs=[s3_in("model", model_for_grading, "/opt/ml/processing/input/model"),
                s3_in("val", prepared["val"].S3Output.S3Uri, "/opt/ml/processing/input/val"),
                s3_in("lib", lib_uri, "/opt/ml/processing/input/lib")],
        outputs=[s3_out("plan", "/opt/ml/processing/output/plan"),
                 ProcessingOutput(output_name="serving", s3_output=ProcessingS3Output(
                     s3_uri=f"{base}/serving", local_path="/opt/ml/processing/output/serving", s3_upload_mode="EndOfJob"))],
        arguments=["--publish-dir", "/opt/ml/processing/output/serving"],
    )
    # depends_on: Plan waits for Register to succeed. If recording the model fails, no table is published.
    plan = ProcessingStep(name="Plan", step_args=plan_args, depends_on=[register])

    # ---- station 4: THE GATE ----
    # JsonGet = the finger that points at one number inside the property file.
    gate_number = JsonGet(step_name=grade.name, property_file=report, json_path="gate.margin_ci_low")
    gate = ConditionStep(
        name="Gate",
        conditions=[ConditionGreaterThanOrEqualTo(left=gate_number, right=qini_bar)],
        if_steps=[register, plan],   # yes -> record the model, THEN publish its targeting table
        else_steps=[],           # no  -> the run ends normally, nothing is recorded
    )

    return Pipeline(name=PIPELINE_NAME, parameters=[sample_fraction, qini_bar, learner, outcome, settings],
                    steps=[prepare, train, grade, gate], sagemaker_session=session)


def deploy(out: dict, boto_session) -> None:
    s3 = boto_session.client("s3")
    for name in LIB_FILES:
        s3.upload_file(str(PROJECT_ROOT / "scripts" / name), out["data_bucket"], f"pipeline/lib/{name}")
        print(f"UPLOADED recipe file: pipeline/lib/{name}")
    pipeline = build_pipeline(out, boto_session)
    steps = [step["Name"] for step in json.loads(pipeline.definition())["Steps"]]
    pipeline.upsert(role_arn=out["sagemaker_role_arn"],
                    description="Ad Incrementality Engine: prepare, train, grade, gate, register.")
    print(f"DEPLOYED: pipeline '{PIPELINE_NAME}' saved. Stations: {' -> '.join(steps)}")
    print("No job has run. Nothing has been billed.")


def run(args, out: dict, boto_session) -> None:
    sm = boto_session.client("sagemaker")
    parameters = {"SampleFraction": args.sample_fraction, "QiniBar": args.qini_bar,
                  "Learner": args.learner, "Outcome": args.outcome, "Settings": args.settings}
    started = sm.start_pipeline_execution(
        PipelineName=PIPELINE_NAME,
        PipelineParameters=[{"Name": k, "Value": str(v)} for k, v in parameters.items()],
        PipelineExecutionDescription=f"sample={args.sample_fraction} bar={args.qini_bar} learner={args.learner} outcome={args.outcome} settings={args.settings}",
    )
    arn = started["PipelineExecutionArn"]
    run_id = arn.split("/")[-1]
    print(f"STARTED run {run_id} with {parameters}")
    print(f"Watching every {POLL_SECONDS} seconds until it ends. Ctrl+C stops the WATCHING only, not the run.\n")

    seen = {}
    while True:
        status = sm.describe_pipeline_execution(PipelineExecutionArn=arn)["PipelineExecutionStatus"]
        steps = sm.list_pipeline_execution_steps(PipelineExecutionArn=arn, SortOrder="Ascending")["PipelineExecutionSteps"]
        for step in steps:
            name, state = step["StepName"], step["StepStatus"]
            if seen.get(name) != state:
                seen[name] = state
                extra = ""
                if name == "Gate" and "Condition" in step.get("Metadata", {}):
                    extra = f"  -> gate answered: {step['Metadata']['Condition'].get('Outcome')}"
                if step.get("FailureReason"):
                    extra += f"  -> reason: {mask(step['FailureReason'])}"
                print(f"  {time.strftime('%H:%M:%S')}  {name:<9} {state}{extra}")
        if status in ("Succeeded", "Failed", "Stopped"):
            break
        time.sleep(POLL_SECONDS)

    registered = "Register" in seen and seen["Register"] == "Succeeded"
    print(f"\nRUN {status.upper()}: {run_id}")
    print("MODEL REGISTERED: yes, a new version is on the shelf." if registered
          else "MODEL REGISTERED: no (the gate refused it, or the run did not reach the gate).")

    # Bring the evaluation back to the laptop so the result is kept in git.
    key = f"pipeline/runs/{run_id}/evaluation/evaluation.json"
    local = PROJECT_ROOT / "reports" / "09_pipeline_runs" / f"{run_id}.json"
    try:
        body = boto_session.client("s3").get_object(Bucket=out["data_bucket"], Key=key)["Body"].read()
        evaluation = json.loads(body)
        evaluation["pipeline_run"] = {"run_id": run_id, "status": status, "registered": registered, "parameters": parameters}
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text(json.dumps(evaluation, indent=2))
        print(f"GATE NUMBER (margin_ci_low): {evaluation['gate']['margin_ci_low']}   pass mark: {args.qini_bar}")
        print(f"Evaluation saved to: reports\\09_pipeline_runs\\{run_id}.json")
    except Exception as error:  # the run failed before grading, so there is no evaluation file
        print(f"No evaluation file for this run ({type(error).__name__}).")
    if registered:
        table_key = f"pipeline/runs/{run_id}/plan/targeting_table.json"
        table_file = PROJECT_ROOT / "reports" / "09_pipeline_runs" / f"{run_id}_targeting_table.json"
        try:
            table_file.write_bytes(boto_session.client("s3").get_object(Bucket=out["data_bucket"], Key=table_key)["Body"].read())
            row = {r["top_percent"]: r for r in json.loads(table_file.read_text())["rows"]}[20]
            print(f"TARGETING TABLE: top 20 percent keeps {row['kept_pct']} percent of extra outcomes "
                  f"(95 percent range {row['ci_low']} to {row['ci_high']}). Saved to reports\\09_pipeline_runs\\{table_file.name}")
        except Exception as error:
            print(f"No targeting table for this run ({type(error).__name__}).")
    if status != "Succeeded":
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("deploy")
    runner = sub.add_parser("run")
    runner.add_argument("--sample-fraction", type=float, default=0.05)
    runner.add_argument("--qini-bar", type=float, default=0.0)
    runner.add_argument("--learner", choices=["s", "t", "x"], default="s")
    runner.add_argument("--outcome", choices=["visit", "conversion"], default="visit")
    runner.add_argument("--settings", choices=["common", "rare"], default="common")
    args = parser.parse_args()

    # File paths below are written relative to the project folder ("pipeline/process.py").
    # The SDK misreads a Windows path that starts with a drive letter ("D:\...") as a web
    # address, so the script moves into the project folder and uses relative paths instead.
    os.chdir(PROJECT_ROOT)
    out = terraform_outputs()
    boto_session = boto3.Session(profile_name=AWS_PROFILE, region_name=REGION)
    check_account(out, boto_session)
    if args.action == "deploy":
        deploy(out, boto_session)
    else:
        run(args, out, boto_session)


if __name__ == "__main__":
    main()
