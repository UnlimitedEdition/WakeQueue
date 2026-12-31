// Illustrative sample only. Generated from sample-report.json.
window.WAKEQUEUE_SAMPLE = {
  "schema_version": 1,
  "generated_for": {
    "model": "example-b",
    "date": "2026-12-31"
  },
  "summary": {
    "total": 8,
    "ready": 1,
    "retry": 1,
    "waiting": 2,
    "blocked": 1,
    "review": 2,
    "due": 1
  },
  "tasks": [
    {
      "task": {
        "id": "WQ-100",
        "title": "Stream large exports",
        "description": "Generate a CSV export without buffering the full dataset in memory.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Preserve the existing export schema.",
          "Do not expose additional fields."
        ],
        "acceptance_criteria": [
          "Existing export tests pass.",
          "Memory stays within the agreed fixture limit."
        ],
        "risk": "medium",
        "review_on": "2026-12-31",
        "deadline": null,
        "budget": {
          "max_runtime_seconds": 2700,
          "max_cost_micros": 3000000,
          "max_tokens": 60000
        },
        "demo": true
      },
      "decision": {
        "status": "review",
        "reason": "Illustrative pass only; this is not a measured or independently verified result."
      },
      "attempts": [
        {
          "model": "example-a",
          "recorded_at": "2026-12-02T10:30:00Z",
          "outcome": "failed",
          "evidence_kind": "demo",
          "duration_ms": 480000,
          "cost_micros": 1400000,
          "tokens": 31200,
          "summary": "Illustrative: the large dataset fixture exceeded its memory budget.",
          "evidence": [
            {
              "name": "Sample test report (not an artifact)",
              "sha256": null,
              "location": "Illustrative reference only; no artifact was generated."
            }
          ]
        },
        {
          "model": "example-b",
          "recorded_at": "2026-12-31T08:20:00Z",
          "outcome": "passed",
          "evidence_kind": "demo",
          "duration_ms": 195000,
          "cost_micros": 860000,
          "tokens": 17800,
          "summary": "Illustrative: the patch passed the defined checks. No real task was executed.",
          "evidence": [
            {
              "name": "Sample test report (not an artifact)",
              "sha256": null,
              "location": "Illustrative reference only; no artifact was generated."
            }
          ]
        }
      ]
    },
    {
      "task": {
        "id": "WQ-101",
        "title": "Accessible keyboard navigation",
        "description": "Add a reliable keyboard path through a multi-step settings flow.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Do not alter the underlying permissions model."
        ],
        "acceptance_criteria": [
          "Focus order follows the visual order.",
          "Escape dismisses the overlay and returns focus."
        ],
        "risk": "low",
        "review_on": "2026-12-31",
        "deadline": null,
        "budget": {
          "max_runtime_seconds": 1800,
          "max_cost_micros": 1000000,
          "max_tokens": 24000
        },
        "demo": true
      },
      "decision": {
        "status": "retry",
        "reason": "No prior attempt with this exact model identifier. A bounded retry is eligible; improvement is not guaranteed."
      },
      "attempts": [
        {
          "model": "example-a",
          "recorded_at": "2026-12-03T09:00:00Z",
          "outcome": "failed",
          "evidence_kind": "demo",
          "duration_ms": 310000,
          "cost_micros": 640000,
          "tokens": 15500,
          "summary": "Illustrative: focus restoration remained inconsistent after dismissal.",
          "evidence": [
            {
              "name": "Sample keyboard test",
              "sha256": null,
              "location": "Illustrative reference only; no artifact was generated."
            }
          ]
        }
      ]
    },
    {
      "task": {
        "id": "WQ-102",
        "title": "Normalize locale-aware dates",
        "description": "Make dates predictable across supported time zones without changing stored timestamps.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Keep existing UTC storage and public API shapes."
        ],
        "acceptance_criteria": [
          "All defined time-zone fixtures pass.",
          "No dependency upgrade is required."
        ],
        "risk": "medium",
        "review_on": "2027-01-15",
        "deadline": null,
        "budget": {
          "max_runtime_seconds": 1200,
          "max_cost_micros": 1100000,
          "max_tokens": 24000
        },
        "demo": true
      },
      "decision": {
        "status": "waiting",
        "reason": "Previous attempt with this model did not yield a verdict; wait until the review date (2027-01-15), or select another candidate."
      },
      "attempts": [
        {
          "model": "example-b",
          "recorded_at": "2026-12-29T11:45:00Z",
          "outcome": "inconclusive",
          "evidence_kind": "demo",
          "duration_ms": 480000,
          "cost_micros": 740000,
          "tokens": 19000,
          "summary": "Illustrative: ambiguous daylight-saving behavior needs a stronger verifier.",
          "evidence": [
            {
              "name": "Sample fixture report",
              "sha256": null,
              "location": "Illustrative reference only; no artifact was generated."
            }
          ]
        }
      ]
    },
    {
      "task": {
        "id": "WQ-103",
        "title": "Fix session isolation",
        "description": "Review a possible cross-account session exposure.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Keep authorization enforced on every request."
        ],
        "acceptance_criteria": [
          "Independent security review.",
          "Session-isolation regression test passes."
        ],
        "risk": "critical",
        "review_on": "2026-12-31",
        "deadline": "2026-12-31",
        "budget": {
          "max_runtime_seconds": 900,
          "max_cost_micros": 0,
          "max_tokens": 0
        },
        "demo": true
      },
      "decision": {
        "status": "blocked",
        "reason": "High or critical risk: do not defer to future models; an owner must triage immediately."
      },
      "attempts": []
    },
    {
      "task": {
        "id": "WQ-105",
        "title": "Rework audit-log pagination",
        "description": "Replace offset pagination with a stable cursor in an internal audit screen.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Maintain chronological order across inserts."
        ],
        "acceptance_criteria": [
          "No duplicate records in cursor regression fixtures."
        ],
        "risk": "low",
        "review_on": "2027-01-10",
        "deadline": null,
        "budget": {
          "max_runtime_seconds": 1200,
          "max_cost_micros": 900000,
          "max_tokens": 12000
        },
        "demo": true
      },
      "decision": {
        "status": "waiting",
        "reason": "Review date is 2027-01-10; no prior attempt yet."
      },
      "attempts": []
    },
    {
      "task": {
        "id": "WQ-106",
        "title": "Reproduce intermittent CI failure",
        "description": "Diagnose a failure that cannot yet be reproduced on the pinned revision.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Keep the frozen environment manifest unchanged."
        ],
        "acceptance_criteria": [
          "The failure appears reliably before a fix."
        ],
        "risk": "medium",
        "review_on": "2026-12-31",
        "deadline": "2026-12-31",
        "budget": {
          "max_runtime_seconds": 1600,
          "max_cost_micros": 2000000,
          "max_tokens": 40000
        },
        "demo": true
      },
      "decision": {
        "status": "due",
        "reason": "Hard deadline reached: owner must prioritize and decide next action now."
      },
      "attempts": [
        {
          "model": "example-a",
          "recorded_at": "2026-12-30T13:00:00Z",
          "outcome": "error",
          "evidence_kind": "demo",
          "duration_ms": 110000,
          "cost_micros": null,
          "tokens": 8000,
          "summary": "Illustrative: test setup failed before verification.",
          "evidence": [
            {
              "name": "Sample setup log (not an artifact)",
              "sha256": null,
              "location": "Illustrative reference only; no artifact was generated."
            }
          ]
        }
      ]
    },
    {
      "task": {
        "id": "WQ-107",
        "title": "Refactor report filter query",
        "description": "Remove duplicate filter construction without changing query behavior.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Do not change result ordering or filtering semantics."
        ],
        "acceptance_criteria": [
          "Run the existing filter regression suite."
        ],
        "risk": "low",
        "review_on": "2026-12-31",
        "deadline": null,
        "budget": {
          "max_runtime_seconds": 900,
          "max_cost_micros": 500000,
          "max_tokens": 18000
        },
        "demo": true
      },
      "decision": {
        "status": "ready",
        "reason": "Review date reached and there is no recorded attempt; eligible for owner-approved evaluation."
      },
      "attempts": []
    },
    {
      "task": {
        "id": "WQ-108",
        "title": "Typed configuration parser",
        "description": "Produce actionable errors for configuration fields with invalid types.",
        "base_revision": "1111111111111111111111111111111111111111",
        "requirements": [
          "Existing valid configuration remains accepted."
        ],
        "acceptance_criteria": [
          "Invalid fixtures return stable, field-specific error messages."
        ],
        "risk": "low",
        "review_on": "2027-01-04",
        "deadline": null,
        "budget": {
          "max_runtime_seconds": 1800,
          "max_cost_micros": 1200000,
          "max_tokens": 22000
        },
        "demo": true
      },
      "decision": {
        "status": "review",
        "reason": "Illustrative pass only; this is not a measured or independently verified result."
      },
      "attempts": [
        {
          "model": "example-b",
          "recorded_at": "2026-12-30T17:00:00Z",
          "outcome": "passed",
          "evidence_kind": "demo",
          "duration_ms": 152000,
          "cost_micros": 500000,
          "tokens": 11900,
          "summary": "Illustrative: all provided valid and invalid inputs passed their expected checks.",
          "evidence": [
            {
              "name": "Sample parser checks (not an artifact)",
              "sha256": null,
              "location": "Illustrative reference only; no artifact was generated."
            }
          ]
        }
      ]
    }
  ]
};
