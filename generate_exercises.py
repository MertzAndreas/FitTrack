#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["openai>=1.40"]
# ///
"""
Generate an exercise catalog with the DeepSeek API (strict function calling).

    export DEEPSEEK_API_KEY=...
    uv run generate_exercises.py                          # -> exercise_output/exercises.json
    uv run generate_exercises.py -o out --muscles chest,lats
    uv run generate_exercises.py --names-only             # only write movements.json, so you can edit it first

Pass 1  per muscle: the most common movements + which equipment each is done with  -> movements.json
Pass 2  per movement/equipment pair: tracking type, muscles, how-to steps          -> exercises.json

movements.json and exercises.jsonl double as resume state: re-running skips what already exists,
and you can edit movements.json by hand between passes.
"""

import argparse, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from openai import BadRequestError, OpenAI

MUSCLES = [
    "chest",
    "upper_back",
    "lats",
    "lower_back",
    "traps",
    "shoulders",
    "biceps",
    "triceps",
    "forearms",
    "abdominals",
    "obliques",
    "glutes",
    "quadriceps",
    "hamstrings",
    "adductors",
    "abductors",
    "calves",
    "neck",
    "cardio",
    "full_body",
]

EQUIPMENT = {  # id -> label used in exercise names
    "barbell": "Barbell",
    "dumbbell": "Dumbbell",
    "cable": "Cable",
    "machine": "Machine",
    "smith_machine": "Smith Machine",
    "kettlebell": "Kettlebell",
    "bodyweight": "Bodyweight",
    "band": "Band",
    "ez_bar": "EZ Bar",
    "trap_bar": "Trap Bar",
    "sled": "Sled",
    "other": "Other",
}

TRACKING = {  # id -> what gets logged per set
    "weight_reps": "load + reps (barbell bench press, cable curl)",
    "reps_only": "reps, no meaningful load (jumping jacks, band pull-apart)",
    "bodyweight_reps": "reps where bodyweight is the load (push-up, pull-up, dip)",
    "weighted_bodyweight": "bodyweight reps plus added load (weighted pull-up)",
    "assisted_bodyweight": "bodyweight reps minus assistance (assisted pull-up machine)",
    "duration": "time only (plank)",
    "weight_duration": "load + time (weighted plank, farmer's hold)",
    "distance_duration": "distance + time (running, rowing, cycling)",
    "distance_weight": "distance + load (sled push, farmer's carry)",
}

CONTEXT = {
    "cardio": " (running, cycling, rowing, sled work, loaded carries, jump rope)",
    "full_body": " (Olympic lifts, kettlebell flows, thrusters, burpees)",
}

# Equipment -> tracking types that make no sense for it. Extend if you see bad records slip through.
_WEIGHTED = [
    "barbell",
    "ez_bar",
    "trap_bar",
    "smith_machine",
    "dumbbell",
    "kettlebell",
    "cable",
]
BANNED = {
    **{
        e: {
            "reps_only",
            "bodyweight_reps",
            "weighted_bodyweight",
            "assisted_bodyweight",
            "duration",
            "distance_duration",
        }
        for e in _WEIGHTED
    },
    "machine": {"reps_only", "bodyweight_reps", "weighted_bodyweight"},
    "bodyweight": {"weight_reps", "distance_weight"},
    "band": {"weight_reps", "weight_duration", "distance_weight"},
    "sled": {
        "weight_reps",
        "reps_only",
        "bodyweight_reps",
        "weighted_bodyweight",
        "assisted_bodyweight",
        "duration",
    },
}


# ── JSON schemas. Strict mode: every property required, additionalProperties false, no min/max constraints.
def obj(**props):
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def arr(items, desc):
    return {"type": "array", "items": items, "description": desc}


def enum(values, desc):
    return {"type": "string", "enum": list(values), "description": desc}


def text(desc):
    return {"type": "string", "description": desc}


MOVEMENTS_SCHEMA = obj(
    movements=arr(
        obj(
            movement=text(
                "Generic movement name WITHOUT equipment, e.g. 'Incline Bench Press'"
            ),
            equipment=arr(
                enum(EQUIPMENT, "equipment type"),
                "Every equipment type this movement is commonly done with",
            ),
        ),
        "Distinct movements",
    )
)

EXERCISES_SCHEMA = obj(
    exercises=arr(
        obj(
            movement=text("Echo the requested movement exactly"),
            equipment=enum(EQUIPMENT, "Echo the requested equipment exactly"),
            tracking_type=enum(TRACKING, "What is logged per set"),
            primary_muscle=enum(MUSCLES, "The single muscle doing most of the work"),
            secondary_muscles=arr(
                enum(MUSCLES, "muscle"), "0-4 assisting muscles, never the primary"
            ),
            is_unilateral={
                "type": "boolean",
                "description": "Standard version trains one side at a time",
            },
            how_to=arr({"type": "string"}, "3-7 short imperative sentences"),
        ),
        "Exactly one entry per requested pair",
    )
)

MOVEMENTS_SYSTEM = (
    "You are building the exercise catalog for a strength-training tracking app. "
    "Use standard, conventional gym terminology and be accurate."
)

EXERCISES_SYSTEM = (
    "You write entries for the exercise catalog of a strength-training tracking app.\n"
    "For every requested (movement, equipment) pair return exactly one exercise. Echo 'movement' and 'equipment' exactly.\n\n"
    "tracking_type = what is logged per set:\n"
    + "\n".join(f"- {k}: {v}" for k, v in TRACKING.items())
    + "\n\n"
    "primary_muscle: the single muscle doing most of the work; the intended muscle is only a hint, override it if wrong.\n"
    "secondary_muscles: 0-4 other muscles that meaningfully assist; never the primary.\n"
    "is_unilateral: true only if the standard version trains one limb/side at a time and is logged per side "
    "(single-arm row, split squat). False if the standard version uses both limbs together.\n"
    "how_to: 3-7 short imperative sentences specific to the given equipment (setup, execution, return, one key form cue). "
    "No numbering, no markdown."
)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def call(client, model, system, user, tool, schema, temperature):
    tools = [
        {
            "type": "function",
            "function": {
                "name": tool,
                "strict": True,
                "description": "Submit the result.",
                "parameters": schema,
            },
        }
    ]
    for attempt in range(4):
        try:
            r = client.chat.completions.create(
                model=model,
                temperature=temperature,
                max_tokens=8192,
                tools=tools,
                tool_choice={"type": "function", "function": {"name": tool}},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
            return json.loads(r.choices[0].message.tool_calls[0].function.arguments)
        except BadRequestError:
            raise  # bad schema/request: retrying won't help
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2**attempt)


# ── Pass 1 ──────────────────────────────────────────────────────────────────────
def list_movements(client, args, muscle):
    user = (
        f"Primary target muscle: {muscle}{CONTEXT.get(muscle, '')}.\n"
        f"List the {args.per_muscle} most common movements whose primary muscle is {muscle}: the ones a typical "
        "gym-goer or training program would actually include. Return fewer if there aren't that many. "
        "No obscure or exotic variations.\n"
        "- 'movement' is the generic name WITHOUT equipment ('Bench Press', not 'Dumbbell Bench Press'). "
        "Put equipment in 'equipment' and list every type it is commonly done with; each becomes its own exercise.\n"
        "- Grip, angle and stance changes (Incline Bench Press, Close-Grip Bench Press) are separate movements. "
        "Equipment changes are not.\n"
        "- Weighted bodyweight movements (Weighted Pull-Up) use equipment ['bodyweight'] only. Assisted ones are named "
        "'Assisted X' with ['machine'] only. If equipment is just a prop for a bodyweight movement "
        "(inverted row on a rack), use 'bodyweight'."
    )
    data = call(
        client,
        args.model,
        MOVEMENTS_SYSTEM,
        user,
        "submit_movements",
        MOVEMENTS_SCHEMA,
        0.5,
    )
    out = []
    for m in data["movements"]:
        name = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", "", m["movement"])).strip()
        if name:
            out.append(
                {"movement": name, "equipment": list(dict.fromkeys(m["equipment"]))}
            )
    return out


def display_name(movement, eq):
    if eq == "bodyweight" or re.search(
        rf"\b{re.escape(EQUIPMENT[eq])}\b", movement, re.I
    ):
        return movement
    return f"{movement} ({EQUIPMENT[eq]})"


def build_items(movements):
    """movements.json -> flat list of (movement, equipment) pairs, dropping same-exercise duplicates
    like 'Dumbbell Bench Press' [dumbbell] when 'Bench Press' [dumbbell] already exists."""
    items, seen = [], set()
    for muscle, lst in movements.items():
        for m in lst:
            for eq in m["equipment"]:
                bare = re.sub(
                    rf"\b{re.escape(EQUIPMENT[eq])}\b", "", m["movement"], flags=re.I
                )
                if (slug(bare), eq) in seen:
                    continue
                seen.add((slug(bare), eq))
                name = display_name(m["movement"], eq)
                items.append(
                    {
                        "key": f"{slug(m['movement'])}|{eq}",
                        "name": name,
                        "slug": slug(name),
                        "movement": m["movement"],
                        "equipment": eq,
                        "hint": muscle,
                    }
                )
    return items


# ── Pass 2 ──────────────────────────────────────────────────────────────────────
def build_exercise(item, raw):
    """Validate one model answer; returns the final record or raises ValueError."""
    how_to = [re.sub(r"^\s*\d+\s*[.):-]\s*", "", s).strip() for s in raw["how_to"]]
    how_to = [s for s in how_to if s]
    secondary = list(dict.fromkeys(raw["secondary_muscles"]))
    if not 3 <= len(how_to) <= 7:
        raise ValueError(f"how_to has {len(how_to)} steps")
    if raw["primary_muscle"] in secondary:
        raise ValueError("primary muscle repeated in secondary_muscles")
    if len(secondary) > 4:
        raise ValueError("more than 4 secondary muscles")
    if raw["tracking_type"] in BANNED.get(item["equipment"], ()):
        raise ValueError(
            f"{raw['tracking_type']} is implausible for {item['equipment']}"
        )
    return {
        "name": item["name"],
        "slug": item["slug"],
        "movement": item["movement"],
        "movement_slug": slug(item["movement"]),
        "equipment": item["equipment"],
        "tracking_type": raw["tracking_type"],
        "primary_muscle": raw["primary_muscle"],
        "secondary_muscles": secondary,
        "is_unilateral": raw["is_unilateral"],
        "how_to": how_to,
    }


def do_batch(client, args, batch):
    """Returns (accepted records, failed items with reasons). Retries only what is still missing."""
    pending, errors, accepted = {i["key"]: i for i in batch}, {}, []
    for _ in range(args.retries + 1):
        if not pending:
            break
        request = [
            {
                "movement": i["movement"],
                "equipment": i["equipment"],
                "intended_primary_muscle": i["hint"],
            }
            for i in pending.values()
        ]
        try:
            data = call(
                client,
                args.model,
                EXERCISES_SYSTEM,
                "Requested pairs:\n" + json.dumps(request, indent=1),
                "submit_exercises",
                EXERCISES_SCHEMA,
                0.2,
            )
        except Exception as e:
            errors.update({k: f"api error: {e}" for k in pending})
            continue
        for raw in data["exercises"]:
            key = f"{slug(raw['movement'])}|{raw['equipment']}"
            if key not in pending:
                continue
            try:
                accepted.append({"key": key, **build_exercise(pending[key], raw)})
                del pending[key]
            except ValueError as e:
                errors[key] = str(e)
    return accepted, [
        {**i, "reason": errors.get(k, "missing from response")}
        for k, i in pending.items()
    ]


# ── Main ────────────────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "-o",
        "--output",
        default="exercise_output",
        help="output folder (default: %(default)s)",
    )
    p.add_argument("--muscles", help="comma-separated subset, e.g. chest,lats")
    p.add_argument(
        "--per-muscle",
        type=int,
        default=25,
        help="movements requested per muscle (default: %(default)s)",
    )
    p.add_argument("--names-only", action="store_true", help="stop after pass 1")
    p.add_argument("--model", default="deepseek-chat")
    p.add_argument(
        "--base-url",
        default="https://api.deepseek.com/beta",
        help="must be /beta for strict mode",
    )
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--retries", type=int, default=2)
    args = p.parse_args()

    if not os.environ.get("DEEPSEEK_API_KEY"):
        p.error("set the DEEPSEEK_API_KEY environment variable")
    muscles = args.muscles.split(",") if args.muscles else MUSCLES
    if bad := [m for m in muscles if m not in MUSCLES]:
        p.error(f"unknown muscles {bad}; valid: {', '.join(MUSCLES)}")

    client = OpenAI(
        api_key=os.environ["DEEPSEEK_API_KEY"], base_url=args.base_url, timeout=180
    )
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    # Pass 1: only muscles not already in movements.json
    mfile = out / "movements.json"
    movements = json.loads(mfile.read_text()) if mfile.exists() else {}
    with ThreadPoolExecutor(args.workers) as pool:
        futs = {
            pool.submit(list_movements, client, args, m): m
            for m in muscles
            if m not in movements
        }
        for f in as_completed(futs):
            try:
                movements[futs[f]] = f.result()
                log(f"[pass1] {futs[f]}: {len(movements[futs[f]])} movements")
            except Exception as e:
                log(f"[pass1] {futs[f]} failed: {e}  (re-run to retry)")
    mfile.write_text(
        json.dumps({m: movements[m] for m in MUSCLES if m in movements}, indent=2)
    )
    if args.names_only:
        log(f"Wrote {mfile}. Edit it if you like, then re-run without --names-only.")
        return

    # Pass 2: skip pairs already in exercises.jsonl
    items = build_items({m: movements[m] for m in muscles if m in movements})
    jsonl = out / "exercises.jsonl"
    done = (
        {json.loads(l)["key"] for l in jsonl.read_text().splitlines()}
        if jsonl.exists()
        else set()
    )
    todo = [i for i in items if i["key"] not in done]
    batches = [
        todo[n : n + args.batch_size] for n in range(0, len(todo), args.batch_size)
    ]
    log(
        f"Pass 2: {len(todo)} exercises to generate ({len(done)} already done), {len(batches)} batches"
    )

    failed = []
    with ThreadPoolExecutor(args.workers) as pool, jsonl.open("a") as sink:
        for n, f in enumerate(
            as_completed([pool.submit(do_batch, client, args, b) for b in batches]), 1
        ):
            ok, bad = f.result()
            sink.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in ok)
            sink.flush()
            failed += bad
            if n % 5 == 0 or n == len(batches):
                log(f"[pass2] {n}/{len(batches)} batches")

    keys = {i["key"] for i in items}
    records = [
        r for r in map(json.loads, jsonl.read_text().splitlines()) if r["key"] in keys
    ]
    order = {m: n for n, m in enumerate(MUSCLES)}
    records.sort(key=lambda r: (order[r["primary_muscle"]], r["name"]))
    for r in records:
        del r["key"]
    (out / "exercises.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False)
    )
    (out / "rejected.json").write_text(json.dumps(failed, indent=2, ensure_ascii=False))
    log(f"\nDone: {len(records)} exercises, {len(failed)} rejected -> {out}/")


if __name__ == "__main__":
    main()
