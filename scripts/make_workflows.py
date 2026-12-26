"""Generate the importable n8n workflow JSON files.

Run:  python scripts/make_workflows.py

Design rules encoded here:
* ``active`` is always ``false`` so nothing schedules until an operator opts in.
* The bearer token is read from the n8n process environment, never inlined.
* Every call targets the authenticated studio API; nothing bypasses the queue.
* No workflow publishes a video.
"""
import json
import uuid
from pathlib import Path

D = Path(__file__).resolve().parents[1] / "automation"
# n8n only evaluates an expression when the WHOLE value starts with "=".
# Building the header as "Bearer " + an expression string produced the literal
# text "Bearer ={{ $env.STUDIO_API_TOKEN }}", which the API rejected with 401.
# The prefix must be inside the expression instead.
TOKEN = "={{ 'Bearer ' + $env.STUDIO_API_TOKEN }}"
BASE = "={{ $env.STUDIO_API_URL || 'http://api:8000' }}"


def http(name, method, path, body=None, headers=None, pos=(0, 0), never_error=False):
    """Build an HTTP Request node.

    ``never_error`` defaults to False: a non-2xx response must fail the node.
    A previous version set it True everywhere, which turned a 401 into a
    "successful" execution with no job queued — exactly the silent failure this
    test caught. Only read-only monitoring nodes opt in.
    """
    options = {"timeout": 20000}
    if never_error:
        options["response"] = {"response": {"neverError": True}}
    parameters = {
        "method": method,
        "url": BASE + path,
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "Authorization", "value": TOKEN},
                *[{"name": k, "value": v} for k, v in (headers or {}).items()],
            ]
        },
        "options": options,
    }
    if body is not None:
        parameters["sendBody"] = True
        parameters["specifyBody"] = "json"
        parameters["jsonBody"] = body
    return {
        "parameters": parameters,
        "id": str(uuid.uuid4()),
        "name": name,
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "position": list(pos),
    }


def node(name, kind, parameters=None, pos=(0, 0), version=1):
    return {
        "parameters": parameters or {},
        "id": str(uuid.uuid4()),
        "name": name,
        "type": kind,
        "typeVersion": version,
        "position": list(pos),
    }


def link(source, target):
    return {source: {"main": [[{"node": target, "type": "main", "index": 0}]]}}


def truthy(left):
    return {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
            "conditions": [
                {
                    "leftValue": left,
                    "rightValue": "",
                    "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                }
            ],
            "combinator": "and",
        }
    }


def save(filename, name, nodes, connections, description):
    payload = {
        "name": name,
        "nodes": nodes,
        "connections": connections,
        "active": False,
        "settings": {"executionOrder": "v1", "timezone": "Asia/Jakarta"},
        "pinData": {},
        "meta": {"description": description, "hauStudio": {"version": "1.0.0-rc1"}},
    }
    (D / filename).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"wrote {filename} ({len(nodes)} nodes)")


def manual():
    nodes = [
        node("Manual Trigger", "n8n-nodes-base.manualTrigger", pos=(0, 0)),
        http(
            "Queue Studio Video",
            "POST",
            "/api/v1/jobs",
            body=(
                "={{ JSON.stringify({ topic: 'Manual run ' + $now.toISO(), "
                "mode: 'demo', language: 'id', scenes: 3, voice: 'none', "
                "aspect: '9:16', resolution: '720p' }) }}"
            ),
            headers={"Idempotency-Key": "={{ 'hau-manual-' + $execution.id }}"},
            pos=(280, 0),
        ),
    ]
    save(
        "n8n-manual-video.json",
        "Hau - manual video",
        nodes,
        link("Manual Trigger", "Queue Studio Video"),
        "Manual trigger. Queues one demo video through the authenticated API. Never publishes.",
    )


def daily():
    nodes = [
        node(
            "Daily Schedule",
            "n8n-nodes-base.scheduleTrigger",
            {"rule": {"interval": [{"field": "days", "triggerAtHour": 9, "triggerAtMinute": 0}]}},
            pos=(0, 0),
            version=1.2,
        ),
        http(
            "Queue Studio Video",
            "POST",
            "/api/v1/jobs",
            body=(
                "={{ JSON.stringify({ topic: 'Tips produktivitas - ' + $now.toISODate(), "
                "mode: 'demo', language: 'id', scenes: 3, voice: 'none' }) }}"
            ),
            headers={"Idempotency-Key": "={{ 'hau-daily-' + $now.toISODate() }}"},
            pos=(280, 0),
        ),
    ]
    save(
        "n8n-daily-video.json",
        "Hau - daily video queue",
        nodes,
        link("Daily Schedule", "Queue Studio Video"),
        "Daily 09:00 Asia/Jakarta. A per-date idempotency key prevents duplicate jobs. Inactive by default.",
    )


def batch():
    nodes = [
        node("Manual Trigger", "n8n-nodes-base.manualTrigger", pos=(0, 0)),
        node(
            "Topics",
            "n8n-nodes-base.code",
            {
                "jsCode": (
                    "const topics = $json.topics || "
                    "['Cara fokus belajar', 'Menata meja kerja', 'Kebiasaan membaca'];\n"
                    "return topics.map((topic, index) => ({ json: { topic, index } }));"
                )
            },
            pos=(220, 0),
            version=2,
        ),
        http(
            "Queue Each Topic",
            "POST",
            "/api/v1/jobs",
            body=(
                "={{ JSON.stringify({ topic: $json.topic, mode: 'demo', "
                "language: 'id', scenes: 3, voice: 'none' }) }}"
            ),
            headers={
                "Idempotency-Key": "={{ 'hau-batch-' + $now.toISODate() + '-' + $json.index }}"
            },
            pos=(500, 0),
        ),
    ]
    connections = link("Manual Trigger", "Topics")
    connections.update(link("Topics", "Queue Each Topic"))
    save(
        "n8n-batch-video.json",
        "Hau - batch video queue",
        nodes,
        connections,
        "Queues a list of topics with distinct idempotency keys. Respects the studio queue limit.",
    )


def monitor():
    nodes = [
        node("Manual Trigger", "n8n-nodes-base.manualTrigger", pos=(0, 0)),
        http("Get Jobs", "GET", "/api/v1/jobs?limit=50", pos=(220, 0)),
        node(
            "Split Jobs",
            "n8n-nodes-base.code",
            {"jsCode": "return ($json.jobs || []).map((job) => ({ json: job }));"},
            pos=(420, 0),
            version=2,
        ),
        node(
            "Filter Running",
            "n8n-nodes-base.filter",
            {
                "conditions": {
                    "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                    "conditions": [
                        {
                            "leftValue": "={{ $json.status }}",
                            "rightValue": "running",
                            "operator": {"type": "string", "operation": "equals"},
                        }
                    ],
                    "combinator": "and",
                }
            },
            pos=(640, 0),
            version=2,
        ),
        node("Report", "n8n-nodes-base.noOp", pos=(860, 0)),
    ]
    connections = link("Manual Trigger", "Get Jobs")
    connections.update(link("Get Jobs", "Split Jobs"))
    connections.update(link("Split Jobs", "Filter Running"))
    connections.update(link("Filter Running", "Report"))
    save(
        "n8n-job-monitor.json",
        "Hau - job monitor",
        nodes,
        connections,
        "Reads job status and filters in-flight jobs. Read-only; safe to schedule.",
    )


def failure_notify():
    nodes = [
        node("Manual Trigger", "n8n-nodes-base.manualTrigger", pos=(0, 0)),
        http("Get Failed Jobs", "GET", "/api/v1/jobs?status=failed&limit=20", pos=(220, 0)),
        node(
            "Split Failures",
            "n8n-nodes-base.code",
            {
                "jsCode": (
                    "return ($json.jobs || []).map((job) => ({ json: { "
                    "job_id: job.id, topic: job.request && job.request.topic, "
                    "code: job.error_code, error: job.error, attempt: job.attempt } }));"
                )
            },
            pos=(420, 0),
            version=2,
        ),
        node(
            "Build Alert",
            "n8n-nodes-base.code",
            {
                "jsCode": (
                    "const items = $items();\n"
                    "if (!items.length) return [];\n"
                    "return [{ json: { title: 'Hau studio failures', count: items.length, "
                    "failures: items.map((item) => item.json) } }];"
                )
            },
            pos=(640, 0),
            version=2,
        ),
    ]
    connections = link("Manual Trigger", "Get Failed Jobs")
    connections.update(link("Get Failed Jobs", "Split Failures"))
    connections.update(link("Split Failures", "Build Alert"))
    save(
        "n8n-failure-notify.json",
        "Hau - failure notification",
        nodes,
        connections,
        "Builds an alert payload for failed jobs. Attach your own notification channel; no credentials are bundled.",
    )


def approved_delivery():
    nodes = [
        node("Manual Trigger", "n8n-nodes-base.manualTrigger", pos=(0, 0)),
        http("Get Succeeded Jobs", "GET", "/api/v1/jobs?status=succeeded&limit=20", pos=(220, 0)),
        node(
            "Split Jobs",
            "n8n-nodes-base.code",
            {"jsCode": "return ($json.jobs || []).map((job) => ({ json: job }));"},
            pos=(420, 0),
            version=2,
        ),
        http(
            "Read QC Report",
            "GET",
            "={{ '/api/v1/jobs/' + $json.id + '/artifact/qc' }}",
            pos=(640, 0),
        ),
        node(
            "Require Passed QC",
            "n8n-nodes-base.if",
            truthy("={{ $json.passed }}"),
            pos=(860, 0),
            version=2,
        ),
        node(
            "Delivery Manifest",
            "n8n-nodes-base.code",
            {
                "jsCode": (
                    "const job = $('Split Jobs').item.json;\n"
                    "return [{ json: { job_id: job.id, "
                    "video_path: '/api/v1/jobs/' + job.id + '/artifact/video?download=true', "
                    "passed: true, "
                    "review: 'Human review is still required before publication.' } }];"
                )
            },
            pos=(1080, 0),
            version=2,
        ),
    ]
    connections = link("Manual Trigger", "Get Succeeded Jobs")
    connections.update(link("Get Succeeded Jobs", "Split Jobs"))
    connections.update(link("Split Jobs", "Read QC Report"))
    connections.update(link("Read QC Report", "Require Passed QC"))
    connections["Require Passed QC"] = {
        "main": [[{"node": "Delivery Manifest", "type": "main", "index": 0}], []]
    }
    save(
        "n8n-approved-delivery.json",
        "Hau - approved output delivery",
        nodes,
        connections,
        "Only surfaces jobs that passed QC. Does NOT publish anywhere; publication remains a manual, authorized step.",
    )


if __name__ == "__main__":
    manual()
    daily()
    batch()
    monitor()
    failure_notify()
    approved_delivery()
