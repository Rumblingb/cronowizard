#!/usr/bin/env python3
"""CronoWizard — Cron expression builder, validator, humanizer, next-run calculator MCP server.

Tools:
- cron_validate: Validate and explain a cron expression
- cron_next_runs: Calculate next N run times from a cron expression
- cron_humanize: Convert cron expression to human-readable description
- cron_builder: Build a cron expression from natural language parameters
- cron_list_formats: List common cron patterns with examples
"""

import asyncio
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from typing import Any

# ──────────────────────────── Configuration ────────────────────────────

RATE_LIMIT_FREE = 50
PRO_KEY = "PROL_AGENTPAY_DEMO"
USAGE_COUNTER: dict[str, int] = defaultdict(int)
PRO_USERS: set[str] = set()

STRIPE_LINK = "https://buy.stripe.com/your-link-here"  # placeholder, update after manual payment link creation


def check_rate_limit(client_id: str | None) -> str | None:
    """Return error message if rate-limited, None otherwise."""
    if client_id and client_id in PRO_USERS:
        return None
    cid = client_id or "anonymous"
    if USAGE_COUNTER[cid] >= RATE_LIMIT_FREE:
        return f"Free tier limit of {RATE_LIMIT_FREE} calls reached. Upgrade at {STRIPE_LINK}"
    USAGE_COUNTER[cid] += 1
    return None


# ──────────────────────────────── Cron Engine ────────────────────────────────

# Standard cron: minute(0-59) hour(0-23) day-of-month(1-31) month(1-12) day-of-week(0-7, 0/7=Sun)
# Also supports: @yearly, @monthly, @weekly, @daily, @hourly, @reboot

MONTH_NAMES = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December",
}

DOW_NAMES = {
    0: "Sunday", 1: "Monday", 2: "Tuesday", 3: "Wednesday",
    4: "Thursday", 5: "Friday", 6: "Saturday", 7: "Sunday",
}

DOW_ABBREV = {
    "sun": 0, "mon": 1, "tue": 2, "wed": 3,
    "thu": 4, "fri": 5, "sat": 6,
}

MONTH_ABBREV = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

SPECIAL_EXPRESSIONS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

SPECIAL_NAMES = {
    "@yearly": "Yearly (midnight, Jan 1)",
    "@annually": "Yearly (midnight, Jan 1)",
    "@monthly": "Monthly (midnight, 1st of month)",
    "@weekly": "Weekly (midnight Sunday)",
    "@daily": "Daily (midnight)",
    "@midnight": "Daily (midnight)",
    "@hourly": "Hourly (at minute 0)",
}

COMMON_PATTERNS = [
    {"expression": "* * * * *", "name": "Every minute", "description": "Runs every minute of every hour, every day."},
    {"expression": "*/5 * * * *", "name": "Every 5 minutes", "description": "Runs every 5 minutes."},
    {"expression": "*/15 * * * *", "name": "Every 15 minutes", "description": "Runs every 15 minutes."},
    {"expression": "0 * * * *", "name": "Every hour", "description": "Runs at the start of every hour."},
    {"expression": "0 */2 * * *", "name": "Every 2 hours", "description": "Runs every 2 hours on the hour."},
    {"expression": "0 9 * * *", "name": "Daily at 9 AM", "description": "Runs once daily at 9:00 AM."},
    {"expression": "0 9,17 * * *", "name": "Twice daily", "description": "Runs at 9:00 AM and 5:00 PM daily."},
    {"expression": "0 9 * * 1-5", "name": "Weekdays at 9 AM", "description": "Runs at 9:00 AM Monday through Friday."},
    {"expression": "0 0 * * 0", "name": "Weekly (Sunday midnight)", "description": "Runs at midnight every Sunday."},
    {"expression": "0 0 1 * *", "name": "Monthly (1st)", "description": "Runs at midnight on the 1st of every month."},
    {"expression": "0 0 1 1 *", "name": "Yearly (Jan 1)", "description": "Runs at midnight on January 1st."},
    {"expression": "30 4 * * 1-5", "name": "Weekdays 4:30 AM", "description": "Runs at 4:30 AM, Monday through Friday."},
    {"expression": "*/10 * * * 1-5", "name": "Weekdays every 10 min", "description": "Runs every 10 minutes, weekdays only."},
    {"expression": "0 0 */3 * *", "name": "Every 3 days at midnight", "description": "Runs at midnight every 3 days."},
    {"expression": "0 6,12,18 * * *", "name": "Three times daily", "description": "Runs at 6 AM, 12 PM, 6 PM daily."},
    {"expression": "45 23 * * 6", "name": "Saturday late night", "description": "Runs at 11:45 PM every Saturday."},
]

# ──────────────────────────── Parsing ────────────────────────────

def _expand_field(field: str, min_val: int, max_val: int) -> list[int]:
    """Expand a cron field value into a list of integers."""
    if field == "*":
        return list(range(min_val, max_val + 1))

    # Handle comma-separated values
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        step = 1
        if "/" in part:
            part, step_str = part.split("/", 1)
            step = int(step_str)

        if part == "*":
            values.update(range(min_val, max_val + 1, step))
        elif "-" in part:
            parts = part.split("-")
            start = int(parts[0])
            end = int(parts[1])
            values.update(range(start, end + 1, step))
        else:
            values.add(int(part))

    result = sorted(v for v in values if min_val <= v <= max_val)
    return result


def _parse_cron(expression: str) -> dict | None:
    """Parse a cron expression into its 5 fields. Returns None on error."""
    expr = expression.strip().lower()

    # Handle special expressions
    if expr in SPECIAL_EXPRESSIONS:
        expr = SPECIAL_EXPRESSIONS[expr]

    parts = expr.split()
    if len(parts) != 5:
        return None

    try:
        minutes = _expand_field(parts[0], 0, 59)
        hours = _expand_field(parts[1], 0, 23)
        dom = _expand_field(parts[2], 1, 31)
        months = _expand_field(parts[3], 1, 12)
        dow = _expand_field(parts[4], 0, 7)
    except (ValueError, IndexError):
        return None

    # Normalize DOW (7 → 0 for Sunday)
    dow = [0 if d == 7 else d for d in dow]

    return {
        "raw": expression,
        "minutes": minutes,
        "hours": hours,
        "dom": dom,
        "months": months,
        "dow": dow,
    }


def _humanize_field(field: str, min_val: int, max_val: int, labels: dict[int, str] | None = None) -> str:
    """Humanize a single cron field."""
    if field == "*":
        return "every"

    parts = field.split(",")
    descriptions = []
    for part in parts:
        step = None
        base = part
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = int(step_str)

        if base == "*":
            if step:
                descriptions.append(f"every {step}")
            else:
                descriptions.append("every")
        elif "-" in base:
            range_parts = base.split("-")
            start = int(range_parts[0])
            end = int(range_parts[1])
            if labels:
                start_label = labels.get(start, str(start))
                end_label = labels.get(end, str(end))
                label = f"{start_label}-{end_label}"
            else:
                label = f"{start}-{end}"
            if step and step > 1:
                descriptions.append(f"{label} every {step}")
            else:
                descriptions.append(label)
        else:
            val = int(base)
            label = labels.get(val, str(val)) if labels else str(val)
            if step and step > 1:
                descriptions.append(f"{label} every {step}")
            else:
                descriptions.append(label)

    return ", ".join(descriptions)


def _humanize_cron(expression: str) -> list[str]:
    """Convert a cron expression to human-readable description parts."""
    expr = expression.strip().lower()

    if expr in SPECIAL_EXPRESSIONS:
        orig = expr
        expr = SPECIAL_EXPRESSIONS[expr]
        return [SPECIAL_NAMES.get(expression.strip().lower(), "")]

    parts = expr.split()
    if len(parts) != 5:
        return ["Invalid cron expression"]

    minute_str = _humanize_field(parts[0], 0, 59)
    hour_str = _humanize_field(parts[1], 0, 23)
    dom_str = _humanize_field(parts[2], 1, 31)
    month_str = _humanize_field(parts[3], 1, 12, MONTH_NAMES)
    dow_str = _humanize_field(parts[4], 0, 7, DOW_NAMES)

    clauses = []

    # Minute specificity
    if parts[0] == "*" and parts[1] == "*":
        clauses.append("every minute")
    elif parts[0] == "*":
        clauses.append(f"minute {minute_str}")
    else:
        clauses.append(f"at minute {minute_str}")

    # Hour
    if parts[1] != "*" and hour_str != "every":
        if parts[0] == "*":
            clauses.append(f"past every hour")
        else:
            clauses.append(f"past hour {hour_str}")

    # Day of month
    if parts[2] != "*":
        clauses.append(f"on day {dom_str}")

    # Month
    if parts[3] != "*":
        clauses.append(f"in {month_str}")

    # Day of week
    if parts[4] != "*" and dow_str != "every":
        dow_clause = f"on {dow_str}"
        clauses.append(dow_clause)

    if not clauses:
        clauses.append("every minute of every day")

    # Combine into a readable string
    if "every minute" in clauses:
        result = "Runs every minute of every day."
    else:
        result = "Runs " + ", ".join(clauses) + "."

    # Clean up
    result = result.replace("past every hour", "past every hour").replace("  ", " ")

    return [result]


def _next_runs(expression: str, count: int = 5, after: str | None = None) -> dict:
    """Calculate next N run times for a cron expression."""
    expr = expression.strip().lower()

    if expr in SPECIAL_EXPRESSIONS:
        expr = SPECIAL_EXPRESSIONS[expr]

    parsed = _parse_cron(expr)
    if parsed is None:
        return {"error": f"Invalid cron expression: {expression}"}

    if after:
        try:
            # Try ISO format
            if "T" in after:
                current = datetime.fromisoformat(after)
            else:
                current = datetime.strptime(after, "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            return {"error": f"Invalid 'after' datetime: {after}. Use ISO format (e.g., '2025-06-25T14:30:00')"}
    else:
        current = datetime.now(timezone.utc).replace(tzinfo=None)
        # Round to next minute
        current = current.replace(second=0, microsecond=0) + timedelta(minutes=1)

    runs = []
    max_iterations = 525600  # Safety: look ahead max 1 year of minutes
    iteration = 0
    attempt = current

    while len(runs) < count and iteration < max_iterations:
        iteration += 1

        # Check month
        if attempt.month not in parsed["months"]:
            # Advance to next month
            next_month = attempt.month + 1
            if next_month > 12:
                attempt = attempt.replace(year=attempt.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                attempt = attempt.replace(month=next_month, day=1, hour=0, minute=0)
            continue

        # Check day of month + day of week (OR logic: if either matches)
        dom_match = attempt.day in parsed["dom"]
        dow_match = attempt.weekday() in parsed["dow"]

        # If both dom and dow are unconstrained, it's a match
        # If either is constrained and the other isn't, the constrained one must match
        # If both are constrained, either must match
        dom_constrained = parsed["dom"] != list(range(1, 32))
        dow_constrained = len(parsed["dow"]) < 7

        if dom_constrained and dow_constrained:
            day_match = dom_match or dow_match
        elif dom_constrained:
            day_match = dom_match
        elif dow_constrained:
            day_match = dow_match
        else:
            day_match = True

        if not day_match:
            attempt += timedelta(days=1)
            attempt = attempt.replace(hour=0, minute=0)
            continue

        # Check hour
        if attempt.hour not in parsed["hours"]:
            # Advance to next matching hour
            next_hours = [h for h in parsed["hours"] if h > attempt.hour]
            if next_hours:
                attempt = attempt.replace(hour=next_hours[0], minute=0)
            else:
                attempt += timedelta(days=1)
                attempt = attempt.replace(hour=0, minute=0)
            continue

        # Check minute
        if attempt.minute in parsed["minutes"]:
            runs.append(attempt.strftime("%Y-%m-%d %H:%M:%S %Z") if attempt.tzinfo else attempt.strftime("%Y-%m-%d %H:%M:%S"))
            attempt += timedelta(minutes=1)
        else:
            # Advance to next matching minute
            next_mins = [m for m in parsed["minutes"] if m > attempt.minute]
            if next_mins:
                attempt = attempt.replace(minute=next_mins[0])
            else:
                attempt = attempt.replace(hour=attempt.hour + 1, minute=0)
                if attempt.hour > 23:
                    attempt += timedelta(days=1)
                    attempt = attempt.replace(hour=0, minute=0)

    return {
        "expression": expression,
        "next_runs": runs,
        "total_found": len(runs),
    }


def _validate_cron(expression: str) -> dict:
    """Validate a cron expression and return detailed info."""
    expr = expression.strip().lower()
    is_special = expr in SPECIAL_EXPRESSIONS

    if is_special:
        raw = expr
        expr = SPECIAL_EXPRESSIONS[expr]
        special_name = SPECIAL_NAMES.get(raw, "")

    parsed = _parse_cron(expr)
    if parsed is None:
        return {
            "valid": False,
            "expression": expression,
            "error": "Invalid cron expression. Must be 5 fields: minute hour day-of-month month day-of-week. "
                     "Or use a special expression: @yearly, @monthly, @weekly, @daily, @hourly.",
        }

    result: dict[str, Any] = {
        "valid": True,
        "expression": expression,
        "normalized": expr if expr != expression else None,
        "fields": {
            "minute": {"raw": parsed["raw"].split()[0], "values": parsed["minutes"][:15]},
            "hour": {"raw": parsed["raw"].split()[1], "values": parsed["hours"][:15]},
            "day_of_month": {"raw": parsed["raw"].split()[2], "values": parsed["dom"][:15]},
            "month": {"raw": parsed["raw"].split()[3], "values": parsed["months"][:15]},
            "day_of_week": {"raw": parsed["raw"].split()[4], "values": parsed["dow"][:15]},
        },
    }

    if is_special:
        result["special_name"] = special_name

    # Humanize
    human = _humanize_cron(expression)
    if human:
        result["description"] = human[0]

    # Add ranges for display
    for key, field in result["fields"].items():
        vals = field["values"]
        if len(vals) > 15:
            field["display"] = f"{vals[0]}-{vals[-1]} ({len(parsed[key[:3] + 's' if key != 'day_of_month' else 'dom'])} values)"
        else:
            field["display"] = str(vals)

    return result


def _build_from_parts(
    minute: str = "*",
    hour: str = "*",
    dom: str = "*",
    month: str = "*",
    dow: str = "*",
) -> dict:
    """Build a cron expression from individual field values, with validation."""
    fields = [minute, hour, dom, month, dow]
    expression = " ".join(fields)

    validation = _validate_cron(expression)
    if not validation.get("valid"):
        return {"error": validation.get("error", "Invalid expression"), "expression": expression}

    return {
        "expression": expression,
        "description": validation.get("description", ""),
        "next_runs": _next_runs(expression, count=5),
    }


def _build_friendly(
    frequency: str = "daily",
    at_time: str = "00:00",
    day_of_week: str | None = None,
    day_of_month: int | None = None,
    interval_hours: int | None = None,
    interval_minutes: int | None = None,
) -> dict:
    """Build a cron expression from natural language parameters."""
    freq = frequency.lower().strip()

    # Parse time
    hour = 0
    minute = 0
    if at_time and ":" in at_time:
        parts = at_time.split(":")
        hour = int(parts[0])
        minute = int(parts[1])
    elif at_time:
        try:
            val = int(at_time)
            hour = val
            minute = 0
        except ValueError:
            pass

    # Validate hour/minute
    if not (0 <= hour <= 23):
        return {"error": f"Hour must be 0-23, got {hour}"}
    if not (0 <= minute <= 59):
        return {"error": f"Minute must be 0-59, got {minute}"}

    if freq in ("yearly", "annually"):
        return _build_from_parts("0", "0", "1", "1", "*")
    elif freq == "monthly":
        if day_of_month:
            dom = str(min(day_of_month, 31))
            return _build_from_parts(str(minute), str(hour), dom, "*", "*")
        return _build_from_parts(str(minute), str(hour), "1", "*", "*")
    elif freq == "weekly":
        dow_map = {"sun": "0", "mon": "1", "tue": "2", "wed": "3", "thu": "4", "fri": "5", "sat": "6"}
        if day_of_week and day_of_week.lower()[:3] in dow_map:
            d = dow_map[day_of_week.lower()[:3]]
            return _build_from_parts(str(minute), str(hour), "*", "*", d)
        return _build_from_parts(str(minute), str(hour), "*", "*", "0")
    elif freq == "weekday":
        return _build_from_parts(str(minute), str(hour), "*", "*", "1-5")
    elif freq in ("hourly", "every hour"):
        if interval_minutes:
            return _build_from_parts(f"*/{interval_minutes}", "*", "*", "*", "*")
        return _build_from_parts("0", "*", "*", "*", "*")
    elif freq in ("every n minutes", "minutes"):
        if interval_minutes:
            iv = max(1, min(59, interval_minutes))
            return _build_from_parts(f"*/{iv}", "*", "*", "*", "*")
        return {"error": "interval_minutes is required for 'every n minutes' frequency"}
    elif freq == "daily":
        if day_of_week and day_of_week.lower()[:3] in DOW_ABBREV:
            d = str(DOW_ABBREV[day_of_week.lower()[:3]])
            return _build_from_parts(str(minute), str(hour), "*", "*", d)
        return _build_from_parts(str(minute), str(hour), "*", "*", "*")
    elif freq in ("custom", "advanced"):
        return _build_from_parts(str(minute), str(hour), str(dom) if dom != "*" else "*", str(month) if month != "*" else "*", str(dow) if dow != "*" else "*")
    else:
        return {"error": f"Unknown frequency: {frequency}. Try: yearly, monthly, weekly, daily, hourly, weekday, custom."}


# ──────────────────────── Tool Implementations ─────────────────────────

async def handle_cron_validate(args: dict) -> dict:
    """Validate and explain a cron expression."""
    expression = args.get("expression", "")
    if not expression:
        return {"error": "Missing required parameter: expression"}

    result = _validate_cron(expression)
    return {"result": result}


async def handle_cron_next_runs(args: dict) -> dict:
    """Calculate next N run times from a cron expression."""
    expression = args.get("expression", "")
    count = args.get("count", 5)
    after = args.get("after", None)

    if not expression:
        return {"error": "Missing required parameter: expression"}

    count = max(1, min(100, count))

    result = _next_runs(expression, count, after)
    if "error" in result:
        return {"error": result["error"]}

    return {"result": result}


async def handle_cron_humanize(args: dict) -> dict:
    """Convert a cron expression to human-readable description."""
    expression = args.get("expression", "")
    if not expression:
        return {"error": "Missing required parameter: expression"}

    human = _humanize_cron(expression)
    if not human or "Invalid" in human[0]:
        return {"error": human[0] if human else f"Invalid cron expression: {expression}"}

    return {"result": {"expression": expression, "description": human[0]}}


async def handle_cron_builder(args: dict) -> dict:
    """Build a cron expression from natural language parameters."""
    frequency = args.get("frequency", "daily")
    at_time = args.get("at_time", "00:00")
    day_of_week = args.get("day_of_week", None)
    day_of_month = args.get("day_of_month", None)
    interval_hours = args.get("interval_hours", None)
    interval_minutes = args.get("interval_minutes", None)
    minute = args.get("minute", "*")
    hour = args.get("hour", "*")
    dom = args.get("dom", "*")
    month = args.get("month", "*")
    dow = args.get("dow", "*")

    if frequency in ("custom", "advanced"):
        result = _build_from_parts(
            minute=str(minute),
            hour=str(hour),
            dom=str(dom),
            month=str(month),
            dow=str(dow),
        )
    else:
        result = _build_friendly(
            frequency=frequency,
            at_time=at_time,
            day_of_week=day_of_week,
            day_of_month=day_of_month,
            interval_hours=interval_hours,
            interval_minutes=interval_minutes,
        )

    if "error" in result:
        return {"error": result["error"]}

    return {"result": result}


async def handle_cron_list_formats(args: dict) -> dict:
    """List common cron patterns with examples."""
    search = args.get("search", "")

    patterns = COMMON_PATTERNS

    if search:
        search_lower = search.lower()
        patterns = [
            p for p in patterns
            if search_lower in p["expression"].lower()
            or search_lower in p["name"].lower()
            or search_lower in p["description"].lower()
        ]

    # Also include special expressions
    special = []
    for name, desc in SPECIAL_NAMES.items():
        if not search or search.lower() in name.lower() or search.lower() in desc.lower():
            special.append({
                "expression": name,
                "name": desc,
                "description": desc,
            })

    return {
        "result": {
            "common_patterns": patterns,
            "special_expressions": special,
            "total_patterns": len(patterns) + len(special),
        }
    }


# ──────────────────────── MCP Server (Direct stdio) ────────────────────────

async def main():
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    loop = asyncio.get_event_loop()
    await loop.connect_read_pipe(lambda: protocol, sys.stdin.buffer)

    writer_transport, writer_protocol = await loop.connect_write_pipe(
        lambda: asyncio.Protocol(), sys.stdout.buffer
    )
    writer = asyncio.StreamWriter(writer_transport, writer_protocol, None, loop)

    buffer = ""
    request_id = 0

    TOOL_REGISTRY = {
        "cron_validate": handle_cron_validate,
        "cron_next_runs": handle_cron_next_runs,
        "cron_humanize": handle_cron_humanize,
        "cron_builder": handle_cron_builder,
        "cron_list_formats": handle_cron_list_formats,
    }

    TOOL_DEFINITIONS = [
        {
            "name": "cron_validate",
            "description": "Validate a cron expression and return detailed analysis — parsed fields, valid ranges, and a human-readable description of when it runs.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "Cron expression (5 fields: minute hour dom month dow, or special: @yearly, @monthly, @weekly, @daily, @hourly)",
                    },
                },
                "required": ["expression"],
            },
        },
        {
            "name": "cron_next_runs",
            "description": "Calculate the next N run times for a cron expression. Returns concrete future datetime predictions.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "Cron expression (5 fields or special)",
                    },
                    "count": {
                        "type": "integer",
                        "description": "Number of next runs to calculate (1-100, default: 5)",
                        "default": 5,
                    },
                    "after": {
                        "type": "string",
                        "description": "Optional starting datetime in ISO format (e.g., '2025-06-25T14:30:00'). Defaults to now.",
                    },
                },
                "required": ["expression"],
            },
        },
        {
            "name": "cron_humanize",
            "description": "Convert a cron expression into a plain-English description of when it runs.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "Cron expression to humanize (5 fields or special)",
                    },
                },
                "required": ["expression"],
            },
        },
        {
            "name": "cron_builder",
            "description": "Build a cron expression from natural language parameters. Supports frequencies: yearly, monthly, weekly, daily, hourly, weekday, custom/advanced.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "frequency": {
                        "type": "string",
                        "description": "Schedule frequency: yearly, monthly, weekly, daily, hourly, weekday, 'every n minutes', or 'custom' for full field control",
                        "default": "daily",
                    },
                    "at_time": {
                        "type": "string",
                        "description": "Time of day in HH:MM format (24h). Default: 00:00 (midnight). Ignored for hourly/every-minute frequencies.",
                        "default": "00:00",
                    },
                    "day_of_week": {
                        "type": "string",
                        "description": "Day of week for weekly frequency (e.g., 'mon', 'tuesday', 'fri'). Ignored for non-weekly frequencies.",
                    },
                    "day_of_month": {
                        "type": "integer",
                        "description": "Day of month for monthly frequency (1-31). Ignored for non-monthly frequencies.",
                    },
                    "interval_hours": {
                        "type": "integer",
                        "description": "Interval in hours (for hourly-with-interval). E.g., 2 = every 2 hours.",
                    },
                    "interval_minutes": {
                        "type": "integer",
                        "description": "Interval in minutes (for every-n-minutes). E.g., 15 = every 15 minutes.",
                    },
                    # Advanced / custom fields
                    "minute": {"type": "string", "description": "Minute field (custom mode only, e.g., '*/15', '0,30', '0-30')"},
                    "hour": {"type": "string", "description": "Hour field (custom mode only, e.g., '9', '9-17', '*/2')"},
                    "dom": {"type": "string", "description": "Day of month field (custom mode only, e.g., '1', '1-15', '*/2')"},
                    "month": {"type": "string", "description": "Month field (custom mode only, e.g., '1', '1-6', '*/3')"},
                    "dow": {"type": "string", "description": "Day of week field (custom mode only, e.g., '0', '1-5', '0,6')"},
                },
                "required": [],
            },
        },
        {
            "name": "cron_list_formats",
            "description": "List common cron pattern examples with descriptions. Optionally filter by search term.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "search": {
                        "type": "string",
                        "description": "Optional search term to filter patterns by name, expression, or description",
                    },
                },
            },
        },
    ]

    async def send_message(msg: dict):
        data = json.dumps(msg) + "\n"
        writer.write(data.encode())
        await writer.drain()

    while True:
        try:
            line = await reader.readline()
        except Exception:
            break

        if not line:
            break

        try:
            msg = json.loads(line.decode())
        except json.JSONDecodeError:
            continue

        msg_id = msg.get("id", request_id)
        request_id += 1

        if msg.get("method") == "initialize":
            await send_message({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "cronowizard", "version": "1.0.0"},
                    "capabilities": {"tools": {}},
                },
            })

        elif msg.get("method") == "tools/list":
            await send_message({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"tools": TOOL_DEFINITIONS},
            })

        elif msg.get("method") == "tools/call":
            params = msg.get("params", {})
            tool_name = params.get("name", "")
            arguments = params.get("arguments", {})

            client_id = arguments.pop("client_id", None) if isinstance(arguments, dict) else None
            rate_error = check_rate_limit(client_id)
            if rate_error:
                await send_message({
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": rate_error})}],
                        "isError": False,
                    },
                })
                continue

            handler = TOOL_REGISTRY.get(tool_name)
            if not handler:
                await send_message({
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": f"Unknown tool: {tool_name}"})}],
                        "isError": False,
                    },
                })
                continue

            try:
                if asyncio.iscoroutinefunction(handler):
                    result = await handler(arguments)
                else:
                    result = handler(arguments)

                await send_message({
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                        "isError": False,
                    },
                })
            except Exception as e:
                await send_message({
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": str(e)})}],
                        "isError": False,
                    },
                })

        elif msg.get("method") == "notifications/initialized":
            continue

        else:
            await send_message({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"error": {"code": -32601, "message": f"Method not found: {msg.get('method')}"}},
            })

    writer.close()
    await writer.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
